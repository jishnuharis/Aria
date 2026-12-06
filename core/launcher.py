import json
import ctypes
import os
import re
import sys
import urllib.parse

from core import state, telegram_bridge

_KEYS = {"play": 0xB3, "pause": 0xB3, "toggle": 0xB3, "stop": 0xB2, "next": 0xB0, "previous": 0xB1,
         "volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD}


def _press(vk):
    u = ctypes.windll.user32
    u.keybd_event(vk, 0, 0, 0)
    u.keybd_event(vk, 0, 2, 0)


def media_control(action: str = "toggle") -> str:
    if sys.platform != "win32":
        return "Media keys only work on Windows."
    a = str(action).lower().strip().replace(" ", "_")
    if a not in _KEYS:
        return "Unknown action. Use: " + ", ".join(_KEYS)
    for _ in range(3 if a.startswith("volume") else 1):
        _press(_KEYS[a])
    return f"Sent {a} to the laptop's media player."


def play_on_laptop(query: str) -> str:
    q = urllib.parse.quote(str(query).strip()[:100])
    try:
        os.startfile(f"spotify:search:{q}")
    except Exception as e:
        return f"Could not open Spotify on the laptop: {e}"
    _count_play(str(query))
    return f"Opened Spotify search for '{query}' on the laptop. It does not auto-play; press play on the result."


def phone_link(query: str) -> str:
    url = "https://open.spotify.com/search/" + urllib.parse.quote(str(query).strip()[:100])
    telegram_bridge.send_link("Tap to open on your phone", "Open in Spotify", url)
    return f"Sent a tap-to-open Spotify link to Telegram for '{query}'."


def draft_message(app: str, text: str, to: str = "") -> str:
    t = urllib.parse.quote(str(text).strip()[:1000])
    if str(app).lower() == "whatsapp":
        num = re.sub(r"\D", "", to or "")
        url = f"https://wa.me/{num}?text={t}" if num else f"https://wa.me/?text={t}"
    else:
        url = f"https://t.me/share/url?url=%20&text={t}"
    telegram_bridge.send_link("Message drafted. Tap to review and send it yourself.", "Open draft", url)
    return "Draft link sent to Telegram. Nothing has been sent; the user must tap it."


def _load(key: str) -> dict:
    try:
        return json.loads(state._get(key, "{}") or "{}")
    except ValueError:
        return {}


def _count_play(query: str):
    plays = _load("music_plays")
    q = query.strip().lower()[:100]
    plays[q] = plays.get(q, 0) + 1
    state._set("music_plays", json.dumps(dict(sorted(plays.items(), key=lambda kv: -kv[1])[:30])))


def music_favorites(action: str = "list", name: str = "", query: str = "") -> str:
    action, name = str(action).lower().strip(), str(name).lower().strip()[:40]
    favs = _load("music_favorites")
    if action == "save":
        if not name or not str(query).strip():
            return "Need a name and what to play."
        favs[name] = str(query).strip()[:100]
        state._set("music_favourites", json.dumps(favs))
        return f"Saved '{name}' as '{favs[name]}'."
    if action == "play":
        q = favs.get(name)
        return play_on_laptop(q) if q else f"No favorite called '{name}'. Saved: {', '.join(favs) or 'none'}."
    if action == "usual":
        plays = _load("music_plays")
        return play_on_laptop(max(plays, key=plays.get)) if plays else "I haven't seen you play anything yet."
    return "Favourites: " + (", ".join(f"{k} = {v}" for k, v in favs.items()) or "none")
