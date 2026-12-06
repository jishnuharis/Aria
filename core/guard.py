import re
import json
import threading

from core import db, state, events

APPROVAL_TTL_HOURS = 12

TIERS = {
    "read_file": "auto", "calculator": "auto", "get_weather": "auto", "web_search": "auto",
    "list_reminders": "auto", "search_notes": "auto", "list_tasks": "auto",
    "what_do_you_know": "auto", "describe_image": "auto", "list_jobs": "auto",
    "set_reminder": "log", "add_note": "log", "add_task": "log", "complete_task": "log",
    "request_skill": "log", "start_job": "log", "cancel_job": "log",
    "list_folder": "auto", "organize_folder": "auto", "undo_file_plan": "log",
    "calendar_agenda": "auto", "calendar_free_slots": "auto",
    "calendar_add": "log", "calendar_move": "log", "calendar_delete": "ask",
    "email_inbox": "auto", "email_read": "auto", "email_important": "auto", "email_reply": "ask",
    "mail_dismiss": "log",
    "media_control": "log", "play_music": "log", "music_link_phone": "auto", "music_favorites": "log",
    "draft_message": "auto",
    "list_goals": "auto", "add_goal": "log", "update_goal": "log",
    "echo_test": "ask",
}

DEFAULT_TIER = "log"


def _organizer_tier(args: dict) -> str:
    from core import fileops
    return "log" if fileops.trusted() else "ask"


def _email_tier(args: dict) -> str:
    from core import gmail
    return gmail.send_tier(args)


DYNAMIC = {"apply_file_plan": _organizer_tier, "email_send": _email_tier}


def _summ_plan(args: dict) -> str:
    from core import fileops
    return fileops.plan_summary(args.get("plan_id"))


def _summ_cal_delete(args: dict) -> str:
    from core import gcal
    return gcal.describe_delete(args)


def _summ_email_send(args: dict) -> str:
    from core import gmail
    return gmail.describe_send(args)


def _summ_email_reply(args: dict) -> str:
    from core import gmail
    return gmail.describe_reply(args)


SUMMARIES = {"apply_file_plan": _summ_plan, "calendar_delete": _summ_cal_delete,
             "email_send": _summ_email_send, "email_reply": _summ_email_reply}

_ctx = threading.local()


def set_job(job_id):
    _ctx.job_id = job_id


def current_job():
    return getattr(_ctx, "job_id", None)


def tier(name: str, args=None) -> str:
    if name in DYNAMIC:
        try:
            return DYNAMIC[name](args or {})
        except Exception:
            return "ask"
    return TIERS.get(name, DEFAULT_TIER)
    

def paused() -> bool:
    return state._get("agent_paused") == "1"


def set_paused(on: bool):
    state._set("agent_paused", "1" if on else "0")


def describe(name: str, args: dict) -> str:
    if name in SUMMARIES:
        try:
            return SUMMARIES[name](args)[:800]
        except Exception:
            pass
    inner = ", ".join(f"{k}={str(v)[:80]!r}" for k, v in args.items())
    return f"{name}({inner})"[:250]


def pending_ids() -> list:
    con = db.connect()
    rows = con.execute("SELECT id FROM approvals WHERE status = 'pending' AND created_at > datetime('now', ?)",
                       (f"-{APPROVAL_TTL_HOURS} hours",)).fetchall()
    con.close()
    return [r["id"] for r in rows]


def log_action(tool, args, result, tier_name, ok=True, job_id=None):
    try:
        con = db.connect()
        con.execute("INSERT INTO action_log (tool, args, result, tier, ok, job_id) VALUES (?, ?, ?, ?, ?, ?)",
                    (tool, json.dumps(args, default=str)[:500], str(result)[:500], tier_name, int(bool(ok)), job_id))
        con.execute("DELETE FROM action_log WHERE id <= (SELECT MAX(id) FROM action_log) - 1000")
        con.commit()
        con.close()
    except Exception as e:
        print(f"[guard] could not log action: {e}")


def recent_actions_text(limit: int = 10) -> str:
    con = db.connect()
    rows = con.execute("SELECT at, tool, args, result, tier, ok FROM action_log ORDER BY id DESC LIMIT ?",
                       (int(limit),)).fetchall()
    con.close()
    if not rows:
        return "Nothing logged yet."
    return "\n".join(f"{str(r['at'])[5:16]} [{r['tier']}{'' if r['ok'] else ', failed'}] "
                     f"{r['tool']} -> {str(r['result'])[:80]}" for r in rows)


def request_approval(tool: str, args: dict, summary: str, job_id=None) -> int:
    con = db.connect()
    cur = con.execute("INSERT INTO approvals (tool, args, summary, job_id) VALUES (?, ?, ?, ?)",
                      (tool, json.dumps(args, default=str), summary[:900], job_id))
    con.commit()
    aid = cur.lastrowid
    con.close()
    from core import telegram_bridge
    telegram_bridge.send_button(f"Aria wants to: {summary}", [("Approve", f"ok:{aid}"), ("Deny", f"no:{aid}")])
    return aid


def _clear_mail_commitments():
    try:
        con = db.connect()
        con.execute("DELETE FROM facts WHERE category = 'commitment' AND subject = 'user' AND fact LIKE '%mail%'")
        con.commit()
        con.close()
    except Exception as e:
        print(f"[guard] could not clear mail commitments: {e}")


