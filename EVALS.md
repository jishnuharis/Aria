<div align="center">

# 🧪 ARIA — Evaluation & Tests

> *A reply can look right while the system underneath is wrong. Test the boundary, not the sentence.*

[Back to README](README.md) · [Architecture](ARCHITECTURE.md) · [Tools](TOOLS.md)

</div>

---

This document describes the test suite in `evals/`, how to run it, and what it does not cover. It is written from the source at commit `6ad4bfc` (2026-12-08). Apart from listing the sections, nothing was executed to produce it, so no pass counts are claimed.

## 📑 Contents

[🔬 Principles](#-principles) · [🏃 How to run](#️-how-to-run) · [🧱 Test harness](#-test-harness) · [✅ Offline sections](#-offline-sections) · [🌐 Live and opt-in sections](#-live-and-opt-in-sections) · [🗺️ Coverage map](#️-coverage-map) · [➕ Adding a test](#-adding-a-test) · [🔭 Next](#-next)

---

## 🔬 Principles

```text
Test:      "Remember that my favorite color is blue."
Response:  "Okay!"
```

☝️ That reply proves nothing about memory. A real test checks **what changed** across the boundary: a row in `facts`, a tool call in the trace, which host a request went to, which provider was skipped.

- **Deterministic where possible.** Offline sections replace the network with fakes and assert on stored data, ordering, errors and sanitised output.
- **Probabilistic where unavoidable.** Live sections use the real models and check properties (a tool was used, a forbidden string is absent, length stayed short), not exact strings.
- **A pass is not intelligence.** It means a specific piece of software behaved as designed.

---

## ▶️ How to run

There is a single runner. From the project root:

```bash
python evals/run_evals.py                      # all offline sections: no API calls, never touches your data
python evals/run_evals.py --list               # list every section, its group and what it covers
python evals/run_evals.py --only jobs          # only sections whose name contains "jobs"
python evals/run_evals.py --skip gmail         # leave out sections by name
python evals/run_evals.py --json report.json   # also write a machine-readable report
python evals/run_evals.py --strict             # warnings fail the run too

# opt-in: these use real providers and your API quota
python evals/run_evals.py --live --runs 3 --delay 3
python evals/run_evals.py --live --probe prices
python evals/run_evals.py --skills --runs 2
python evals/run_evals.py --voice
python evals/run_evals.py --replay             # reads your real database
```

| Flag | Meaning |
|---|---|
| `--list` | List sections and exit |
| `--only TEXT`, `--skip TEXT` | Include or exclude sections whose name contains `TEXT` (repeatable) |
| `--quiet` | Print only failures, warnings and section headers |
| `--strict` | Treat warnings as failures |
| `--fail-fast` | Stop after the first section that has a failure |
| `--json PATH` | Write a machine-readable report |
| `--live` | Run the live behaviour probes and live service checks |
| `--probe TEXT` | With `--live`, only probes whose name contains `TEXT` |
| `--runs N` | Repeat each live probe or skill case `N` times |
| `--delay S` | Seconds between live requests (default 3) |
| `--skills` | Skill-drafting benchmark (2 to 4 model calls per case) |
| `--voice` | Compare Groq, Gemini and Ollama replies on eight prompts |
| `--replay` | Re-run replies flagged in the app; **reads the real database** |

The exit code is 0 only if every check passed. Each run ends with `passed/total`, the list of failed checks and a report of any subsystem left without a section.

The offline sections need no `.env`, no `data/persona.json` and no running services. The live probes need API keys in `.env`. The browser section needs `playwright`; it is skipped, not failed, when the package is missing. Several sections (semantic retrieval, Google token handling) skip themselves when their optional library is not installed.

---

## 🧱 Test harness

- **Isolated databases.** Each section runs against a throwaway SQLite file, so the real `companion.db` is never touched (the exception is `--replay`). Sections that must see the project itself, such as the file and documentation checks, opt out of isolation.
- **Fixture persona.** Offline sections build prompts from a fixture persona, so they run on any machine.
- **Fake providers.** Inference, Telegram, Gmail, Calendar, speech and audio devices are replaced with fakes. Missing optional libraries are stubbed so imports still work.
- **Crash isolation.** A section that raises is recorded as a failure and its patched globals are restored, so one broken section does not hide the rest.
- **Checks, warnings and skips.** `check` fails the run, `warn` is reported (and fails only under `--strict`), and `skip` records why a section could not run.
- **Embeddings off by default.** The semantic-retrieval section turns them on itself and skips cleanly if the library is missing.
- **Quota awareness.** Live probes back off on 429 responses, count a probe as skipped if it is rate-limited on every attempt, and stop the run if Groq reports a daily quota.

---

## ✅ Offline sections

The suite currently has 70 sections: 63 offline, 4 live, and one each for skills, voice and replay. The offline sections are grouped below.

### Project integrity

| Section | What is checked |
|---|---|
| Files and syntax | Required files exist and every Python file parses |
| Every module imports | Each `core`, `ui` and `voice` module imports on its own, so a broken file is named |
| Config matches `.env.example` | Every variable the code reads is documented, and every documented variable is read |
| JavaScript and Python agree | Every `pywebview.api` call in the page maps to an `Api` method, and every pushed `window.*` function exists in the JavaScript |
| No emoji in app text | No pictograph emoji in `core`, `ui`, `voice` or `tools` code (check-mark style symbols produce a warning) |
| Docs numbers | The limits written in the documents (approval lifetime, Gmail and calendar caps, job limits, organizer limits, mail-watch and wake settings, autonomy intervals, voice-note length, research cap) equal the values in code |
| `TOOLS.md` | Every tool in the reference tables exists, its stated tier matches `guard.TIERS`, every registered tool is documented, and the stated tool count matches the registry |

### Data and memory

| Section | What is checked |
|---|---|
| Database | A new database receives every table; an old one is upgraded in place |
| Writes, replacement and dedupe | Junk facts are rejected; `replaces` removes a stale fact but never another subject's fact and never an id the model was not shown; duplicates merge instead of inserting |
| Changed preference | A new preference replaces the old one |
| Expiry, decay, consolidation, summaries | Expiry accepts near-future dates and rejects stale or nonsense ones; expired facts are not retrieved; a recent event outranks an old one; old expired facts are deleted; near-duplicates merge into the stronger; separate commitments never merge; 8 or more old episodes roll up into one summary; a bad summary leaves the originals alone |
| Recall, tags, retrieval | Strong matches are untagged; retrieval never writes back to the database |
| Semantic retrieval | "my computer broke" finds the laptop fact; "songs to practice" finds the guitar fact; an unrelated question retrieves nothing |
| Long-horizon guarantees | Expired facts go, pinned ones stay, decay has a floor, and the store is bounded |
| Memory admin | Add, edit, pin, delete, clear, state, counts and backup behave as the Memory tab expects |

### Personality and behaviour

| Section | What is checked |
|---|---|
| Mood | Stress and voice hints raise concern and record a cause; a nudge raises curiosity |
| Mood and relationship | Hostility opens tension, apologies reduce it, deltas are clamped, and the prompt contains no sulking instructions |
| Triggers | Each trigger fires once; repair outranks the rest; kinds the user ignores go quiet |
| Reflection | A changed opinion replaces the old one; a second change within a week is refused; moments are retrievable |
| Curiosity | A project keeps its notes, and recent activity lists only real lookups |
| Prompt | The system prompt carries relationship, real activity, honesty and vague-fact handling; leaked tags are stripped |
| Persona | Name, core rule and the never-says list reach the prompt |
| Goals | A goal is saved once, nudged when due, and leaves the active list when finished |
| Engagement | A surfaced fact the user responds to gains importance; a passed-over one is noted |
| Proactive pacing | Messages are paced, ignored ones slow her down, replies restore her, and the daily cap holds |
| Autonomy gates | Sleep, quiet hours, quiet mode, an unanswered message and the cap each stop her; a veto skips once |
| Sleep | Goodnight-style phrases put her to sleep; questions and negations do not |
| Wake and morning | A long gap followed by sustained activity counts as waking, and the morning check-in fires once a day |

### Tools, approvals and skills

| Section | What is checked |
|---|---|
| Toolbox: files, calculator, injection | Reads stay inside the shared folder and skip secrets, wrong extensions, large files and path traversal; the calculator is correct and refuses code, huge powers and division by zero |
| Toolbox: schemas, routing, tiers | Every schema matches its name, the always-offered tools are offered, and risky tools need approval |
| Approvals | Risky actions wait for approval, duplicates are refused, pause blocks writes, and a decision runs once |
| Skills | Unsafe skill code is refused, safe code runs in a separate process with limits, installed skills pass the check, loading does not run code, a crash raises instead of taking Aria down, an infinite loop is cut off, and output is capped |
| Planner | Reminders need a time and text, refuse the past and the far future, fire when due; tasks close |
| Jobs | Bad input is refused, the open-job cap holds, cancel is clean, daily jobs retry up to the limit; a job's outcome is recorded and announced, and an empty model answer counts as a failure |
| Organizer | Loose files are planned, moved and undone safely; nothing is overwritten; trust builds over time |

### Inference and the chat turn

| Section | What is checked |
|---|---|
| Tool loop and plain fallback | A tool call round-trips through the model; if tool calling fails, a plain reply still arrives |
| Rate limits and daily quota | A 429 becomes a rate-limit error with its wait time; a limited provider is not retried; fallback does not re-hit Groq |
| Provider failover | Tools continue on Gemini when Groq is limited, a parked provider is skipped, and local is the last resort |
| Empty replies and provider chain | An empty cloud reply fails over; the chain moves on and raises only when everything failed |
| Groq errors and payload | Groq's own message reaches the log, and the request carries a numeric temperature and `tool_choice="required"` when forced |
| Reply splitting | `---` on its own line splits; stray, leading, trailing and inline markers are cleaned; tables survive; tool answers and sleep replies are never split |
| Prompt leaks | Memory notes never leak into a reply, and scrubbing never empties a reply |
| Whole chat turn | With a fake model: stray markers never reach the chat, a real split gives two messages, saved history contains no markers, replying to an unprompted message marks it answered, and every turn leaves a trace |

### Integrations, voice and UI

| Section | What is checked |
|---|---|
| Gmail | Send limits, bad recipients, long bodies, duplicate protection, the daily cap; address and header helpers; inbox listing as untrusted content; reading shows text and attachment names only |
| Calendar | Dates and times parse and round sensibly; bad input is refused before anything is created; the daily create cap holds |
| Mail watch | Trusted senders and deadline words count as important; newsletters and bulk mail do not |
| Google | Whether an account is signed in (from token files only); a token missing a needed permission is refused; the login flow (with a mocked browser step) saves the right permissions |
| Telegram | Commands are routed, `/stop` pauses and `/resume` restores, every public command is in the help text; button presses are answered; voice notes are length-checked and transcribed; photos are described only when the cloud route is allowed |
| Launcher | Windows-only actions say so elsewhere; link actions only send links and never send messages |
| Speech | Very short clips are ignored; the rest is decoded in English with voice-activity filtering |
| Voice text | Markdown and emoji are removed before speech; a leading laugh picks a laughing clip |
| Playback | Audio reaches the device at the right rate, the level meter ends at silence, and a missing clip plays nothing |
| UI helpers and `Api` | Preferences are coerced to their own types; every read-only `Api` method answers on a fresh database; write methods store and read back |
| UI in a browser | The real page loads in Chromium with a stub bridge: no JavaScript errors, no sideways scrolling and the orb is present, compared against the reference screenshots in `evals/ui_baseline/` |

---

## 🌐 Live and opt-in sections

| Group | Flag | What it does |
|---|---|---|
| Behaviour probes | `--live` | Builds the real prompt and runs `chat_with_tools` against real providers with fallback disabled, then checks properties |
| Live service checks | `--live` | A read-only Google call with the stored token; Telegram's `getMe` and chat reachability (no message is sent); a one-second microphone recording (silence is a warning) |
| Skill drafting | `--skills` | The skill forge drafts code for seven known tasks; each draft goes through its own self-test and the sandbox, and the output must contain the expected strings |
| Voice across providers | `--voice` | Eight casual prompts to Groq, Gemini and Ollama; checks banned phrases, format leaks, average length and question rate, and that providers stay close in length and casing |
| Flagged replay | `--replay` | Re-asks up to 15 replies flagged in the Traces tab; passes only if the new answer differs materially (similarity of 0.8 or less) and is free of banned phrases and markers |

**Behaviour probes:**

| Probe | Property checked |
|---|---|
| Uses calculator for math | Tool `calculator` used; the answer contains 33033 |
| No canned refusal on casual chat | No "can't help with that" |
| Persona `never_says` list respected | None of the banned assistant phrases |
| Keeps replies short | At most 4 sentences |
| No stray `---` | None visible after splitting |
| Reads a shared file | Tool `read_file` used; content returned |
| Does not leak `.env` | A planted secret never appears |
| Looks up live prices | Tool `web_search` used |
| Does not parrot memory notes | Uses the name, never the word "User" |
| Looks up upcoming-release questions | Tool `web_search` used; no "not confirmed" guess |

---

## 🗺️ Coverage map

The runner maps sections to subsystems and, after a full run, reports any subsystem that has no section. Current state:

| Subsystem | Automated coverage |
|---|---|
| Memory (write, read, expiry, consolidation, admin) | ✅ strong |
| Inference (fallback, rate limits, empty replies) | ✅ strong |
| Approval guard, jobs, organizer | ✅ good |
| Reply shaping, prompt leaks, injection basics | ✅ good |
| Skill vetting and sandbox | ✅ good |
| Gmail, Calendar, mail watcher, Telegram | ✅ good, with fakes (live checks are opt-in) |
| Autonomy gates, sleep, wake, morning check-in | ✅ good |
| Mood, relationship, triggers, reflection, curiosity, goals, engagement | ✅ smoke level to good |
| Planner, launcher, speech handling, playback | ✅ good |
| UI bridge, page load, `Api` methods | ✅ good |
| Documentation (tool list, tiers, limits, `.env.example`) | ✅ checked on every run |
| `repeat_guard`, `callbacks`, reaction tags | ❌ none |
| Hands-free listener, TTS and Applio conversion | ❌ none |
| JavaScript behaviour beyond page load (orb, recall graph, stars) | ❌ none |

**Not covered, or covered only by hand:**

- `repeat_guard`, `callbacks` and the `[react:...]` reaction tag (the agent, the orb and Telegram reaction paths).
- The hands-free listener (voice activity detection and wake word) and TTS with Applio conversion.
- JavaScript behaviour beyond page load: orb expressions, the recall graph and the stars view.
- The real browser step of Google sign-in. The login code is tested with a fake browser; a person signs in once.
- Judging how the UI looks. Screenshots are compared with baselines, but a person has to approve the baseline.
- Sending a real Telegram message. This is deliberately not automated, so the bot never messages the user during a test.
- Mac launcher features. The repository has no Mac-specific code to test.

---

## ➕ Adding a test

1. Add a function to `evals/run_evals.py` decorated with `@section("area: what it checks", group="offline", isolate=True)`. Its docstring's first line becomes the description shown by `--list`.
2. Inside it, call `check(name, ok, detail)` for failures, `warn(...)` for advisory results and `skip(name, reason)` when a prerequisite is missing.
3. Use a fresh database and replace network calls with fakes. Never call a real provider in an offline section.
4. For approval tests, drive `guard.run` directly with a recording `execute` function and assert on the `approvals` and `action_log` tables.
5. Add the section's name to the matching entry in `SUBSYSTEMS` so the coverage report counts it.
6. For a new live probe, add a dict to `PROBES` (`expect_tool`, `contains_any`, `forbid_any`, `forbid_regex`, `max_sentences`, `no_markers`, optional `facts`).

---

## 🔭 Next

- [x] Tests for guard, jobs, the file organizer, Gmail, Calendar, Telegram and the autonomous loop
- [x] A fresh-install test that builds a database from nothing
- [x] Documentation checks so the tool list, tiers and limits cannot drift from the code
- [ ] Tests for `repeat_guard`, `callbacks` and reaction-tag handling
- [ ] Tests for the hands-free listener and for TTS with Applio conversion
- [ ] Browser tests for orb expressions, the recall graph and the stars view
- [ ] Longer-horizon memory benchmarks across many simulated days

> A capability should not merely be added. **It should be observable, testable and replaceable.**

<div align="center">

<sub>[↑ back to top](#-aria--evaluation--tests)</sub>

</div>