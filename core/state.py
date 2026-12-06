import re
import json

from datetime import datetime, timedelta
from core import db


def _ensure_table(con):
    con.execute("CREATE TABLE IF NOT EXISTS companion_state (key TEXT PRIMARY KEY, value TEXT)")


def _get(key, default=None):
    con = db.connect()
    _ensure_table(con)
    row = con.execute("SELECT value FROM companion_state WHERE key = ?", (key,)).fetchone()
    con.close()
    return row[0] if row else default


def _set(key, value):
    con = db.connect()
    _ensure_table(con)
    con.execute(
        "INSERT INTO companion_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value))
    )
    con.commit()
    con.close()


_SLEEP_RE = re.compile(r"\b(?:go to sleep|goodnight|good night|gotta sleep|gonna sleep|going to sleep|sleep now|time to sleep|i'?m sleeping|night night)\b")
_NOT_A_GOODNIGHT = re.compile(
    r"\b(?:a|the|my|your|our|his|her|their|last|this|that|every|one|such|great|lovely|nice|terrible|bad|rough|"
    r"restful|had|have|having|has|got|get|getting)\s+(?:good\s?night|goodnight|night night)\b"
    r"|\b(?:good\s?night|goodnight)['\u2019]s\b")


def detect_sleep_command(user_message: str) -> bool:
    t = user_message.lower()
    if "?" in t or re.search(r"\b(?:can'?t|cannot|don'?t|not|never)\b", t):
        return False
    if _NOT_A_GOODNIGHT.search(t):
        return False
    return bool(_SLEEP_RE.search(t))


def put_to_sleep():
    _set("is_sleeping", "1")
    _set("slept_at", datetime.now().isoformat())


def _wake_up():
    _set("is_sleeping", "0")


def is_sleeping() -> bool:
    return _get("is_sleeping", "0") == "1"


def _hours_since_sleep() -> float:
    slept_at = _get("slept_at")
    if not slept_at:
        return 0.0
    return (datetime.now() - datetime.fromisoformat(slept_at)).total_seconds() / 3600


def wake_up_prompt():
    if not is_sleeping():
        return None

    hours = _hours_since_sleep()
    if hours < 0.2:
        time_desc = "barely any time"
    elif hours < 2:
        time_desc = f"about {int(hours * 60)} minutes"
    elif hours < 20:
        time_desc = f"about {hours:.1f} hours"
    else:
        time_desc = f"about {hours / 24:.1f} days"

    _wake_up()

    return (
        f"The user told you to go to sleep last time you talked, and you've been "
        f"'asleep' since then. It's been {time_desc}. This message just woke you up. "
        f"React like a real person waking up would — briefly, scaled to how much time "
        f"passed (barely any time = mildly amused/annoyed at being woken so soon; a "
        f"long stretch = groggy, maybe a small comment about it). Don't overdo it or "
        f"make it the whole reply — let it color your first message back, then "
        f"continue normally."
    )


def mark_active():
    _set("last_active_at", datetime.now().isoformat())


def minutes_since_active() -> float:
    last = _get("last_active_at")
    if not last:
        return 9999.0
    return (datetime.now() - datetime.fromisoformat(last)).total_seconds() / 60


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def research_count_today() -> int:
    if _get("research_date") != _today_str():
        return 0
    return int(_get("research_count", "0"))


def increament_research_count() -> int:
    today = _today_str()
    count = research_count_today() + 1
    _set("research_date", today)
    _set("research_count", str(count))
    return count


def quiet_until():
    raw = _get("quiet_until")
    if not raw:
        return None
    try:
        until = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return until if until > datetime.now() else None


def set_quiet(minutes: int):
    if minutes == 0:
        _set("quiet_until", "")
    elif minutes < 0:
        now = datetime.now()
        morning = now.replace(hour=quiet_window()[1], minute=0, second=0, microsecond=0)
        if morning <= now:
            morning += timedelta(days=1)
        _set("quiet_until", morning.isoformat())
    else:
        _set("quiet_until", (datetime.now() + timedelta(minutes=int(minutes))).isoformat())
    return quiet_until()


def quiet_active() -> bool:
    return quiet_until() is not None


def quiet_window():
    try:
        start, end = int(_get("quiet_start", "23")), int(_get("quiet_end", "8"))
    except ValueError:
        start, end = 23, 8
    return start % 24, end % 24


def set_quiet_window(start, end):
    start, end = int(start) % 24, int(end) % 24
    _set("quiet_start", str(start))
    _set("quiet_end", str(end))
    return start, end


def in_quiet_window(hour=None) -> bool:
    hour = datetime.now().hour if hour is None else hour
    start, end = quiet_window()
    if start == end:
        return False
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


def set_voice_hint(stress_hint: float):
    _set("voice_hint", json.dumps({"stress_hint": round(float(stress_hint), 2), "at": datetime.now().isoformat()}))


def take_voice_hint(max_age_s: float = 25.0):
    raw = _get("voice_hint")
    if not raw:
        return None
    _set("voice_hint", "")
    try:
        data = json.loads(raw)
        age = (datetime.now() - datetime.fromisoformat(data["at"])).total_seconds()
    except (ValueError, KeyError, TypeError):
        return None
    return data if age <= max_age_s else None
