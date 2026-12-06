import random
import re
import requests
import json

from datetime import datetime
from config import TAVILY_API_KEY, RESEARCH_DAILY_CAP, RESEARCH_INACTIVITY_MINUTES
from core import db, memory, persona, state
from core.inference import get_reply, call_ollama, call_groq, call_gemini

_RESEARCH_PROVIDER_ORDER = [call_ollama, call_groq, call_gemini]
_STRIP_ARIA_PREFIX = re.compile(r"^aria\s+", re.IGNORECASE)

USER_TOPIC_SHARE = 0.6
REPEAT_DAYS = 14
SKIP_CATEGORIES = ('commitment', 'identity', 'personal', 'insight')

PROJECT_MAX_NOTES = 6
PROJECT_MAX_DAYS = 10


def _persona_topics() -> list:
    topics = list(persona.load_persona().get("interests", {}).get("core", []))
    for fact in memory.get_all_facts("aria", exclude_categories=("reflection",)):
        if fact.lower().startswith("aria learned about"):
            continue
        topics.append(_STRIP_ARIA_PREFIX.sub("", fact).rstrip('.'))
    return topics


def _user_facts() -> list:
    marks = ", ".join("?" * len(SKIP_CATEGORIES))
    con = db.connect()
    rows = con.execute(
        "SELECT fact FROM facts WHERE subject = 'user' AND kind = 'fact' AND importance >= 0.5 "
        f'AND category NOT IN ({marks}) AND (valid_until IS NULL OR valid_until >= ?)',
        (*SKIP_CATEGORIES, memory._now_str()),
    ).fetchall()
    con.close()
    return [r["fact"] for r in rows]


def _to_query(fact: str):
    prompt = ("Turn this private note about a person into a web search query of 3 to 6 words about the SUBJECT "
              "they care about. Never include their name or any personal detail. Reply with the query only.\n\n"
              f"Note: {fact}")
    try:
        q = get_reply([{"role": "user", "content": prompt}], temperature=0.2, max_tokens=30,
                      provider_chain=_RESEARCH_PROVIDER_ORDER)
    except RuntimeError:
        return None
    q = q.strip().splitlines()[0].strip().strip(".").replace('"', "").replace("'", "") if q.strip() else ""
    return q if 3 <= len(q) <= 80 else None


def _recent() -> list:
    con = db.connect()
    rows = con.execute("SELECT query, summary FROM curiosity_log WHERE created_at > datetime('now', ?) "
                       "ORDER BY id DESC", (f"-{REPEAT_DAYS} days",)).fetchall()
    con.close()
    return rows


def _seen(query: str, recent) -> bool:
    tokens = memory._tokens(query)
    return any(memory._jaccard(tokens, memory._tokens(r["query"])) >= 0.6 for r in recent)


def project_active():
    try:
        p = json.loads(state._get("project", ""))
        age = (datetime.now() - datetime.fromisoformat(p["started"])).days
    except (ValueError, KeyError, TypeError):
        return None
    if age > PROJECT_MAX_DAYS or len(p.get("notes", [])) >= PROJECT_MAX_NOTES:
        state._set("project", "")
        return None
    return p


def _project_update(topic: dict, message: str):
    p = project_active()
    if topic["kind"] == "project" and p:
        p["notes"] = (p.get("notes", []) + [message[:200]])[-PROJECT_MAX_NOTES:]
        state._set("project", json.dumps(p))
    elif topic["kind"] == "own" and p is None and random.random() < 0.3:
        state._set("project", json.dumps({"topic": topic["query"], "started": datetime.now().isoformat(),
                                          "notes": [message[:200]]}))


def recent_activity(days: int = 3, limit: int = 3) -> list:
    try:
        con = db.connect()
        rows = con.execute("SELECT query FROM curiosity_log WHERE created_at > datetime('now', ?) "
                           "ORDER BY id DESC LIMIT ?", (f"-{days} days", limit)).fetchall()
        con.close()
    except Exception:
        return []
    return list(dict.fromkeys(r["query"] for r in rows))


def pick_topic():
    recent = _recent()
    proj = project_active()
    if proj and random.random() < 0.5:
        return {"query": proj["topic"], "fact": None, "kind": "project", "notes": proj.get("notes", [])}
    facts = _user_facts()
    if facts and random.random() < USER_TOPIC_SHARE:
        random.shuffle(facts)
        for fact in facts[:3]:
            query = _to_query(fact)
            if query and not _seen(query, recent):
                return {"query": query, "fact": fact, "kind": "user"}
    topics = _persona_topics()
    random.shuffle(topics)
    for topic in topics[:5]:
        if not _seen(topic, recent):
            return {"query": topic, "fact": None, "kind": "own"}
    return None


def search_topic(topic: str, max_results: int = 3) -> list[str]:
    if not TAVILY_API_KEY:
        raise RuntimeError("TAVILY_API_KEY not set")

    r = requests.post(
        "https://api.tavily.com/search",
        json={
            "api_key": TAVILY_API_KEY,
            "query": topic,
            "max_results": max_results,
            "search_depth": "basic",
        },
        timeout=10,
    )
    r.raise_for_status()
    results = r.json().get("results", [])
    return [res["content"] for res in results if res.get("content")]


def synthesize(topic: dict, snippets: list, already_shared: list) -> str:
    query, fact = topic["query"], topic["fact"]
    context = "\n".join(f"- {s[:300]}" for s in snippets)
    shared = "\n".join(f"- {s}" for s in already_shared[:5]) or "(nothing)"
    if topic["kind"] == "user":
        why = f"You looked up {query} because you remembered this about the user: {fact}."
        ask = ("Share the single most interesting or useful bit, the way a friend who remembered what they are "
               "into would: tie it to them naturally, in 1 or 2 casual sentences.")
    elif topic["kind"] == "project":
        notes = "\n".join(f"- {n}" for n in topic.get("notes", [])[-3:]) or "(nothing yet)"
        why = f"You've been digging into {query} on your own over the past few days. Your earlier notes:\n{notes}"
        ask = "Share one new thing since then, like a small update on something you've been working through: casual, 1 or 2 sentences."
    else:
        why = f"You got curious and looked up {query} because it is something you are into."
        ask = "Mention the single most interesting bit like a random thing you just learned: casual, 1 or 2 sentences."
    prompt = (f"{why} Here is what you found:\n\n{context}\n\n"
              f"Things you already told them recently (do not repeat these):\n{shared}\n\n"
              f"{ask} Never say you researched or found an article, and never write the word User.")
    return get_reply([{"role": "user", "content": prompt}], temperature=0.8, provider_chain=_RESEARCH_PROVIDER_ORDER)


def _log(topic: dict, message: str):
    con = db.connect()
    con.execute("INSERT INTO curiosity_log (query, kind, summary) VALUES (?, ?, ?)",
                (topic["query"], topic["kind"], message))
    con.commit()
    con.close()


def run_research_cycle(current_mood: dict) -> str | None:
    if state.minutes_since_active() < RESEARCH_INACTIVITY_MINUTES:
        return None
    if state.research_count_today() >= RESEARCH_DAILY_CAP:
        return None

    topic = pick_topic()
    if not topic:
        return None

    try:
        snippets = search_topic(topic["query"])
        if not snippets:
            return None
        message = synthesize(topic, snippets, [r["summary"] for r in _recent()])
    except Exception as e:
        print(f"[curiosity] research cycle failed: {e}")
        return None

    state.increament_research_count()
    _log(topic, message)
    _project_update(topic, message)
    memory.save_facts([{"fact": f"Aria learned about {topic['query']}", "category": "curiosity", "subject": "aria"}])
    return message
