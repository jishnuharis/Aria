import random

from core import memory, repeat_guard, reply_parser

MIN_AGE_DAYS = 3
OFFER_CHANCE = 0.35


def pick_callback(user_message: str, mood=None):
    try:
        if not (user_message or "").strip() or random.random() > OFFER_CHANCE:
            return None
        con = memory.get_db()
        rows = con.execute(
            "SELECT id, fact, importance, embedding, kind, valence, category, created_at FROM facts "
            "WHERE subject = 'user' AND (kind = 'episode' OR category = 'inside_joke') "
            "AND created_at < datetime('now', ?) AND (pinned = 1 OR valid_until IS NULL OR valid_until >= ?)",
            (f"-{MIN_AGE_DAYS} days", memory._now_str())
        ).fetchall()
        con.close()
        scored = [s for s in memory._score_rows(user_message, rows, mood)
                  if s["matched"] and not repeat_guard.told_recently(s["fact"])]
        return max(scored, key=lambda s: s["score"])["fact"] if scored else None
    except Exception as e:
        print(f"[callbacks] skipped: {e}")
        return None


def last_exchange() -> str:
    try:
        con = memory.get_db()
        rows = con.execute("SELECT role, content FROM conversation_log ORDER BY id DESC LIMIT 2").fetchall()
        con.close()
    except Exception:
        return ""
    bits = []
    for r in reversed(rows):
        text = " ".join(reply_parser.split_reply(r["content"], allow_split=True, max_parts=8)) or r["content"]
        bits.append(f'{"you" if r["role"] == "assistant" else "they"} said "{text[:140]}"')
    return "; ".join(bits)
