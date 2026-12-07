import threading
import time
import io

import requests

from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID

API = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"
FILE_API = f"https://api.telegram.org/file/bot{TELEGRAM_BOT_TOKEN}"
MAX_MEDIA_BYTES = 8_000_000
MAX_VOICE_SECONDS = 180
_started = False
_ui_listener = None


def _download(file_id: str) -> bytes:
    info = requests.get(f"{API}/getFile", params={"file_id": file_id}, timeout=15).json()
    if not info.get("ok"):
        raise RuntimeError("telegram would not give me that file")
    meta = info["result"]
    if meta.get("file_size", 0) > MAX_MEDIA_BYTES:
        raise RuntimeError("file is too big")
    r = requests.get(f"{FILE_API}/{meta['file_path']}", timeout=60)
    r.raise_for_status()
    return r.content


def _transcribe_voice(data: bytes) -> str:
    from faster_whisper.audio import decode_audio
    from voice import stt
    audio = decode_audio(io.BytesIO(data), sampling_rate=stt.SAMPLE_RATE)
    return stt.transcribe(audio)


def _media_to_text(msg: dict) -> str:
    caption = (msg.get("caption") or "").strip()
    voice = msg.get("voice") or msg.get("audio")
    if voice:
        if voice.get("duration", 0) > MAX_VOICE_SECONDS:
            raise RuntimeError("voice note is too long")
        return _transcribe_voice(_download(voice["file_id"]))
    photos = msg.get("photo")
    if photos:
        from core import inference
        if not inference._allowed("gemini"):
            raise RuntimeError("route mode is local-only and photos need the cloud model")
        data = _download(photos[-1]["file_id"])
        desc = inference.call_gemini_vision(
            data, "image/jpeg", "Describe this image in detail. Transcribe any visible text.")
        return (caption + " " if caption else "") + f"[they sent a photo showing: {desc}]"
    return ""


def _answer_media(msg: dict):
    _typing_once()
    try:
        text = _media_to_text(msg)
    except Exception as e:
        print(f"[telegram] media failed: {str(e).replace(TELEGRAM_BOT_TOKEN, '***')}")
        send("i couldn't open that one, sorry. can you try again or type it?")
        return
    if text:
        _answer(text, _reply_context(msg), msg.get("message_id"))
    else:
        send("i couldn't make that out. can you say it again?")


def set_ui_listener(fn):
    global _ui_listener
    _ui_listener = fn


def _ui(role, text, mood=None, trace_id=None):
    if _ui_listener:
        try:
            _ui_listener(role, text, mood, trace_id)
        except Exception as e:
            print(f"[telegram] ui mirror failed: {e}")


def _reply_context(msg):
    r = msg.get("reply_to_message")
    if not r:
        return None
    text = (msg.get("quote") or {}).get("text") or r.get("text") or r.get("caption") or ""
    if not text:
        return None
    return bool((r.get("from") or {}).get("is_bot")), text


def enabled() -> bool:
    return bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID)


def send(text: str):
    if not enabled() or not text:
        return
    try:
        requests.post(f"{API}/sendMessage", json={"chat_id": TELEGRAM_CHAT_ID, "text": text[:4096]}, timeout=10)
    except requests.RequestException as e:
        print(f"[telegram] send failed: {str(e).replace(TELEGRAM_BOT_TOKEN, '***')}")


def react(message_id, emoji: str):
    if not enabled() or not message_id or not emoji:
        return
    try:
        requests.post(f"{API}/setMessageReaction", timeout=10, json={
            "chat_id": TELEGRAM_CHAT_ID, "message_id": message_id,
            "reaction": [{"type": "emoji", "emoji": emoji}]})
    except requests.RequestException as e:
        print(f"[telegram] reaction failed: {str(e).replace(TELEGRAM_BOT_TOKEN, '***')}")


def send_button(text: str, buttons: list, stacked: bool = True):
    if not enabled() or not text:
        return
    cells = [{"text": label, "callback_data": data} for label, data in buttons]
    keyboard = [[c] for c in cells] if stacked else [cells]
    try:
        requests.post(f"{API}/sendMessage", timeout=10, json={
            "chat_id": TELEGRAM_CHAT_ID, "text": text[:4096],
            "reply_markup": {"inline_keyboard": keyboard},
        })
    except requests.RequestException as e:
        print(f"[telegram] send_buttons failed: {str(e).replace(TELEGRAM_BOT_TOKEN, '***')}")


