from datetime import date

from core import db

MAX_ACTIVE = 12
STATUSES = ("active", "done", "dropped")
STALE_DAYS = 7
NEAR_DAYS = 3


def _parse_due(value):
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        return None


def _when(due) -> str:
    d = _parse_due(due) if due else None
    if not d:
        return "no deadline"
    left = (d - date.today()).days
    if left < 0:
        return f"{-left} day(s) overdue"
    return "due today" if left == 0 else f"due in {left} day(s), on {d}"


def active() -> list:
    con = db.connect()
    rows = con.execute("SELECT * FROM goals WHERE status = 'active' "
                       "ORDER BY due_on IS NULL, due_on, id").fetchall()
    con.close()
    return [dict(r) for r in rows]


def add_goal(goal: str, due: str = "") -> str:
    goal = " ".join((goal or "").split())[:200]
    if len(goal) < 3:
        return "Refused: say what the goal is."
    due_on = None
    if due:
        d = _parse_due(due)
        if not d or d < date.today():
            return "Refused: due must be today or later, as YYYY-MM-DD."
        due_on = d.isoformat()
    current = active()
    if any(g["text"].lower() == goal.lower() for g in current):
        return "That goal is already being tracked."
    if len(current) >= MAX_ACTIVE:
        return "Refused: too many active goals. Finish or drop one first."
    con = db.connect()
    cur = con.execute("INSERT INTO goals (text, due_on) VALUES (?, ?)", (goal, due_on))
    con.commit()
    gid = cur.lastrowid
    con.close()
    return f"Goal #{gid} saved ({_when(due_on)}): {goal}"


def list_goals() -> str:
    rows = active()
    if not rows:
        return "No active goals."
    return "\n".join(f"#{g['id']} {g['text']} ({_when(g['due_on'])})"
                     + (f" - last progress: {g['progress']}" if g["progress"] else "") for g in rows)


def update_goal(goal_id, progress: str = "", status: str = "", due: str = "") -> str:
    try:
        gid = int(goal_id)
    except (TypeError, ValueError):
        return "Refused: goal_id must be a number."
    sets, params = [], []
    if progress:
        sets.append("progress = ?")
        params.append(" ".join(progress.split())[:300])
    if status:
        if status not in STATUSES:
            return f"Refused: status must be one of {', '.join(STATUSES)}."
        sets.append("status = ?")
        params.append(status)
    if due:
        d = _parse_due(due)
        if not d:
            return "Refused: due must be YYYY-MM-DD."
        sets.append("due_on = ?")
        params.append(d.isoformat())
    if not sets:
        return "Refused: nothing to update."
    con = db.connect()
    n = con.execute(f"UPDATE goals SET {', '.join(sets)}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    params + [gid]).rowcount
    con.commit()
    con.close()
    return f"Goal #{gid} updated." if n else f"There is no goal #{gid}."


def to_prompt() -> str:
    rows = active()[:5]
    if not rows:
        return ""
    return ("Goals they are working towards (background; bring one up only when it fits, never nag):\n"
            + "\n".join(f"- #{g['id']} {g['text']} ({_when(g['due_on'])})" for g in rows))


def checkin_candidates() -> list:
    con = db.connect()
    rows = con.execute(
        "SELECT *, julianday('now') - julianday(updated_at) AS quiet, "
        "julianday('now') - julianday(COALESCE(last_checkin_at, created_at)) AS unasked "
        "FROM goals WHERE status = 'active'"
    ).fetchall()
    con.close()
    found = []
    for g in rows:
        due = _parse_due(g["due_on"]) if g["due_on"] else None
        left = (due - date.today()).days if due else None
        if left is not None and left < 0:
            found.append((0, left, "overdue", f"goal:{g['id']}:overdue:{due}", g))
        elif left is not None and left <= NEAR_DAYS:
            found.append((1, left, "near", f"goal:{g['id']}:near:{due}", g))
        else:
            every = 3 if left is not None and left <= 14 else STALE_DAYS
            if g["quiet"] >= every and g["unasked"] >= every:
                found.append((2, -g["quiet"], "stale", None, g))
    found.sort(key=lambda f: (f[0], f[1]))
    return [{"id": g["id"], "text": g["text"], "state": kind, "key": key, "when": _when(g["due_on"])}
            for _, _, kind, key, g in found]


def mark_checked(goal_id: int):
    con = db.connect()
    con.execute("UPDATE goals SET last_checkin_at = CURRENT_TIMESTAMP WHERE id = ?", (int(goal_id),))
    con.commit()
    con.close()
