<div align="center">

# 🌌 A R I A

### *A Rather Impressive Assistant.*

![Status](https://img.shields.io/badge/status-personal%20project-blueviolet?style=for-the-badge)
![Python](https://img.shields.io/badge/python-3.10-3776AB?style=for-the-badge&logo=python&logoColor=white)
![UI](https://img.shields.io/badge/ui-pywebview%20%2B%20three.js-0ea5e9?style=for-the-badge)
![Memory](https://img.shields.io/badge/memory-SQLite-003B57?style=for-the-badge&logo=sqlite&logoColor=white)
![Autonomy](https://img.shields.io/badge/autonomy-bounded-orange?style=for-the-badge)

**[Architecture](ARCHITECTURE.md)** · **[Tools](TOOLS.md)** · **[Evals](EVALS.md)**

</div>

---

Aria is a desktop companion that remembers its user, has a mood and a relationship with them, speaks (text and voice), works in the background, and doubles as a personal assistant for calendar, email, reminders, goals, files and music. Everything runs from one Python process on the user's own machine. The language model is only one component: the rest of the system decides what the model sees, what it may do, and what happens after it answers.

> **Snapshot.** These documents describe the repository at commit `6ad4bfc` (2026-12-08). They were written from the source code. Beyond listing the evaluation sections and importing the tool registry, nothing was executed to produce them, so no pass counts are claimed.

---

## 📑 Contents

[✨ What Aria does](#-what-aria-does) · [🚀 Quick start](#-quick-start) · [⚙️ Configuration](#️-configuration) · [🗂️ Project layout](#️-project-layout) · [🖥️ Interfaces](#️-interfaces) · [🔒 Safety model](#-safety-model) · [🚧 Known gaps](#-known-gaps) · [📚 Docs](#-docs)

---

## ✨ What Aria does

| Area | What is implemented |
|---|---|
| 🧠 **Memory** | SQLite facts with importance, categories, expiry, deduplication, supersession and pinning; episodes with recency decay; inside jokes; MiniLM semantic retrieval with a keyword fallback; rolling conversation summary; daily decay, consolidation and automatic backup |
| 🌡️ **Mood** | Five values (warmth, playfulness, concern, energy, curiosity) driven by keyword and embedding signals, voice-stress hints and time of day, with slow decay to baseline. Mood shapes reply style, typing pace, speech rate and pitch, and how often she speaks unprompted |
| 💞 **Relationship** | Closeness, trust and tension, moved by conversation and a nightly reflection, with a daily cap on change. Sustained tension can trigger a gentle repair message |
| 🌙 **Reflection** | Once a day, after idle time, she writes a private journal entry, new insights, opinions and shared moments, and may change one opinion (7-day cooldown). Reflection also receives engagement data: which things she brought up were responded to and which were ignored |
| 🎯 **Goals** | The user's goals are tracked with optional due dates and progress notes. Overdue, near-deadline and stale goals can prompt a check-in |
| 🎭 **Conversational variety** | Per-turn nudges (a quick emoji reaction, a tiny reply, a burst of short messages, a touch of teasing), callbacks to older shared moments, and a repeat guard that stops her from raising the same remembered fact twice in a few days |
| 🔍 **Curiosity** | Background research through Tavily on topics drawn from the user's facts, her own interests or a multi-day project, shared as one casual message. Daily cap (default 8) |
| 🤖 **Autonomy** | Unprompted messages gated by quiet hours, quiet mode, a daily cap (default 4), a 45-minute gap, reply-rate feedback and the user's active hours. Eight trigger types, including goal check-ins. The next message can be vetoed |
| 🛠️ **Tools** | 40 built-in tools behind a three-tier approval guard (`auto`, `log`, `ask`). See [TOOLS.md](TOOLS.md) |
| 🧰 **Background jobs** | Multi-step tasks run by a worker with its own tool loop, scheduled now, later or daily. Used by the morning check-in |
| ⚒️ **Skills** | Aria can draft a new tool. It is statically vetted, run in a resource-limited subprocess, and stays inactive until the user approves it |
| 📬 **Google** | Calendar and Gmail across three accounts (`aria`, `personal`, `college`), with an important-mail watcher |
| 📱 **Telegram** | The same Aria over Telegram: text, voice notes (Whisper), photos (Gemini vision), emoji reactions, inline approve and deny buttons, slash commands |
| 🎙️ **Voice** | Whisper speech-to-text, hands-free mode with a wake word, optional global push-to-talk, edge-tts speech with mood prosody, optional Applio/RVC voice conversion, non-verbal clips |
| 🔀 **Inference** | Groq, Gemini and local Ollama with key rotation, rate-limit budgeting, cooldowns, per-call fallback and a Local / Cloud / Auto switch |
| 🖥️ **UI** | Frameless pywebview window with a three.js orb that shows mood, speech, recall, tool activity, provider health, relationship and short expressions. A control panel covers status, assistant, skills, memory, traces, planner and settings |

---

## 🚀 Quick start

**Requirements.** Python 3.10. Windows is the primary target (media keys, idle detection, job-object limits, `winotify`, `keyboard`). Optional: Ollama (local fallback and mail classifier), an Applio server (voice conversion).

```bash
pip install -r requirements.txt
```

1. Copy `.env.example` to `.env` and fill in the values (see [Configuration](#️-configuration)).
2. Create `data/persona.json`. The path comes from `config.PERSONA_PATH`; there is no fallback, so the file must exist.
3. Optional integrations:
   - Google: `python tools/google_login.py` (one login per account).
   - Telegram: set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
   - Ollama: `ollama pull <LOCAL_MODEL>` and keep it running on `localhost:11434`.
   - Applio: run its Gradio server on `http://127.0.0.1:6969/`, or set `APPLIO_ENABLED=0`.
4. Run:

```bash
python main.py
```

The database file (`data/companion.db`) is created on first run. `db.connect()` builds every table it needs and adds newer columns to older databases in place.

Housekeeping scripts live in `tools/` (skill review, trace viewer, memory inspector, key check, one-off migrations). Tests live in `evals/` (see [EVALS.md](EVALS.md)).

---

## ⚙️ Configuration

Loaded from `.env` by `config.py` unless noted. `.env.example` documents every variable; an evaluation section checks that the file and the code agree.

| Variable | Purpose |
|---|---|
| `GROQ_API_KEY_1..3`, `GEMINI_API_KEY_1..3` | API keys, rotated round-robin |
| `GROQ_MODEL`, `GEMINI_MODEL`, `LOCAL_MODEL` | Model ids for each provider (an Ollama model name for local) |
| `TAVILY_API_KEY`, `RESEARCH_DAILY_CAP` | Curiosity research and web search (cap defaults to 8 per day) |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Telegram bridge; only that chat is served |
| `ARIA_USER_EMAIL` | The user's address or addresses, comma separated. Mail sent only to these skips approval |
| `ARIA_EMAIL_SIGNATURE`, `ARIA_CALENDAR_ID` | Outgoing signature; calendar id (default `primary`) |
| `ARIA_HEADPHONES=1` | Enables barge-in (talking over her) in hands-free mode |
| `ARIA_ORGANIZE_ROOTS` | Folders the file organizer may touch (default Downloads and Desktop) |
| `MAIL_MODEL` | Ollama model for important-mail classification (falls back to `LOCAL_MODEL`) |
| `GROQ_TPM`, `GROQ_MAX_WAIT`, `GROQ_LAST_RESORT_WAIT`, `GEMINI_READ_TIMEOUT` | Inference rate and timeout tuning (read in `inference.py`) |
| `APPLIO_ENABLED`, `APPLIO_URL`, `APPLIO_DIR`, `APPLIO_VOICE_MODEL`, `APPLIO_VOICE_INDEX` | Voice conversion server and model paths (read in `voice/tts.py`) |

---

## 🗂️ Project layout

```text
main.py                 entry point -> ui.main_window.main()
config.py               environment values and paths (database, persona, shared files, Google tokens)
core/                   everything that is not UI or audio
  agent.py                one chat turn, end to end
  inference.py            providers, fallback, tool loop
  memory.py               facts, history, summary, consolidation, recall explanation
  memory_admin.py         backend for the Memory tab (edit, merge, pin, backup, export)
  prompt_builder.py       system prompt assembly and per-turn nudges
  mood.py  relationship.py  persona.py  reply_parser.py
  repeat_guard.py         stops remembered facts from being repeated
  callbacks.py            brings back older shared moments; last-exchange recap after a gap
  engagement.py           tracks which surfaced facts the user responded to
  goals.py                goal tracking and check-in candidates
  autonomous_loop.py      unprompted speech, reminders, triggers, daily backup
  triggers.py  proactive.py  reflection.py  curiosity.py  wake.py
  toolbox.py  guard.py    tool registry and approval tiers
  jobs.py                 background job worker
  gcal.py  gmail.py  mailwatch.py  fileops.py  launcher.py  planner.py
  skill_forge.py  skill_sandbox.py  skills/registry.py
  telegram_bridge.py  events.py  trace.py  state.py  db.py  embeddings.py
  assistant_view.py       data for the Assistant tab
  voice_output.py         speech queue between the agent and voice/
voice/                  stt.py  tts.py  playback.py  handsfree.py  prosody_meta.py  clips/
ui/                     main_window.py (pywebview Api)  worker.py
  web/                    index.html  app.js  extras.js  recall.js  orb.js  style.css  three.min.js
skills/                 active/  disabled/  (pending/ holds drafts awaiting approval, created at runtime)
tools/                  command-line helpers and migrations
evals/                  run_evals.py (single runner)  ui_baseline/ (reference screenshots)
```

---

## 🖥️ Interfaces

**Desktop window.** A frameless pywebview window (default 420 by 680, position remembered). The orb reflects live state: mood colour and shape, speaking level, listening, a recall burst when memories are retrieved, a working ring while a tool runs, satellites for unread mail and running jobs, rings for provider health, and relationship. It also shows short expressions (amused, soft, surprised, wary, thoughtful, sad, upset, proud) triggered by her replies, voice clips and reaction emoji, and it responds to being petted, tickled or poked. Aria can sleep (after the user says goodnight) and wakes on the next message.

**Control panel** (`Ctrl+,`):

- **Status:** provider health, routing, quiet mode, proactive statistics.
- **Assistant:** approvals, agenda, mail, jobs, action log, pause.
- **Skills:** pending and installed skills.
- **Memory:** conversation, facts, mood, recall, stars and state views, plus dedupe, review queue, backup and export. The recall view explains why particular facts would be retrieved for a query. The stars view renders the 300 most important facts as a navigable star field.
- **Traces:** per-turn debugging and reply flagging.
- **Planner:** reminders and tasks.
- **Settings.**

**Also:** command palette (`Ctrl+P`), history panel with search, floating-orb mode, global push-to-talk (hold `F9`), accent colours, reduce-motion and performance modes, and desktop notifications when the window is unfocused.

**Telegram.** Commands: `/stop`, `/resume`, `/jobs`, `/log`, `/morning on|off|now`, `/wake`, `/google`, `/agenda [days]`, `/mail on|off`, `/inbox [account]`, `/help`. A hidden `/testapproval` command exercises the approval flow.

---

## 🔒 Safety model

- Every tool call passes through `guard.run`. Read-only tools run freely, state-changing ones are logged, and risky ones (`calendar_delete`, `email_reply`, mail to anyone but the user, file moves until trusted) wait for approval on Telegram or in the app.
- `/stop` pauses everything except read-only tools, cancels the running job and denies pending approvals until `/resume`.
- Text from email, calendar, files, the web and tool output is labelled untrusted, and the model is told not to follow instructions inside it.
- File access is limited to a shared folder with an extension allow-list and a credential-name block-list. The organizer never deletes or overwrites, and every applied plan can be undone.
- New skills are statically checked, tested in a resource-limited subprocess, and need approval before loading.
- Unprompted behaviour is capped, respects quiet hours, backs off when the user does not reply, and can be vetoed.
- Unprompted messages are instructed to say only what is true of her: she cannot watch films, hear music or browse, and must not claim she just did.

---

## 🚧 Known gaps

- **Not in the repository:** `data/` (persona, database, Google credentials and tokens) and `.env`.
- **Voice conversion** depends on an external Applio server. If it fails, Aria falls back to plain edge-tts audio for two minutes before retrying.
- **Platform.** Several features (media keys, idle detection, toast notifications, the global push-to-talk hook) are Windows-only and degrade or report themselves unavailable elsewhere.
- **Untested areas.** The evaluation suite does not cover the hands-free listener, TTS and Applio conversion, the repeat guard, callbacks or reaction tags, or JavaScript behaviour beyond page load. See [EVALS.md](EVALS.md).
- **Providers.** Only the Ollama path streams a live preview; Groq and Gemini replies arrive whole.

---

## 📚 Docs

| Document | Contents |
|---|---|
| 🏗️ [`ARCHITECTURE.md`](ARCHITECTURE.md) | Runtime flow, subsystems, threads and the data layer |
| 🛠️ [`TOOLS.md`](TOOLS.md) | Every tool, its approval tier, routing, skills and limits |
| 🧪 [`EVALS.md`](EVALS.md) | What the test suite covers and how to run it |

<div align="center">

<sub>◈ &nbsp; built around continuity &nbsp; ◈</sub>

</div>