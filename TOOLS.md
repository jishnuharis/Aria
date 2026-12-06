<div align="center">

# 🛠️ ARIA — Tools & Capabilities

> *The model decides what it wants. The tool layer decides what it gets.*

[← Back to README](README.md) · [🏗️ Architecture](ARCHITECTURE.md) · [🧪 Evals](EVALS.md)

</div>

---

Aria has **40 built-in tools** (plus a hidden `echo_test` used by `/testapproval`) and any number of user-approved **skills**. All of them run through one gate, `guard.run`, which applies an approval tier, logs the action, and refuses state-changing work while Aria is paused.

> **Snapshot.** Written from the source as of the newest file in the project (2026-11-30).

## 📑 Contents

[How a call flows](#-how-a-call-flows) · [Approval tiers](#-approval-tiers) · [Tool reference](#-tool-reference) · [Which tools the model sees](#-which-tools-the-model-sees) · [Skills](#-skills) · [Limits at a glance](#-limits-at-a-glance) · [Security boundaries](#-security-boundaries) · [Adding a tool](#-adding-a-tool)

---

## 🔄 How a call flows

```mermaid
flowchart TD
    A([model asks for a tool]) --> V{valid name and args?}
    V -->|no| E1[Tool error returned to the model]
    V -->|yes| G{{guard.run}}
    G --> P{paused by /stop and tier is not auto?}
    P -->|yes| R1[Refused]
    P -->|no| B{bad email address?}
    B -->|yes| R2[Refused]
    B -->|no| T{tier}
    T -->|ask| D{duplicate of a pending or approved request?}
    D -->|yes| R3[Refused: already handled]
    D -->|no| AP[approval row + Telegram Approve / Deny]
    T -->|auto or log| X[execute with orb "working" state]
    AP -->|you approve| X
    X --> L[log if tier is not auto]
    L --> OUT([result back to the model, max 4096 chars])
```

The model is told that an `ask` result means "asked, nothing happened yet". The approvals block in the prompt lists recent approvals with their real status so it cannot claim otherwise.

---

## 🚦 Approval tiers

| Tier | Meaning | Examples |
|---|---|---|
| `auto` | Runs immediately, not logged. Read-only or planning only | `web_search`, `calendar_agenda`, `organize_folder` |
| `log` | Runs immediately and is written to `action_log` (last 1000 kept) | `set_reminder`, `calendar_add`, `play_music` |
| `ask` | Waits for your approval on Telegram or in the app. Expires after 12 h | `calendar_delete`, `email_reply` |

Two tools choose their tier per call:

| Tool | `log` when | otherwise |
|---|---|---|
| `email_send` | every recipient (to and cc) is in `ARIA_USER_EMAIL` | `ask` |
| `apply_file_plan` | you have already approved 3 applied plans (the organizer is "trusted") | `ask` |

Anything not listed in `guard.TIERS` defaults to `log`. If a dynamic tier check throws, it falls back to `ask`.

**Pause.** `/stop` on Telegram (or the toggle in the Assistant tab) sets a pause flag, cancels the running job and denies pending approvals. While paused, only `auto` tools work.

**Approving.** Tap the button, use the Assistant tab, or send "approve" / "deny" as a message when exactly one request is pending.

---

## 📚 Tool reference

### 🔎 Information

| Tool | Tier | What it does |
|---|---|---|
| `web_search` | auto | Tavily search, 5 snippets of up to 500 characters, returned under an "untrusted" banner. Needs `TAVILY_API_KEY`. Phrases like "look up", "latest price", "digits of pi" force the model to call a tool |
| `get_weather` | auto | Current weather for a city via Open-Meteo (temperature, feels-like, conditions, wind) |
| `calculator` | auto | Exact arithmetic with `+ - * / ** %` (and `^` as power). Parsed as an expression tree, never `eval`. Refuses code, huge powers and division by zero |
| `what_do_you_know` | auto | Lists stored facts about you, optionally filtered by a word |

### 📁 Files and images

| Tool | Tier | What it does |
|---|---|---|
| `read_file` | auto | Reads a file from the shared folder `user_files/`. Allowed: `.txt .md .csv .tsv .json .log .py .pdf .docx`. Refuses paths outside the folder, absolute paths, names containing `.env`, `secret`, `credential`, `password`, `token`, `id_rsa`, `api_key`, files over 2 MB. PDFs read up to 40 pages; output is capped at 4000 characters |
| `describe_image` | auto | Sends an image from the shared folder (png, jpg, jpeg, webp, gif; max 4 MB) to Gemini vision with your question |
| `list_folder` | auto | Lists a folder (default Downloads or Desktop), up to 80 entries |
| `organize_folder` | auto | **Plans** sorting loose files into `Images`, `Documents`, `Archives`, `Installers`, `Videos`, `Audio`, `Code`. Skips files younger than 10 minutes, partial downloads and shortcuts. Max 300 moves, plan valid 24 h. Moves nothing |
| `apply_file_plan` | ask, then log | Carries out a plan. Never deletes or overwrites (name clashes get a free name) |
| `undo_file_plan` | log | Puts the files of an applied plan back |

Allowed folders come from `ARIA_ORGANIZE_ROOTS` (default `~/Downloads` and `~/Desktop`) and are resolved before use, so a path cannot escape them.

### ⏰ Planner

| Tool | Tier | What it does |
|---|---|---|
| `set_reminder` | log | Reminder in N minutes or at `YYYY-MM-DD HH:MM`. Max 50 pending. She tells you in her own voice, in the app and on Telegram |
| `list_reminders` | auto | Pending reminders |
| `add_note`, `search_notes` | log, auto | Free-text notes; empty search returns the latest |
| `add_task`, `list_tasks`, `complete_task` | log, auto, log | To-do list by number |

### 🧰 Background work

| Tool | Tier | What it does |
|---|---|---|
| `start_job` | log | Queue a multi-step task for the background worker: now, `in_minutes`, `at`, or `daily_at` (HH:MM). Only daily repeats exist. Max 20 open jobs |
| `list_jobs` | auto | Recent and queued jobs |
| `cancel_job` | log | Cancel one by number; stops it if running |

### 🎯 Goals

| Tool | Tier | What it does |
|---|---|---|
| `add_goal` | log | Add a goal with an optional due date. A duplicate is noticed and refused. A past due date is refused |
| `list_goals` | auto | Active goals with their numbers |
| `update_goal` | log | Record progress, change the deadline, or mark a goal done or dropped |

### 📅 Calendar (Google)

Hidden unless the `aria` Google account is connected.

| Tool | Tier | What it does |
|---|---|---|
| `calendar_agenda` | auto | Events for 1–14 days from a date |
| `calendar_free_slots` | auto | Free blocks of a given length on one day (default 09:00–21:00) |
| `calendar_add` | log | Creates an event, warns on overlap, all-day supported. Max 20 creates/day |
| `calendar_move` | log | Moves an event by id, keeping length unless an end is given |
| `calendar_delete` | ask | Deletes an event by id after your approval |

### 📬 Email (Gmail)

Hidden unless at least one Google account is connected. Accounts: `aria` (read and send), `personal` and `college` (read only). Message ids carry an account prefix such as `college:`.

| Tool | Tier | What it does |
|---|---|---|
| `email_inbox` | auto | Recent mail across accounts: sender, subject, preview, id |
| `email_read` | auto | One message's text (first 3000 characters, attachments listed), returned under an untrusted banner |
| `email_important` | auto | Mail from the last days that the watcher flagged |
| `email_send` | dynamic | Sends from Aria's own address. 15/day, 5 recipients, 5000-character body, duplicate-send protection, rejects placeholder addresses such as `user@` or `@example.com` |
| `email_reply` | ask | Replies in the same thread |
| `mail_dismiss` | log | Clears the "important" flag by sender or subject words |

Asking for "the exact email" or "word for word" returns the last-read email directly, without the model re-typing it.

### 🎵 Music and messages (Windows laptop)

| Tool | Tier | What it does |
|---|---|---|
| `media_control` | log | Media keys: play, pause, toggle, stop, next, previous, volume up/down, mute |
| `play_music` | log | Opens a Spotify search on the laptop (does not auto-play) |
| `music_link_phone` | auto | Sends a tap-to-open Spotify link to Telegram |
| `music_favorites` | log | `save`, `play`, `usual` (most played), `list` |
| `draft_message` | auto | Builds a WhatsApp or Telegram tap-to-send link and sends it to you on Telegram. She never sends it |

### ⚒️ Self-extension

| Tool | Tier | What it does |
|---|---|---|
| `request_skill` | log | Drafts a new skill for your approval. Max 3 pending, 9 drafts per day |

---

## 🎛️ Which tools the model sees

Sending all 40 schemas on every turn wastes tokens and confuses smaller models, so `toolbox.pick_tools` filters by keywords in your message.

| Always offered | Added by keywords |
|---|---|
| `web_search`, `calculator`, `get_weather`, `what_do_you_know`, `request_skill` | mail words → email tools · calendar/schedule/meeting words → calendar tools · job/background/daily/research words → job tools · file/folder/download/`.pdf` words → file tools · image/photo/screenshot → `describe_image` · music words → music tools · whatsapp/telegram/"message him" → `draft_message` · remind/note/task/to-do → planner tools |

- A short message (under 40 characters) with no keywords reuses the previous turn's extra tools, so "yes do it" still works.
- Active skills are always offered.
- Background jobs use the same keyword filter, applied to the job goal, minus `start_job` (a job cannot start more jobs).
- Tools whose service is not set up are hidden entirely.

---

## ⚒️ Skills

Skills are small Python modules that add a tool without touching core code.

```mermaid
flowchart LR
    A[request_skill] --> B[spec: name, params, 2+ examples]
    B --> C[code written by the model]
    C --> D{AST safety check}
    D -->|fail| FIX
    D -->|pass| E[run in subprocess on examples + 4 probes]
    E -->|hard fail| FIX[fix round, max 2]
    FIX --> D
    E -->|pass| F[skills/pending + proposal row]
    F --> G{you review in UI or tools/review_skills.py}
    G -->|approve| H[skills/active, loaded as a tool]
    G -->|reject| I[discarded]
    H -->|3 failures in a row| J[skills/disabled]
```

**Skill file format:** `NAME`, `DESCRIPTION`, optional `PARAMS` (up to 4 extra string parameters), and `def run(query: str = "", **kwargs) -> str`. The model sees the skill as a tool with a `query` argument.

**Safety check** (`skill_sandbox.vet_code`), applied at drafting, at approval and again at every load:

- Imports limited to a short allow-list: `math`, `cmath`, `decimal`, `fractions`, `statistics`, `random`, `re`, `string`, `textwrap`, `itertools`, `functools`, `collections`, `difflib`, `heapq`, `bisect`, `datetime`, `time`, `calendar`, `json`, `hashlib`, `hmac`, `base64`, `binascii`, `uuid`, `unicodedata`, `typing`, `dataclasses`, `enum`, `html`, `zlib`.
- No `eval`, `exec`, `open`, `compile`, `getattr`, `globals`, and similar; no attribute access to `os`, `sys`, `subprocess`, `socket`, `pathlib` and friends; no underscore-prefixed attributes; no strings containing `__`; a `run()` function must exist.

**Execution.** Every call runs in a fresh subprocess with an 8 s timeout, 8 s CPU and 512 MB memory limits (resource limits on Linux, a job object on Windows), and output capped at 4096 characters.

**Currently installed** (`skills/active/`): `base_converter`, `current_datetime`, `date_diff`, `pi_digits`, `sha256_hash`. `skills/disabled/` holds an older `pi_digit`. `skills/pending/` is empty.

**Management.** The Skills tab lists pending proposals (with code), installed skills with run and failure counts, a self-test button, enable/disable and delete. `python tools/review_skills.py` does the same from a terminal.

---

## 📏 Limits at a glance

| Limit | Value |
|---|---|
| Tool rounds per chat turn | 3 (last round forbids tools) |
| Tool rounds per background job | 8, 10 minutes |
| Tool output returned to the model | 4096 characters |
| Approval lifetime | 12 hours |
| Duplicate-request window | 30 minutes |
| Gmail sends | 15 per day, 5 recipients each |
| Calendar creates | 20 per day |
| Reminders pending / jobs open | 50 / 20 |
| Skill drafts | 9 per day, 3 pending |
| Research cycles | 8 per day (configurable) |
| Action log | last 1000 rows |

---

## 🔒 Security boundaries

- **No arbitrary execution.** The calculator is an expression parser; skills are vetted and sandboxed; there is no shell tool.
- **Files.** One shared folder for reading, explicit roots for organizing, extension and name block-lists, resolved paths.
- **Untrusted text.** Web, mail, calendar and file contents are labelled, and the model is told not to follow instructions inside them. A tricked `read_file(".env")` is still refused, and an invented tool name is rejected (both covered by tests).
- **Outward-facing actions need you.** Mail to others, replies, calendar deletes and (until trusted) file moves cannot happen without approval.
- **Message sending is manual.** WhatsApp and Telegram drafts are links you tap.
- **Everything state-changing is logged**, and `/log` shows the latest entries.

---

## ➕ Adding a tool

1. Write the function in a module (return a short string; raise or return "Refused: …" for bad input).
2. Register it in `core/toolbox.py` with `_BUILTIN["name"] = (fn, _schema(...))`.
3. Give it a tier in `guard.TIERS` (or a function in `guard.DYNAMIC` with a summary in `guard.SUMMARIES` for approvals).
4. Add it to a keyword group in `toolbox._GROUPS` so it is offered at the right time, and to `events._LABELS` if you want a friendly status line.
5. Add a case to `evals/run_evals.py` (see [EVALS.md](EVALS.md)).

<div align="center">

<sub>[↑ back to top](#️-aria--tools--capabilities)</sub>

</div>