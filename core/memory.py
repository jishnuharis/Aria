import json
import re
import threading
from datetime import datetime, timedelta

import numpy as np

from core import embeddings, db
from core.inference import get_reply

_summary_lock = threading.Lock()

MAX_RECENT_TURNS = 12
MAX_FACT_WORDS = 16
MAX_FACTS_PER_SUBJECT = 150
DEDUP_THRESHOLD = 0.45
CORE_CATEGORIES = {"identity", "personal"}

SEMANTIC_THRESHOLD = 0.24
SEMANTIC_WEIGHT = 3.0

EPISODE_HALF_LIFE_DAYS = 21
EPISODE_ROLLUP_AFTER_DAYS = 45
MERGE_THRESHOLD = 0.6

STOPWORDS = {"the", "a", "an", "is", "are", "of", "to", "and", "in", "on", "for", "with", "her", "she", "he", "his"}


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _parse_expiry(value):
    if not isinstance(value, str):
        return None
    try:
        day = datetime.strptime(value.strip()[:10], "%Y-%m-%d")
    except ValueError:
        return None
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    if day < today - timedelta(days=1) or day > today + timedelta(days=400):
        return None
    return day.strftime("%Y-%m-%d") + " 23:59:59"


def _recency_bonus(kind, created_at) -> float:
    if kind != "episode" or not created_at:
        return 0.0
    try:
        age_days = max(0.0, (datetime.now() - datetime.fromisoformat(str(created_at))).total_seconds() / 86400)
    except ValueError:
        return 0.0
    return 0.5 ** (age_days / EPISODE_HALF_LIFE_DAYS)


def get_db():
    con = db.connect()
    return con


def last_message_time():
    con = get_db()
    row = con.execute("SELECT created_at FROM conversation_log ORDER BY id DESC LIMIT 1").fetchone()
    con.close()
    return row[0] if row else None


def summarize_turns(turns: list, existing_summary: str = "") -> str:
    convo_text = "\n".join(f"{t['role']}: {t['content']}" for t in turns)
    prior = f"Previous summary: {existing_summary}\n\n" if existing_summary else ""
    prompt = f"""{prior}Fold this new conversation segment into an updated running summary.
Keep it to 2-3 sentences. Preserve anything factual, emotional, or likely to be
referenced again. Be concise.
Drop one-off details such as a schedule or times from an email unless the person is still discussing them.

New segment:
{convo_text}"""

    try:
        return get_reply([{"role": "user", "content": prompt}], temperature=0.2)
    except RuntimeError:
        return None


def _compact(fact: str, max_words: int = MAX_FACT_WORDS) -> str:
    words = fact.split()
    if len(words) <= MAX_FACT_WORDS:
        return fact
    return " ".join(words[:max_words]) + "..."


def _derive_subject(fact_text: str):
    t = fact_text.strip()
    m = re.match(r"(user|aria)\b", t, re.IGNORECASE)
    if m:
        return m.group(1).lower(), t
    return None, t


def _stem(word: str) -> str:
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _tokens(text: str, skip_first: bool = False) -> set:
    words = text.lower().replace(".", "").replace(",", "").replace("?", "").replace("!", "").split()
    if skip_first:
        words = words[1:]
    return {_stem(w) for w in words if w not in STOPWORDS}


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _parse_json_list(text: str) -> list:
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end < start:
        return []

    return json.loads(text[start:end + 1])


def _is_valid_fact(f: dict) -> bool:
    text = f.get("fact", "").strip()
    subject = f.get("subject")
    return subject in ("user", "aria") and re.match(rf"{subject}\b", text, re.IGNORECASE) is not None and len(text.split()) >= 3


def _semantic_sims(text: str, rows) -> dict:
    have = [r for r in rows if r["embedding"] is not None]
    if not have or not text.strip():
        return {}
    q = embeddings.embed([text])
    if q is None:
        return {}
    mat = np.vstack([embeddings.from_blob(r["embedding"]) for r in have])
    return {r["id"]: float(s) for r, s in zip(have, mat @ q[0])} 


