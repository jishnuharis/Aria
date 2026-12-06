import json
from datetime import datetime, timezone

from core import db, state

DEFAULTS = {"closeness": 0.2, "trust": 0.5, "tension": 0.0}
MAX_DAILY_STEP = 0.03
TENSION_HALF_LIFE_H = 24.0
HOSTILE_BUMP = 0.5


def _clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


def days_known() -> int:
    con = db.connect()
    row = con.execute("SELECT MIN(created_at) FROM conversation_log").fetchone()
    con.close()
    if not row or not row[0]:
        return 0
    try:
        first = datetime.fromisoformat(str(row[0]))
    except ValueError:
        return 0
    if first.tzinfo is None:
        first = first.replace(tzinfo=timezone.utc)
    return max(0, (datetime.now(timezone.utc) - first).days)


def _read() -> dict:
    try:
        data = json.loads(state._get("relationship", ""))
    except (ValueError, TypeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    d = {**DEFAULTS, "cause": None, "tension_at": None}
    if "closeness" not in data:
        d["closeness"] = min(0.6, 0.2 + days_known() / 200)
    d.update(data)
    return d


def _write(d: dict):
    state._set("relationship", json.dumps(d))
    _log_point(d)


def _log_point(d: dict, min_gap_s: int = 3600, keep: int = 200):
    try:
        pts = json.loads(state._get("relationship_hist", "[]"))
        now = datetime.now()
        if pts and (now - datetime.fromisoformat(pts[-1]["at"])).total_seconds() < min_gap_s:
            pts[-1].update(closeness=d["closeness"], trust=d["trust"], tension=d["tension"])
        else:
            pts.append({"at": now.isoformat(timespec="seconds"), "closeness": d["closeness"],
                        "trust": d["trust"], "tension": d["tension"]})
        state._set("relationship_hist", json.dumps(pts[-keep:]))
    except Exception as e:
        print(f"[relationship] could not log history: {e}")


def history() -> list:
    try:
        return json.loads(state._get("relationship_hist", "[]"))
    except (ValueError, TypeError):
        return []


def get() -> dict:
    d = _read()
    if d["tension"] and d["tension_at"]:
        hours = (datetime.now() - datetime.fromisoformat(d["tension_at"])).total_seconds() / 3600
        d["tension"] = round(d["tension"] * 0.5 ** (hours / TENSION_HALF_LIFE_H), 3)
    return d


def apply_delta(delta) -> None:
    if not isinstance(delta, dict):
        return
    d = _read()
    for k in ("closeness", "trust"):
        try:
            step = max(-MAX_DAILY_STEP, min(MAX_DAILY_STEP, float(delta.get(k, 0))))
        except (TypeError, ValueError):
            step = 0.0
        d[k] = round(_clamp(d[k] + step), 3)
    if delta.get("tension_resolved") is True:
        d["tension"], d["cause"] = 0.0, None
    _write(d)


def react(sig: dict) -> None:
    hostile, warm = sig.get("hostile", 0.0), sig.get("affection", 0.0)
    if hostile < 0.5 and warm < 0.5:
        return
    d = _read()
    current = get()["tension"]
    now = datetime.now().isoformat()
    if hostile >= 0.5:
        d.update(tension=_clamp(current + HOSTILE_BUMP), cause="they snapped at you", tension_at=now,
                 closeness=round(_clamp(d["closeness"] - 0.01), 3))
    elif current > 0:
        left = _clamp(current - 0.35)
        d.update(tension=left, tension_at=now)
        if left < 0.1:
            d.update(tension=0.0, cause=None)
    _write(d)


def to_prompt() -> str:
    d = get()
    c = d["closeness"]
    if c < 0.35:
        tone = "You're still getting to know them: warm, but not overly familiar."
    elif c < 0.7:
        tone = "You're comfortable with them: light teasing and inside jokes are fine."
    else:
        tone = "You're very close: you can be playful, blunt and affectionate in ways you wouldn't be with a stranger."
    s = f"Your relationship with them: {tone}"
    if d["trust"] < 0.4:
        s += " They haven't fully opened up to you yet, so don't push for personal details."
    if d["tension"] >= 0.25 and d["cause"]:
        s += (f" Something is slightly off between you ({d['cause']}). Be a touch more reserved until it's smoothed over: "
              "no scene, no sulking, never punish or guilt-trip them, and warm up as soon as they do.")
    return s + " Never mention these notes."
