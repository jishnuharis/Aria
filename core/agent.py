import threading
import time
import re
import random
import json

from datetime import datetime, timedelta

from core import memory, mood, prompt_builder, proactive, state, toolbox, voice_output, reply_parser, trace, relationship, events, engagement, repeat_guard, callbacks
from core.inference import get_reply, chat_with_tools

_VERBATIM_EMAIL = re.compile(
    r"\b(exact|full|whole|entire|original|actual|raw|complete)\b[^.?!]{0,30}\b(e-?mail|mail)\b"
    r"|\b(e-?mail|mail)\b[^.?!]{0,30}\b(word for word|verbatim|as is|as it is)\b"
    r"|\bread (it|the (e-?mail|mail)) (myself|by myself)\b", re.I)

MAX_MESSAGES_PER_TURN = 4
turn_lock = threading.Lock()
_turn_seq = 0
_seq_lock = threading.Lock()

LAST_SECOND_CHANCE = 0.12

EMPTY_FALLBACK = "hmm... my brain blanked on that one. try me again?"
REACTIONS = {"\U0001F440", "\U0001F914", "\U0001F923", "\u2764", "\U0001F525", "\U0001F970", "\U0001F92F", "\U0001F622",
             "\U0001F389", "\U0001F917", "\U0001F44D", "\U0001F601", "\U0001F4AF", "\U0001F64F", "\U0001F60D",
             "\U0001F971", "\U0001F634", "\U0001F928", "\U0001F631"}
_REACT_TAG = re.compile(r"^\s*\[react:\s*([^\]\s]+?)\s*\]\s*")


def split_reaction(reply: str):
    m = _REACT_TAG.match(reply or "")
    if not m:
        return None, reply
    emoji = m.group(1).replace("\ufe0f", "")
    return (emoji if emoji in REACTIONS else None), reply[m.end():]


def _pace(m: dict) -> float:
    if m.get("energy", 0.5) > 0.7 and m.get("playfulness", 0.5) > 0.6:
        return 0.5
    if m.get("concern", 0.0) >= 0.5:
        return 1.4
    return 1.0


def _verbatim_email(user_text: str):
    if not _VERBATIM_EMAIL.search(user_text or ""):
        return None
    mid, _, when = (state._get("gmail_last_read", "") or "").partition("|")
    try:
        if not mid or datetime.now() - datetime.fromisoformat(when) > timedelta(hours=12):
            return None
    except ValueError:
        return None
    from core import gmail
    text = gmail.read(mid)
    if not text.startswith(gmail.UNTRUSTED):
        return None
    return "Here's the email, word for word:\n\n" + text.split("\n", 1)[1].strip()


def _typing_delay(text: str) -> float:
    return min(3.0, 0.4 + len(text) * 0.03)


def _read_delay(m: dict, reply_len: int, elapsed: float) -> float:
    target = 0.4 + (1.0 - m.get("energy", 0.5)) * 1.4 + m.get("concern", 0.0) * 0.8 + min(1.5, reply_len * 0.012)
    if m.get("concern", 0.0) >= 0.5:
        target += 1.5
    elif m.get("energy", 0.5) > 0.7 and m.get("playfulness", 0.5) > 0.6:
        target *= 0.5
    target *= random.uniform(0.85, 1.25)
    return max(0.0, min(5.0, target) - elapsed)


def _wait(seconds: float, my_seq: int) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if _turn_seq != my_seq:
            return False
        time.sleep(min(0.1, max(0.0, end - time.monotonic())))
    return _turn_seq == my_seq


def _deliver_rate(part, on_message, mood_, trace_id, speak, channel, t_user):
    last = state._get("last_active_at")
    if last and datetime.fromisoformat(last).timestamp() > t_user + 0.5:
        return
    on_message(part, mood_, trace_id)
    if speak:
        voice_output.speak(part)
    memory.save_history([{"role": "assistant", "content": part}], trace_id=trace_id, source=channel)



def _learn(user_text: str, turns: list, source_id=None, told=None):
    reply_text = " ".join(t["content"] for t in turns if t["role"] == "assistant")
    try:
        repeat_guard.note(reply_text, told or [])
    except Exception as e:
        print(f"[learn] repeat note failed: {e}")
    try:
        memory.save_facts(memory.extract_facts(user_text, reply_text), source_id=source_id)
        memory.update_summary()
    except Exception as e:
        print(f"[learn] failed: {e}")


_APPROVE = re.compile(r"^\s*(ok(ay)?|yes|yep|yeah)?[ ,.!]*(i )?(approve|approved|approve it|approved it)[ .!]*$", re.I)
_DENY = re.compile(r"^\s*(no[ ,.!]*)?(deny|denied|deny it|cancel it|cancel that|reject it|reject)[ .!]*$", re.I)


def _quick_decide(text: str):
    ok, no = _APPROVE.match(text), _DENY.match(text)
    if not (ok or no):
        return None
    from core import guard
    ids = guard.pending_ids()
    if not ids:
        return "That one is already handled. Nothing is waiting for approval right now."
    if len(ids) > 1:
        return f"{len(ids)} things are waiting. Tap Approve or Deny on the one you mean."
    return guard.decide(ids[0], bool(ok), announce=False)[1][:300]


