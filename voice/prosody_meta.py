import json

import numpy as np

from core import state

MIN_SAMPLES = 15
ALPHA = 0.1


def _features(audio: np.ndarray, rate: int, text: str) -> dict:
    secs = max(len(audio) / rate, 0.5)
    hop = int(rate * 0.03)
    frames = audio[:len(audio) // hop * hop].reshape(-1, hop)
    energy = np.sqrt((frames ** 2).mean(axis=1))
    loud_ref = float(np.percentile(energy, 90)) or 1e-6
    return {"wps": len(text.split()) / secs,
            "rms": float(np.sqrt(np.mean(audio ** 2))),
            "pause": float((energy < 0.25 * loud_ref).mean())}


def _baseline() -> dict:
    try:
        b = json.loads(state._get("voice_baseline", ""))
        return b if isinstance(b, dict) and "n" in b else {"n": 0}
    except (ValueError, TypeError):
        return {"n": 0}


def observe(audio: np.ndarray, text: str, rate: int = 16000):
    if len(audio) < rate * 1.0 or len(text.split()) < 3:
        return
    f = _features(audio, rate, text)
    b = _baseline()
    hint = 0.0
    if b["n"] >= MIN_SAMPLES:
        slow = max(0.0, (b["wps"] - f["wps"]) / b["wps"])
        quiet = max(0.0, (b["rms"] - f["rms"]) / b["rms"])
        pausey = max(0.0, f["pause"] - b["pause"])
        hint = float(min(1.0, 1.2 * slow + 0.8 * quiet + 1.5 * pausey))
    for k in ("wps", "rms", "pause"):
        b[k] = f[k] if b["n"] == 0 else (1 - ALPHA) * b[k] + ALPHA * f[k]
    b["n"] += 1
    state._set("voice_baseline", json.dumps(b))
    if hint > 0.15:
        state.set_voice_hint(hint)
