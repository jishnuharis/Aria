from datetime import datetime, timedelta

from core import db

FMT = '%Y-%m-%d %H:%M:%S'
MAX_PENDING_REMINDERS = 50


def _now_str() -> str:
    return datetime.now().strftime(FMT)


def _pretty(dt: datetime) -> str:
    return dt.strftime('%a %d %b, %I:%M %p')


def _parse_at(at: str):
    at = (at or '').strip().replace('T', ' ')
    for fmt in (FMT, '%Y-%m-%d %H:%M'):
        try:
            return datetime.strptime(at, fmt)
        except ValueError:
            continue
    return None


def set_reminder(text: str, in_minutes=None, at: str = None) -> str:
    text = " ".join((text or "").split())[:200]
    if len(text) < 3:
        return "Refused: say what the reminder is for."
    now = datetime.now()
    if in_minutes not in (None, ""):
        try:
            due = now + timedelta(minutes=float(in_minutes))
        except (TypeError, ValueError):
            return "Refused: in_minutes must be a number."
    elif at:
        due = _parse_at(at)
        if due is None:
            return "Refused: use at as YYYY-MM-DD HH:MM (24 hour, local time)."
    else:
        return "Refused: give either in_minutes or at."
    if due <= now:
        return "Refused: that time is already in the past."
    if due > now + timedelta(days=366):
        return "Refused: that is more than a year away."
    con = db.connect()
    pending = con.execute("SELECT COUNT(*) FROM reminders WHERE status = 'pending'").fetchone()[0]
    if pending >= MAX_PENDING_REMINDERS:
        con.close()
        return "Refused: too many pending reminders."
    cur = con.execute("INSERT INTO reminders (text, due_at) VALUES (?, ?)", (text, due.strftime(FMT)))
    con.commit()
    reminder_id = cur.lastrowid
    con.close()
    return f"Reminder #{reminder_id} saved for {_pretty(due)}: {text}"


def list_reminders() -> str:
    con = db.connect()
    rows = con.execute("SELECT id, text, due_at FROM reminders WHERE status = 'pending' "
                       "ORDER BY due_at LIMIT 20").fetchall()
    con.close()
    if not rows:
        return "No pending reminders."
    return "\n".join(f"#{r['id']} {_pretty(datetime.strptime(r['due_at'], FMT))}: {r['text']}" for r in rows)


def due_reminders(limit: int = 1) -> list:
    con = db.connect()
    rows = con.execute("SELECT id, text FROM reminders WHERE status = 'pending' AND due_at <= ? "
                       "ORDER BY due_at LIMIT ?", (_now_str(), limit)).fetchall()
    con.close()
    return [(r["id"], r["text"]) for r in rows]


def mark_fired(reminder_id: int):
    con = db.connect()
    con.execute("UPDATE reminders SET status = 'fired', fired_at = CURRENT_TIMESTAMP WHERE id = ?", (reminder_id,))
    con.commit()
    con.close()


def add_note(text: str) -> str:
    text = " ".join((text or "").split())[:1000]
    if len(text) < 3:
        return "Refused: the note is empty."
    con = db.connect()
    cur = con.execute("INSERT INTO notes (text) VALUES (?)", (text,))
    con.commit()
    note_id = cur.lastrowid
    con.close()
    return f"Note #{note_id} saved."


def search_notes(query: str = "") -> str:
    q = (query or "").strip()
    con = db.connect()
    if q:
        rows = con.execute("SELECT id, text, created_at FROM notes WHERE text LIKE ? ORDER BY id DESC LIMIT 10",
                           (f"%{q}%",)).fetchall()
    else:
        rows = con.execute("SELECT id, text, created_at FROM notes ORDER BY id DESC LIMIT 10").fetchall()
    con.close()
    if not rows:
        return "No matching notes."
    return "\n".join(f"#{r['id']} ({str(r['created_at'])[:10]}): {r['text']}" for r in rows)


def add_task(text: str) -> str:
    text = " ".join((text or "").split())[:300]
    if len(text) < 3:
        return "Refused: the task is empty."
    con = db.connect()
    cur = con.execute("INSERT INTO tasks (text) VALUES (?)", (text,))
    con.commit()
    task_id = cur.lastrowid
    con.close()
    return f"Task #{task_id} added."


def list_tasks() -> str:
    con = db.connect()
    rows = con.execute("SELECT id, text FROM tasks WHERE status = 'open' ORDER BY id LIMIT 30").fetchall()
    con.close()
    if not rows:
        return "No open tasks."
    return "\n".join(f"#{r['id']} {r['text']}" for r in rows)


def complete_task(task_id) -> str:
    try:
        tid = int(task_id)
    except (TypeError, ValueError):
        return "Refused: task_id must be a number."
    con = db.connect()
    n = con.execute("UPDATE tasks SET status = 'done', done_at = CURRENT_TIMESTAMP "
                    "WHERE id = ? AND status = 'open'", (tid,)).rowcount
    con.commit()
    con.close()
    return f"Task #{tid} marked done." if n else f"There is no open task #{tid}."


def pending_reminders(limit: int = 30) -> list:
    con = db.connect()
    rows = con.execute("SELECT id, text, due_at FROM reminders WHERE status = 'pending' "
                       "ORDER BY due_at LIMIT ?", (int(limit),)).fetchall()
    con.close()
    return [dict(r) for r in rows]


def cancel_reminder(reminder_id) -> bool:
    con = db.connect()
    n = con.execute("UPDATE reminders SET status = 'cancelled' WHERE id = ? AND status = 'pending'",
                    (int(reminder_id),)).rowcount
    con.commit()
    con.close()
    return bool(n)


def open_tasks(limit: int = 30) -> list:
    con = db.connect()
    rows = con.execute("SELECT id, text FROM tasks WHERE status = 'open' ORDER BY id LIMIT ?",
                       (int(limit),)).fetchall()
    con.close()
    return [dict(r) for r in rows]