def run_turn(user_text: str, on_message, on_typing=None, speak: bool = True, channel: str = "app", reply_to=None, hint=None, on_react=None):
    global _turn_seq
    with _seq_lock:
        _turn_seq += 1
        my_seq = _turn_seq
    with turn_lock:
        quick = _quick_decide(user_text)
        if quick:
            state.mark_active()
            proactive.mark_replied()
            on_message(quick, mood.load_mood_with_time_delay(), None)
            memory.save_history([{"role": "user", "content": user_text},
                                 {"role": "assistant", "content": quick}], source=channel)
            return

        trace.begin("chat", user_text)
        t0, t_user = time.monotonic(), time.time()
        state.mark_active()
        proactive.mark_replied()
        engagement.score_reply(user_text)

        current_mood = mood.load_mood_with_time_delay()
        summary, history = memory.load_context()

        if state.detect_sleep_command(user_text):
            state.put_to_sleep()
            wake_message = None
            allow_continuation = False
        else:
            wake_message = state.wake_up_prompt()
            allow_continuation = True

        mood_before = dict(current_mood)
        current_mood = mood.update_mood(current_mood, user_text, voice=state.take_voice_hint())
        relationship.react(mood.last_signals())
        voice_output.set_mood(current_mood)

        facts = memory.retrieve_relevant_facts(user_text, mood=current_mood, mark_vague=True)
        facts = repeat_guard.filter_facts(facts, user_text)
        if facts:
            events.orb_recall(len(facts))
        state._set("last_retrieved_facts", json.dumps(facts))
        callback = callbacks.pick_callback(user_text, current_mood)
        nudge = "" if toolbox.needs_lookup(user_text) else prompt_builder.turn_nudge(user_text, current_mood, allow_split=allow_continuation)
        messages = prompt_builder.build_prompt(user_text, history, current_mood, facts, summary=summary, allow_split=allow_continuation, channel=channel, reply_to=reply_to, callback=callback, nudge=nudge)

        if wake_message:
            messages[0]["content"] += "\n\n" + wake_message

        if hint:
            messages[0]["content"] += f"\n\n[For this reply only: {hint}]"

        all_new_turns = [{"role": "user", "content": user_text}]

        reply = _verbatim_email(user_text)
        if reply:
            tool_used = ["email_read"]
        else:
            reply, tool_used = chat_with_tools(messages, toolbox.get_schemas(text=user_text), toolbox.run_tool, force_tool=toolbox.needs_lookup(user_text))
        r2 = lambda m: {k: round(v, 2) for k, v in m.items()}
        trace.note(mood_before=r2(mood_before), mood_after=r2(current_mood), facts=facts,
                   tool_used=list(tool_used), woke=bool(wake_message),
                   relationship=relationship.get(),
                   mood_cause=mood.current_cause(),
                   prompt_chars=sum(len(m["content"]) for m in messages))

        if not reply.strip():
            print("[run_turn] empty reply, retrying once")
            try:
                reply = get_reply(messages, temperature=0.7, purpose="chat")
            except RuntimeError:
                reply = ""

        reaction = None
        if not tool_used:
            reaction, reply = split_reaction(reply)

        parts = reply_parser.split_reply(reply, allow_split=allow_continuation, tool_used=bool(tool_used), max_parts=MAX_MESSAGES_PER_TURN)
        parts = [prompt_builder.strip_untrusted(prompt_builder.strip_note_leaks(p)) if not tool_used
                 else prompt_builder.strip_untrusted(p) for p in parts]

        memory.save_mood(current_mood)
        trace_id = trace.finish(reply or reaction or "")

        _wait(_read_delay(current_mood, len(reply), time.monotonic() - t0), my_seq)

        late_part = None
        if len(parts) >= 2 and not tool_used and random.random() < LAST_SECOND_CHANCE:
            late_part = parts.pop()

        if reaction:
            events.orb_express(reaction)
            if on_react:
                on_react(reaction, current_mood, trace_id)
            elif not parts:
                on_message(None, current_mood, trace_id)

        if not parts:
            on_message(EMPTY_FALLBACK, current_mood, trace_id)

        for i, part in enumerate(parts):
            if i:
                if _turn_seq != my_seq:
                    break
                if on_typing:
                    on_typing()
                if not _wait(_typing_delay(part) * _pace(current_mood), my_seq):
                    break
            all_new_turns.append({"role": "assistant", "content": part})
            on_message(part, current_mood, trace_id)
            if speak:
                voice_output.speak(part)

        if late_part:
            threading.Timer(random.uniform(25, 70), _deliver_rate,
                             args=(late_part, on_message, current_mood, trace_id, speak, channel, t_user)).start()

        memory.save_history(all_new_turns, trace_id=trace_id, source=channel)
        engagement.note_surfaced(" ".join(parts), trace_id, user_text)
        source_id = memory.last_message_id()

    threading.Thread(target=_learn, args=(user_text, all_new_turns, source_id, list(facts) + ([callback] if callback else [])), daemon=True).start()    
