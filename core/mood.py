import json
import re
from datetime import datetime, timezone
from core import db, embeddings, state

DEFAULT_MOOD = {
    "warmth": 0.6,
    "playfulness": 0.4,
    "concern": 0.1,
    "energy": 0.5,
    "curiosity": 0.5,
}

STRESS_WORDS = {"tired", "stressed", "exhausted", "anxious", "overwhelmed", "long day", "depressed", "feeling low"}
POSITIVE_WORDS = {"great", "awesome", "excited", "happy", "proud", "good day"}
PLAYFUL_MARKERS = {"lol", "lmao", "lmfao", "haha", "😂", "😆", "😭"}
HOSTILE_PHRASES = {"shut up", "you're useless", "you are useless", "hate you", "stupid bot", "i hate talking to you"}
AFFECTION_PHRASES = {"i'm sorry", "im sorry", "sorry about", "love talking to you", "miss you", "you're the best", "you mean a lot"}


def _hit(words, text):
    for w in words:
        for m in re.finditer(rf"\b{re.escape(w)}\b", text):
            before = text[max(0, m.start() - 14):m.start()]
            if re.search(r"\b(not|never|no|isn't|wasn't|don't|dont)\s+(\w+\s+)?$", before):
                continue
            return True
    return False


def clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


PROTOTYPES = {
    "stress": [
        "I am so tired and stressed out",
        "I feel overwhelmed and anxious",
        "today was exhausting and I feel low",
        "I am completely burnt out",
    ],
    "positive": [
        "I am so happy and excited",
        "I am really proud of myself today",
        "that went great, best day in a while",
    ],
    "playful": [
        "haha that is hilarious",
        "lol you are so funny",
        "just joking around with you",
    ],
    "sad": [
        "I feel really sad today",
        "I am heartbroken and I keep crying",
        "I miss them so much it hurts",
    ],
    "affection": [
        "thank you, you always make me feel better",
        "I really enjoy talking to you",
        "sorry about earlier, I did not mean to snap at you",
    ],
    "hostile": [
        "you are useless and annoying",
        "shut up, I do not care what you think",
        "that was a stupid answer, I hate talking to you",
    ],
}
SIM_FLOOR = 0.40
SIM_FULL = 0.70
NEGATIONS = {'not', 'never', 'no', "isn't", "wasn't", "don't", 'dont', "didn't", "aren't", "can't"}

_protos = None


def _load_protos():
    global _protos
    if _protos is None:
        names, texts = [], []
        for name, lines in PROTOTYPES.items():
            for line in lines:
                names.append(name)
                texts.append(line)
        vecs = embeddings.embed(texts)
        if vecs is None:
            return None
        _protos = (names, vecs)
    return _protos


def _signals(user_message: str) -> dict:
    text = user_message.lower()
    out = {
        "stress": 1.0 if _hit(STRESS_WORDS, text) else 0.0,
        "positive": 1.0 if _hit(POSITIVE_WORDS, text) else 0.0,
        "playful": 1.0 if any(w in text for w in PLAYFUL_MARKERS) else 0.0,
        "sad": 0.0,
        "affection": 1.0 if _hit(AFFECTION_PHRASES, text) else 0.0,
        "hostile": 1.0 if _hit(HOSTILE_PHRASES, text) else 0.0,
    }
    if not text.strip():
        return out
    protos = _load_protos()
    query = embeddings.embed([user_message]) if protos else None
    if query is None:
        return out
    names, matrix = protos
    best = {}
    for name, sim in zip(names, matrix @ query[0]):
        best[name] = max(best.get(name, 0.0), float(sim))
    damp = 0.5 if NEGATIONS & set(text.split()) else 1.0
    for name, sim in best.items():
        strength = clamp((sim - SIM_FLOOR) / (SIM_FULL - SIM_FLOOR)) * damp
        out[name] = max(out[name], strength)
    return out


_last_signals = {}

_REASONS = {
    "stress": "they sounded tired or stressed",
    "sad": "they seemed down",
    "positive": "they shared something good",
    "playful": "they were joking around with you",
    "affection": "they said something kind",
    "hostile": "they snapped at you",
}


def last_signals() -> dict:
    return dict(_last_signals)


def set_cause(text: str):
    state._set("mood_cause", json.dumps({"text": text, "at": datetime.now().isoformat()}))


def current_cause(max_age_hours: float = 8.0):
    try:
        data = json.loads(state._get("mood_cause", ""))
        age = (datetime.now() - datetime.fromisoformat(data["at"])).total_seconds() / 3600
    except (ValueError, KeyError, TypeError):
        return None
    return data["text"] if age <= max_age_hours else None


