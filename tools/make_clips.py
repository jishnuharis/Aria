import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voice.tts import _generate_raw_speech, apply_aria_voice

CLIPS = {"mm": "Mm.", "hmm": "Hmm...", "laugh": "Haha!", "sigh": "Ugh."}
OUT = Path(__file__).resolve().parent.parent / "voice" / "clips"
OUT.mkdir(exist_ok=True)

for name, text in CLIPS.items():
    raw = OUT / f"raw_{name}.wav"
    _generate_raw_speech(text, str(raw))
    target = OUT / f"{name}.wav"
    result = apply_aria_voice(str(raw), str(target))
    if Path(result) != target:
        shutil.copy(result, target)
    raw.unlink(missing_ok=True)
    print("made", target)