def send_link(text: str, label: str, url: str):
    if not enabled() or not text:
        return
    try:
        requests.post(f"{API}/sendMessage", timeout=10, json={
            "chat_id": TELEGRAM_CHAT_ID, "text": text[:4096],
            "reply_markup": {"inline_keyboard": [[{"text": label, "url": url}]]}})
    except requests.RequestException as e:
        print(f"[telegram] send_link failed: {str(e).replace(TELEGRAM_BOT_TOKEN, '***')}")


def _answer_callback(callback_id: str, text: str = ""):
    try:
        requests.post(f"{API}/answerCallbackQuery", json={"callback_query_id": callback_id, "text": text[:180]}, timeout=10)
    except requests.RequestException:
        pass


def _replace_message(message: dict, text: str):
    try:
        requests.post(f"{API}/editMessageText", timeout=10, json={
            "chat_id": TELEGRAM_CHAT_ID, "message_id": message["message_id"], "text": text[:4096]
        })
    except requests.RequestException as e:
        print(f"[telegram] edit failed: {str(e).replace(TELEGRAM_BOT_TOKEN, '***')}")


def _clear_buttons(message: dict):
    try:
        requests.post(f"{API}/editMessageReplyMarkup", timeout=10, json={
            "chat_id": TELEGRAM_CHAT_ID, "message_id": message["message_id"], "reply_markup": {"inline_keyboard": []}})
    except requests.RequestException:
        pass


_MAIL_PROMPTS = {
    "msum": "Please read the email with message_id {mid} and summarize it in two or three sentences.",
    "mrep": "Please read the email with message_id {mid} and draft a short reply for me to approve using email_reply.",
    "mrem": "Remind me in one hour to look at the email with message_id {mid}.",
}


def _quick_action(kind: str, raw: str, cb: dict):
    from core import mailwatch, state
    if kind == "ack":
        _answer_callback(cb["id"], "\U0001F44D")
        _clear_buttons(cb["message"])
    elif kind == "snz":
        try:
            state.set_quiet(-1 if raw == "morning" else int(raw or 60))
        except ValueError:
            state.set_quiet(60)
        _answer_callback(cb["id"], "okay, quiet for a while")
        _clear_buttons(cb["message"])
    elif kind == "mdis":
        mailwatch.dismiss_id(raw)
        _answer_callback(cb["id"], "dismissed")
        _clear_buttons(cb["message"])
    else:
        _answer_callback(cb["id"], "on it")
        _clear_buttons(cb["message"])
        threading.Thread(target=_answer, args=(_MAIL_PROMPTS[kind].format(mid=raw), None), daemon=True).start()


def _handle_callback(cb: dict):
    from core import guard
    kind, _, raw = (cb.get("data") or "").partition(":")
    if kind in ("msum", "mrep", "mrem", "mdis", "ack", "snz"):
        _quick_action(kind, raw, cb)
        return
    if kind not in ("ok", "no") or not raw.isdigit():
        _answer_callback(cb["id"])
        return
    try:
        status, text = guard.decide(int(raw), kind == "ok")
    except Exception as e:
        print(f"[telegram] approval failed: {e}")
        _answer_callback(cb["id"], "something went wrong")
        return
    _answer_callback(cb["id"], status)
    _replace_message(cb["message"], text)


COMMANDS = {"/stop", "/resume", "/jobs", "/log", "/help", "/testapproval", "/morning", "/wake", "/google", "/agenda", "/mail", "/inbox"}


def _command_name(text: str) -> str:
    parts = text.split()
    return parts[0].lower().split("@")[0] if parts else ""


