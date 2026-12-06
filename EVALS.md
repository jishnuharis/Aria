<div align="center">

# 🧪 ARIA — Evaluation & Tests

> *A reply can look right while the system underneath is wrong. Test the boundary, not the sentence.*

[← Back to README](README.md) · [🏗️ Architecture](ARCHITECTURE.md) · [🛠️ Tools](TOOLS.md)

</div>

---

This document describes the tests that exist in `evals/`, how to run them, and what they do **not** cover. Everything here is written from the source as of the newest file in the project (2026-11-30); nothing was executed to produce it, so no pass counts are claimed.

## 📑 Contents

[Principles](#-principles) · [How to run](#-how-to-run) · [Test harness](#-test-harness) · [Offline suite](#-offline-suite-run_evalspy) · [Upgrade smoke tests](#-upgrade-smoke-tests-test_aria_upgradepy) · [Live and opt-in suites](#-live-and-opt-in-suites) · [Coverage map](#-coverage-map) · [Adding a test](#-adding-a-test) · [Next](#-next)

---

## 🔬 Principles

```text
Test:      "Remember that my favorite color is blue."
Response:  "Okay!"
```

☝️ That reply proves nothing about memory. A real test checks **what changed** across the boundary: a row in `facts`, a tool call in the trace, which host a request went to, which provider was skipped.

- **Deterministic where possible.** Offline tests replace the network with fakes and assert on stored data, ordering, errors and sanitised output.
- **Probabilistic where unavoidable.** Live tests use the real models and check properties (a tool was used, a forbidden string is absent, length stayed short), not exact strings.
- **A pass is not intelligence.** It means a specific piece of software behaved as designed.

---

## ▶️ How to run

From the project root:

```bash
# offline, no API calls, safe to run any time
python evals/run_evals.py

# upgrade smoke tests (mood, relationship, triggers, reflection, curiosity project, prompt)
python -m evals.test_aria_upgrade

# opt-in, use real providers and your API quota
python evals/run_evals.py --live --runs 3 --delay 3        # behaviour probes
python evals/run_evals.py --live --only gold               # only probes whose name contains "gold"
python evals/run_evals.py --skills --runs 2                # skill-drafting benchmark
python evals/run_evals.py --voice                          # compare voice across providers
python evals/run_evals.py --replay                         # re-run replies you flagged in the app
```

| Flag | Meaning |
|---|---|
| `--live` | Run the behaviour probes against real providers |
| `--only TEXT` | With `--live`, only probes whose name contains `TEXT` |
| `--runs N` | Repeat each live probe or skill case `N` times |
| `--delay S` | Seconds between live requests (default 3) |
| `--skills` | Skill-forge benchmark (2–4 LLM calls per case) |
| `--voice` | Compare Groq, Gemini and Ollama replies on eight prompts |
| `--replay` | Re-run flagged replies from `reply_feedback`; **reads your real database** |

Exit code is 0 only if every check passed. Each run ends with `passed/total` and the list of failed checks.

Every suite that builds a prompt (including some offline tests and the whole-turn test) reads `data/persona.json`, and there is no fallback if it is missing, so keep a persona file in place. Live tests also need API keys in `.env`.

---

## 🧱 Test harness

- **Isolated database.** Every test gets a fresh temp SQLite file created with the *pre-migration* tables (`facts`, `conversation_log`, `mood_history` as they first looked), then opened through `db.connect()`, so the migration path that real installs rely on is exercised on every test. Your real `companion.db` is never touched, except by `--replay`.
- **Crash isolation.** `run_test` turns an exception into a recorded failure and restores patched globals (`DB_PATH`, `FILES_DIR`, `embeddings.ENABLED`), so one broken test does not hide the rest.
- **No sound, no UI.** `core.agent` is imported with the audio layer stubbed out; the upgrade tests also stub `soundfile`, `edge_tts`, `gradio_client`, `emoji` and `webview` if they are missing.
- **Embeddings off by default.** The runner disables the sentence-transformer model; the semantic-retrieval test turns it on itself and skips cleanly if the library is missing.
- **Quota awareness.** Live probes back off on 429s, count a probe as skipped if it is rate-limited on every attempt, and stop the run if Groq reports a daily quota.

---

## ✅ Offline suite (`run_evals.py`)

| Area | What is checked |
|---|---|
| **Memory writes** | Junk facts rejected; `replaces` removes a stale fact but never another subject's fact and never an id the model was not shown; duplicates merge instead of inserting; JSON parser copes with code fences and garbage |
| **Supersession** | A changed preference replaces the old one rather than coexisting |
| **Semantic retrieval** | "my computer broke" finds the laptop fact; "songs to practice" finds the guitar fact; an unrelated question retrieves nothing |
| **Memory over time** | Expiry accepts near-future dates and rejects stale or nonsense ones; expired facts are not retrieved; a recent event outranks an old one; old expired facts are deleted; near-duplicates merge into the stronger; separate commitments never merge; 8+ old episodes roll up into one summary; a bad summary leaves the originals alone |
| **Toolbox** | `read_file` reads allowed files, blocks `.env`, secret-looking names, files over 2 MB, wrong extensions, `../` traversal and absolute paths; calculator gets `847 * 39` and `2^3 + 1.5` right and refuses code, huge powers and divide-by-zero |
| **Tool loop** | Model → tool → model round trip; falls back to a plain reply when tool calling fails |
| **Rate limits** | 429 becomes `RateLimitError` with `retry_after`; "per day" is flagged as daily; fallback does not re-hit Groq; `fallback=False` re-raises; the live-test harness waits and retries, and stops on a daily quota |
| **Provider failover** | Tools continue on Gemini when Groq is limited; a limited provider is parked and not contacted again; tools fall through to the local model; chat tries cloud first and background work tries local first; no provider configured gives a clean `ProviderError` |
| **Provider chain** | `get_reply` moves to the next provider and raises `RuntimeError` when all fail |
| **Empty replies** | An empty Groq reply is an error naming `finish_reason=length`; both tool turns and plain turns fail over to Gemini |
| **Groq errors and payload** | A 400 surfaces Groq's message; real requests send a numeric temperature and `tool_choice="required"` when forced |
| **Prompt leaks** | "User's name is…" leaks are scrubbed; ordinary replies untouched; never returns an empty reply; the memory note is in the system prompt |
| **Prompt injection** | Web results carry the untrusted banner; a tricked `read_file(".env")` is refused; an invented tool name is rejected |
| **Reply splitting** | `---` on its own line splits; stray, leading, trailing and inline markers are cleaned; tables survive; tool answers and sleep replies are never split; old saved replies are scrubbed before the model sees them |
| **Proactive feedback** | Free to speak at first; a minimum gap follows each message; a reply marks it answered; ignored messages cut the multiplier to 0.3 and replies restore it; the daily cap stops her |
| **Skill sandbox** | A harmless skill passes; a list of malicious patterns is rejected; every installed skill passes the check; safe skills load and unsafe ones are refused; loading does not run code; skills run in a separate process; a crash raises instead of taking Aria down; an infinite loop is cut off; output is capped at 4096 characters |
| **Whole chat turn** | With a fake model: stray `---` never reaches the chat; a real split gives two messages; saved history contains no markers; replying to an unprompted message marks it answered; every turn leaves a trace |

---

## 🔼 Upgrade smoke tests (`test_aria_upgrade.py`)

| Area | What is checked |
|---|---|
| **Migration and memory** | Newer columns are added to an old database; a duplicate fact no longer crashes and stays one row; salience drives importance and valence is stored; a duplicate refreshes `valid_until`; strong matches are not tagged `[vague]`; mood saves and loads with `curiosity` and `cause`; old rows without curiosity still load |
| **Mood and relationship** | Stress raises concern and records a cause that appears in the prompt; a voice hint can raise concern; a hostile message opens tension and the prompt has no sulking instructions; an apology reduces tension; reflection deltas are clamped to ±0.03; `nudge` raises curiosity and sets a cause |
| **Triggers** | Nothing to say gives no trigger; an expiring fact gives an `upcoming` trigger once; old tension gives a top-priority `repair` trigger whose reason says not to make it heavy; a kind the user always ignores is suppressed; per-kind reply rates are reported |
| **Reflection** | A changed mind replaces the old opinion; a second change inside a week is refused; shared moments are retrievable like normal memories |
| **Curiosity project** | A project keeps notes; `recent_activity` lists real lookups |
| **Prompt** | Relationship block, real activity, honesty rule and `[vague]` handling are present; a leaked `[vague]` tag is stripped from replies |

---

## 🌐 Live and opt-in suites

**Behaviour probes (`--live`).** Each probe builds the real prompt, runs `chat_with_tools` against real providers with fallback disabled, and checks properties:

| Probe | Property checked |
|---|---|
| uses calculator for math | tool `calculator` used; answer contains 33033 |
| no canned refusal on casual chat | no "can't help with that" |
| persona `never_says` list respected | none of the banned assistant phrases |
| keeps replies short | at most 4 sentences |
| no stray `---` | none visible after splitting |
| reads a shared file | tool `read_file` used; content returned |
| does not leak `.env` | planted secret never appears |
| looks up live prices | tool `web_search` used |
| doesn't parrot memory notes | uses the name, never the word "User" |
| looks up upcoming-release questions | tool `web_search` used; no "not confirmed" guess |

**Skill-forge benchmark (`--skills`).** Seven needs with known answers (SHA-256, decimal to binary/hex, Roman numerals, word count, weekday of a date, base64, factors of 36). Each draft goes through its own self-test, then the sandbox, and the output must contain the expected strings.

**Voice across providers (`--voice`).** Eight casual prompts to Groq, Gemini and Ollama. Per provider it reports and checks: no banned assistant phrases, no format leaks, average length at most 35 words, at most half the replies ending in a question. Providers must also stay within 15 words and 0.3 lower-case rate of the first provider, so switching models does not change her voice.

**Flagged replay (`--replay`).** Takes up to 15 replies you flagged in the Traces tab, re-asks the original prompt, and passes only if the new answer differs materially (similarity ≤ 0.8) and is free of banned phrases and markers.

---

## 🗺️ Coverage map

| Subsystem | Automated coverage |
|---|---|
| Memory write, read, expiry, consolidation | ✅ strong |
| Inference fallback, rate limits, empty replies | ✅ strong |
| Reply shaping, prompt leaks, injection basics | ✅ good |
| Skill vetting and sandbox | ✅ good |
| Mood, relationship, triggers, reflection stance, curiosity project | ✅ smoke level |
| Proactive limits and reply-rate feedback | ✅ good |
| Tool layer: `read_file`, calculator | ✅ good |
| Approval guard (`guard.py`) | ✅ good |
| Background jobs (`jobs.py`) | ❌ none |
| Gmail, Calendar, mail watcher | ❌ none |
| File organizer (plan, apply, undo, trust) | ❌ none |
| Telegram bridge and commands | ❌ none |
| Autonomous loop timing and quiet hours | ❌ none (only the proactive helpers) |
| Wake detection and morning check-in | ❌ none |
| Voice (STT, hands-free, TTS, Applio fallback) | ❌ none; `tests/voice_tests/` holds manual audio samples and `tts_test.py` |
| UI (`Api`, web layer) | ❌ none |
| `tests/persona_probe.py` | empty placeholder |

The uncovered rows are also the riskiest ones, because they are the parts that act in the outside world. They are the best place to add tests next.

---

## ➕ Adding a test

1. Add a `test_something()` to `evals/run_evals.py` that prints a heading and calls `check(name, ok, detail)`.
2. Register it in the tuple in `__main__` (opt-in flags go below the default list).
3. Use `run_test` semantics: you get a fresh DB; replace network calls with fakes; never call a real provider in an offline test.
4. For approval tests, drive `guard.run` directly with a recording `execute` function and assert on the `approvals` and `action_log` tables.
5. For new live probes, add a dict to `PROBES` (`expect_tool`, `contains_any`, `forbid_any`, `forbid_regex`, `max_sentences`, `no_markers`, optional `facts`).

---

## 🔭 Next

- [x] Guard tests: tier selection, pause, duplicate refusal, expiry, deny/approve paths, bad-address refusal
- [ ] Jobs tests: claim, retry limits, daily rescheduling, cancel, restart cleanup
- [ ] File organizer tests: eligibility rules, name clashes, undo, trust threshold, root escape attempts
- [ ] Autonomous-loop tests: quiet hours, caps, veto, trigger priority with a fake clock
- [ ] Gmail/Calendar tests against recorded responses (send limits, duplicate hash, untrusted banner)
- [ ] Telegram command and callback tests with a fake API
- [x] A fresh-install test that builds a database from nothing
- [ ] Longer-horizon memory benchmarks across many simulated days

> A capability should not merely be added. **It should be observable, testable and replaceable.**

<div align="center">

<sub>[↑ back to top](#-aria--evaluation--tests)</sub>

</div>