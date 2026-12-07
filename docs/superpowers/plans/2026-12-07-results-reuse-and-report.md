# Result Reuse and HTML Report Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Reruns call a model only for what is new or changed, and `score.py` writes a readable HTML report.

**Architecture:** The run logs are the only store. `vce/records.py` defines what a setup is, used by both runner and scorer. `vce/report.py` turns the scorer's selection into data embedded in one HTML file, drawn by vanilla JS.

**Tech Stack:** As before. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-07-results-reuse-and-report-design.md`

## Global Constraints

- Logs are never edited or overwritten.
- The report is one self-contained file that opens from disk: no network requests.
- Model output is untrusted: inserted with `textContent` only, never `innerHTML`.
- Design tokens and component styles come from `../STT-Comparison-Prototype/src/styles.css`. British English, sentence case.
- `pathlib`, UTF-8, no shell scripts, no em dashes. Work on `main`.

## Review Focus

1. Ollama is not running: no model is rerun into a log full of errors; a clear message instead.
2. A case edited and rerun: the old record no longer counts as stale.
3. Raw model output containing `</script>` or markup: shown as text.
4. Setups with different case coverage: an incomplete one is never marked "Best".
5. A run file with a half-written line still counts its good records for reuse.

---

### Task 1: Setups and reuse

**Files:** Create `vce/records.py`. Modify `vce/runner.py`, `run.py`. Test `tests/test_runner.py` (rewrite).

**Interfaces:**
- `vce.records`: `SETUP_KEYS = ("model_key", "model", "model_digest", "model_settings", "temperature", "prompt_sha", "context_condition", "hardware", "server_version")`, `setup_of(record: dict) -> str` (canonical JSON of those keys), `read_records(path) -> list[dict]` (moved from runner), `read_all(paths) -> list[dict]` (all records, stably sorted by `started_at`)
- `vce.runner`: `setup_for(model, *, condition, temperature, prompt_version, hardware, info) -> dict`; `pending_calls(cases, setup: dict, runs_dir, repeats: int, fresh: bool = False) -> list[tuple[Case, int, str]]` (case, repeat, input hash); `run_calls(model, client, calls, *, setup, run_id, runs_dir, prompt_version, info, blocked=None, call=openai_chat) -> Path | None`

- [ ] Tests: a second run has no pending calls and writes no file; only an added or edited case is pending; more repeats pend only the new ones; failed calls stay pending; changed temperature, model settings, hardware, digest or server version pends everything; changed `context_length` pends nothing; `fresh=True` pends everything; a half-written line does not hide the good records; `run_calls` never appends to an existing file (`FileExistsError`); blocked cases are logged without calling.
- [ ] Run, see them fail, implement, see them pass.
- [ ] `run.py`: drop `--run-id`, add `--fresh`. Per model: `server_info`; if Ollama and no `server_version`, say it cannot be reached and skip; compute pending; if none, print `nothing new to run`; otherwise length check the pending cases, warm up, `server_info` again, `run_calls`.
- [ ] Live check: `run.py` for both models with `--hardware "M3 Pro 18GB"` prints `nothing new to run` twice.
- [ ] Commit `feat: reuse earlier results instead of rerunning`

### Task 2: Score per setup

**Files:** Modify `vce/scoring.py`, `score.py`. Test `tests/test_scoring.py`.

**Interfaces:**
- `Group` dataclass: `id: str` (8 hex of the setup), `first: dict` (a record), `rows: list[tuple[record, Case, Expected]]`, `failed: set[tuple[case_id, repeat]]`, `stale: int`
- `select(records, cases) -> list[Group]`
- `tone(answer: tuple[str, str] | None, expected: Expected) -> "right" | "nothing_run" | "wrong_action"`
- `labels(summary: DataFrame) -> list[str]`: model key, plus condition, temperature, prompt or hardware where setups of one model differ in it, plus the setup id if still not unique
- `score()` keeps its return type; summary columns start `setup, model_key, context_condition, temperature, prompt_version, hardware`

Rules: latest successful record per (case, repeat) wins; `errors` and `stale` count slots with no usable record. `tone` is `wrong_action` only when a wrong answer is `command` with a real target.

- [ ] Tests: two runs of one setup give one row; a stale record superseded by a fresh one gives `stale == 0`; a changed digest gives two rows with distinct labels; tone table (right; wrong other, none, ambiguous, invalid are `nothing_run`; wrong real target is `wrong_action`).
- [ ] Run, fail, implement, pass. Commit `feat: score one row per setup`

### Task 3: HTML report

**Files:** Create `vce/report.py`, `vce/report_assets/{report.css,report.js,fonts/}`. Modify `score.py`. Test `tests/test_report.py`.

**Interfaces:**
- `build_data(records, cases, summary) -> dict` with `setups[]` (id, label, hardware, prompt, temperature, condition, metrics, `accuracyValue`, `complete`), `breakdown[]`, `cases[]` (id, utterance, screen, tags, review, targets, expected words, `results{setupId: {tone, text, sub, right, total, expected, replies[]}}`)
- `render_html(data) -> str`

Answer words: `Not a command`, `No target`, `Ambiguous`, `Invalid reply`, or the target's name with its context as `sub`. With repeats the cell shows the most common answer. A slot with only errors is `{tone: "error", text: "Error"}`.

Screen: pill header "Voice Command Eval"; page title; `Results | Metrics` segmented; filters (All, Misses, Disagreements; tag select; setup toggle buttons with `aria-pressed`); matrix with accuracy large per column and "Best" among shown complete setups when two or more; `#case/<id>` opens the case view with a back link, targets left, replies right.

Safety: data in `<script type="application/json">` with every `<` written as `<`; a CSP meta tag allowing only inline script and style and `data:` fonts.

- [ ] Copy the two woff2 files and their licences from the prototype's `node_modules/@fontsource*`.
- [ ] Tests: words and tones for each answer kind; repeats pick the common answer; hostile raw output does not appear unescaped and round-trips through the JSON; `report.js` has no `innerHTML`; fonts are embedded and the page has no `http://` or `https://` resource.
- [ ] Run, fail, implement, pass. `score.py` writes `report.html`.
- [ ] Open it in the browser: matrix, each filter, toggles, case view and back, Metrics, dark mode, phone width, no console errors.
- [ ] Commit `feat: add HTML results report`

### Task 4: README

- [ ] Replace the resume section with reuse and `--fresh`; describe the report and its three tones. Commit `docs: describe result reuse and the report`
