import threading
import json
import pathlib
import webview
import requests
import time

from ui import worker
from voice import playback
from core import memory_admin, inference, mood, state
from config import GROQ_MODEL, GROQ_KEYS, GEMINI_MODEL, GEMINI_KEYS, LOCAL_MODEL

_ollama_cache = {"at": 0.0, "status": "offline"}

_DEFAULT_PREFS = {
    "voice_review": False, "always_on_top": False, "notify": True,
    "reduce_motion": False, "perf_mode": "auto", "accent": "cyan",
    "caption_size": 14, "word_reveal": False, "ui_sounds": False, "global_ptt": False,
}


def _coerce_pref(default, value):
    if isinstance(default, bool):
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)
    if isinstance(default, int):
        return int(float(value))
    return type(default)(value)


def _load_prefs() -> dict:
    try:
        saved = json.loads(state._get("ui_prefs", "{}"))
    except ValueError:
        saved = {}
    return {**_DEFAULT_PREFS, **{k: v for k, v in saved.items() if k in _DEFAULT_PREFS}}


def _load_geometry() -> dict:
    try:
        g = json.loads(state._get("window_geom", "{}"))
        out = {"w": max(420, int(g["w"])), "h": max(640, int(g["h"]))}
    except (ValueError, KeyError, TypeError):
        return {}

    try:
        x, y = int(g["x"]), int(g["y"])
        try:
            screens = list(webview.screens)
        except Exception:
            screens = []
        if screens:
            on_screen = any(s.x <= x < s.x + s.width and s.y <= y < s.y + s.height for s in screens)
        else:
            on_screen = 0 <= x <= 4000 and 0 <= y <= 3000
        if on_screen:
            out.update(x=x, y=y)
    except (ValueError, KeyError, TypeError):
        pass
    return out


def _ollama_status() -> str:
    if time.time() - _ollama_cache["at"] < 15:
        return _ollama_cache["status"]
    try:
        requests.get("http://localhost:11434/api/tags", timeout=2)
        status = "online"
    except Exception:
        status = "offline"
    _ollama_cache.update(at=time.time(), status=status)
    return status


