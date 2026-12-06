<div align="center">

# 🌌 A R I A

### *A personal AI companion and assistant built around continuity.*

![Status](https://img.shields.io/badge/status-personal%20project-blueviolet?style=for-the-badge)
![Python](https://img.shields.io/badge/python-3.10-3776AB?style=for-the-badge&logo=python&logoColor=white)
![UI](https://img.shields.io/badge/ui-pywebview%20%2B%20three.js-0ea5e9?style=for-the-badge)
![Memory](https://img.shields.io/badge/memory-SQLite-003B57?style=for-the-badge&logo=sqlite&logoColor=white)
![Autonomy](https://img.shields.io/badge/autonomy-bounded-orange?style=for-the-badge)

**[Architecture](ARCHITECTURE.md)** · **[Tools](TOOLS.md)** · **[Evals](EVALS.md)**

</div>

---

Aria is a desktop companion that remembers you, has a mood and a relationship with you, talks (text and voice), works in the background, and also acts as a personal assistant: calendar, email, reminders, files, music. Everything runs from one Python process on your own machine. The language model is only one part of it; the rest decides what the model sees, what it may do, and what happens after it answers.

> **Snapshot.** These docs describe the code as of the newest file in the project (2026-11-30). They are written from reading the source, not from a fresh run. Where something exists in code but is optional or needs setup, it says so.

---

## 📑 Contents

[What Aria does](#-what-aria-does) · [Quick start](#-quick-start) · [Configuration](#-configuration) · [Project layout](#-project-layout) · [Interfaces](#-interfaces) · [Safety model](#-safety-model) · [Known gaps](#-known-gaps) · [Docs](#-docs)

---

## ✨ What Aria does

| Area | What is implemented |
|---|---|
| 🧠 **Memory** | SQLite facts with importance, categories, expiry, dedupe, supersession, episodes with recency decay, pinned facts, MiniLM semantic retrieval (keyword fallback), rolling conversation summary, daily consolidation, daily auto-backup |
| 🌡️ **Mood** | Five values (warmth, playfulness, concern, energy, curiosity) driven by keyword and embedding signals, voice-stress hints, time-of-day energy, and slow decay to baseline. Mood changes reply style, typing delays, speech rate/pitch and how often she speaks unprompted |
| 💞 **Relationship** | Closeness, trust and tension, moved by conversation and a nightly reflection, capped per day. Tension can trigger a gentle "repair" message |
| 🌙 **Reflection** | Once a day (after 8 pm or when overdue, and only after 30 idle minutes) she writes a private journal entry, new insights, her own opinions, shared moments, and may change one opinion (7-day cooldown) |
| 🔍 **Curiosity** | Background research via Tavily on topics from your facts, her own interests, or a multi-day "project", shared as one casual message. Daily cap (default 8) |
| 🤖 **Autonomy** | Unprompted messages gated by quiet hours, quiet mode, a daily cap (default 4), a 45 min gap, reply-rate feedback and your active hours. Seven trigger types (meeting soon, upcoming event, commitment follow-up, heavy-day check-in, milestone, approval waiting, repair). You can veto the next one |
| 🛠️ **Tools** | 37 built-in tools behind a three-tier approval guard (`auto` / `log` / `ask`). See [TOOLS.md](TOOLS.md) |
| 🧰 **Background jobs** | Multi-step tasks run by a worker with its own tool loop, scheduled now, later, or daily. Used by the morning check-in |
| ⚒️ **Skills** | She can draft a new tool; it is AST-vetted, run in a subprocess sandbox, and stays inactive until you approve it |
| 📬 **Google** | Calendar and Gmail across three accounts (`aria`, `personal`, `college`), with an important-mail watcher |
| 📱 **Telegram** | Same Aria over Telegram: text, voice notes (Whisper), photos (Gemini vision), inline approve/deny buttons, slash commands |
| 🎙️ **Voice** | Whisper STT, hands-free mode with wake word, optional global push-to-talk, edge-tts speech with mood prosody, optional Applio/RVC voice conversion, non-verbal clips |
| 🔀 **Inference** | Groq, Gemini and local Ollama with key rotation, rate-limit budgeting, cooldowns, per-call fallback and a Local/Cloud/Auto switch |
| 🖥️ **UI** | Frameless pywebview window with a three.js orb that visualises mood, speech, recall, tools, provider health and relationship. Control panel for status, assistant, skills, memory, traces, planner, settings |

---

## 🚀 Quick start

**Requirements:** Python 3.10, Windows is the primary target (media keys, idle detection, Windows job-object limits, `winotify`, `keyboard`). Optional: Ollama (local fallback and mail classifier), an Applio server (voice conversion).

```bash
pip install -r requirements.txt
```

1. Create a `.env` next to `config.py` (see [Configuration](#-configuration)).
2. Put your persona in `data/persona.json` (path comes from `config.PERSONA_PATH`).
3. Make sure `data/companion.db` has its base tables (see [Known gaps](#-known-gaps) for the DDL).
4. Optional integrations:
   - Google: `python tools/google_login.py` (one login per account).
   - Telegram: set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
   - Ollama: `ollama pull <your LOCAL_MODEL>` and keep it running on `localhost:11434`.
   - Applio: run its Gradio server on `http://127.0.0.1:6969/` (or set `APPLIO_ENABLED=0`).
5. Run:

```bash
python main.py
```

Housekeeping scripts live in `tools/` (skill review, trace viewer, memory inspector, key check, migrations). Tests live in `evals/` (see [EVALS.md](EVALS.md)).

---

## ⚙️ Configuration

Loaded from `.env` by `config.py` unless noted.

| Variable | Purpose |
|---|---|
| `GROQ_API_KEY_1..3`, `GEMINI_API_KEY_1..3` | API keys, rotated round-robin |
| `GROQ_MODEL`, `GEMINI_MODEL`, `LOCAL_MODEL` | Model ids for each provider (Ollama model name for local) |
| `TAVILY_API_KEY`, `RESEARCH_DAILY_CAP` | Curiosity research (cap defaults to 8/day) |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Telegram bridge; only that chat is served |
| `ARIA_USER_EMAIL` | Your address(es), comma separated. Mail only to these skips approval |
| `ARIA_EMAIL_SIGNATURE`, `ARIA_CALENDAR_ID` | Outgoing signature, calendar id (default `primary`) |
| `ARIA_HEADPHONES=1` | Enables barge-in (talking over her) in hands-free mode |
| `ARIA_ORGANIZE_ROOTS` | Folders the file organizer may touch (default Downloads and Desktop) |
| `MAIL_MODEL` | Ollama model for important-mail classification (falls back to `LOCAL_MODEL`) |
| `GROQ_TPM`, `GROQ_MAX_WAIT`, `GROQ_LAST_RESORT_WAIT`, `GEMINI_READ_TIMEOUT` | Inference rate/timeout tuning (read in `inference.py`) |
| `APPLIO_ENABLED`, `APPLIO_URL`, `APPLIO_DIR`, `APPLIO_VOICE_MODEL`, `APPLIO_VOICE_INDEX` | Voice conversion server and model paths (read in `voice/tts.py`) |

---

## 🗂️ Project layout

```text
main.py                 entry point -> ui.main_window.main()
config.py               env + paths (DB, persona, shared files, Google tokens)
core/                   everything that is not UI or audio
  agent.py                one chat turn, end to end
  inference.py            providers, fallback, tool loop
  memory.py               facts, history, summary, consolidation
  memory_admin.py         backend for the Memory tab (edit, merge, pin, backup, export)
  mood.py  relationship.py  persona.py  prompt_builder.py  reply_parser.py
  autonomous_loop.py      unprompted speech, reminders, triggers, daily backup
  triggers.py  proactive.py  reflection.py  curiosity.py  wake.py
  toolbox.py  guard.py    tool registry and approval tiers
  jobs.py                 background job worker
  gcal.py  gmail.py  mailwatch.py  fileops.py  launcher.py  planner.py
  skill_forge.py  skill_sandbox.py  skills/registry.py
  telegram_bridge.py  events.py  trace.py  state.py  db.py  embeddings.py
  voice_output.py         speech queue between the agent and voice/
voice/                  stt.py  tts.py  playback.py  handsfree.py  prosody_meta.py  clips/
ui/                     main_window.py (pywebview Api)  worker.py  web/ (index.html, app.js, extras.js, orb.js, style.css)
skills/                 active/  pending/  disabled/   (user-approved extra tools)
tools/                  CLI helpers and migrations
evals/                  run_evals.py  test_aria_upgrade.py
```

---

## 🖥️ Interfaces

**Desktop window.** A frameless pywebview window (default 420×680, position remembered). The orb reflects live state: mood colours and shape, speaking level, listening, a recall burst when memories are retrieved, a working ring while a tool runs, satellites for unread mail and running jobs, rings for provider health, and relationship. Aria can sleep (after you say goodnight) and wakes on your next message.

**Control panel** (`Ctrl+,`): Status (provider health, routing, quiet mode, proactive stats), Assistant (approvals, agenda, mail, jobs, action log, pause), Skills (pending and installed), Memory (facts, messages, mood, state, dedupe, review queue, backup, export), Traces (per-turn debug and flagging), Planner (reminders, tasks), Settings.

**Also:** command palette (`Ctrl+P`), history panel with search, floating-orb mode, global push-to-talk (hold `F9`), accent colours, reduce-motion and performance modes, desktop notifications when unfocused.

**Telegram.** Commands: `/stop`, `/resume`, `/jobs`, `/log`, `/morning on|off|now`, `/wake`, `/google`, `/agenda [days]`, `/mail on|off`, `/inbox [account]`, `/help`.

---

## 🔒 Safety model

- Every tool call passes through `guard.run`. Read-only tools run freely, state-changing ones are logged, risky ones (`calendar_delete`, `email_reply`, mail to anyone but you, file moves until trusted) wait for approval on Telegram or in the app.
- `/stop` pauses everything except read-only tools, cancels the running job and denies pending approvals until `/resume`.
- Text from email, calendar, files, web and tool output is labelled untrusted and the model is told not to follow instructions inside it.
- File access is limited to a shared folder with an extension allow-list and a credential-name block-list; the organizer never deletes or overwrites and every applied plan can be undone.
- New skills are static-checked, tested in a resource-limited subprocess, and need your approval before loading.
- Unprompted behaviour is capped, respects quiet hours, backs off when you do not reply, and can be vetoed.

---

## 🚧 Known gaps

- **Not in the snapshot:** `data/` (persona, database, Google credentials and tokens) and `.env`.
- **Voice conversion** depends on an external Applio server. If it fails, Aria falls back to plain edge-tts audio for two minutes before retrying.
- **Not built yet:** a memory-graph view in the UI, explicit goal modelling, and automated tests for the assistant layer (approvals, jobs, Google, Telegram, voice). See the "Next" lists in the other docs.
- `tests/persona_probe.py` is an empty placeholder.

---

## 📚 Docs

| Document | What's inside |
|---|---|
| 🏗️ [`ARCHITECTURE.md`](ARCHITECTURE.md) | Runtime flow, subsystems, threads, data layer |
| 🛠️ [`TOOLS.md`](TOOLS.md) | Every tool, its approval tier, routing, skills, limits |
| 🧪 [`EVALS.md`](EVALS.md) | What the test suites cover and how to run them |

<div align="center">

<sub>◈ &nbsp; built around continuity &nbsp; ◈</sub>

</div>