def get_candidate_facts(text: str, limit: int = 10) -> list[tuple[int, str]]:
    con = get_db()
    rows = con.execute("SELECT id, fact, importance, embedding FROM facts WHERE subject = 'user' "
                       "AND (pinned = 1 OR valid_until IS NULL OR valid_until >= ?)", (_now_str(),)).fetchall()
    con.close()
    words = _tokens(text)
    sims = _semantic_sims(text, rows)
    ranked = sorted(
        rows,
        key=lambda r: (len(words & _tokens(r["fact"], skip_first=True)) + 3 * sims.get(r["id"], 0.0), r["importance"]),
        reverse=True,
    )
    return [(r["id"], r["fact"]) for r in ranked[:limit]]


def _find_duplicate(con, subject: str, new_fact: str, category: str = None):
    new_tokens = _tokens(new_fact, skip_first=True)
    threshold = DEDUP_THRESHOLD
    if category == "commitment":
        threshold = 0.3
        rows = con.execute("SELECT id, fact FROM facts WHERE subject = ? AND category = 'commitment'", (subject,)).fetchall()
    else:
        rows = con.execute("SELECT id, fact FROM facts WHERE subject = ?", (subject,)).fetchall()
    for fact_id, existing_fact in rows:
        sim = _jaccard(new_tokens, _tokens(existing_fact, skip_first=True))
        if sim >= threshold:
            return fact_id
    return None


def _trim_facts(con, subject: str, max_facts: int = MAX_FACTS_PER_SUBJECT):
    count = con.execute("SELECT COUNT(*) FROM facts WHERE subject = ?", (subject, )).fetchone()[0]
    if count <= max_facts:
        return
    excess = count - max_facts
    rows = con.execute(
        "SELECT id FROM facts WHERE subject = ? AND pinned = 0 ORDER BY importance ASC, last_referenced ASC LIMIT ?",
        (subject, excess),
    ).fetchall()
    con.executemany("DELETE FROM facts WHERE id = ?", [(r[0], ) for r in rows])
    con.commit()


def save_mood(mood: dict):
    from core import state
    try:
        cause = json.loads(state._get("mood_cause", "")).get("text")
    except (ValueError, AttributeError, TypeError):
        cause = None
    con = get_db()
    con.execute(
        "INSERT INTO mood_history (warmth, playfulness, concern, energy, curiosity, cause) VALUES (?, ?, ?, ?, ?, ?)",
        (mood["warmth"], mood["playfulness"], mood["concern"], mood["energy"], mood.get("curiosity"), cause),
    )
    con.commit()
    con.close()


def _unit(value, lo, hi):
    try:
        return max(lo, min(hi, float(value)))
    except (TypeError, ValueError):
        return None


def extract_facts(user_message: str, reply: str) -> list[dict]:
    existing = get_candidate_facts(user_message)
    existing_block = "\n".join(f"{i}: {f}" for i, f in existing) or "(none)"

    today = datetime.now()
    prompt = f"""Today is {today:%A %Y-%m-%d}.
Extract any durable facts worth remembering long-term from this exchange.
Only include facts that would still matter in a month (interests, life events,
preferences, relationships, ongoing projects, established opinions), OR a
near-term commitment/plan the user mentioned that's worth checking back on
(things they said they'd do, promises, plans for later today/tomorrow).
Ignore plain small talk and goodbyes with no actual content.

FORMAT RULE — every fact string MUST start with the literal word "User" or "Aria":
- Start with "User" for anything about the human — including commitments they
  mentioned (use category "commitment" for these specifically).
- Start with "Aria" ONLY for a specific, durable opinion/preference Aria revealed
  about herself in her reply — not generic personality flavor, and never anything
  the user asked her to do or remember (that's still a "User" fact).
If a fact can't be clearly written starting with one of those two words, skip it.

Keep each fact to ONE short sentence, max ~{MAX_FACT_WORDS} words. Be terse.
Never record what Aria does NOT know, cannot do, or refused to do.

Facts already stored about the user (id: fact):
{existing_block}

If a NEW fact corrects or updates a stored one (a corrected name, a changed plan or
opinion), add "replaces": [ids of the outdated stored facts]. Otherwise leave it out.

If a fact is only true until a certain date (an exam, a trip, a deadline, "tomorrow"), add
"expires": "YYYY-MM-DD" = the last day it still matters. If it describes something that HAPPENED (an
event, not a lasting trait), add "kind": "episode" and put the date in the fact, e.g.
"User bombed a presentation on 2026-10-20". Otherwise leave both out.
Schedules, timetables, meeting times and plans for a specific day or week (including ones read out of an
email or document) are only true until they pass: always give them an "expires" date.
If the exchange creates a running joke, a nickname or a shared reference only the two of them would get,
store it with category "inside_joke".

Also rate every fact: "salience" from 0 to 1 (how much it would matter to the person: a small preference 0.3, a big life event 0.9)
and "valence" from -1 to 1 (how good or bad it was for them: bombed a presentation -0.7, got a job 0.9, neutral 0).

Return ONLY a JSON array, like: [{{"fact": "User ...", "category": "...", "replaces": [], "expires": null, "kind": "fact", "salience": 0.5, "valence": 0.0}}]
If nothing worth remembering happened, return [].

user: {user_message}
reply: {reply}"""

    try:
        result = get_reply([{"role": "user", "content": prompt}], temperature=0.2)
        raw_facts = _parse_json_list(result)
    except (json.JSONDecodeError, RuntimeError):
        return []

    offered_ids = {i for i, _ in existing}
    cleaned = []
    for f in raw_facts:
        if not isinstance(f, dict):
            continue
        subject, fact_text = _derive_subject(f.get("fact", ""))
        if subject is None:
            continue

        replaces = f.get("replaces") or []
        if not isinstance(replaces, list):
            replaces = []
        cleaned.append({
            "fact": _compact(fact_text),
            "category": f.get("category", "general"),
            "subject": subject,
            "replaces": [i for i in replaces if i in offered_ids],
            "expires": _parse_expiry(f.get("expires")),
            "kind": "episode" if f.get("kind") == "episode" else "fact",
            "salience": _unit(f.get("salience"), 0.0, 1.0),
            "valence": _unit(f.get("valence"), -1.0, 1.0),
        })

    return cleaned


