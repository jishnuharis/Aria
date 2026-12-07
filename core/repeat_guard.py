import json
import re
import time

from core import state


KEY = "told_log"
KEEP_DAYS = 7
MAX_KEYS = 200
_VAGUE = re.compile(r"^\[vague\]\s*")


def _clean(fact: str) -> str:
    return _VAGUE.sub("", fact or "").strip()


def _load() -> dict:
    try:
        data = json.loads(state._get(KEY, "{}"))
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(data: dict):
    cutoff = time.time() - KEEP_DAYS * 86400
    data = {k: [t for t in v if t >= cutoff] for k, v in data.items() if isinstance(v, list)}
    data = {k: v for k, v in data.items() if v}
    if len(data) > MAX_KEYS:
        data = dict(sorted(data.items(), key=lambda kv: max(kv[1]), reverse=True)[:MAX_KEYS])
    state._set(KEY, json.dumps(data))


def _cooling(stamps: list) -> bool:
    return bool(stamps) and time.time() < max(stamps) + min(len(stamps), 7) * 86400


def note(reply: str, facts: list):
    if not (reply or "").strip() or not facts:
        return
    from core import engagement
    data, now, changed = _load(), time.time(), False
    for f in facts:
        f = _clean(f)
        if f and engagement._mentions(reply, f):
            data.setdefault(f, []).append(now)
            changed = True
    if changed:
        _save(data)


def told_recently(fact: str) -> bool:
    return _cooling(_load().get(_clean(fact), []))


def filter_facts(facts: list, user_text: str) -> list:
    from core import memory
    words = memory._tokens(user_text or "")
    data, out = _load(), []
    for f in facts:
        c = _clean(f)
        if _cooling(data.get(c, [])) and not (words & memory._tokens(c, skip_first=True)):
            continue
        out.append(f)
    return out


def block() -> str:
    lines = [f for f, stamps in _load().items() if _cooling(stamps)][:6]
    if not lines:
        return ""
    return ("You already brought these up with them recently. Don't mention them again unless they do; if something "
            "really changed, say it's an update instead of repeating yourself:\n" + "\n".join(f"- {x}" for x in lines))
