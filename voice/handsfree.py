import collections
import queue
import re
import threading
import time
import random

import numpy as np
import sounddevice as sd
from config import HEADPHONES

from voice import playback, prosody_meta, stt

BLOCK_S = 0.03
START_BLOCKS = 5
END_BLOCKS = 24
MAX_BLOCKS = 500
MIN_RMS = 0.012
NOISE_RATIO = 3.0
WINDOW_S = 30.0
BARGE_IN = False
MUTE_TAIL_S = 0.7

BARGE_IN = HEADPHONES
BACKCHANNELS = True
BC_PAUSE_BLOCKS = 12
BC_MIN_BLOCKS = 150
BC_GAP_S = 6.0

_WAKE_RE = re.compile(r"^\W*(?:(?:hey|hi|hello|okay|ok)\W+)?(?:aria|area|arya|ariya|ariah)\b", re.I)


class HandsFree:
    def __init__(self, on_text, on_state=None, on_level=None):
        self.on_text = on_text
        self.on_state = on_state or (lambda on: None)
        self.on_level = on_level
        self._q = queue.Queue()
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._thread = None
        self._rate = stt.SAMPLE_RATE
        self._awake_until = 0.0
        self._mute_until = 0.0
        self._skip_until = 0.0
        self._last_bc = 0.0
        self._last_level_t = 0.0
        self._last_level = 0.0

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def pause(self):
        self._paused.set()

    def resume(self):
        self._paused.clear()

    def _on_block(self, indata, frames, time_info, status):
        self._q.put(indata.copy().flatten())

    def _open(self):
        last = None
        for rate in stt.Recorder._candidate_rates():
            try:
                stream = sd.InputStream(samplerate=rate, channels=1, dtype="float32",
                                        blocksize=int(rate * BLOCK_S), callback=self._on_block)
                stream.start()
                self._rate = rate
                return stream
            except sd.PortAudioError as e:
                last = e
        raise RuntimeError(f"could not open the microphone: {last}")

    def _drain(self):
        try:
            while True:
                self._q.get_nowait()
        except queue.Empty:
            pass

    def _run(self):
        from core import voice_output
        stream = None
        pre = collections.deque(maxlen=10)
        frames, in_speech, run, silent, floor = [], False, 0, 0, 0.005
        try:
            while not self._stop.is_set():
                if self._paused.is_set():
                    if stream is not None:
                        stream.stop()
                        stream.close()
                        stream = None
                        self.on_state(False)
                    self._drain()
                    frames, in_speech, run = [], False, 0
                    time.sleep(0.1)
                    continue
                if stream is None:
                    stream = self._open()
                    self.on_state(True)
                try:
                    block = self._q.get(timeout=0.2)
                except queue.Empty:
                    continue

                now = time.monotonic()
                speaking = voice_output.is_speaking()
                if speaking:
                    self._mute_until = now + MUTE_TAIL_S
                    if self._awake_until > now:
                        self._awake_until = now + WINDOW_S
                    if not BARGE_IN:
                        frames, in_speech, run = [], False, 0
                        pre.clear()
                        continue
                elif now < self._mute_until:
                    frames, in_speech, run = [], False, 0
                    pre.clear()
                    continue

                rms = float(np.sqrt(np.mean(block ** 2)))
                loud = rms > max(MIN_RMS, floor * NOISE_RATIO) * (2.0 if speaking else 1.0)

                if self.on_level and not speaking and now - self._last_level_t >= 0.066:
                    gate = max(MIN_RMS, floor * NOISE_RATIO)
                    level = min(1.0, max(0.0, rms - gate) * 12.0)
                    if level > 0.0 or self._last_level > 0.0:
                        self._last_level_t = now
                        self._last_level = level
                        try:
                            self.on_level(level)
                        except Exception:
                            pass

                if not in_speech:
                    pre.append(block)
                    if loud:
                        run += 1
                    else:
                        run = 0
                        floor = 0.98 * floor + 0.02 * rms
                    if run >= START_BLOCKS:
                        if speaking:
                            voice_output.stop()
                        in_speech, silent, frames = True, 0, list(pre)
                else:
                    if now < self._skip_until:
                        continue
                    frames.append(block)
                    silent = 0 if loud else silent + 1
                    if (BACKCHANNELS and not speaking and silent == BC_PAUSE_BLOCKS and len(frames) > BC_MIN_BLOCKS
                        and now - self._last_bc > BC_GAP_S and random.random() < 0.5):
                        self._last_bc = now
                        self._skip_until = now + 0.6
                        threading.Thread(target=playback.play_clip, args=("mm",), daemon=True).start()
                    if silent >= END_BLOCKS or len(frames) >= MAX_BLOCKS:
                        audio = np.concatenate(frames)
                        frames, in_speech, run = [], False, 0
                        pre.clear()
                        self._handle(audio)
        except Exception as e:
            print(f"[handsfree] stopped: {e}")
        finally:
            if stream is not None:
                try:
                    stream.stop()
                    stream.close()
                except Exception:
                    pass
            self.on_state(False)

    def _handle(self, audio):
        try:
            audio16 = stt.Recorder._to_16k(audio, self._rate)
            text = stt.transcribe(audio16)
        except Exception as e:
            print(f"[handsfree] transcription failed: {e}")
            return
        if not text:
            return
        print(f"[handsfree] heard: {text!r}")
        now = time.monotonic()
        m = _WAKE_RE.match(text)
        if m:
            self._awake_until = now + WINDOW_S
            text = text[m.end():].strip(" ,.!?")
        elif now > self._awake_until:
            return
        if text:
            self._awake_until = time.monotonic() + WINDOW_S
            try:
                prosody_meta.observe(audio16, text, stt.SAMPLE_RATE)
            except Exception as e:
                print(f"[handsfree] voice features failed: {e}")
            self.on_text(text)
