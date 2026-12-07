import json
import random
import threading
import time
from datetime import datetime, timedelta
from core import memory, mood, state, agent, voice_output, curiosity, trace, proactive, reply_parser, planner, telegram_bridge, reflection, triggers, engagement, repeat_guard
from core.inference import get_reply
from core.prompt_builder import build_prompt

MIN_INTERVAL_MINUTES = 4
MAX_INTERVAL_MINUTES = 90


def _next_interval_seconds(current_mood: dict) -> float:
    activity = (current_mood.get("energy", 0.5) + current_mood.get("warmth", 0.5)) / 2
    span = MAX_INTERVAL_MINUTES - MIN_INTERVAL_MINUTES
    base_minutes = MAX_INTERVAL_MINUTES - (activity * span)
    jitter = random.uniform(0.7, 1.3)
    return base_minutes * 60 * jitter


def _block_reason():
    if state.is_sleeping():
        return "she's asleep"
    if state.in_quiet_window():
        return "quiet hours"
    if state.quiet_active():
        return "quiet mode is on"
    if proactive.has_unanswered():
        return "her last unprompted message hasn't been answered yet"
    if not proactive.allowed_now():
        return "daily limit reached or too soon after the last one"
    return None


def _can_speak() -> bool:
    return _block_reason() is None


def _note(result: str):
    state._set("proactive_last", json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "result": result}))


def _maybe_daily_backup():
    today = datetime.now().strftime("%Y-%m-%d")
    if state._get("last_auto_backup") == today:
        return
    try:
        from core import memory_admin
        path = memory_admin.backup_db(keep=7, prefix="auto")
        state._set("last_auto_backup", today)
        print(f"[backup] daily backup saved: {path}")
    except Exception as e:
        print(f"[backup] daily backup failed: {e}")


def set_veto(on: bool) -> bool:
    state._set("proactive_veto", "1" if on else "0")
    return bool(on)


def _take_veto() -> bool:
    if state._get("proactive_veto", "0") != "1":
        return False
    state._set("proactive_veto", "0")
    return True


def _speak_chance(current_mood: dict) -> float:
    base = min(0.15 + (current_mood.get("warmth", 0.5) + current_mood.get("playfulness", 0.5)) * 0.2, 0.6)
    return min(1.0, base * proactive.multiplier() * proactive.timing_multiplier())


def explain_next() -> dict:
    m = mood.load_mood_with_time_delay()
    lines = []
    nxt = state._get("proactive_next")
    mins = (MAX_INTERVAL_MINUTES - ((m.get("energy", 0.5) + m.get("warmth", 0.5)) / 2) * (MAX_INTERVAL_MINUTES - MIN_INTERVAL_MINUTES))
    lines.append(f"She checks in roughly every {mins:.0f} min (shorter when her energy and warmth are high).")
    blocked = _block_reason()
    if blocked:
        lines.append(f"Right now she would hold back: {blocked}.")
    else:
        lines.append(f"Each check has about a {_speak_chance(m) * 100:.0f}% chance to speak "
                     f"(mood, how often you reply, and your usual active hours).")
    try:
        trig = triggers.next_trigger()
    except Exception:
        trig = None
    if trig:
        lines.append(f"Waiting reason ({trig['kind']}): {trig['reason'][:160]}")
    vetoed = state._get("proactive_veto", "0") == "1"
    if vetoed:
        lines.append("You vetoed her next message: it will be skipped.")
    return {"next_at": nxt, "text": " ".join(lines), "vetoed": vetoed}


def _should_speak_now(current_mood: dict) -> bool:
    if not _can_speak():
        return False

    chance = 0.15 + (current_mood.get("warmth", 0.5) + current_mood.get("playfulness", 0.5)) * 0.2
    return random.random() < min(chance, 0.6) * proactive.multiplier() * proactive.timing_multiplier()


def _generate_unprompted_message(current_mood: dict, trigger=None) -> str:
    history = memory.load_history()
    facts = memory.retrieve_relevant_facts(
        " ".join(m["content"] for m in history[-4:]) if history else "",
        limit=5
    )
    if trigger:
        system_note = f"You've decided to reach out on your own because: {trigger['reason']}"
    else:
        system_note = ("You've decided to reach out on your own: something small and natural, like a real person "
                       "would if a thought crossed their mind, not necessarily a question. Only say things that are true "
                       "for you: you can't watch films, hear music, scroll the internet or go outside, so never claim you "
                       "just saw, heard, read or found something. Talk about a feeling, a thought, or something you "
                       "actually know about them, and never mention an old email, schedule or plan unless it is still ahead.")
    system_note += (" Keep it short. Never mention that they haven't replied or been around, "
                    "and never make them feel guilty for being quiet.")

    messages = build_prompt(system_note, history, current_mood, facts=facts, channel="both")
    return get_reply(messages, purpose="chat")


