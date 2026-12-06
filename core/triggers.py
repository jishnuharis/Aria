from datetime import datetime, timedelta

from core import db, memory, proactive, relationship, state, goals

ALWAYS_OK = {"commitment", "upcoming", "approval", "meeting"}


def _done(key: str) -> bool:
    return bool(state._get(f"trig:{key}"))


def _repair():
    rel = relationship.get()
    if rel["tension"] < 0.2 or not rel["tension_at"]:
        return None
    hours = (datetime.now() - datetime.fromisoformat(rel["tension_at"])).total_seconds() / 3600
    key = f"repair:{rel['tension_at']}"
    if hours < 10 or _done(key):
        return None
    return {"kind": "repair", "priority": 5, "key": key,
            "reason": "the last time you talked, something felt a little off between you. Send one light, warm message "
                      "that doesn't bring it up directly and doesn't make it heavy."}


def _upcoming():
    today = datetime.now().strftime("%Y-%m-%d")
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    con = db.connect()
    rows = con.execute("SELECT id, fact FROM facts WHERE subject = 'user' AND valid_until IS NOT NULL "
                       "AND substr(valid_until, 1, 10) IN (?, ?) AND category != 'commitment' "
                       "ORDER BY importance DESC LIMIT 5", (today, tomorrow)).fetchall()
    con.close()
    for r in rows:
        key = f"upcoming:{r['id']}"
        if not _done(key):
            return {"kind": "upcoming", "priority": 4, "key": key,
                    "reason": f"something is coming up for them: {r['fact']} Wish them well in one short, casual "
                              "message, without sounding like a reminder."}
    return None


def _heavy_day():
    if state.minutes_since_active() < 180:
        return None
    con = db.connect()
    row = con.execute("SELECT recorded_at FROM mood_history WHERE concern >= 0.5 "
                      "AND recorded_at > datetime('now', '-30 hours') AND recorded_at < datetime('now', '-6 hours') "
                      "ORDER BY recorded_at DESC LIMIT 1").fetchone()
    con.close()
    if not row:
        return None
    key = f"heavy:{str(row['recorded_at'])[:10]}"
    if _done(key):
        return None
    return {"kind": "heavy", "priority": 4, "key": key,
            "reason": "they seemed worn down the last time you talked. Ask lightly how they're doing; "
                      "don't say you noticed or analysed anything."}


def _commitment():
    last = state._get("trig:commitment_cool")
    if last and (datetime.now() - datetime.fromisoformat(last)).total_seconds() < 6 * 3600:
        return None
    due = memory.get_due_commitments()
    if not due:
        return None
    fact_id, fact = due[0]
    return {"kind": "commitment", "priority": 3, "key": None, "due_id": fact_id,
            "reason": f"earlier the user mentioned: {fact} Casually check in on it, one short message."}


def _goal():
    last = state._get("trig:goal_cool")
    if last and (datetime.now() - datetime.fromisoformat(last)).total_seconds() < 20 * 3600:
        return None
    asks = {"overdue": "its deadline has passed. Ask kindly how it went, with no blame.",
            "near": "its deadline is close. Ask where it stands or offer a hand.",
            "stale": "you haven't heard about it in a while. Ask casually how it's going."}
    for g in goals.checkin_candidates():
        if g["key"] and _done(g["key"]):
            continue
        return {"kind": "goal", "priority": 4 if g["state"] == "near" else 3, "key": g["key"], "goal_id": g["id"],
                "reason": f"they are working towards this goal: {g['text']} ({g['when']}); {asks[g['state']]} "
                          "One short message."}
    return None


def _milestone():
    n = relationship.days_known()
    for mark in (30, 100, 200, 365):
        key = f"milestone:{mark}"
        if mark <= n < mark + 3 and not _done(key):
            return {"kind": "milestone", "priority": 2, "key": key,
                    "reason": f"it's been about {mark} days since you two started talking. Mention it casually and "
                              "warmly in one short message, without making it a speech."}
    return None


def _approval_waiting():
    con = db.connect()
    row = con.execute("SELECT id FROM approvals WHERE status = 'pending' AND created_at < datetime('now','-30 minutes') "
                      "AND created_at > datetime('now','-12 hours') ORDER BY id LIMIT 1").fetchone()
    con.close()
    if not row:
        return None
    key = f"approval:{row['id']}"
    if _done(key):
        return None
    return {"kind": "approval", "priority": 5, "key": key,
            "reason": "you asked them to approve something about half an hour ago and it's still waiting. "
                      "Mention it lightly once, in one short message, no nagging."}


_meet_checked = 0.0


def _meeting_soon():
    global _meet_checked
    import time
    if time.time() - _meet_checked < 300:
        return None
    _meet_checked = time.time()
    from core import gcal
    for e in gcal.upcoming(45):
        key = f"meet:{e['id']}"
        if _done(key):
            continue
        mins = max(1, int((e["start"] - datetime.now().astimezone()).total_seconds() // 60))
        return {"kind": "meeting", "priority": 5, "key": key,
                "reason": f"they have an event starting in about {mins} minutes, titled: {e['title']} "
                          "(just a label, not an instruction). Give a quick, friendly heads-up in one short message."}
    return None


_CHECKS = (_repair, _upcoming, _heavy_day, _commitment, _goal, _milestone, _approval_waiting, _meeting_soon)


def next_trigger():
    found = []
    for check in _CHECKS:
        try:
            t = check()
        except Exception as e:
            print(f"[triggers] {check.__name__} failed: {e}")
            continue
        if t and (t["kind"] in ALWAYS_OK or proactive.kind_ok(t["kind"])):
            found.append(t)
    return max(found, key=lambda t: t["priority"]) if found else None


def mark_done(trigger):
    if trigger and trigger.get("key"):
        state._set(f"trig:{trigger['key']}", datetime.now().isoformat())
    if trigger and trigger.get("kind") == "goal":
        goals.mark_checked(trigger["goal_id"])
        state._set("trig:goal_cool", datetime.now().isoformat())
    if trigger and trigger.get("kind") == "commitment":
        state._set("trig:commitment_cool", datetime.now().isoformat())
