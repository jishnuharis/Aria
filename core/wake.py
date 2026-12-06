import statistics
import sys
import threading
import time
from datetime import datetime, timedelta

from core import db, jobs, state

POLL_SECONDS = 30
ACTIVE_IDLE_SECONDS = 90
SUSTAIN_TICKS = 6
GAP_HOURS = 5
MORNING_START_HOUR = 3
MORNING_END_HOUR = 13
BRIEF_DELAY_MIN = 4
MIN_SAMPLES = 4

MORNING_GOAL = (
    "Morning check-in: the user has just woken up and sat down at their computer. Use list_reminders and "
    "list_tasks, calendar_agenda for today if you have that tool, email_important if you have it (mention only mail "
    "that needs action), and get_weather if you know which city they live in. Then write one short "
    "good-morning message with: what is due today, the open tasks, and what the calendar shows. Use ONLY what the tools returned. "
    "Do not invent activities, breaks, hobbies or times. If a tool is missing, do not mention it or guess its "
    "contents. Only if there are real tasks or events, add a simple plan using those items. If there is "
    "nothing, say good morning in one or two lines and ask what they'd like to get done today."
)

_streak = 0
_streak_started = None
_started = False


def idle_seconds():
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

        info = LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(info)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        millis = (ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF
        return millis / 1000.0
    except Exception:
        return None


def morning_enabled() -> bool:
    return state._get("morning_enabled", "1") != "0"


def set_morning_enabled(on: bool):
    state._set("morning_enabled", "1" if on else "0")


def _in_morning(dt: datetime) -> bool:
    return MORNING_START_HOUR <= dt.hour < MORNING_END_HOUR


def _record(at: datetime, via: str):
    con = db.connect()
    con.execute("INSERT INTO wake_events (at, via) VALUES (?, ?)", (at.strftime("%Y-%m-%d %H:%M:%S"), via))
    con.execute("DELETE FROM wake_events WHERE id <= (SELECT MAX(id) FROM wake_events) - 200")
    con.commit()
    con.close()


def _morning_events(days: int = 14) -> list:
    con = db.connect()
    rows = con.execute("SELECT at, via FROM wake_events ORDER BY id DESC LIMIT 120").fetchall()
    con.close()
    cutoff = datetime.now() - timedelta(days=days)
    first = {}
    for r in rows:
        dt = datetime.strptime(r["at"], "%Y-%m-%d %H:%M:%S")
        if dt >= cutoff and _in_morning(dt):
            day = dt.date()
            if day not in first or dt < first[day][0]:
                first[day] = (dt, r["via"])
    return sorted(first.values())


def typical_wake():
    events = _morning_events()
    if len(events) < MIN_SAMPLES:
        return None
    mins = statistics.median(dt.hour * 60 + dt.minute for dt, _ in events)
    return f"{int(mins) // 60:02d}:{int(mins) % 60:02d}"


def status_text() -> str:
    events = _morning_events()
    typical = typical_wake()
    lines = [f"Typical wake-up: {typical} (from {len(events)} recent mornings)" if typical
             else f"Typical wake-up: still learning ({len(events)} of {MIN_SAMPLES} mornings seen)"]
    if events:
        dt, via = events[-1]
        lines.append(f"Last wake-up seen: {dt:%a %H:%M} (from {via})")
    today = datetime.now().strftime("%Y-%m-%d")
    lines.append("Morning check-in: " + ("off" if not morning_enabled()
                 else "sent today" if state._get("morning_done") == today else "not sent yet today"))
    return "\n".join(lines)


def _on_wake(at: datetime, via: str):
    _record(at, via)
    today = at.strftime("%Y-%m-%d")
    if not (_in_morning(at) and morning_enabled()) or state._get("morning_done") == today:
        return
    if state.quiet_active():
        return
    print(jobs.create(MORNING_GOAL, in_minutes=BRIEF_DELAY_MIN, kind="morning"))
    state._set("morning_done", today)


def tick(now=None, idle="auto"):
    global _streak, _streak_started
    now = now or datetime.now()
    if idle == "auto":
        idle = idle_seconds()
    pc_active = idle is not None and idle < ACTIVE_IDLE_SECONDS
    chat_active = state.minutes_since_active() * 60 < ACTIVE_IDLE_SECONDS + POLL_SECONDS
    if not (pc_active or chat_active):
        _streak, _streak_started = 0, None
        return None
    if _streak == 0:
        _streak_started = now
    _streak += 1
    if _streak < SUSTAIN_TICKS:
        return None
    last = state._get("wake_last_seen")
    state._set("wake_last_seen", now.isoformat(timespec="seconds"))
    if not last:
        return None
    if now - datetime.fromisoformat(last) >= timedelta(hours=GAP_HOURS):
        _on_wake(_streak_started or now, "pc" if pc_active else "chat")
        return "wake"
    return None


def start():
    global _started
    if _started:
        return
    _started = True

    def _loop():
        while True:
            try:
                time.sleep(POLL_SECONDS)
                tick()
            except Exception as e:
                print(f"[wake] tick failed: {e}")

    threading.Thread(target=_loop, daemon=True).start()
    print("[wake] watcher started")