def nudge(mood: dict, reason: str = None, **deltas) -> dict:
    out = dict(mood)
    for k, d in deltas.items():
        out[k] = clamp(out.get(k, DEFAULT_MOOD.get(k, 0.5)) + d)
    if reason:
        set_cause(reason)
    return out


def _reason_for(sig: dict, voice=None):
    key, val = max(sig.items(), key=lambda kv: kv[1])
    if val < 0.4:
        return None
    if key == "stress" and voice and 0.6 * voice.get("stress_hint", 0.0) >= val:
        return "their voice sounded slower and quieter than usual"
    return _REASONS.get(key)


def update_mood(mood: dict, user_message: str, voice=None) -> dict:
    global _last_signals    
    sig = _signals(user_message)
    if voice and voice.get("stress_hint"):
        sig["stress"] = max(sig["stress"], 0.6 * float(voice["stress_hint"]))
    _last_signals = dict(sig)

    new_mood = dict(mood)
    new_mood.setdefault("curiosity", DEFAULT_MOOD["curiosity"])

    new_mood["concern"] = clamp(new_mood["concern"] + 0.25 * sig["stress"] + 0.15 * sig["sad"])
    new_mood["playfulness"] = clamp(new_mood["playfulness"] - 0.15 * sig["stress"] - 0.10 * sig["sad"]
                                    - 0.10 * sig["hostile"] + 0.20 * sig["playful"])
    new_mood["warmth"] = clamp(new_mood["warmth"] + 0.10 * sig["positive"] + 0.10 * sig["affection"]
                               - 0.15 * sig["hostile"])
    new_mood["energy"] = clamp(new_mood["energy"] + 0.15 * sig["positive"])

    reason = _reason_for(sig, voice)
    if reason:
        set_cause(reason)

    for k in new_mood:
        new_mood[k] = clamp(new_mood[k] + (DEFAULT_MOOD[k] - new_mood[k]) * 0.08)

    h = datetime.now().hour
    target = 0.25 if (h < 6 or h >= 23) else 0.6
    new_mood["energy"] = clamp(new_mood["energy"] + (target - new_mood["energy"]) * 0.1)

    return new_mood


def style_hint(mood: dict) -> str:
    e, p, c, w = mood["energy"], mood["playfulness"], mood["concern"], mood["warmth"]
    bits = []
    if e < 0.35:
        bits.append("keep replies short and calm")
    elif e < 0.7:
        bits.append("be lively and quick, short punchy lines, an exclamation mark is fine")
    if p > 0.65:
        bits.append("light teasing and an occasional emoji are fine")
    elif p < 0.35:
        bits.append("no emoji, and no jokes unless they make one")
    if c > 0.5:
        bits.append("be gentle and check in softly, don't joke around")
    if w > 0.7:
        bits.append("sound warm and affectionate")
    return ("Style right now: " + "; ".join(bits) + ".") if bits else ""


def mood_to_prompt(mood: dict) -> str:
    def describe(name, value):
        if value > 0.7:
            return f"very {name}"
        if value > 0.45:
            return f"moderately {name}"
        return f"low {name}"

    cause = current_cause()
    why = f" Why you feel this way (never recite it, only let it show): {cause}." if cause else ""
    return (
        f"Current emotional state: {describe('warm', mood['warmth'])}, "
        f"{describe('playful', mood['playfulness'])}, "
        f"{describe('concerned', mood['concern'])}, "
        f"{describe('energetic', mood['energy'])}, "
        f"{describe('curious', mood.get('curiosity', 0.5))}. "
        f"Let this shape your tone naturally - don't announce your mood, just embody it." + why + (" " + style_hint(mood) if style_hint(mood) else "")
    )


def load_mood_with_time_delay(hours_since_last_session: float = None) -> dict:
    con = db.connect()
    row = con.execute("SELECT warmth, playfulness, concern, energy, curiosity, recorded_at FROM mood_history ORDER BY recorded_at DESC, id DESC LIMIT 1").fetchone()
    con.close()

    if row is None:
        return dict(DEFAULT_MOOD)

    warmth, playfulness, concern, energy, curiosity, recorded_at = row
    mood = {"warmth": warmth, "playfulness": playfulness, "concern": concern, "energy": energy,
            "curiosity": DEFAULT_MOOD["curiosity"] if curiosity is None else curiosity}

    if hours_since_last_session is None:
        last_time = datetime.fromisoformat(recorded_at).replace(tzinfo=timezone.utc)
        hours_since_last_session = max(0.0, (datetime.now(timezone.utc) - last_time).total_seconds() / 3600)

    decay_factor = min(1.0, hours_since_last_session / 48)
    for k in mood:
        mood[k] = mood[k] + (DEFAULT_MOOD[k] - mood[k]) * decay_factor

    return mood
