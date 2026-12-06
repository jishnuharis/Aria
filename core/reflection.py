import json
from datetime import datetime, timedelta

from core import db, memory, relationship, state, engagement
from core.inference import get_reply

MIN_NEW_USER_MESSAGES = 6
MAX_TRANSCRIPT_MESSAGES = 80
MIN_IDLE_MINUTES = 30

STANCE_COOLDOWN_DAYS = 7

PROMPT = """You are Aria, privately reflecting at the end of the day. Below is the conversation you had with the user since your last reflection, and what you already know about them.

Reply with ONLY a JSON object with exactly these keys:
journal: a string, 3 to 5 sentences in first person about what happened, how it felt, and what you want to follow up on.
user_insights: a list of 0 to 3 strings, each a pattern you noticed about the user, starting with the word User, under 16 words.
aria_reflections: a list of 0 to 2 strings, each an opinion or feeling of yours that formed today, starting with the word Aria, under 16 words.
moments: a list of 0 to 2 strings, each a shared moment between you and the user worth keeping (an inside joke, a milestone, a hurt, a boundary they set), starting with the words User and Aria, under 16 words.
relationship_delta: an object like {"closeness": 0.01, "trust": 0.0, "tension_resolved": false}. closeness and trust are between -0.03 and 0.03: how today moved things between you. Use 0 when nothing changed. tension_resolved is true only if something that felt off between you got smoothed over today.
aria_changed_mind: a list of 0 or 1 objects like {"id": 12, "now": "Aria ..."}, ONLY if something today genuinely changed one of your opinions listed below (use its id). Usually empty.

Rules: only record patterns supported by what was actually said. Never diagnose, and never guess at private matters. Skip anything you are unsure about. Empty lists are fine.

Already known about the user:
__KNOWN__

Your current opinions (id: text):
__OPINIONS__

How they reacted when you brought things up lately (use it to choose what to follow up on and which moments matter; never change an opinion just to please them):
__ENGAGEMENT__

Conversation:
__CONVO__"""


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _due() -> bool:
    last = state._get('reflect_date')
    if last == _today() or state.minutes_since_active() < MIN_IDLE_MINUTES:
        return False
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    stale = last is None or last < yesterday
    return datetime.now().hour >= 20 or stale


def _parse_object(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        return {}
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _clean(items, prefix: str) -> list:
    if not isinstance(items, list):
        return[]
    out = []
    for t in items:
        if isinstance(t, str) and t.strip().lower().startswith(prefix.lower()):
            out.append(memory._compact(" ".join(t.split())))
    return out[:3]


def latest_journal(max_chars: int = 400) -> str:
    try:
        con = db.connect()
        row = con.execute("SELECT text FROM journal ORDER BY day DESC LIMIT 1").fetchone()
        con.close()
    except Exception:
        return ""
    return row["text"][:max_chars] if row else ""


def _stance_changes(items, valid_ids) -> list:
    last = state._get("stance_changed_on")
    if last and (datetime.now() - datetime.strptime(last, "%Y-%m-%d")).days < STANCE_COOLDOWN_DAYS:
        return []
    if not isinstance(items, list):
        return []
    for it in items[:1]:
        try:
            rid = int(it.get("id"))
        except (AttributeError, TypeError, ValueError):
            continue
        now = it.get("now")
        if rid in valid_ids and isinstance(now, str) and now.strip().lower().startswith("aria"):
            state._set("stance_changed_on", _today())
            return [{"fact": memory._compact(" ".join(now.split())), "category": "reflection",
                     "subject": "aria", "replaces": [rid]}]
    return []


def maybe_run(force: bool = False) -> bool:
    try:
        if not force and not _due():
            return False
        upto = int(state._get("reflect_upto", "0"))
        con = db.connect()
        rows = con.execute("SELECT id, role, content FROM conversation_log WHERE id > ? ORDER BY id",
                           (upto,)).fetchall()
        con.close()
        if sum(1 for r in rows if r["role"] == "user") < MIN_NEW_USER_MESSAGES:
            return False
        rows = rows[-MAX_TRANSCRIPT_MESSAGES:]
        convo = "\n".join(f"{'user' if r['role'] == 'user' else 'you'}: {r['content'][:300]}" for r in rows)
        known = "\n".join(f" - {f}" for f in memory.get_all_facts('user')[-25:]) or "(nothing yet)"

        con = db.connect()
        opinions = con.execute("SELECT id, fact FROM facts WHERE subject = 'aria' AND category = 'reflection' "
                               "ORDER BY id DESC LIMIT 12").fetchall()
        con.close()
        opinions_block = "\n".join(f"{r['id']}: {r['fact']}" for r in opinions) or "(none yet)"
        prompt = (PROMPT.replace("__KNOWN__", known).replace("__CONVO__", convo)
                  .replace("__OPINIONS__", opinions_block)
                  .replace("__ENGAGEMENT__", engagement.to_reflection_block()))

        data = _parse_object(get_reply([{"role": "user", "content": prompt}], temperature=0.4, max_tokens=700))
        if not data:
            state._set("reflect_date", _today())
            return False

        facts = [{"fact": t, "category": "insight", "subject": "user"}
                 for t in _clean(data.get("user_insights"), "User")]
        facts += [{"fact": t, "category": "reflection", "subject": "aria"}
                  for t in _clean(data.get("aria_reflections"), "Aria")]
        facts += [{"fact": t, "category": "relationship", "subject": "user", "kind": "moment", "salience": 0.8}
                  for t in _clean(data.get("moments", ""), "User")]
        facts += _stance_changes(data.get("aria_changed_mind"), {r["id"] for r in opinions})
        relationship.apply_delta(data.get("relationship_delta"))
        memory.save_facts(facts)
        engagement.apply_to_memory()

        journal = " ".join(str(data.get("journal") or "").split())[:900]
        if journal:
            con = db.connect()
            con.execute("INSERT INTO journal (day, text) VALUES (?, ?) "
                        "ON CONFLICT(day) DO UPDATE SET text = excluded.text", (_today(), journal))
            con.commit()
            con.close()
        state._set("reflect_date", _today())
        state._set("reflect_upto", rows[-1]["id"])
        print(f"[reflection] saved {len(facts)} fact(s), journal: {bool(journal)}")
        return True
    except Exception as e:
        print(f"[reflection] failed: {e}")
        return False