def _store_embeddings(con, rows: list[tuple[int, str]]):
    if not rows:
        return
    vecs =  embeddings.embed([text for _, text in rows])
    if vecs is None:
        return
    con.executemany(
        "UPDATE facts SET embedding = ? WHERE id = ?",
        [(embeddings.to_blob(v), fid) for v, (fid, _) in zip(vecs, rows)],
    )
    con.commit()


def save_facts(facts: list[dict], source_id=None):
    if not facts:
        return
    con = get_db()
    subjects_touched = set()
    new_rows = []

    for f in facts:
        if not _is_valid_fact(f):
            continue
        for old_id in f.get("replaces", []):
            con.execute("DELETE FROM facts WHERE id = ? AND subject = ?", (old_id, f["subject"]))
        if f.get("category") == "commitment" and not f.get("expires"):
            f["expires"] = (datetime.now() + timedelta(hours=36)).strftime("%Y-%m-%d %H:%M:%S")
        dup_id = None if f.get("kind") == "episode" else _find_duplicate(con, f["subject"], f["fact"], f.get("category"))
        if dup_id is not None:
            con.execute(
                "UPDATE facts SET last_referenced = ?, importance = CASE WHEN importance < 0.8 THEN MIN(0.8, importance + 0.05) ELSE importance END, "
                "valid_until = COALESCE(?, valid_until) WHERE id = ?",
                (datetime.now(), f.get("expires"), dup_id),
            )
        else:
            sal = f.get("salience")
            importance = 0.9 if f["category"] in CORE_CATEGORIES else (0.5 if sal is None else round(min(0.8, 0.35 + 0.5 * sal), 2))
            cur = con.execute(
                "INSERT INTO facts (fact, category, subject, last_referenced, importance, valid_until, kind, source_id, valence, salience) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (f["fact"], f["category"], f["subject"], datetime.now(), importance,
                 f.get("expires"), f.get("kind", "fact"), source_id, f.get("valence"), sal),
            )
            new_rows.append((cur.lastrowid, f["fact"]))
        subjects_touched.add(f["subject"])

    con.commit()
    _store_embeddings(con, new_rows)
    for subject in subjects_touched:
        _trim_facts(con, subject)
    con.close()


VAGUE_BELOW_SIM = 0.32


def _mood_valence(mood) -> float:
    if not mood:
        return 0.0
    v = (mood.get("warmth", 0.5) - 0.5) + 0.5 * (mood.get("energy", 0.5) - 0.5) - mood.get("concern", 0.0)
    return max(-1.0, min(1.0, v))


