import json

from datetime import datetime

from core import db

DAILY_CAP = 4
MIN_GAP_MINUTES = 45
IGNORED_AFTER_HOURS = 6
WINDOW = 8
MIN_SAMPLES = 3
MIN_TIMING_SAMPLES = 30


def hourly_activity(days: int = 30) -> list:
    con = db.connect()
    rows = con.execute(
        "SELECT CAST(strftime('%H', created_at, 'localtime') AS INTEGER) AS h, COUNT(*) AS n "
        "FROM conversation_log WHERE role = 'user' AND created_at > datetime('now', ?) GROUP BY h",
        (f'-{days} days',),
    ).fetchall()
    con.close()
    counts = [0] * 24
    for r in rows:
        counts[r['h']] = r['n']
    return counts


def timing_multiplier(hour=None) -> float:
    hour = datetime.now().hour if hour is None else hour
    try:
        counts = hourly_activity()
    except Exception:
        return 1.0
    if sum(counts) < MIN_TIMING_SAMPLES:
        return 1.0
    smooth = [(counts[(h - 1) % 24] + 2 * counts[h] + counts[(h + 1) % 24]) / 4 for h in range(24)]
    peak = max(smooth) or 1.0
    return 0.3 + 0.9 * (smooth[hour] / peak)


def kind_ok(kind: str, min_samples: int = 5, floor: float = 0.25) -> bool:
    try:
        con = db.connect()
        rows = con.execute(
            "SELECT replied_at IS NOT NULL AS replied FROM proactive_log WHERE kind = ? "
            "AND (replied_at IS NOT NULL OR created_at <= datetime('now', ?)) ORDER BY id DESC LIMIT 10",
            (kind, f"-{IGNORED_AFTER_HOURS} hours")
        ).fetchall()
        con.close()
    except Exception:
        return True
    if len(rows) < min_samples:
        return True
    return sum(r["replied"] for r in rows) / len(rows) >= floor


def reply_rates(days: int = 30) -> dict:
    con = db.connect()
    rows = con.execute(
        "SELECT kind, COUNT(*) AS n, SUM(replied_at IS NOT NULL) AS replied FROM proactive_log "
        "WHERE created_at > datetime('now', ?) AND (replied_at IS NOT NULL OR created_at <= datetime('now', ?)) "
        "GROUP BY kind", (f"-{days} days", f"-{IGNORED_AFTER_HOURS} hours")
    ).fetchall()
    con.close()
    return {r["kind"]: {"sent": r["n"], "rate": round((r["replied"] or 0) / r["n"], 2)} for r in rows}


def log_sent(kind: str, text: str, reason: str = None):
    try:
        con = db.connect()
        con.execute("INSERT INTO proactive_log (kind, text, reason) VALUES(?, ?, ?)", (kind, text, reason))
        con.commit()
        con.close()
    except Exception as e:
        print(f"[proactive] could not log: {e}")


def mark_replied():
    try:
        con = db.connect()
        con.execute(
            "UPDATE proactive_log SET replied_at = CURRENT_TIMESTAMP WHERE id = ("
            "SELECT id FROM proactive_log WHERE replied_at IS NULL AND created_at > datetime('now', ?) "
            "ORDER BY id DESC LIMIT 1)", (f"-{IGNORED_AFTER_HOURS} hours",)
        )
        con.commit()
        con.close()
    except Exception as e:
        print(f"[proactive] could not mark reply: {e}")


def has_unanswered(hours: int = IGNORED_AFTER_HOURS) -> bool:
    try:
        con = db.connect()
        row = con.execute(
            "SELECT replied_at IS NULL AS open, created_at > datetime('now', ?) AS fresh "
            "FROM proactive_log ORDER BY id DESC LIMIT 1",
            (f"-{hours} hours",),
        ).fetchone()
        con.close()
    except Exception:
        return False
    return bool(row and row["open"] and row["fresh"])


def reply_rate():
    con = db.connect()
    rows = con.execute(
        "SELECT replied_at IS NOT NULL AS replied FROM proactive_log "
        "WHERE replied_at IS NOT NULL OR created_at <= datetime('now', ?) ORDER BY id DESC LIMIT ?",
        (f"-{IGNORED_AFTER_HOURS} hours", WINDOW)
    ).fetchall()
    con.close()
    if len(rows) < MIN_SAMPLES:
        return None
    return sum(r["replied"] for r in rows) / len(rows)


def multiplier() -> float:
    try:
        rate = reply_rate()
    except Exception:
        return 1.0
    if rate is None or rate >= 0.5:
        return 1.0
    return 0.6 if rate >= 0.25 else 0.3


def cap() -> int:
    from core import state
    try:
        return max(0, min(12, int(state._get("proactive_cap", str(DAILY_CAP)))))
    except ValueError:
        return DAILY_CAP


def set_cap(n) -> int:
    from core import state
    n = max(0, min(12, int(n)))
    state._set("proactive_cap", str(n))
    return n


def stats() -> dict:
    from core import state
    con = db.connect()
    today = con.execute("SELECT COUNT(*) FROM proactive_log WHERE created_at >= datetime('now', 'localtime', 'start of day', 'utc')").fetchone()[0]
    recent = con.execute("SELECT kind, text, created_at, replied_at FROM proactive_log ORDER BY id DESC LIMIT 5").fetchall()
    con.close()
    try:
        last = json.loads(state._get("proactive_last", "") or "null")
    except ValueError:
        last = None
    return {"today": today, "cap": cap(), "rate": reply_rate(),
            "recent": [dict(r) for r in recent],
            "last": last, "next_at": state._get("proactive_next")}


def allowed_now() -> bool:
    try:
        con = db.connect()
        today = con.execute("SELECT COUNT(*) FROM proactive_log WHERE created_at >= datetime('now', 'localtime', 'start of day', 'utc')").fetchone()[0]
        recent = con.execute("SELECT COUNT(*) FROM proactive_log WHERE created_at > datetime('now', ?)",
                             (f"-{MIN_GAP_MINUTES} minutes",)).fetchone()[0]
        con.close()
    except Exception:
        return True
    return today < cap() and recent == 0
