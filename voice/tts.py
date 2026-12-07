import asyncio
import logging
import os
import queue
import re
import shutil
import threading
import emoji
import time
import uuid
from pathlib import Path

import edge_tts
from gradio_client import Client

logger = logging.getLogger(__name__)

_BASE_VOICE = "en-US-AriaNeural"
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")

_PROJECTS_ROOT = Path(__file__).resolve().parent.parent.parent
_APPLIO_DIR = Path(os.environ.get("APPLIO_DIR", _PROJECTS_ROOT / "Applio"))

_APPLIO_URL = os.environ.get("APPLIO_URL", "http://127.0.0.1:6969/")

_VOICE_MODEL_NAME = os.environ.get("APPLIO_VOICE_MODEL", str(_APPLIO_DIR / "logs" / "aria-voice" / "aria-voice.pth"))
_INDEX_FILE_NAME = os.environ.get("APPLIO_VOICE_INDEX", str(_APPLIO_DIR / "logs" / "aria-voice" / "aria-voice.index"))

_DATA_DIR = Path(__file__).resolve().parent / "data"
_DATA_DIR.mkdir(exist_ok=True)

_applio_client: Client | None = None

def _strip_emoji(text: str) -> str:
    text = emoji.replace_emoji(text, replace="\x00")
    text = re.sub(r"(?<=[A-Za-z0-9'\")])[ \t]*\x00+[ \t]*(?=\S)", ". ", text)
    return re.sub(r"\s+", " ", text.replace("\x00", "")).strip()


def _split_sentence(text: str) -> list[str]:
    chunks = [c.strip() for c in _SENTENCE_SPLIT_RE.split(text.strip())]

    if chunks and len(chunks[0]) > 60:
        m = re.search(r",\s+", chunks[0][20:])
        if m:
            cut = 20 + m.end()
            chunks[0:1] = [chunks[0][:cut].strip(), chunks[0][cut:].strip()]
    return [c for c in chunks if c]


def _adjust_prosody(prosody, sentence: str) -> dict:
    base = dict(prosody or {})

    def num(key, unit):
        try:
            return int(str(base.get(key, "+0" + unit)).replace(unit, ""))
        except ValueError:
            return 0

    rate, pitch = num("rate", "%"), num("pitch", "Hz")
    s = sentence.rstrip()
    if s.endswith("?"):
        pitch += 3
    if s.endswith(("...", "\u2026")):
        rate -= 8
    elif s.endswith("!"):
        rate += 4
        pitch += 1
    return {"rate": f"{max(-30, min(30, rate)):+d}%", "pitch": f"{max(-12, min(12, pitch)):+d}Hz"}


async def _generate_raw_speech_async(text: str, out_path: str, prosody=None) -> str:
    communicate = edge_tts.Communicate(text, _BASE_VOICE, **(prosody or {}))
    await communicate.save(out_path)
    return out_path


def _generate_raw_speech(text: str, out_path: str, prosody=None) -> str:
    cleaned = _strip_emoji(text) or "..."
    last_error = None
    for attempt in range(3):
        try:
            return asyncio.run(_generate_raw_speech_async(cleaned, out_path, prosody))
        except edge_tts.exceptions.NoAudioReceived as e:
            last_error = e
            time.sleep(0.5 * (attempt + 1))
    raise last_error


def _get_applio_client() -> Client:
    global _applio_client
    if _applio_client is None:
        logger.info("Connecting to Applio server at %s", _APPLIO_URL)
        _applio_client = Client(_APPLIO_URL)
    return _applio_client


_applio_down_until = 0.0


def apply_aria_voice(input_path: str, output_path: str = None) -> str:
    global _applio_down_until
    if os.environ.get("APPLIO_ENABLED", "1") == "0" or time.time() < _applio_down_until:
        return str(input_path)
    
    in_path = Path(input_path)
    out_path = Path(output_path) if output_path else in_path.with_name(
        in_path.stem.replace("raw_", "") + "_rec.wav"
    )
    applio_output_path = _APPLIO_DIR / "assets" / "audios" / f"{in_path.stem}_out.wav"

    try:
        client = _get_applio_client()

        result = client.predict(
            True,
            0,
            0,
            1.0,
            0.33,
            "fcpe",
            str(in_path),
            str(applio_output_path),
            _VOICE_MODEL_NAME,
            _INDEX_FILE_NAME,
            False,
            False,
            1.0,
            False,
            155.0,
            False,
            0.7,
            "WAV",
            "contentvec",
            None,
            False,
            1.0,
            1.0,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
            False,
            0.5,
            0.5,
            0.33,
            0.4,
            1.0,
            0.0,
            0,
            -6,
            0.05,
            0,
            25,
            1.0,
            0.25,
            7,
            0.0,
            0.5,
            8,
            -6,
            0,
            1,
            1.0,
            100,
            0.5,
            0.0,
            0.5,
            0,
            api_name="/enforce_terms",
        )
        logger.debug("Applio result: %s", result)
        conversion_output, export_audio = result

        if not export_audio or not Path(export_audio).exists():
            logger.warning(
                "Applio returned no usable audio (%s). Using raw audio instead.",
                conversion_output,
            )
            return str(in_path)

        shutil.copyfile(export_audio, out_path)
        return str(out_path)

    except Exception as e:
        _applio_down_until = time.time() + 120
        logger.warning(
            "Applio inference failed (%s). Using raw audio instead.", e
        )
        return str(in_path)


def speak_sync(text: str) -> str:
    raw_path = _generate_raw_speech(text, str(_DATA_DIR / "raw_reply.wav"))
    return apply_aria_voice(raw_path)


def speak_stream(text: str, prosody=None, cancelled=lambda: False):
    sentences = _split_sentence(text)
    uid = uuid.uuid4().hex[:8]
    result_queue: queue.Queue = queue.Queue()
    _SENTINEL = object()

    def _produce():
        try:
            for i, sentence in enumerate(sentences):
                try:
                    if cancelled():
                        break
                    raw_path = _generate_raw_speech(sentence, str(_DATA_DIR / f"raw_{uid}_{i}.wav"), _adjust_prosody(prosody, sentence))
                    final_path = apply_aria_voice(raw_path)
                    if final_path != raw_path:
                        try:
                            os.remove(raw_path)
                        except OSError:
                            pass
                    result_queue.put(final_path)
                except Exception as e:
                    print(f"[tts] skipping sentence {i} after failure: {e}")
        finally:
            result_queue.put(_SENTINEL)

    threading.Thread(target=_produce, daemon=True).start()

    while True:
        item = result_queue.get()
        if item is _SENTINEL:
            break
        yield item