class Api:
    def __init__(self):
        self.MIN_W = 420
        self.MIN_H = 640

        self._window = None
        self._maximized = False
        self._fullscreen = False
        self._prev_geometry = None
        self._handsfree = None
        self._floating = False
        self._float_prev = None
        self._last_stream = (0.0, "")

    def _js(self, code: str):
        try:
            if self._window is not None:
                self._window.evaluate_js(code)
        except Exception as e:
            print(f"[ui] evaluate_js skipped: {e}")
    
    def send_message(self, text: str):
        from core import voice_output
        voice_output.clear()
        worker.handle_message(text, self._on_reply, self._on_typing, on_stream=self._on_stream)
        return {"status": "received"}

    def _on_stream(self, preview: str):
        now = time.monotonic()
        last_t, last_text = self._last_stream
        if preview == last_text or now - last_t < 0.08:
            return
        self._last_stream = (now, preview)
        self._js(f"window.receiveStream && window.receiveStream({json.dumps(preview)})")

    def stop_speaking(self):
        from core import voice_output
        voice_output.stop()
        return {"ok": True}

    def get_inflight(self):
        return inference.inflight()

    def get_inner_state(self):
        from core import relationship
        return {"relationship": relationship.get(), "mood_cause": mood.current_cause(),
                "days_known": relationship.days_known()}

    def start_listening(self):
        if self._handsfree:
            self._handsfree.pause()
        from core import voice_output
        voice_output.clear()
        import sounddevice as sd
        from voice import stt
        sd.stop()
        stt.recorder.start()
        return {"status": "listening"}

    def stop_listening(self):
        from voice import stt
        audio = stt.recorder.stop()
        threading.Thread(target=self._transcribe_and_send, args=(audio, ), daemon=True).start()
        return {"status": "processing"}

    def set_handsfree(self, on):
        from voice import handsfree
        if self._handsfree is None:
            self._handsfree = handsfree.HandsFree(
                self._on_handsfree_text,
                lambda state_on: self._js(f"setHandsfree({json.dumps(bool(state_on))})"),
                on_level=self._on_mic_level
            )
        if on:
            self._handsfree.start()
        else:
            self._handsfree.stop()
        return {"ok": True, "on": bool(on)}

    def set_floating(self, on):
        w = self._window
        try:
            if on and not self._floating:
                self._float_prev = (w.x, w.y, w.width, w.height)
                self._floating = True
                w.resize(300, 300)
                try:
                    w.on_top = True
                except Exception as e:
                    print(f"[window] on_top failed: {e}")
            elif not on and self._floating:
                x, y, ww, wh = self._float_prev
                self._floating = (False)
                w.resize(ww, wh)
                w.move(x, y)
                w.on_top = _load_prefs()["always_on_top"]
        except Exception as e:
            print(f"[window] floating toggle failed: {e}")
        return {"ok": True, "on": self._floating}

    def _on_handsfree_text(self, text: str):
        self._js(f"receiveHandsfree({json.dumps(text)})")

    def _transcribe_and_send(self, audio):
        from voice import stt
        try:
            text = stt.transcribe(audio)
        except Exception as e:
            print(f"[stt] transcription failed: {e}")
            text = ""
        try:
            self._js(f"receiveTranscript({json.dumps(text)})")
        finally:
            if self._handsfree:
                self._handsfree.resume()

    def _on_autonomous_speak(self, reply: str, new_mood: dict, trace_id=None):
        js = f"receiveUnprompted({json.dumps(reply)}, {json.dumps(new_mood)}, {json.dumps(trace_id)})"
        self._js(js)

    def _on_typing(self):
        self._js("receiveTyping()")

    def _on_speaking(self, speaking: bool):
        self._js(f"setSpeaking({json.dumps(bool(speaking))})")

    def _on_voice_level(self, v):
        try:
            self._window.evaluate_js(f"window.setVoiceLevel && window.setVoiceLevel({v:.2f})")
        except Exception:
            pass

    def _on_clip(self, name: str):
        try:
            self._window.evaluate_js(f"window.orbGesture && window.orbGesture({json.dumps(name)})")
        except Exception:
            pass

    def _on_mic_level(self, v):
        try:
            self._window.evaluate_js(f"window.setMicLevel && window.setMicLevel({v:.2f})")
        except Exception:
            pass
    
    def _on_reply(self, reply: str, new_mood: dict, trace_id=None):
        is_sleeping = state.is_sleeping()
        if reply is None:
            js = f"receiveNoReply({json.dumps(new_mood)}, {json.dumps(is_sleeping)})"
        else:
            js = f"receiveReply({json.dumps(reply)}, {json.dumps(new_mood)}, {json.dumps(is_sleeping)}, {json.dumps(trace_id)})"
        self._js(js)

    def _on_telegram_message(self, role, text, mood, trace_id):
        self._js(
            f"receiveTelegram({json.dumps(role)}, {json.dumps(text)}, {json.dumps(mood)}, {json.dumps(state.is_sleeping())}, {json.dumps(trace_id)})"
        )

    def set_unread(self, n):
        n = max(0, int(n or 0))
        title = f"({n}) Aria" if n else "Aria"
        try:
            self._window.set_title(title)
        except Exception as e:
            print(f"[window] set_title failed: {e}")
        self._flash_taskbar(title, n > 0)
        return {"ok": True}

    def _flash_taskbar(self, title, on):
        import os
        if os.name != "nt":
            return
        try:
            import ctypes
            hwnd = None
            try:
                hwnd = int(self._window.native.Handle.ToInt64())
            except Exception:
                hwnd = ctypes.windll.user32.FindWindowW(None, title) or None
            if not hwnd:
                return

            class FLASHWINFO(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("hwnd", ctypes.c_void_p), ("dwFlags", ctypes.c_uint),
                            ("uCount", ctypes.c_uint), ("dwTimeout", ctypes.c_uint)]

            FLASHW_STOP, FLASHW_TRAY, FLASHW_TIMERNOFG = 0, 2, 12
            info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd,
                              (FLASHW_TRAY | FLASHW_TIMERNOFG) if on else FLASHW_STOP, 0, 0)
            ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))
        except Exception as e:
            print(f"[window] taskbar flash failed: {e}")

    def minimize_window(self):
        self._window.minimize()

    def _current_screen(self):
        screens = list(webview.screens)
        w = self._window
        cx, cy = w.x + w.width // 2, w.y + w.height // 2
        for s in screens:
            if s.x <= cx < s.x + s.width and s.y <= cy < s.y + s.height:
                return s
        return screens[0]

    def _work_area_for(self, screen):
        import os
        full = (screen.x, screen.y, screen.width, screen.height)
        if os.name != "nt":
            return full
        try:
            import ctypes
            from ctypes import wintypes

            class MONITORINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                            ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

            user32 = ctypes.windll.user32
            user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
            user32.MonitorFromWindow.restype = wintypes.HANDLE
            user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
            hwnd = int(self._window.native.Handle.ToInt64())
            mon = user32.MonitorFromWindow(hwnd, 2)
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if not user32.GetMonitorInfoW(mon, ctypes.byref(info)):
                return full
            k = (info.rcMonitor.right - info.rcMonitor.left) / float(screen.width or 1)
            left = (info.rcWork.left - info.rcMonitor.left) / k
            top = (info.rcWork.top - info.rcMonitor.top) / k
            right = (info.rcMonitor.right - info.rcWork.right) / k
            bottom = (info.rcMonitor.bottom - info.rcWork.bottom) / k
            return (int(screen.x + left), int(screen.y + top),
                    int(screen.width - left - right), int(screen.height - top - bottom))
        except Exception as e:
            print(f"[window] work area lookup failed: {e}")
            return full

    def _push_window_mode(self):
        mode = "fullscreen" if self._fullscreen else "maximized" if self._maximized else "normal"
        self._js(f"window.setWindowMode && window.setWindowMode({json.dumps(mode)})")

    def toggle_maximize(self):
        if self._floating:
            return
        if self._fullscreen:
            self.toggle_fullscreen()
            return
        if not self._maximized:
            screen = self._current_screen()
            self._prev_geometry = (self._window.x, self._window.y, self._window.width, self._window.height)
            x, y, w, h = self._work_area_for(screen)
            self._window.move(x, y)
            self._window.resize(w, h)
            self._maximized = True
        else:
            x, y, w, h = self._prev_geometry
            self._window.resize(w, h)
            self._window.move(x, y)
            self._maximized = False
        self._push_window_mode()

    def toggle_fullscreen(self):
        if self._floating:
            return
        if not self._fullscreen:
            if not self._maximized:
                self._prev_geometry = (self._window.x, self._window.y, self._window.width, self._window.height)
            self._window.toggle_fullscreen()
            self._fullscreen = True
        else:
            self._window.toggle_fullscreen()
            self._fullscreen = False
        self._push_window_mode()

    def save_geometry(self):
        if self._window is None:
            return
        try:
            if self._floating and self._float_prev:
                x, y, w, h = self._float_prev
            elif (self._maximized or self._fullscreen) and self._prev_geometry:
                x, y, w, h = self._prev_geometry
            else:
                x, y, w, h = self._window.x, self._window.y, self._window.width, self._window.height
            if w < self.MIN_W or h < self.MIN_H or x <= -10000 or y <= -10000:
                return
            state._set("window_geom", json.dumps({"x": x, "y": y, "w": w, "h": h}))
        except Exception as e:
            print(f"[window] could not save geometry: {e}")

    def close_window(self):
        self.save_geometry()
        self._window.destroy()

    def get_prefs(self):
        return _load_prefs()

    def set_pref(self, key, value):
        if key not in _DEFAULT_PREFS:
            return {"ok": False, "error": f"unknown preference: {key}"}
        prefs = _load_prefs()
        try:
            prefs[key] = _coerce_pref(_DEFAULT_PREFS[key], value)
        except (TypeError, ValueError):
            return {"ok": False, "error": f"bad value for {key}: {value!r}"}
        state._set("ui_prefs", json.dumps(prefs))
        if key == "always_on_top" and self._window is not None:
            self._window.on_top = prefs[key]
        return {"ok": True, "prefs": prefs}

    def resize_by(self, direction: str, dx: int, dy: int):
        x, y, w, h = self._window.x, self._window.y, self._window.width, self._window.height

        if 'e' in direction:
            w = max(self.MIN_W, w + dx)
        if 's' in direction:
            h = max(self.MIN_H, h + dy)
        if 'w' in direction:
            new_w = max(self.MIN_W, w - dx)
            x += (w - new_w)
            w = new_w
        if 'n' in direction:
            new_h = max(self.MIN_H, h - dy)
            y += (h - new_h)
            h = new_h

        self._window.resize(w, h)
        if 'w' in direction or 'n' in direction:
            self._window.move(x, y)

    def get_history(self):
        from core import memory
        return memory.load_recent_history(limit=200)

    def get_older_history(self, before_id):
        from core import memory
        return memory.load_older_history(before_id, limit=200)

    def get_traces(self, limit=30, focus_id=None):
        from core import trace
        return trace.recent(limit, focus_id)

    def flag_reply(self, trace_id):
        from core import trace
        return trace.toggle_flag(trace_id)

    def set_route_mode(self, mode):
        try:
            return {"ok": True, "mode": inference.set_route_mode(mode)}
        except ValueError as e:
            return {"ok": False, "error": str(e)}

    def set_quiet(self, minutes):
        until = state.set_quiet(int(minutes))
        return {"ok": True, "until": until.strftime("%Y-%m-%d %H:%M") if until else None}

    def set_proactive_cap(self, n):
        from core import proactive
        return {"ok": True, "cap": proactive.set_cap(n)}

    def get_proactive(self):
        from core import proactive, autonomous_loop
        out = proactive.stats()
        try:
            out["explain"] = autonomous_loop.explain_next()
        except Exception as e:
            out["explain"] = {"text": f"(could not explain: {e})", "vetoed": False}
        return out

    def proactive_veto(self, on=True):
        from core import autonomous_loop
        return {"ok": True, "vetoed": autonomous_loop.set_veto(bool(on))}

    def get_trends(self):
        from core import relationship
        return {"mood": memory_admin.list_mood(60)[::-1], "relationship": relationship.history()}

    def get_planner(self):
        from core import planner
        return {"reminders": planner.pending_reminders(), "tasks": planner.open_tasks()}

    def cancel_reminder(self, reminder_id):
        from core import planner
        return {"ok": planner.cancel_reminder(reminder_id)}

    def get_assistant(self):
        from core import assistant_view
        return assistant_view.snapshot()

    def get_agenda(self):
        from core import assistant_view
        return assistant_view.agenda()

    def assistant_decide(self, approval_id, approve):
        from core import assistant_view
        return assistant_view.decide(approval_id, approve)

    def assistant_cancel_job(self, job_id):
        from core import assistant_view
        return assistant_view.cancel_job(job_id)

    def assistant_set_paused(self, on):
        from core import assistant_view
        return assistant_view.set_paused(on)

    def assistant_set_mail(self, on):
        from core import assistant_view
        return assistant_view.set_mail_watch(on)

    def assistant_set_morning(self, on):
        from core import assistant_view
        return assistant_view.set_morning(on)

    def get_debug_status(self):
        ollama_status = _ollama_status()
        qu = state.quiet_until()

        return {
            "mood": mood.load_mood_with_time_delay(),
            "inner": self.get_inner_state(),
            "ollama_status": ollama_status,
            "is_sleeping": state.is_sleeping(),
            "llm_last": inference.last_used("chat"),
            "llm_last_bg": inference.last_used("background"),
            "llm_providers": [
                {"name": "groq", "model": GROQ_MODEL, "ready": bool(GROQ_KEYS)},
                {"name": "gemini", "model": GEMINI_MODEL, "ready": bool(GEMINI_KEYS)},
                {"name": "ollama", "model": LOCAL_MODEL, "ready": ollama_status == "online"},
            ],
            "cooldowns": inference.provider_status(),
            "route_mode": inference.route_mode(),
            "quiet_until": (state.quiet_until().strftime("%Y-%m-%d %H:%M") if qu else None),
            "quiet_window": list(state.quiet_window()),
            "prefs": _load_prefs(),
            
        }

    def list_pending_skills(self):
        from tools import review_skills
        con = review_skills.get_con()
        rows = con.execute(
            "SELECT id, name, description, need, created_at FROM skill_proposals "
            "WHERE status = 'pending' ORDER BY id DESC"
        ).fetchall()
        con.close()
        return [dict(r) for r in rows]

    def get_skill_code(self, proposal_id):
        from tools import review_skills
        from pathlib import Path
        con = review_skills.get_con()
        row = con.execute("SELECT * FROM skill_proposals WHERE id = ?", (proposal_id,)).fetchone()
        con.close()
        if not row:
            return {"error": "not found"}
        return {"name": row["name"], "code": Path(row["code_path"]).read_text(encoding="utf-8")}

    def approve_skill(self, proposal_id):
        from tools import review_skills
        ok = review_skills.approve(proposal_id)
        return {"status": "approved" if ok else "refused"}

    def reject_skill(self, proposal_id):
        from tools import review_skills
        review_skills.reject(proposal_id)
        return {"status": "rejected"}

    def mem_list_facts(self, subject=None, category=None, q=None, sort="importance", desc=True, limit=100, offset=0, expiring_days=None):
        return memory_admin.list_facts(subject, category, q, sort, desc, limit, offset, expiring_days)

    def mem_find_duplicates(self):
        return memory_admin.find_duplicates()

    def mem_merge_facts(self, keep_id, drop_ids):
        return memory_admin.merge_facts(keep_id, drop_ids)

    def mem_review_queue(self, hours=48):
        return memory_admin.review_queue(hours)

    def mem_review_keep(self, ids):
        return memory_admin.review_keep(ids)

    def mem_pin_fact(self, fact_id, pinned=True):
        return memory_admin.pin_fact(fact_id, pinned)

    def mem_explain_recall(self, query=""):
        return memory_admin.explain_recall(query)

    def mem_facts_summary(self):
        return memory_admin.facts_summary()

    def mem_fact_source(self, fact_id):
        return memory_admin.fact_source(fact_id)

    def mem_update_fact(self, fact_id, text=None, category=None, importance=None):
        return memory_admin.update_fact(fact_id, text, category, importance)

    def mem_add_fact(self, text, category="general", importance=None):
        return memory_admin.add_fact(text, category, importance)

    def mem_delete_facts(self, ids):
        return memory_admin.delete_facts(ids)

    def mem_clear_facts(self, subject=None, category=None, q=None):
        return memory_admin.clear_facts(subject, category, q)

    def mem_list_messages(self, limit=50, before_id=None, q=None):
        return memory_admin.list_messages(limit, before_id, q)

    def mem_update_message(self, msg_id, content):
        return memory_admin.update_message(msg_id, content)

    def mem_delete_messages(self, ids):
        return memory_admin.delete_messages(ids)

    def mem_delete_messages_from(self, msg_id):
        return memory_admin.delete_messages_from(msg_id)

    def mem_clear_messages(self):
        return memory_admin.clear_messages()

    def mem_list_mood(self, limit=30):
        return memory_admin.list_mood(limit)

    def mem_set_mood(self, warmth, playfulness, concern, energy, curiosity=0.5):
        return memory_admin.set_mood(warmth, playfulness, concern, energy, curiosity)

    def mem_clear_mood(self):
        return memory_admin.clear_mood()

    def mem_list_state(self):
        return memory_admin.list_state()

    def mem_set_state(self,key, value):
        return memory_admin.set_state(key, value)

    def mem_delete_state(self, key):
        return memory_admin.delete_state(key)

    def mem_counts(self):
        return memory_admin.counts()

    def mem_backup(self):
        return {"ok": True, "path": memory_admin.backup_db()}

    def mem_export(self):
        path = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename="aria_memory.json")
        if not path:
            return {"ok": False, "error": "cancelled"}
        path = path if isinstance(path, str) else path[0]
        pathlib.Path(path).write_text(json.dumps(memory_admin.export_all(), indent=2, ensure_ascii=False), encoding="utf-8")
        return {"ok": True, "path": path}

    def skills_list_all(self):
        from core.skills import registry
        return registry.list_all()

    def skills_selftest(self, stem):
        from core.skills import registry
        try:
            return registry.selftest(stem)
        except (ValueError, OSError) as e:
            return {"ok": False, "error": str(e)}

    def skills_set_enabled(self, stem, enabled):
        from core.skills import registry
        try:
            registry.set_enabled(stem, bool(enabled))
            return {"ok": True}
        except (ValueError, OSError) as e:
            return {"ok": False, "error": str(e)}

    def skills_delete(self, stem):
        from core.skills import registry
        try:
            registry.delete_skill(stem)
            return {"ok": True}
        except (ValueError, OSError) as e:
            return {"ok": False, "error": str(e)}

    def attach_file(self):
        import shutil
        from config import FILES_DIR
        picked = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False)
        if not picked:
            return {"ok": False, "error": "cancelled"}
        src = pathlib.Path(picked if isinstance(picked, str) else picked[0])
        dest_dir = pathlib.Path(FILES_DIR)
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest, n = dest_dir / src.name, 1
        while dest.exists():
            dest = dest_dir / f"{src.stem}_{n}{src.suffix}"
            n += 1
        shutil.copy2(src, dest)
        return {"ok": True, "name": dest.name}

    def open_url(self, url):
        import webbrowser
        if str(url).startswith(("http://", "https://")):
            webbrowser.open(url)
        return {"ok": True}

    def notify(self, text):
        def _show():
            try:
                from winotify import Notification
                Notification(app_id="Aria", title="Aria", msg=str(text)[:220], duration="short").show()
            except Exception as e:
                print(f"[notify] failed: {e}")
        threading.Thread(target=_show, daemon=True).start()
        return {"ok": True}

    def set_quiet_window(self, start, end):
        s, e = state.set_quiet_window(start, end)
        return {"ok": True, "window": [s, e]}

    def save_dropped_file(self, name, b64):
        import base64
        from config import FILES_DIR
        safe = pathlib.Path(str(name)).name
        if not safe:
            return {"ok": False, "error": "That file has no usable name."}
        try:
            data = base64.b64decode(b64)
        except Exception:
            return {"ok": False, "error": "Could not read that file."}
        if len(data) > 8_000_000:
            return {"ok": False, "error": "That file is over 8MB."}
        dest_dir = pathlib.Path(FILES_DIR)
        dest_dir.mkdir(parents=True, exist_ok=True)
        stem, suffix = pathlib.Path(safe).stem, pathlib.Path(safe).suffix
        dest, n = dest_dir / safe, 1
        while dest.exists():
            dest = dest_dir / f"{stem}_{n}{suffix}"
            n += 1
        dest.write_bytes(data)
        return {"ok": True, "name": dest.name}

    RETRY_STYLES = {
        "shorter": "Say it again, but much shorter: one or two short sentences at most.",
        "angle": "Take a clearly different angle or tone than your previous answer. Don't reuse its wording.",
    }

    def regenerate_last(self, style=None, other_provider=False):
        from core import db, voice_output
        con = db.connect()
        user = con.execute(
            "SELECT id, content, source FROM conversation_log WHERE role = 'user' ORDER BY id DESC LIMIT 1").fetchone()
        if not user:
            con.close()
            return {"ok": False, "error": "Nothing to retry yet."}
        after = con.execute("SELECT role, source, content FROM conversation_log WHERE id > ?", (user["id"],)).fetchall()
        con.close()
        if (user["source"] or "app") != "app":
            return {"ok": False, "error": "That message came from Telegram, so retry it there."}
        if any(r["role"] != "assistant" or (r["source"] or "app") != "app" for r in after):
            return {"ok": False, "error": "She has sent something else since, so this can't be retried."}
        text = user["content"]
        hint = self.RETRY_STYLES.get(style)
        if hint:
            previous = " ".join(r["content"] for r in after)[:600]
            if previous:
                hint += f" (Your previous answer was: \"{previous}\")"
        avoid = None
        if other_provider:
            last = inference.last_used("chat")
            avoid = last.get("provider") if isinstance(last, dict) else None
        memory_admin.delete_messages_from(user["id"])
        voice_output.clear()
        worker.handle_message(text, self._on_reply, self._on_typing,
                              on_stream=self._on_stream, hint=hint, avoid=avoid)
        return {"ok": True, "text": text}


