import json
import threading
import time

from core import db

_local = threading.local()

_DDL = """CREATE TABLE IF NOT EXISTS turn_traces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    kind TEXT, user_text TEXT, reply TEXT, data TEXT
)"""


def begin(kind: str, user_text: str = ""):
    _local.t = {"kind": kind, "user_text": user_text, "t0": time.monotonic(), "attempts": [], "tools": []}


def current():
    return getattr(_local, "t", None)


def note(**fields):
    t = current()
    if t is not None:
        t.update(fields)


def attempt(provider: str, ok: bool, ms: float, error=None, **extra):
    t = current()
    if t is not None:
        t["attempts"].append({"provider": provider, "ok": ok, "ms": round(ms),
                              "error": str(error)[:160] if error else None, **extra})


def tool(name: str, args: dict, result: str):
    t = current()
    if t is not None:
        t["tools"].append({"name": name, "args": args, "result": str(result)[:256]})


def finish(reply: str):
    t = current()
    if t is None:
        return None
    _local.t = None
    t["total_ms"] = round((time.monotonic() - t.pop("t0")) * 1000)
    won = [a for a in t["attempts"] if a["ok"]]
    t["provider"] = won[-1]["provider"] if won else None
    kind, user_text = t.pop("kind"), t.pop("user_text")
    try:
        con = db.connect()
        con.execute(_DDL)
        cur = con.execute("INSERT INTO turn_traces (kind, user_text, reply, data) VALUES (?, ?, ?, ?)",
                    (kind, user_text, reply, json.dumps(t, default=str)))
        trace_id = cur.lastrowid
        con.execute("DELETE FROM turn_traces WHERE id <= (SELECT MAX(id) FROM turn_traces) - 500 "
                    "AND id NOT IN (SELECT trace_id FROM reply_feedback WHERE trace_id IS NOT NULL)")
        con.commit()
        con.close()
        return trace_id
    except Exception as e:
        print(f"[trace] could not save: {e}")
        return None


def _row(r):
    return {**dict(r), "data": json.loads(r["data"])}


def one(trace_id: int):
    con = db.connect()
    con.execute(_DDL)
    r = con.execute("SELECT id, created_at, kind, user_text, reply, data FROM turn_traces WHERE id = ?",
                    (int(trace_id),)).fetchone()
    con.close()
    return _row(r) if r else None


def recent(limit: int = 30, focus_id=None) -> list[dict]:
    con = db.connect()
    con.execute(_DDL)
    rows = con.execute("SELECT id, created_at, kind, user_text, reply, data FROM turn_traces ORDER BY id DESC LIMIT ?",
                       (limit,)).fetchall()
    con.close()
    out = [_row(r) for r in rows]
    if focus_id is not None and all(t["id"] != int(focus_id) for t in out):
        t = one(focus_id)
        if t:
            out.append(t)
    return out


def toggle_flag(trace_id: int) -> dict:
    t = one(trace_id)
    if t is None:
        return {"ok": False, "error": "trace not found"}
    con = db.connect()
    try:
        gone = con.execute("DELETE FROM reply_feedback WHERE trace_id = ?", (int(trace_id),)).rowcount
        if not gone:
            con.execute("INSERT INTO reply_feedback (trace_id, user_text, reply) VALUES (?, ?, ?)",
                        (int(trace_id), t["user_text"], t["reply"]))
        con.commit()
    finally:
        con.close()
    return {"ok": True, "flagged": not gone}
