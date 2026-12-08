<div align="center">

# 🛠️ ARIA — Tools & Capabilities

> *The model decides what it wants. The tool layer decides what it gets.*

[Back to README](README.md) · [Architecture](ARCHITECTURE.md) · [Evals](EVALS.md)

</div>

---

Aria has **40 built-in tools** (plus a hidden `echo_test` used by `/testapproval`) and any number of user-approved **skills**. All of them run through one gate, `guard.run`, which applies an approval tier, logs the action, and refuses state-changing work while Aria is paused.

> **Snapshot.** Written from the source at commit `6ad4bfc` (2026-12-08). The evaluation suite checks the tool list, the tiers and the limits in this file against the code (see [EVALS.md](EVALS.md)).

## 📑 Contents

[🔄 How a call flows](#-how-a-call-flows) · [🚦 Approval tiers](#-approval-tiers) · [📚 Tool reference](#-tool-reference) · [🔎 Which tools the model sees](#️-which-tools-the-model-sees) · [🧩 Skills](#️-skills) · [📏 Limits at a glance](#-limits-at-a-glance) · [🔒 Security boundaries](#-security-boundaries) · [➕ Adding a tool](#-adding-a-tool)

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
    T -->|auto or log| X[execute with orb working state]
    AP -->|user approves| X
    X --> L[log if tier is not auto]
    L --> OUT([result back to the model, max 4096 chars])
```

The model is told that an `ask` result means "asked, nothing happened yet". The approvals block in the prompt lists recent approvals with their real status so it cannot claim otherwise.

---

## 🚦 Approval tiers

| Tier | Meaning | Examples |
|---|---|---|
| `auto` | Runs immediately and is not logged. Read-only or planning only | `web_search`, `calendar_agenda`, `organize_folder` |
| `log` | Runs immediately and is written to `action_log` (last 1000 kept) | `set_reminder`, `calendar_add`, `play_music` |
| `ask` | Waits for the user's approval on Telegram or in the app. Expires after 12 hours | `calendar_delete`, `email_reply` |

Two tools choose their tier per call:

| Tool | `log` when | otherwise |
|---|---|---|
| `email_send` | every recipient (to and cc) is in `ARIA_USER_EMAIL` | `ask` |
| `apply_file_plan` | the user has already approved 3 applied plans (the organizer is "trusted") | `ask` |

Anything not listed in `guard.TIERS` defaults to `log`. If a dynamic tier check throws, it falls back to `ask`.

**Pause.** `/stop` on Telegram (or the toggle in the Assistant tab) sets a pause flag, cancels the running job and denies pending approvals. While paused, only `auto` tools work.

**Approving.** Tap the button, use the Assistant tab, or send "approve" or "deny" as a message when exactly one request is pending.

---

## 📚 Tool reference

### 🔎 Information

| Tool | Tier | What it does |
|---|---|---|
| `web_search` | auto | Tavily search: 5 snippets of up to 500 characters, returned under an "untrusted" banner. Needs `TAVILY_API_KEY`. Phrases such as "look up", "latest price" and "digits of pi" force the model to call a tool |
| `get_weather` | auto | Current weather for a city via Open-Meteo (temperature, feels-like, conditions, wind) |
| `calculator` | auto | Exact arithmetic with `+ - * / ** %` (and `^` as power). Parsed as an expression tree, never evaluated as code. Refuses code, huge powers and division by zero |
| `what_do_you_know` | auto | Lists stored facts about the user, optionally filtered by a word |

### 📁 Files and images

| Tool | Tier | What it does |
|---|---|---|
| `read_file` | auto | Reads a file from the shared folder `user_files/`. Allowed: `.txt .md .csv .tsv .json .log .py .pdf .docx`. Refuses paths outside the folder, absolute paths, names containing `.env`, `secret`, `credential`, `password`, `token`, `id_rsa` or `api_key`, and files over 2 MB. PDFs are read up to 40 pages; output is capped at 4000 characters |
| `describe_image` | auto | Sends an image from the shared folder (png, jpg, jpeg, webp, gif; max 4 MB) to Gemini vision with the user's question |
| `list_folder` | auto | Lists a folder (default Downloads or Desktop), up to 80 entries |
| `organize_folder` | auto | **Plans** sorting loose files into `Images`, `Documents`, `Archives`, `Installers`, `Videos`, `Audio` and `Code`. Skips files younger than 10 minutes, partial downloads and shortcuts. At most 300 moves; the plan is valid for 24 hours. Moves nothing |
| `apply_file_plan` | ask, then log | Carries out a plan. Never deletes or overwrites (name clashes receive a free name) |
| `undo_file_plan` | log | Puts the files of an applied plan back |

Allowed folders come from `ARIA_ORGANIZE_ROOTS` (default `~/Downloads` and `~/Desktop`) and are resolved before use, so a path cannot escape them.

### ⏰ Planner

| Tool | Tier | What it does |
|---|---|---|
| `set_reminder` | log | Reminder in N minutes or at `YYYY-MM-DD HH:MM`. Maximum 50 pending. She tells the user in her own voice, in the app and on Telegram |
| `list_reminders` | auto | Pending reminders |
| `add_note`, `search_notes` | log, auto | Free-text notes; an empty search returns the latest |
| `add_task`, `list_tasks`, `complete_task` | log, auto, log | To-do list, addressed by number |

### 🎯 Goals

| Tool | Tier | What it does |
|---|---|---|
| `add_goal` | log | Adds a goal with an optional due date (`YYYY-MM-DD`, today or later). A duplicate or a past date is refused. At most 12 goals can be active |
| `list_goals` | auto | Active goals with their numbers, deadlines and last progress note |
| `update_goal` | log | Records progress, changes the deadline, or marks a goal done or dropped |

The model is instructed to call `add_goal` when the user states something they want to achieve (especially by a date) and `update_goal` when they report progress, finishing or giving up. Active goals also feed the `goal` check-in trigger (see [ARCHITECTURE.md](ARCHITECTURE.md#-goals)).

### 🧰 Background work

| Tool | Tier | What it does |
|---|---|---|
| `start_job` | log | Queues a multi-step task for the background worker: now, `in_minutes`, `at`, or `daily_at` (HH:MM). Only daily repeats exist. At most 20 open jobs |
| `list_jobs` | auto | Recent and queued jobs |
| `cancel_job` | log | Cancels a job by number; stops it if it is running |

### 📅 Calendar (Google)

Hidden unless the `aria` Google account is connected.

| Tool | Tier | What it does |
|---|---|---|
| `calendar_agenda` | auto | Events for 1 to 14 days from a date |
| `calendar_free_slots` | auto | Free blocks of a given length on one day (default 09:00 to 21:00) |
| `calendar_add` | log | Creates an event, warns on overlap, supports all-day events. At most 20 creates per day |
| `calendar_move` | log | Moves an event by id, keeping its length unless an end is given |
| `calendar_delete` | ask | Deletes an event by id after the user approves |

### 📬 Email (Gmail)

Hidden unless at least one Google account is connected. Accounts: `aria` (read and send), `personal` and `college` (read only). Message ids carry an account prefix such as `college:`.

| Tool | Tier | What it does |
|---|---|---|
| `email_inbox` | auto | Recent mail across accounts: sender, subject, preview, id |
| `email_read` | auto | One message's text (first 3000 characters, attachments listed), returned under an untrusted banner |
| `email_important` | auto | Mail from the last days that the watcher flagged |
| `email_send` | dynamic | Sends from Aria's own address. 15 per day, 5 recipients, 5000-character body, duplicate-send protection, and rejection of placeholder addresses such as `user@` or `@example.com` |
| `email_reply` | ask | Replies in the same thread |
| `mail_dismiss` | log | Clears the "important" flag by sender or subject words |

A request for "the exact email" or "word for word" returns the last-read email directly, without the model retyping it.

### 🎵 Music and messages (Windows laptop)

| Tool | Tier | What it does |
|---|---|---|
| `media_control` | log | Media keys: play, pause, toggle, stop, next, previous, volume up and down, mute |
| `play_music` | log | Opens a Spotify search on the laptop (does not auto-play) |
| `music_link_phone` | auto | Sends a tap-to-open Spotify link to Telegram |
| `music_favorites` | log | `save`, `play`, `usual` (most played) and `list` |
| `draft_message` | auto | Builds a WhatsApp or Telegram tap-to-send link and sends it to the user on Telegram. She never sends the message herself |

### ⚒️ Self-extension

| Tool | Tier | What it does |
|---|---|---|
| `request_skill` | log | Drafts a new skill for the user's approval. At most 3 pending, 9 drafts per day |

---

## 🎛️ Which tools the model sees

Sending all 40 schemas on every turn wastes tokens and confuses smaller models, so `toolbox.pick_tools` filters by keywords in the user's message.

| Always offered | Added by keywords |
|---|---|
| `web_search`, `calculator`, `get_weather`, `what_do_you_know`, `request_skill` | Mail words: email tools. Calendar, schedule or meeting words: calendar tools. Job, background, daily or research words: job tools. File, folder, download or `.pdf` words: file tools. Image, photo or screenshot: `describe_image`. Music words: music tools. WhatsApp, Telegram or "message him": `draft_message`. Remind, note, task or to-do: planner tools. Goal, deadline, progress, "I want to", "I need to" or "giving up on": goal tools |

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
    F --> G{user reviews in UI or tools/review_skills.py}
    G -->|approve| H[skills/active, loaded as a tool]
    G -->|reject| I[discarded]
    H -->|3 failures in a row| J[skills/disabled]
```

**Skill file format.** `NAME`, `DESCRIPTION`, optional `PARAMS` (up to 4 extra string parameters), and `def run(query: str = "", **kwargs) -> str`. The model sees the skill as a tool with a `query` argument.

**Safety check** (`skill_sandbox.vet_code`), applied at drafting, at approval and again at every load:

- Imports are limited to a short allow-list: `math`, `cmath`, `decimal`, `fractions`, `statistics`, `random`, `re`, `string`, `textwrap`, `itertools`, `functools`, `collections`, `difflib`, `heapq`, `bisect`, `datetime`, `time`, `calendar`, `json`, `hashlib`, `hmac`, `base64`, `binascii`, `uuid`, `unicodedata`, `typing`, `dataclasses`, `enum`, `html` and `zlib`.
- No `eval`, `exec`, `open`, `compile`, `getattr`, `globals` or similar; no attribute access to `os`, `sys`, `subprocess`, `socket`, `pathlib` and related modules; no underscore-prefixed attributes; no strings containing `__`; and a `run()` function must exist.

**Execution.** Every call runs in a fresh subprocess with an 8-second timeout, 8 seconds of CPU, a 512 MB memory limit (resource limits on Linux, a job object on Windows), and output capped at 4096 characters.

**Currently installed** (`skills/active/`): `base_converter`, `current_datetime`, `date_diff`, `pi_digits` and `sha256_hash`. `skills/disabled/` holds an older `pi_digit`.

**Management.** The Skills tab lists pending proposals (with code) and installed skills with run and failure counts, and offers a self-test button, enable and disable, and delete. `python tools/review_skills.py` does the same from a terminal.

---

## 📏 Limits at a glance

| Limit | Value |
|---|---|
| Tool rounds per chat turn | 3 (the last round forbids tools) |
| Tool rounds per background job | 8, within 10 minutes |
| Tool output returned to the model | 4096 characters |
| Approval lifetime | 12 hours |
| Duplicate-request window | 30 minutes |
| Gmail sends | 15 per day, 5 recipients each |
| Calendar creates | 20 per day |
| Reminders pending, jobs open | 50, 20 |
| Active goals | 12 |
| Skill drafts | 9 per day, 3 pending |
| Research cycles | 8 per day (configurable) |
| Action log | Last 1000 rows |

---

## 🔒 Security boundaries

- **No arbitrary execution.** The calculator is an expression parser, skills are vetted and sandboxed, and there is no shell tool.
- **Files.** One shared folder for reading, explicit roots for organizing, extension and name block-lists, and resolved paths.
- **Untrusted text.** Web, mail, calendar and file contents are labelled, and the model is told not to follow instructions inside them. A tricked `read_file(".env")` is still refused, and an invented tool name is rejected (both covered by tests).
- **Outward-facing actions need the user.** Mail to others, replies, calendar deletes and (until trusted) file moves cannot happen without approval.
- **Message sending is manual.** WhatsApp and Telegram drafts are links the user taps.
- **Everything state-changing is logged**, and `/log` shows the latest entries.

---

## ➕ Adding a tool

1. Write the function in a module. Return a short string, and raise or return "Refused: ..." for bad input.
2. Register it in `core/toolbox.py` (`_BUILTIN["name"] = (fn, _schema(...))`).
3. Give it a tier in `guard.TIERS`, or a function in `guard.DYNAMIC` with a summary in `guard.SUMMARIES` for approvals.
4. Add it to a keyword group in `toolbox._GROUPS` so it is offered at the right time, and to `events._LABELS` if a friendly status line is wanted.
5. Document it in the matching table above, using the same layout (tool name in backticks, then its tier). The documentation checks read these tables, compare each tier with `guard.TIERS`, and compare the tool count in the opening paragraph with the number of registered tools.
6. Add a case to `evals/run_evals.py` (see [EVALS.md](EVALS.md)).

<div align="center">

<sub>[↑ back to top](#️-aria--tools--capabilities)</sub>

</div>