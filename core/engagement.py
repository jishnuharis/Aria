import re

from core import db, embeddings, memory

WINDOW_HOURS = 6
FILLER = {"aria", "user", "you", "i", "it", "that", "this", "my", "your", "was", "be", "about", "they", "them"}
_DISMISSIVE = re.compile(r"^\W*(k|ok|okay|hm+|sure|whatever|nvm|anyway|stop|idc)\b\W*$", re.I)
_RESPONSIVE = re.compile(r"\b(haha+|lol|lmao|yes|yeah|true|exactly|same|aww+|remember|why|really|"
                         r"what do you mean|i (dis)?agree)\b", re.I)


def _words(text: str, skip_first: bool = False) -> set:
    return memory._tokens(text, skip_first=skip_first) - FILLER


def _similarity(a: str, b: str) -> float:
    vecs = embeddings.embed([a, b])
    return 0.0 if vecs is None else float(vecs[0] @ vecs[1])


def _mentions(reply: str, fact: str) -> bool:
    wanted = _words(fact, skip_first=True)
    shared = wanted & _words(reply)
    if len(shared) >= 2 and len(shared) / len(wanted) >= 0.3:
        return True
    return _similarity(reply, fact) >= 0.55


def note_surfaced(reply: str, trace_id=None, user_text: str = ""):
    try:
        con = db.connect()
        rows = con.execute("SELECT id, fact FROM facts WHERE (subject = 'aria' AND category = 'reflection') "
                           "OR kind = 'moment' ORDER BY id DESC LIMIT 60").fetchall()
        for r in rows:
            if _mentions(reply, r["fact"]) and not (user_text and _mentions(user_text, r["fact"])):
                con.execute("INSERT INTO surfaced (fact_id, trace_id) VALUES (?, ?)", (r["id"], trace_id))
        con.commit()
        con.close()
    except Exception as e:
        print(f"[engagement] could not note: {e}")


def _responded(user_text: str, fact: str) -> bool:
    if _DISMISSIVE.match(user_text):
        return False
    if _RESPONSIVE.search(user_text) or _words(fact, skip_first=True) & _words(user_text):
        return True
    return _similarity(user_text, fact) >= 0.4


def score_reply(user_text: str):
    try:
        con = db.connect()
        rows = con.execute("SELECT s.id, f.fact FROM surfaced s JOIN facts f ON f.id = s.fact_id "
                           "WHERE s.engaged IS NULL AND s.created_at > datetime('now', ?)",
                           (f"-{WINDOW_HOURS} hours",)).fetchall()
        for r in rows:
            con.execute("UPDATE surfaced SET engaged = ? WHERE id = ?",
                        (int(_responded(user_text, r["fact"])), r["id"]))
        con.commit()
        con.close()
    except Exception as e:
        print(f"[engagement] could not score: {e}")


_RESOLVED = "(s.engaged IS NOT NULL OR s.created_at <= datetime('now', '-6 hours'))"


def stats(days: int = 30) -> list:
    con = db.connect()
    rows = con.execute(
        "SELECT f.id, f.fact, COUNT(*) AS n, SUM(COALESCE(s.engaged, 0)) AS hits "
        f"FROM surfaced s JOIN facts f ON f.id = s.fact_id WHERE {_RESOLVED} "
        "AND s.created_at > datetime('now', ?) GROUP BY f.id", (f"-{days} days",)
    ).fetchall()
    con.close()
    return [dict(r) for r in rows]


def to_reflection_block() -> str:
    rows = stats()
    liked = [r["fact"] for r in sorted(rows, key=lambda r: -r["hits"]) if r["hits"] / r["n"] >= 0.5][:4]
    passed = [r["fact"] for r in rows if r["n"] >= 2 and r["hits"] == 0][:4]
    lines = [f"- they responded to: {f}" for f in liked] + [f"- they passed over: {f}" for f in passed]
    return "\n".join(lines) or "(not enough data yet)"


def apply_to_memory() -> int:
    totals = {r["id"]: r for r in stats()}
    con = db.connect()
    new = con.execute(f"SELECT s.id, s.fact_id, s.engaged FROM surfaced s WHERE s.applied = 0 AND {_RESOLVED}").fetchall()
    hit = {r["fact_id"] for r in new if r["engaged"]}
    changed = 0
    for fid in {r["fact_id"] for r in new}:
        t = totals.get(fid)
        if fid in hit:
            changed += con.execute("UPDATE facts SET importance = MIN(0.8, importance + 0.03) "
                                   "WHERE id = ? AND pinned = 0 AND importance < 0.8", (fid,)).rowcount
        elif t and t["n"] >= 2 and t["hits"] == 0:
            changed += con.execute("UPDATE facts SET importance = MAX(0.1, importance - 0.03) "
                                   "WHERE id = ? AND pinned = 0", (fid,)).rowcount
    con.executemany("UPDATE surfaced SET applied = 1 WHERE id = ?", [(r["id"],) for r in new])
    con.commit()
    con.close()
    return changed