def start_global_ptt(api, key="f9"):
    try:
        import keyboard
    except ImportError:
        print("[ptt] pip install keyboard to enable the global hotkey")
        return
    held = {"on": False}

    def _down(_):
        if held["on"] or not _load_prefs()["global_ptt"]:
            return
        held["on"] = True
        api.start_listening()
        api._js("document.getElementById('mic-btn').classList.add('listening')")

    def _up(_):
        if not held["on"]:
            return
        held["on"] = False
        api._js("document.getElementById('mic-btn').classList.replace('listening','busy')")
        api.stop_listening()

    keyboard.on_press_key(key, _down)
    keyboard.on_release_key(key, _up)
    

def main():
    api = Api()
    web_dir = pathlib.Path(__file__).parent / "web"
    geom = _load_geometry()
    window = webview.create_window(
        "Aria",
        url=str(web_dir / "index.html"),
        js_api=api,
        width=geom.get("w", 420),
        height=geom.get("h", 680),
        x=geom.get("x"),
        y=geom.get("y"),
        frameless=True,
        easy_drag=False,
        on_top=_load_prefs()["always_on_top"],
    )
    api._window = window
    window.events.closing += api.save_geometry

    from core import voice_output
    voice_output.set_listener(api._on_speaking)

    from voice import playback
    playback.set_level_listener(api._on_voice_level)
    playback.set_clip_listener(api._on_clip)

    from core import memory
    memory.decay_facts()

    from core import autonomous_loop
    autonomous_loop.start(api._on_autonomous_speak)

    from core import events
    events.bind(api)

    start_global_ptt(api)

    from core import jobs
    jobs.start(api._on_autonomous_speak)

    from core import wake
    wake.start()

    from core import mailwatch
    mailwatch.start()

    from core import telegram_bridge
    telegram_bridge.set_ui_listener(api._on_telegram_message)
    telegram_bridge.start()

    from core.skills import registry
    registry.load_skills()

    from core import embeddings
    threading.Thread(target=embeddings.embed, args=(["warm up"],), daemon=True).start()

    from voice import stt
    threading.Thread(target=stt.warm_up, daemon=True).start()

    webview.start(debug=False)


if __name__ == "__main__":
    main()
