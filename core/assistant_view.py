import time

from core import db, gcal, guard, jobs, mailwatch, wake

_agenda_cache = {"at": 0.0, "data": None}
AGENDA_TTL = 120


def _rows(sql: str, params=()) -> list:
    con = db.connect()
    try:
        return [dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()


def snapshot() -> dict:
    approvals = _rows("SELECT id, tool, summary, created_at FROM approvals WHERE status = 'pending' "
                      "AND created_at > datetime('now', ?) ORDER BY id DESC LIMIT 10",
                      (f"-{guard.APPROVAL_TTL_HOURS} hours",))
    job_rows = _rows("SELECT id, goal, status, run_at, repeat_daily_at, kind, error FROM jobs "
                     "ORDER BY CASE WHEN status IN ('running','queued') THEN 0 ELSE 1 END, id DESC LIMIT 8")
    for j in job_rows:
        j["goal"] = (j["goal"] or "")[:140]
        j["error"] = (j["error"] or "")[:140]
    actions = _rows("SELECT at, tool, result, tier, ok FROM action_log ORDER BY id DESC LIMIT 10")
    for a in actions:
        a["result"] = str(a["result"] or "")[:110]
    mail = _rows("SELECT id, sender, subject, seen_at FROM mail_seen WHERE important = 1 "
                 "AND seen_at > datetime('now', '-2 days') ORDER BY seen_at DESC LIMIT 6")
    from core import gmail
    for m in mail:
        m["account"] = gmail.tag(m["id"])
        m["sender"] = gmail._who(m["sender"])
        m["subject"] = gmail._clean(m["subject"], 90) or "(no subject)"
    return {
        "paused": guard.paused(),
        "approvals": approvals, "jobs": job_rows, "actions": actions, "mail": mail,
        "accounts": gcal.connected_accounts(),
        "mail_enabled": mailwatch.enabled(),
        "morning_enabled": wake.morning_enabled(),
    }


def agenda() -> dict:
    now = time.time()
    if _agenda_cache["data"] is not None and now - _agenda_cache["at"] < AGENDA_TTL:
        return _agenda_cache["data"]
    if not gcal.configured("aria"):
        data = {"ok": False, "error": "Calendar isn't connected yet.", "events": []}
    else:
        try:
            from datetime import datetime, timedelta
            svc = gcal._service()
            start = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
            evs = gcal._events(svc, start, start + timedelta(days=2), limit=30)
            out = []
            for ev in evs:
                day = "Today" if ev["start"].date() == start.date() else "Tomorrow"
                when = "all day" if ev["all_day"] else f"{ev['start']:%H:%M}-{ev['end']:%H:%M}"
                out.append({"day": day, "when": when, "title": ev["title"], "where": ev["where"]})
            data = {"ok": True, "error": "", "events": out}
        except Exception as e:
            data = {"ok": False, "error": str(e)[:160], "events": []}
    _agenda_cache.update(at=now, data=data)
    return data


def decide(approval_id, approve) -> dict:
    status, text = guard.decide(int(approval_id), bool(approve))
    return {"status": status, "text": text}


def cancel_job(job_id) -> dict:
    return {"text": jobs.cancel(job_id)}


def set_paused(on) -> dict:
    if on:
        guard.set_paused(True)
        jobs.stop_running()
        n = guard.deny_all_pending()
        return {"paused": True, "denied": n}
    guard.set_paused(False)
    return {"paused": False, "denied": 0}


def set_mail_watch(on) -> dict:
    mailwatch.set_enabled(bool(on))
    return {"enabled": mailwatch.enabled()}


def set_morning(on) -> dict:
    wake.set_morning_enabled(bool(on))
    return {"enabled": wake.morning_enabled()}