def _recall_rows(con, subject: str):
    return con.execute(
        "SELECT id, fact, importance, embedding, kind, valence, category, created_at FROM facts WHERE subject = ? "
        "AND (pinned = 1 OR valid_until IS NULL OR valid_until >= ?)", (subject, _now_str()),
    ).fetchall()


def _score_rows(user_message: str, rows, mood=None) -> list[dict]:
    words = _tokens(user_message)
    sims = _semantic_sims(user_message, rows)
    mv = _mood_valence(mood)
    out = []
    for r in rows:
        shared = words & _tokens(r["fact"], skip_first=True)
        sim = sims.get(r["id"], 0.0)
        semantic_hit = sim >= SEMANTIC_THRESHOLD
        parts = {"words": len(shared) * 2, "importance": r["importance"],
                 "meaning": sim * SEMANTIC_WEIGHT if semantic_hit else 0.0,
                 "recency": _recency_bonus(r["kind"], r["created_at"]), "mood": 0.0}
        if r["valence"] is not None and r["kind"] == "episode":
            parts["mood"] = 0.4 * max(0.0, mv * r["valence"])
        out.append({"id": r["id"], "fact": r["fact"], "importance": r["importance"], "category": r["category"],
                    "shared": sorted(shared), "sim": sim, "matched": bool(shared) or semantic_hit,
                    "parts": parts, "score": sum(parts.values())})
    return out


def _pick(scored: list, limit: int, core_count: int, core_threshold: float):
    core = sorted((s for s in scored if s["importance"] >= core_threshold),
                  key=lambda s: (s["importance"], s["id"]), reverse=True)[:core_count]
    core_ids = {s["id"] for s in core}
    topic = sorted((s for s in scored if s["matched"] and s["id"] not in core_ids),
                   key=lambda s: (s["score"], s["id"]), reverse=True)[:max(0, limit - len(core))]
    return core, topic


def _is_vague(s: dict) -> bool:
    return (not s["shared"] and s["sim"] < VAGUE_BELOW_SIM and s["importance"] < 0.6
            and (s["category"] or "") not in CORE_CATEGORIES)


def retrieve_relevant_facts(user_message: str, subject: str = "user", limit: int = 5, core_count: int = 2, core_threshold: float = 0.85, mood=None, mark_vague: bool = False) -> list[str]:
    con = get_db()
    scored = _score_rows(user_message, _recall_rows(con, subject), mood)
    core, topic = _pick(scored, limit, core_count, core_threshold)
    if topic:
        con.executemany(
            "UPDATE facts SET last_referenced = ?, importance = CASE WHEN importance < 0.8 THEN MIN(0.8, importance + 0.03) ELSE importance END WHERE id = ?",
            [(datetime.now(), s["id"]) for s in topic]
        )
        con.commit()
    con.close()
    return [s["fact"] for s in core] + [("[vague] " if mark_vague and _is_vague(s) else "") + s["fact"] for s in topic]


def explain_recall(query: str, mood=None, limit: int = 5, others: int = 12) -> dict:
    con = get_db()
    rows = _recall_rows(con, "user")
    con.close()
    scored = _score_rows(query, rows, mood)
    core, topic = _pick(scored, limit, 2, 0.85)
    picked = {s["id"]: "always-on" for s in core} | {s["id"]: "topic" for s in topic}
    rest = sorted((s for s in scored if s["id"] not in picked), key=lambda s: s["score"], reverse=True)[:others]
    nodes = [{"id": s["id"], "fact": s["fact"], "importance": round(s["importance"], 2), "shared": s["shared"],
              "sim": round(s["sim"], 2), "score": round(s["score"], 2),
              "parts": {k: round(v, 2) for k, v in s["parts"].items()},
              "picked": picked.get(s["id"]), "vague": picked.get(s["id"]) == "topic" and _is_vague(s)}
            for s in core + topic + rest]
    by_id = {r["id"]: r for r in rows}
    edges = []
    for i, a in enumerate(nodes):
        for b in nodes[i + 1:]:
            ra, rb = by_id[a["id"]], by_id[b["id"]]
            if ra["embedding"] is not None and rb["embedding"] is not None:
                linked = float(embeddings.from_blob(ra["embedding"]) @ embeddings.from_blob(rb["embedding"])) >= 0.45
            else:
                linked = _jaccard(_tokens(a["fact"], skip_first=True), _tokens(b["fact"], skip_first=True)) >= 0.2
            if linked:
                edges.append({"a": a["id"], "b": b["id"]})
    return {"query": query, "nodes": nodes, "edges": edges}