def decide(aid: int, approve: bool, announce: bool = True):
    con = db.connect()
    try:
        con.execute("UPDATE approvals SET status = 'expired', decided_at = CURRENT_TIMESTAMP "
                    "WHERE status = 'pending' AND created_at < datetime('now', ?)",
                    (f"-{APPROVAL_TTL_HOURS} hours",))
        row = con.execute("SELECT tool, args, summary, job_id FROM approvals WHERE id = ?", (aid,)).fetchone()
        n = con.execute("UPDATE approvals SET status = ?, decided_at = CURRENT_TIMESTAMP "
                        "WHERE id = ? AND status = 'pending'",
                        ("approved" if approve else "denied", aid)).rowcount
        con.commit()
    finally:
        con.close()
    if not row:
        return "gone", "That request no longer exists."
    if not n:
        return "gone", f"Already handled, or it expired: {row['summary']}"
    args = json.loads(row["args"] or "{}")
    if not approve:
        log_action(row["tool"], args, "denied by the user", "ask", False, row["job_id"])
        if announce:
            events.say("denied", row["summary"][:60])
        return "denied", f"Denied: {row['summary']}"

    from core import toolbox
    try:
        result, ok = str(toolbox._execute(row["tool"], **args)), True
    except Exception as e:
        result, ok = f"Tool error: {e}", False
    con = db.connect()
    con.execute("UPDATE approvals SET result = ? WHERE id = ?", (result[:500], aid))
    con.commit()
    con.close()
    log_action(row["tool"], args, result, "ask", ok, row["job_id"])
    if announce:
        events.say("approved" if ok else "failed", (row["summary"] if ok else result)[:70])
    if ok and row["tool"] in ("email_send", "email_reply"):
        _clear_mail_commitments()
    return "approved", f"Approved: {row['summary']}\nResult: {result[:600]}"


def deny_all_pending() -> int:
    con = db.connect()
    n = con.execute("UPDATE approvals SET status = 'denied', decided_at = CURRENT_TIMESTAMP "
                    "WHERE status = 'pending'").rowcount
    con.commit()
    con.close()
    return n


_BAD_ADDR = re.compile(r"(@example\.(com|org|net)$|^user@|^someone@|^name@)", re.I)
_VOLATILE = {"body", "text", "message", "content"}


def _norm(args) -> str:
    return json.dumps({k: (v.strip().lower() if isinstance(v, str) else v) for k, v in (args or {}).items()
                       if v not in ("", None) and k not in _VOLATILE}, sort_keys=True, default=str)


def _duplicate(name, args):
    con = db.connect()
    try:
        rows = con.execute("SELECT id, status, args FROM approvals WHERE tool = ? AND status IN ('pending','approved') "
                           "AND created_at > datetime('now','-30 minutes') "
                           "AND (result IS NULL OR result NOT LIKE 'Tool error%') ORDER BY id DESC LIMIT 10",
                           (name,)).fetchall()
    finally:
        con.close()
    want = _norm(args)
    for r in rows:
        try:
            if _norm(json.loads(r["args"] or "{}")) == want:
                return r
        except ValueError:
            pass
    return None


def approvals_block(hours: int = 3) -> str:
    try:
        con = db.connect()
        rows = con.execute("SELECT id, status, summary FROM approvals WHERE created_at > datetime('now', ?) "
                        "ORDER BY id DESC LIMIT 6", (f"-{hours} hours",)).fetchall()
        con.close()
    except Exception:
        return ""
    if not rows:
        return ""
    return ("Approvals so far (ground truth; 'approved' means it already ran. Never ask again for an approved or "
            "pending one):\n" + "\n".join(f"- #{r['id']} {r['status']}: {str(r['summary'])[:90]}" for r in rows))


def run(name: str, args: dict, execute) -> str:
    t = tier(name, args)
    job_id = current_job()
    if paused() and t != "auto":
        return ("Refused: Aria is paused because the user sent /stop. Only read-only tools work until they "
                "send /resume. Tell them you can't do that right now.")
    if name in ("email_send", "email_reply"):
        for field in ("to", "cc"):
            if _BAD_ADDR.search(str(args.get(field) or "")):
                return f"Refused: '{args.get(field)}' is not a real address. Ask the user for the correct one."
    if t == "ask":
        dup = _duplicate(name, args)
        if dup:
            return (f"Refused: this exact action is already {dup['status']} (approval #{dup['id']}). "
                    "Do not repeat it; tell the user it's already handled.")
        aid = request_approval(name, args, describe(name, args), job_id)
        log_action(name, args, f"asked for approval #{aid}", t, True, job_id)
        return (f"Approval #{aid} was sent to the user's Telegram. Nothing has happened yet and it only runs "
                "if they approve. Do not say it is done; tell them you asked.")
    events.orb_work(True, name)
    try:
        result = execute(name, **args)
    except Exception as e:
        if t != "auto":
            log_action(name, args, f"error: {e}", t, False, job_id)
        raise
    finally:
        events.orb_work(False)
    if t != "auto":
        log_action(name, args, result, t, True, job_id)
    if name in ("email_send", "email_reply"):
        _clear_mail_commitments()
    return result
