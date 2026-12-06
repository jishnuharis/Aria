import queue
import threading
import re

from voice.playback import speak_and_play_stream, stop_audio, play_clip, clip_path

_queue: "queue.Queue[tuple[int, str, dict]]" = queue.Queue()
_worker_started = False
_start_lock = threading.Lock()

_gen = 0
_speaking = False
_listener = None
_mood = None

_STRIP = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF*_`#~]")
_CLIP_PREFIX = "\x00clip:"
_LEAD_CLIPS = [
    (re.compile(r"^(?:ha(?:ha)+h?|hehe+|lol)\b[\s,.!\u2026-]*", re.I), "laugh"),
    (re.compile(r"^ugh+\b[\s,.!\u2026-]*", re.I), "sigh"),
    (re.compile(r"^hmm+\b[\s,.!\u2026-]*", re.I), "hmm"),
]


def set_mood(mood):
    global _mood
    _mood = dict(mood) if mood else None


def prosody_for(mood) -> dict:
    if not mood:
        return {}
    energy = mood.get("energy", 0.5) - 0.5
    play = mood.get("playfulness", 0.5) - 0.5
    concern = mood.get("concern", 0.0)
    rate = max(-15, min(15, round(energy * 30 + play * 10 - concern * 8)))
    pitch = max(-6, min(6, round(play * 8 + energy * 4 - concern * 4)))
    return {"rate": f"{rate:+d}%", "pitch": f"{pitch:+d}Hz"}


def set_listener(fn):
    global _listener
    _listener = fn


def is_speaking() -> bool:
    return _speaking


def _set_speaking(value: bool):
    global _speaking
    if _speaking == value:
        return
    _speaking = value
    if _listener:
        try:
            _listener(value)
        except Exception as e:
            print(f"[voice_output] listener failed: {e}")


def _worker():
    while True:
        gen, text, prosody = _queue.get()
        try:
            if gen == _gen:
                _set_speaking(True)
                if text.startswith(_CLIP_PREFIX):
                    play_clip(text[len(_CLIP_PREFIX):], lambda: gen != _gen)
                else:
                    speak_and_play_stream(text, lambda: gen != _gen, prosody=prosody)
        except Exception as e:
            print(f"[voice_output] speech failed: {e}")
        finally:
            _queue.task_done()
            if _queue.empty():
                _set_speaking(False)


def _ensure_worker_started():
    global _worker_started
    with _start_lock:
        if not _worker_started:
            threading.Thread(target=_worker, daemon=True).start()
            _worker_started = True


def clear():
    try:
        while True:
            _queue.get_nowait()
            _queue.task_done()
    except queue.Empty:
        pass


def stop():
    global _gen
    _gen += 1
    clear()
    try:
        stop_audio()
    except Exception as e:
        print(f"[voice_output] stop failed: {e}")


def speak(text: str):
    text = _STRIP.sub("", text or "").strip()
    if not text:
        return
    _ensure_worker_started()
    for pattern, clip in _LEAD_CLIPS:
        m = pattern.match(text)
        if m and clip_path(clip):
            _queue.put((_gen, _CLIP_PREFIX + clip, {}))
            text = text[m.end():].strip()
            break
    if text:
        _queue.put((_gen, text, prosody_for(_mood)))
