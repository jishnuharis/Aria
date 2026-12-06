import os
import time

import numpy as np
import soundfile as sf
import sounddevice as sd
from pathlib import Path
from voice.tts import speak_sync, speak_stream

_CLIPS_DIR = Path(__file__).resolve().parent / "clips"

_level_cb = None
_clip_listener = None


def set_clip_listener(fn):
    global _clip_listener
    _clip_listener = fn


def set_level_listener(fn):
    global _level_cb
    _level_cb = fn


def clip_path(name: str):
    p = _CLIPS_DIR / f"{name}.wav"
    return p if p.exists() else None


def play_clip(name: str, cancelled=lambda: False):
    p = clip_path(name)
    if p is None or cancelled():
        return
    if _clip_listener:
        try:
            _clip_listener(name)
        except Exception:
            pass
    play_audio(str(p))


def play_audio(path: str):
    data, sample_rate = sf.read(path)
    mono = data if data.ndim == 1 else data.mean(axis=1)
    hop = max(1, int(sample_rate * 0.05))
    env = [float(np.sqrt(np.mean(mono[i:i + hop] ** 2))) for i in range(0, len(mono), hop)]
    peak = max(env) if env else 0
    env = [min(1.0, e / peak) for e in env] if peak > 0 else env
    sd.play(data, sample_rate)
    t0, duration = time.monotonic(), len(mono) / sample_rate
    while (time.monotonic() - t0) < duration:
        try:
            if not sd.get_stream().active:
                break
        except Exception:
            break
        i = int((time.monotonic() - t0) / 0.05)
        if _level_cb and i < len(env):
            _level_cb(env[i])
        time.sleep(0.05)
    sd.wait()
    if _level_cb:
        _level_cb(0.0)


def speak_and_play(text: str) -> str:
    path = speak_sync(text)
    play_audio(path)
    return path


def stop_audio():
    sd.stop()


def speak_and_play_stream(text: str, cancelled=lambda: False, prosody=None):
    for chunk_path in speak_stream(text, prosody, cancelled):
        try:
            if cancelled():
                break
            play_audio(chunk_path)
        finally:
            try:
                os.remove(chunk_path)
            except OSError:
                pass
    
