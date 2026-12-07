import json
import random
import threading
import time

from core import state

_api = None
_last = {}

LINES = {
    "approved": ["done, it went through.", "all sorted, that's out.", "got your approval, done."],
    "denied": ["okay, dropped it.", "no worries, cancelled.", "understood, I won't do that."],
    "failed": ["hmm, that didn't go through:"],
    "mail": ["psst, something that looks important just landed.", "new important mail, take a look when you can."],
}

_LABELS = {
    "email_inbox": "checking your mail", "email_read": "reading an email", "email_important": "checking important mail",
    "email_send": "preparing an email", "email_reply": "preparing a reply", "web_search": "searching the web",
    "get_weather": "checking the weather", "play_music": "opening Spotify", "media_control": "controlling the music",
    "music_link_phone": "sending a Spotify link", "draft_message": "drafting a message", "read_file": "reading a file",
    "list_folder": "looking through a folder", "organize_folder": "planning file moves",
    "what_do_you_know": "thinking back", "describe_image": "looking at the image", "calculator": "calculating",
}


def bind(api):
    global _api
    _api = api


def _js(code: str):
    try:
        _api._window.evaluate_js(code)
    except Exception:
        pass


def orb_event(kind: str):
    _js(f"window.orbEvent && window.orbEvent({json.dumps(kind)})")


def orb_work(on: bool, name: str = ""):
    _js(f"window.setWorkingVisual && window.setWorkingVisual({json.dumps(bool(on))},  {json.dumps(name)})")
    label = _LABELS.get(name, name.replace("_", " ")) if on else ""
    _js(f"window.setStatusLine && window.setStatusLine({json.dumps(label)})")


def orb_express(text: str):
    _js(f"window.expressFromText && window.expressFromText({json.dumps(text)})")


def orb_recall(n: int):
    _js(f"window.orbRecall && window.orbRecall({int(n)})")


def say(kind: str, detail: str = "", orb_kind: str = None):
    detail = " ".join(str(detail).split())
    if _api is None or time.time() - _last.get(kind, 0) < 15:
        return
    _last[kind] = time.time()
    threading.Thread(target=_speak, args=(kind, detail, orb_kind or kind), daemon=True).start()


def _speak(kind, detail, orb_kind):
    from core import agent, memory, mood, trace
    if state.is_sleeping():
        orb_event(orb_kind)
        return
    text = random.choice(LINES[kind]) + (f" {detail}" if detail else "")
    for _ in range(15):
        if agent.turn_lock.acquire(blocking=False):
            break
        time.sleep(2)
    else:
        return
    try:
        m = mood.load_mood_with_time_delay()
        trace.begin("event", text)
        tid = trace.finish(text)
        memory.save_history([{"role": "assistant", "content": text}], trace_id=tid, source="both")
    finally:
        agent.turn_lock.release()
    _api._on_autonomous_speak(text, m, tid)
    orb_event(orb_kind)
