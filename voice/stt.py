import threading

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000
MIN_SECONDS = 0.4
MODEL_SIZE = "base.en"

_model = None
_model_lock = threading.Lock()


def _get_model():
    global _model
    with _model_lock:
        if _model is None:
            from faster_whisper import WhisperModel
            _model = WhisperModel(MODEL_SIZE, device="cpu", compute_type="int8")
    return _model


class Recorder:
    def __init__(self):
        self._frames = []
        self._stream = None
        self._rate = SAMPLE_RATE

    @staticmethod
    def _candidate_rates():
        rates = []
        try:
            rates.append(int(sd.query_devices(kind="input")["default_samplerate"]))
        except Exception:
            pass
        rates += [SAMPLE_RATE, 48000, 44100]
        return list(dict.fromkeys(rates))

    def start(self):
        if self._stream is not None:
            return
        self._frames = []

        def _callback(indata, frames, time_info, status):
            self._frames.append(indata.copy())

        last_error = None
        for rate in self._candidate_rates():
            stream = None
            try:
                stream = sd.InputStream(samplerate=rate, channels=1, dtype="float32", callback=_callback)
                stream.start()
            except sd.PortAudioError as e:
                last_error = e
                if stream is not None:
                    stream.close()
                continue
            self._stream, self._rate = stream, rate
            return
        raise RuntimeError(f"could not open the microphone: {last_error}")

    def stop(self):
        if self._stream is None:
            return np.zeros(0, dtype=np.float32)
        self._stream.stop()
        self._stream.close()
        self._stream = None
        if not self._frames:
            return np.zeros(0, dtype=np.float32)
        audio = np.concatenate(self._frames).flatten()
        return self._to_16k(audio, self._rate)

    @staticmethod
    def _to_16k(audio, rate):
        if rate == SAMPLE_RATE:
            return audio
        if rate % SAMPLE_RATE == 0:
            k = rate // SAMPLE_RATE
            return audio[:len(audio) // k * k].reshape(-1, k).mean(axis=1).astype(np.float32)
        n = int(len(audio) * SAMPLE_RATE / rate)
        return np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype(np.float32)


recorder = Recorder()


def transcribe(audio) -> str:
    if audio.size < SAMPLE_RATE * MIN_SECONDS:
        return ""
    segments, _info = _get_model().transcribe(audio, language="en", beam_size=1, vad_filter=True,
                                              initial_prompt="Hey Aria.")
    return " ".join(seg.text.strip() for seg in segments).strip()


def warm_up():
    _get_model()