def _fire_due_reminders(on_speak):
    due = planner.due_reminders(limit=1)
    if not due:
        return
    reminder_id, text = due[0]
    if agent.turn_lock.locked():
        return
    current_mood = mood.load_mood_with_time_delay()
    trace.begin("reminder", text)
    note = (f"The user asked you to remind them: {text}. It is time. Tell them in one short, natural "
            "message, in your own voice.")
    try:
        summary, history = memory.load_context()
        messages = build_prompt(note, history, current_mood, facts=[], summary=summary, channel="both")
        parts = reply_parser.split_reply(get_reply(messages, purpose="chat"), allow_split=False)
        reply = parts[0] if parts else f"hey, reminder: {text}"
    except Exception as e:
        print(f"[reminder] could not generate a message, using plain text: {e}")
        reply = f"hey, reminder: {text}"
    if not agent.turn_lock.acquire(blocking=False):
        return
    try:
        trace_id = trace.finish(reply)
        memory.save_history([{"role": "assistant", "content": reply}], trace_id=trace_id, source="both")
        planner.mark_fired(reminder_id)
    finally:
        agent.turn_lock.release()
    on_speak(reply, current_mood, trace_id)
    telegram_bridge.send(reply)
    voice_output.set_mood(current_mood)
    voice_output.speak(reply)


def _once(on_speak, trigger=None):
    current_mood = mood.load_mood_with_time_delay()
    if state.minutes_since_active() < 1:
        _note("you were just active")
        return
    if trigger is None and not _should_speak_now(current_mood):
        _note(_block_reason() or "no urge to speak this time")
        return
    if trigger is not None and not _can_speak():
        _note(f"{trigger['kind']} trigger held back: {_block_reason()}")
        return
    if _take_veto():
        _note("skipped: you vetoed this one")
        if trigger:
            triggers.mark_done(trigger)
            if trigger.get("due_id") is not None:
                memory.drop_facts(trigger["due_id"])
        return
    trace.begin("unprompted", "")
    reply, kind = None, "unprompted"
    if trigger is None and random.random() < 0.4:
        reply = curiosity.run_research_cycle(current_mood)
        if reply is not None:
            kind = "research"
    if reply is None:
        reply = _generate_unprompted_message(current_mood, trigger)
        if trigger:
            kind = trigger["kind"]

    parts = reply_parser.split_reply(reply, allow_split=False)
    if not parts:
        _note("couldn't come up with anything")
        return
    reply = parts[0]


    reason = trigger["reason"] if trigger else None
    trace.note(proactive_kind=kind, reason=reason)

    if state.minutes_since_active() < 1 or not agent.turn_lock.acquire(blocking=False):
        _note("you started talking, so she held back")
        return
    try:
        new_mood = mood.update_mood(current_mood, "")
        if kind == "research":
            new_mood = mood.nudge(new_mood, "you just found something interesting to share", curiosity=0.2, energy=0.1)
        memory.save_mood(new_mood)
        trace_id = trace.finish(reply)
        memory.save_history([{"role": "assistant", "content": reply}], trace_id=trace_id, source="both")
    finally:
        agent.turn_lock.release()
    on_speak(reply, new_mood, trace_id)
    telegram_bridge.send_button(reply, [("\U0001F44D", "ack:1"), ("Snooze 1h", "snz:60"), ("Quiet till morning", "snz:morning")], stacked=True)
    proactive.log_sent(kind, reply, reason)
    engagement.note_surfaced(reply, trace_id)
    _note(f"spoke ({kind})")
    if trigger:
        triggers.mark_done(trigger)
        if trigger.get("due_id") is not None:
            memory.drop_facts(trigger["due_id"])
    voice_output.set_mood(new_mood)
    voice_output.speak(reply)


def start(on_speak):
    threading.Thread(target=_maybe_daily_backup, daemon=True).start()
    def _loop():
        while True:
            try:
                wait = _next_interval_seconds(mood.load_mood_with_time_delay())
                state._set("proactive_next", (datetime.now() + timedelta(seconds=wait)).isoformat(timespec="seconds"))
                time.sleep(wait)
                _once(on_speak)
                reflection.maybe_run()
            except Exception as e:
                print(f"[autonomous_loop] iteration failed: {e}")

    threading.Thread(target=_loop, daemon=True).start()

    def _trigger_loop():
            while True:
                try:
                    time.sleep(300)
                    _maybe_daily_backup()
                    trig = triggers.next_trigger()
                    if trig:
                        _once(on_speak, trig)
                except Exception as e:
                    print(f"[trigger_loop] iteration failed: {e}")

    threading.Thread(target=_trigger_loop, daemon=True).start()

    def _reminder_loop():
        while True:
            try:
                time.sleep(30)
                _fire_due_reminders(on_speak)
            except Exception as e:
                print(f"[reminder_loop] iteration failed: {e}")

    threading.Thread(target=_reminder_loop, daemon=True).start()
    threading.Thread(target=reflection.maybe_run, daemon=True).start()