def get_all_facts(subject: str = "aria", exclude_categories: tuple = ()) -> list[str]:
    sql = "SELECT fact FROM facts WHERE subject = ?"
    params = [subject]
    if exclude_categories:
        sql += f" AND COALESCE(category, '') NOT IN ({', '.join('?' * len(exclude_categories))})"
        params += list(exclude_categories)
    con = get_db()
    rows = con.execute(sql, params).fetchall()
    con.close()
    return [r[0] for r in rows]



def save_history(history: list, from_idx: int = 0, trace_id=None, source: str = "app"):
    con = get_db()
    con.executemany(
        "INSERT INTO conversation_log (role, content, trace_id, source) VALUES (?, ?, ?, ?)",
        [(m["role"], m["content"], trace_id if m["role"] == "assistant" else None, source) for m in history[from_idx:]],
    )
    con.commit()
    con.close()


def last_message_id():
    con = get_db()
    row = con.execute("SELECT MAX(id) FROM conversation_log").fetchone()
    con.close()
    return row[0]


def load_history(limit: int = MAX_RECENT_TURNS) -> list:
    con = get_db()
    rows = con.execute("SELECT role, content FROM conversation_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    con.close()
    return [{"role": r, "content": c} for r, c in reversed(rows)]


def _history_row(r) -> dict:
    return {"id": r["id"], "role": r["role"], "content": r["content"], "created_at": r["created_at"],
            "trace_id": r["trace_id"], "source": r["source"], "flagged": bool(r["flagged"])}


def load_recent_history(limit: int = 200) -> list:
    con = get_db()
    rows = con.execute("SELECT id, role, content, created_at, trace_id, source, "
                       "EXISTS(SELECT 1 FROM reply_feedback f WHERE f.trace_id = conversation_log.trace_id) AS flagged "
                       "FROM conversation_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    con.close()
    return [_history_row(r) for r in reversed(rows)]


def load_older_history(before_id: int, limit: int = 200) -> list:
    con = get_db()
    rows = con.execute(
        "SELECT id, role, content, created_at, trace_id, source, "
        "EXISTS(SELECT 1 FROM reply_feedback f WHERE f.trace_id = conversation_log.trace_id) AS flagged "
        "FROM conversation_log WHERE id < ? ORDER BY id DESC LIMIT ?",
        (before_id, limit),
    ).fetchall()
    con.close()
    return [_history_row(r) for r in reversed(rows)]


def load_context():
    from core import state
    con = get_db()
    rows = con.execute("SELECT role, content FROM conversation_log ORDER BY id DESC LIMIT ?",
                       (MAX_RECENT_TURNS,)).fetchall()
    con.close()
    return state._get("conv_summary", ""), [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


def update_summary():
    if not _summary_lock.acquire(blocking=False):
        return

    try:
        from core import state
        upto = int(state._get("conv_summary_upto", "0"))
        con = get_db()
        start = con.execute("SELECT MIN(id) FROM (SELECT id FROM conversation_log ORDER BY id DESC LIMIT ?)",
                            (MAX_RECENT_TURNS,)).fetchone()[0] or 0
        aged = con.execute("SELECT id, role, content FROM conversation_log WHERE id > ? AND id < ? ORDER BY id",
                        (upto, start)).fetchall()
        con.close()
        if len(aged) < 6:
            return
        aged = aged[-40:]
        new = summarize_turns([dict(r) for r in aged], state._get("conv_summary", ""))
        if not new:
            return
        state._set("conv_summary", new)
        state._set("conv_summary_upto", aged[-1]["id"])
    finally:
        _summary_lock.release()


def get_due_commitments(min_age_hours=3, max_age_days=3, limit=1):
    con = get_db()
    rows = con.execute(
        "SELECT id, fact FROM facts WHERE category='commitment' AND subject='user' "
        "AND created_at < datetime('now', ?) AND created_at > datetime('now', ?) "
        "AND (valid_until IS NULL OR valid_until > datetime('now', 'localtime')) "
        "ORDER BY created_at DESC LIMIT ?",
        (f"-{min_age_hours} hours", f"-{max_age_days} days", limit)).fetchall()
    con.close()
    return [(r["id"], r["fact"]) for r in rows]


def drop_facts(fact_id):
    con = get_db()
    con.execute("DELETE FROM facts WHERE id = ? ", (fact_id,))
    con.commit()
    con.close()


def consolidate() -> dict:
    stats = {"expired": 0, "merged": 0, "rolled_up": 0}
    con = get_db()

    cutoff = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    stats["expired"] = con.execute("DELETE FROM facts WHERE valid_until IS NOT NULL AND pinned = 0 AND valid_until < ? AND kind != 'episode'", (cutoff,)).rowcount

    rows = con.execute("SELECT id, fact, subject, category, importance, pinned FROM facts "
                       "WHERE category != 'commitment' ORDER BY id").fetchall()
    gone, bumped = set(), {}
    for i, a in enumerate(rows):
        if a["id"] in gone:
            continue
        ta = _tokens(a["fact"], skip_first=True)
        for b in rows[i + 1:]:
            if b["id"] in gone or b["subject"] != a["subject"]:
                continue
            if _jaccard(ta, _tokens(b["fact"], skip_first=True)) >= MERGE_THRESHOLD:
                if a["pinned"] and b["pinned"]:
                    continue
                keep, drop = (a, b) if (a["pinned"], a["importance"]) > (b["pinned"], b["importance"]) else (b, a)
                gone.add(drop["id"])
                bumped[keep["id"]] = True
                if drop is a:
                    break

    if gone:
        con.executemany("DELETE FROM facts WHERE id = ?", [(i,) for i in gone])
        _now = datetime.now()
        con.executemany("UPDATE facts SET last_referenced = ?, importance = CASE WHEN importance < 0.8 THEN MIN(0.8, importance + 0.02) ELSE importance END WHERE id = ?", [(_now, i) for i in bumped if i not in gone])
        stats["merged"] = len(gone)

    old_cut = (datetime.now() - timedelta(days=EPISODE_ROLLUP_AFTER_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    old = con.execute("SELECT id, fact FROM facts WHERE kind = 'episode' AND subject = 'user' AND created_at < ? "
                      "ORDER BY created_at LIMIT 30", (old_cut,)).fetchall()
    con.commit()

    if len(old) >= 8:
        prompt = ("Compress these dated events about the user into at most 3 short sentences that keep the "
                  "important facts and rough dates. Each sentence must start with the word \"User\" and be at most "
                  "25 words. Return ONLY a JSON array of strings.\n\n" + "\n".join(f"- {r['fact']}" for r in old))
        try:
            summaries = _parse_json_list(get_reply([{"role": "user", "content": prompt}], temperature=0.2))
        except (json.JSONDecodeError, RuntimeError):
            summaries = []
        ok = (isinstance(summaries, list) and 1 <= len(summaries) <= 3 and all(isinstance(t, str) and t.startswith("User") and 3 <= len(t.split()) <= 30 for t in summaries))
        if ok:
            con.executemany(
                "INSERT INTO facts (fact, category, subject, last_referenced, importance, kind) VALUES (?, 'summary', 'user', ?, 0.6, 'fact')",
                [(t, datetime.now()) for t in summaries]
            )
            con.executemany("DELETE FROM facts WHERE id = ?", [(r["id"],) for r in old])
            con.commit()
            stats["rolled_up"] = len(old)

    con.close()
    return stats


def _consolidate_safely():
    try:
        print(f"[memory] consolidated: {consolidate()}")
    except Exception as e:
        print(f"[memory] consolidation failed: {e}")
 

def decay_facts():
    from core import state
    today = datetime.now().strftime("%Y-%m-%d")
    if state._get("last_decay_date") == today:
        return
    con = get_db()
    con.execute("UPDATE facts SET importance = MAX(0.1, importance - 0.02) "
                "WHERE category NOT IN ('identity','personal', 'relationship') AND pinned = 0 "
                "AND COALESCE(last_referenced, created_at) < datetime('now','-14 days')")
    con.commit()
    con.close()
    state._set("last_decay_date", today)

    threading.Thread(target=_consolidate_safely, daemon=True).start()