def _run_command(text: str):
    from core import gcal, gmail, guard, jobs, mailwatch, toolbox, wake
    cmd = _command_name(text)
    if cmd == "/stop":
        guard.set_paused(True)
        jobs.stop_running()
        n = guard.deny_all_pending()
        send("Stopped. I'll only do read-only things until you send /resume."
             + (f" ({n} waiting approval{'s' if n != 1 else ''} denied.)" if n else ""))
    elif cmd == "/resume":
        guard.set_paused(False)
        send("Okay, I'm back to normal.")
    elif cmd == "/jobs":
        send(jobs.list_text())
    elif cmd == "/log":
        send(guard.recent_actions_text())
    elif cmd == "/testapproval":
        guard.run("echo_test", {"text": "hello"}, toolbox._execute)
        send("Approval request sent. Tap Approve or Deny on the message above.")
    elif cmd == "/morning":
        arg = (text.split() + [""])[1].lower()
        if arg == "off":
            wake.set_morning_enabled(False)
            send("Okay, no more morning check-ins. /morning on brings them back.")
        elif arg == "on":
            wake.set_morning_enabled(True)
            send("Morning check-ins are on.")
        elif arg == "now":
            jobs.create(wake.MORNING_GOAL, in_minutes=0, kind="morning")
            send("On it, give me a minute.")
        else:
            send(f"Morning check-in is {'on' if wake.morning_enabled() else 'off'}. Use /morning on, off or now.")
    elif cmd == "/mail":
        arg = (text.split() + [""])[1].lower()
        if arg in ("on", "off"):
            mailwatch.set_enabled(arg == "on")
        send(mailwatch.status_text())
    elif cmd == "/inbox":
        arg = (text.split() + [""])[1].lower()
        send(gmail.inbox(8, account=arg or "all"))
    elif cmd == "/wake":
        send(wake.status_text())
    elif cmd == "/google":
        send(gcal.status_text())
    elif cmd == "/agenda":
        arg = (text.split() + ["1"])[1]
        send(gcal.agenda(int(arg) if arg.isdigit() else 1))
    else:
        send("/help  this list\n/stop  pause everything and cancel the running job\n/resume  carry on\n"
             "/jobs  recent background jobs\n/log  what I did lately\n"
             "/morning on|off|now  morning check-in\n/wake  what I know about when you wake up\n"
             "/google  calendar connection status\n/agenda [days]  your calendar\n"
             "/mail on|off  inbox watching\n/inbox [personal|college|aria]  unread mail")


def _typing_once():
    if not enabled():
        return
    try:
        requests.post(f"{API}/sendChatAction",
                      json={"chat_id": TELEGRAM_CHAT_ID, "action": "typing"}, timeout=5)
    except requests.RequestException:
        pass


def _typing_loop(stop: threading.Event):
    while not stop.is_set():
        _typing_once()
        stop.wait(4)


def _answer(text: str, reply_to=None, message_id=None):
    from core import agent
    _ui("user", text)
    stop = threading.Event()
    threading.Thread(target=_typing_loop, args=(stop,), daemon=True).start()

    def on_message(part, mood, trace_id=None):
        stop.set()
        send(part)
        _ui("assistant", part, mood, trace_id)

    def on_react(emoji, mood, trace_id=None):
        stop.set()
        if message_id:
            react(message_id, emoji)
        else:
            send(emoji)

    try:
        agent.run_turn(text, on_message, on_typing=_typing_once, speak=False, channel="telegram", reply_to=reply_to, on_react=on_react)
    except Exception as e:
        print(f"[telegram] turn failed: {e}")
        send("hmm, something broke on my side. try again?")
    finally:
        stop.set()


def _poll():
    offset = None
    while True:
        try:
            r = requests.get(f"{API}/getUpdates", params={"timeout": 30, "offset": offset}, timeout=40)
            data = r.json()
            if not data.get("ok"):
                print(f"[telegram] getUpdates refused: {str(data)[:256]}")
                time.sleep(15)
                continue
            for update in data.get("result", []):
                offset = update["update_id"] + 1
                cb = update.get("callback_query")
                if cb:
                    if str(((cb.get("message") or {}).get("chat") or {}).get("id")) == str(TELEGRAM_CHAT_ID):
                        threading.Thread(target=_handle_callback, args=(cb,), daemon=True).start()
                    continue
                msg = update.get("message") or {}
                if str(msg.get("chat", {}).get("id")) != str(TELEGRAM_CHAT_ID):
                    continue
                text = (msg.get("text") or "").strip()
                if text and _command_name(text) in COMMANDS:
                    threading.Thread(target=_run_command, args=(text,), daemon=True).start()
                elif text:
                    threading.Thread(target=_answer, args=(text, _reply_context(msg), msg.get("message_id")), daemon=True).start()
                elif msg.get("voice") or msg.get("audio") or msg.get("photo"):
                    threading.Thread(target=_answer_media, args=(msg,), daemon=True).start()
        except Exception as e:
            print(f"[telegram] polling error: {str(e).replace(TELEGRAM_BOT_TOKEN, '***')}")
            time.sleep(5)


def start():
    global _started
    if _started or not enabled():
        return
    _started = True
    threading.Thread(target=_poll, daemon=True).start()
    print("[telegram] bridge started")
 