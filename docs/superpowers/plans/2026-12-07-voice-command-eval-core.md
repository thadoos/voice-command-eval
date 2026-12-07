# voice-command-eval Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run local models over the test cases from the command line, log every call, and score the logs.

**Architecture:** A small `vce` package: case loading, prompt/reply handling, one adapter function, a resumable runner and a log-only scorer. `probe.py`, `run.py` and `score.py` are thin command lines over it.

**Tech Stack:** Python 3.12 (3.11+ must work), openai, pydantic, PyYAML, python-dotenv, pandas, pytest. Ollama for models.

**Spec:** `docs/superpowers/specs/2026-12-07-voice-command-eval-design.md`, which amends `docs/brief.md`. Read both.

## Global Constraints

- No LangChain, LangGraph or similar. Adapters are one function each.
- API keys live only in `.env` (git-ignored). Never in the repo, logs or run records.
- Routes are `command` and `other`. Targets are a visible id, `none` or `ambiguous`.
- Works on Windows and macOS: `pathlib`, `encoding="utf-8"` on every open, no shell scripts.
- Run files are `runs/<run_id>_<model_key>.jsonl`, appended to, never overwritten. `runs/` is committed, `results/` is not.
- Work in place on `main`. No branches or worktrees. Commit after each task, with no co-author line.
- Ask before downloading a model over 5 GB or installing system software. Disk is tight (about 14 GB free).
- Stop after Tasks 3, 4 and 5 and show the user what works.
- Never use an em dash in any file.

## Review Focus

1. A crash leaves a half-written last line in a run file: resume still works (Task 4).
2. A case is edited after it was run: the old record is excluded and counted as stale (Task 5).
3. The endpoint returns no choices or null content: logged, and the run carries on (Task 3).
4. A long target list is silently truncated by Ollama's context window: the record is marked as an error (Task 3).
5. A typo in a hand-edited target id: loading fails and names the case (Task 1).

## File Structure

| File | Responsibility |
| --- | --- |
| `vce/cases.py` | Case types, loading, validation, context conditions |
| `vce/prompt.py` | Messages, reply schema, reply parsing |
| `vce/models.py` | `models.yaml`, API client, server info |
| `vce/adapters.py` | `openai_chat` |
| `vce/runner.py` | Loop, run records, resume |
| `vce/scoring.py` | Judging and tables |
| `probe.py`, `run.py`, `score.py` | Command lines |
| `prompts/route_v1.md`, `prompts/route_schema.json` | Prompt and schema template |

---

### Task 1: Project setup and case loading

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.env.example`, `vce/__init__.py`, `vce/cases.py`
- Test: `tests/conftest.py`, `tests/test_cases.py`
- Already present, commit with this task: `docs/`, `cases/cases.jsonl`, `cases/host_commands.json`

**Interfaces:**
- Produces:
  - `CONDITIONS = ("viewport_only", "whole_page", "flagged")`
  - `Target(id: str, name: str, in_viewport: bool = True, context: str | None = None)`
  - `Expected(route: Literal["command","other"], target: str | list[str])` with `.accepted() -> set[str]`
  - `Case` with `id, utterance, targets, expected, expected_by_condition: dict[str, Expected], case_set (alias "set"), screen_type, scroll_y, tags, source, noise, review`
  - `load_cases(path: Path, host_path: Path) -> list[Case]` (JSONL or JSON array; appends host targets to every case)
  - `targets_for(case: Case, condition: str) -> list[Target]`
  - `expected_for(case: Case, condition: str) -> Expected`
  - `input_hash(case: Case, condition: str) -> str`: first 12 hex of SHA-256 over the utterance and the target fields the model sees (`in_viewport` only when `flagged`)
  - pytest fixture `case_dict(**overrides) -> dict`

- [ ] **Step 1: Set up the project**

`pyproject.toml`: name `voice-command-eval`, `requires-python = ">=3.11"`, dependencies `openai`, `pydantic`, `PyYAML`, `python-dotenv`, `pandas`; optional `dev = ["pytest"]`; `[tool.setuptools] packages = ["vce"]`; pytest `testpaths = ["tests"]`.
`.gitignore` already exists: leave it as is.
`.env.example`: `VCE_HARDWARE=M3 Pro 18GB` and `OPENROUTER_API_KEY=`.

Run: `python3.12 -m venv .venv`, then `.venv/bin/pip install -e ".[dev]"`. Then pin each direct dependency in `pyproject.toml` to the installed version with `==`.

- [ ] **Step 2: Write the failing tests**

```python
# tests/conftest.py
import pytest

@pytest.fixture
def case_dict():
    def make(**over):
        base = {"id": "x1", "utterance": "open settings",
                "targets": [{"id": "t_settings", "name": "Settings", "in_viewport": True}],
                "expected": {"route": "command", "target": "t_settings"},
                "set": "general", "screen_type": "settings", "source": "synthetic"}
        return base | over
    return make
```

```python
# tests/test_cases.py
import json
from pathlib import Path
import pytest
from vce.cases import load_cases, targets_for, expected_for, input_hash

ROOT = Path(__file__).parents[1]
HOST = ROOT / "cases" / "host_commands.json"

def real():
    return {c.id: c for c in load_cases(ROOT / "cases" / "cases.jsonl", HOST)}

def write(tmp_path, *cases, array=False):
    p = tmp_path / "c.jsonl"
    text = json.dumps(list(cases), indent=2) if array else "\n".join(map(json.dumps, cases))
    p.write_text(text, encoding="utf-8")
    return p

def test_real_cases_load_with_host_commands():
    cases = real()
    assert len(cases) == 26
    assert all({"h_back", "h_read_aloud"} <= {t.id for t in c.targets} for c in cases.values())

def test_json_array_loads(tmp_path, case_dict):
    assert load_cases(write(tmp_path, case_dict(), array=True), HOST)[0].id == "x1"

def test_viewport_only_filters_and_overrides():
    c = real()["c007"]
    assert "t_signout" not in {t.id for t in targets_for(c, "viewport_only")}
    assert expected_for(c, "viewport_only").target == "none"
    assert expected_for(c, "whole_page").accepted() == {"t_signout"}

def test_list_target_accepts_any_member():
    assert real()["c001"].expected.accepted() == {"t_home", "t_home_footer"}

def test_input_hash_changes_with_utterance(tmp_path, case_dict):
    a = load_cases(write(tmp_path, case_dict()), HOST)[0]
    b = load_cases(write(tmp_path, case_dict(utterance="open setting")), HOST)[0]
    assert input_hash(a, "whole_page") != input_hash(b, "whole_page")

@pytest.mark.parametrize("over", [
    {"expected": {"route": "command", "target": "t_missing"}},
    {"expected": {"route": "other", "target": "t_settings"}},
    {"targets": [{"id": "t_settings", "name": "Settings", "in_viewport": False}]},
])
def test_bad_labels_name_the_case(tmp_path, case_dict, over):
    with pytest.raises(ValueError, match="x1"):
        load_cases(write(tmp_path, case_dict(**over)), HOST)

def test_duplicate_case_ids_rejected(tmp_path, case_dict):
    with pytest.raises(ValueError, match="x1"):
        load_cases(write(tmp_path, case_dict(), case_dict()), HOST)
```

- [ ] **Step 3: Run to see them fail**

Run: `.venv/bin/pytest tests/test_cases.py -q`. Expected: FAIL, `No module named 'vce.cases'`.

- [ ] **Step 4: Implement `vce/cases.py`**

Pydantic models. Validation checks every condition: each expected target must be among that condition's targets, or `none`/`ambiguous`; `other` requires `none`; target ids unique per case. The third bad-label test passes because `viewport_only` has no override for an off-screen target.

- [ ] **Step 5: Run to see them pass**

Run: `.venv/bin/pytest -q`. Expected: all pass.

- [ ] **Step 6: Commit**

`git add -A && git commit -m "feat: add case loading and draft cases"`

---

### Task 2: Prompt, schema and reply parsing

**Files:**
- Create: `prompts/route_v1.md`, `prompts/route_schema.json`, `vce/prompt.py`
- Test: `tests/test_prompt.py`

**Interfaces:**
- Consumes: `Case`, `targets_for`
- Produces:
  - `load_prompt(version: str) -> str`
  - `build_schema(target_ids: list[str]) -> dict` (fills the template's target enum with ids + `none`, `ambiguous`)
  - `build_messages(system_prompt: str, case: Case, condition: str) -> list[dict]`
  - `Parsed(route: Literal["command","other"], target: str, confidence: float | None = None)`
  - `parse_reply(raw: str | None, target_ids: list[str]) -> Parsed | None`

- [ ] **Step 1: Write the prompt and schema files**

`prompts/route_v1.md`:

```
You route what a person said while using a web page.

You get a list of targets (things the page or browser can do right now) and an utterance. The utterance is a speech-to-text transcript and may contain recognition errors. Each target has an id, a name, and sometimes a context saying where it is.

Decide:
- route:
  - "command" if the person wants the page or browser to do something now: press, open, go somewhere, scroll, go back, read aloud, send, delete, log out.
  - "other" for anything else: conversation, questions, comments, reading text out loud, talking to someone nearby. If you are unsure, answer "other".
- target:
  - the id of the single target the person means.
  - "none" if the route is "other", or if it is a command but no listed target matches.
  - "ambiguous" if two or more targets with different effects match equally and the utterance does not tell them apart.
- confidence: a number from 0 to 1 for how sure you are.

Use only ids from the list. Reply with JSON only, with the keys route, target and confidence.
```

`prompts/route_schema.json`:

```json
{
  "type": "object",
  "properties": {
    "route": {"type": "string", "enum": ["command", "other"]},
    "target": {"type": "string", "enum": []},
    "confidence": {"type": "number", "minimum": 0, "maximum": 1}
  },
  "required": ["route", "target"],
  "additionalProperties": false
}
```

The user message is JSON: `{"targets": [...], "utterance": "..."}`, targets first. Each target has `id`, `name`, `context` if set, and `in_viewport` only when `flagged`. For `flagged`, append to the system prompt: `Each target has an in_viewport flag. When two or more targets match equally, prefer the one with in_viewport true.`

- [ ] **Step 2: Write the failing tests**

```python
# tests/test_prompt.py
import json
import pytest
from vce.cases import Case
from vce.prompt import load_prompt, build_schema, build_messages, parse_reply

IDS = ["t_a", "t_b"]

def test_schema_enum():
    assert build_schema(IDS)["properties"]["target"]["enum"] == ["t_a", "t_b", "none", "ambiguous"]

@pytest.mark.parametrize("condition,shown", [("whole_page", False), ("viewport_only", False), ("flagged", True)])
def test_viewport_flag_only_in_flagged(case_dict, condition, shown):
    system, user = build_messages(load_prompt("route_v1"), Case(**case_dict()), condition)
    assert ("in_viewport" in json.loads(user["content"])["targets"][0]) is shown
    assert ("in_viewport" in system["content"]) is shown

@pytest.mark.parametrize("raw", [
    '{"route":"command","target":"t_a"}',
    '```json\n{"route":"command","target":"t_a"}\n```',
    '<think>\nhmm\n</think>\n{"route":"command","target":"t_a"}',
])
def test_parses(raw):
    assert parse_reply(raw, IDS).target == "t_a"

@pytest.mark.parametrize("raw", [
    None, "", "sure! t_a", "[]",
    '{"route":"command","target":"t_zzz"}',
    '{"route":"chat","target":"none"}',
    '{"route":"command","target":"t_a","confidence":2}',
    '{"route":"command"}',
])
def test_invalid(raw):
    assert parse_reply(raw, IDS) is None
```

- [ ] **Step 3: Run to see them fail** (`.venv/bin/pytest tests/test_prompt.py -q`, expected: import error)
- [ ] **Step 4: Implement `vce/prompt.py`**. Paths resolve from the repo root, not the working directory. Only a leading think block and one surrounding code fence are stripped.
- [ ] **Step 5: Run to see them pass** (`.venv/bin/pytest -q`)
- [ ] **Step 6: Commit** `feat: add routing prompt, schema and reply parsing`

---

### Task 3: Model config, adapter and probe (milestone 1)

**Files:**
- Create: `models.yaml`, `vce/models.py`, `vce/adapters.py`, `probe.py`
- Test: `tests/test_adapters.py`

**Interfaces:**
- Consumes: `Case`, `targets_for`, `load_prompt`, `build_messages`, `build_schema`, `parse_reply`, `Parsed`
- Produces:
  - `ModelConfig(key, provider: Literal["ollama","openrouter"], base_url, model, api_key_env: str | None = None, tier: str, runs_on: str, quantisation: str | None = None, structured_output: bool = True, logprobs: bool | Literal["unknown"] = "unknown", context_length: int = 4096, max_tokens: int = 256, extra_body: dict = {})`
  - `load_models(path: Path) -> dict[str, ModelConfig]`
  - `make_client(model: ModelConfig) -> openai.OpenAI` (`max_retries=0`, `timeout=120`; raises if `api_key_env` is named but unset)
  - `server_info(model: ModelConfig) -> dict` with `server_version`, `model_digest`, `quantisation` (Ollama `/api/version`, `/api/tags`, `/api/show`; `None` where unavailable)
  - `CallResult` dataclass: `raw_output, reasoning, parsed: Parsed | None, valid: bool, latency_ms: int | None, tokens_in, tokens_out, finish_reason, logprobs_raw: list | None, error: str | None`
  - `openai_chat(client, model, system_prompt: str, case: Case, condition: str, temperature: float, seed: int, sleep=time.sleep) -> CallResult`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_adapters.py
from types import SimpleNamespace
import httpx
import openai
from vce.adapters import openai_chat
from vce.cases import Case
from vce.models import ModelConfig

MODEL = ModelConfig(key="m", provider="ollama", base_url="http://x/v1", model="m", tier="small", runs_on="mac")
DOWN = openai.APIConnectionError(request=httpx.Request("POST", "http://x"))

def reply(content='{"route":"command","target":"t_settings"}', prompt_tokens=100):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop", logprobs=None)],
        usage=SimpleNamespace(prompt_tokens=prompt_tokens, completion_tokens=10))

class Fake:
    def __init__(self, *outcomes):
        self.outcomes, self.calls = list(outcomes), []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
    def create(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

def call(client, case_dict):
    waits = []
    result = openai_chat(client, MODEL, "sys", Case(**case_dict()), "whole_page", 0.0, 0, sleep=waits.append)
    return result, waits

def test_success(case_dict):
    client = Fake(reply())
    result, _ = call(client, case_dict)
    assert result.valid and result.parsed.target == "t_settings" and result.error is None
    assert client.calls[0]["response_format"]["type"] == "json_schema"
    assert client.calls[0]["seed"] == 0

def test_retries_with_backoff(case_dict):
    result, waits = call(Fake(DOWN, DOWN, reply()), case_dict)
    assert result.valid and waits == [2, 4]

def test_gives_up_without_raising(case_dict):
    result, waits = call(Fake(*[DOWN] * 5), case_dict)
    assert result.error and not result.valid and waits == [2, 4, 8, 16]

def test_other_errors_not_retried(case_dict):
    result, waits = call(Fake(RuntimeError("bad request")), case_dict)
    assert "bad request" in result.error and waits == []

def test_no_choices_is_an_error(case_dict):
    result, _ = call(Fake(SimpleNamespace(choices=None, usage=None)), case_dict)
    assert result.error and not result.valid

def test_null_content_is_invalid_not_error(case_dict):
    result, _ = call(Fake(reply(content=None)), case_dict)
    assert result.error is None and not result.valid

def test_possible_truncation_is_an_error(case_dict):
    result, _ = call(Fake(reply(prompt_tokens=3900)), case_dict)
    assert "truncat" in result.error
```

- [ ] **Step 2: Run to see them fail** (expected: import error)
- [ ] **Step 3: Implement `vce/models.py` and `vce/adapters.py`**

Retry `RateLimitError`, `APITimeoutError`, `APIConnectionError`, `InternalServerError`. Time only the successful attempt. Send `logprobs=True, top_logprobs=5` unless `logprobs is False`; store `choices[0].logprobs.content` dumped to plain dicts. Send `response_format` (`json_schema`) only if `structured_output`. Pass `max_tokens` and `extra_body`. Truncation rule: `tokens_in >= 0.9 * context_length` sets `error`. `reasoning` is the message's `reasoning` attribute if present.

- [ ] **Step 4: Run to see them pass** (`.venv/bin/pytest -q`)
- [ ] **Step 5: Write `models.yaml` and `probe.py`**

```yaml
- key: qwen3-1.7b-local
  provider: ollama
  base_url: http://localhost:11434/v1
  model: qwen3:1.7b
  tier: small
  runs_on: mac
  logprobs: unknown
  extra_body: {reasoning_effort: none}
- key: qwen3-8b-local
  provider: ollama
  base_url: http://localhost:11434/v1
  model: qwen3:8b
  tier: mid
  runs_on: mac
  logprobs: unknown
  extra_body: {reasoning_effort: none}
```

`probe.py --model KEY` calls `openai_chat` on case `c001` and prints: error, valid, raw output, whether logprobs came back, whether reasoning is non-empty, tokens in/out, latency, server info.

- [ ] **Step 6: Probe both models and record the findings**

Run: `.venv/bin/python probe.py --model qwen3-1.7b-local`, then the 8b.
Expected: no error, valid `True`, no reasoning, output tokens under 60.
Set `logprobs: true` or `false` from the result. If reasoning is still present, find the setting that disables it, update `extra_body`, and rerun. If the schema is not enforced, set `structured_output: false`. Report anything that cannot be made to work.

- [ ] **Step 7: Commit** `feat: add model config, openai_chat adapter and probe`. **Stop and show the user.**

---

### Task 4: Resumable runner (milestone 4)

**Files:**
- Create: `vce/runner.py`, `run.py`
- Test: `tests/test_runner.py`

**Interfaces:**
- Consumes: `load_cases`, `input_hash`, `load_prompt`, `load_models`, `make_client`, `server_info`, `openai_chat`, `CallResult`
- Produces:
  - `read_records(path: Path) -> list[dict]` (skips unparsable lines with a warning)
  - `run_model(model, client, cases, *, run_id: str, runs_dir: Path, condition: str, repeats: int, temperature: float, prompt_version: str, hardware: str, info: dict, call=openai_chat) -> Path`
  - Record keys: `run_id, case_id, model_key, model, model_digest, quantisation, method, context_condition, repeat, seed, temperature, prompt_version, prompt_sha, input_hash, context_length, started_at, latency_ms, latency_source, raw_output, reasoning, parsed, valid, finish_reason, logprobs_raw, probabilities, tokens_in, tokens_out, error, hardware, server_version`

`logprobs_raw` replaces the brief's `logprob`: keeping the raw tokens means confidence can be derived later without rerunning. `method` is `openai_chat`, `seed` equals `repeat`, `started_at` is UTC ISO 8601, `latency_source` is `measured` or `none`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_runner.py
import pytest
from vce.adapters import CallResult
from vce.cases import Case
from vce.models import ModelConfig
from vce.prompt import Parsed
from vce.runner import run_model, read_records

MODEL = ModelConfig(key="m", provider="ollama", base_url="http://x/v1", model="m", tier="small", runs_on="mac")

def result(error=None):
    parsed = None if error else Parsed(route="command", target="t_settings")
    return CallResult(raw_output=None, reasoning=None, parsed=parsed, valid=error is None, latency_ms=5,
                      tokens_in=1, tokens_out=1, finish_reason="stop", logprobs_raw=None, error=error)

@pytest.fixture
def go(tmp_path, case_dict):
    cases = [Case(**case_dict()), Case(**case_dict(id="x2"))]
    def run(outcome=result, **over):
        calls = []
        def call(client, model, system, case, *args, **kwargs):
            calls.append(case.id)
            return outcome()
        kwargs = dict(run_id="r", runs_dir=tmp_path, condition="whole_page", repeats=2, temperature=0.0,
                      prompt_version="route_v1", hardware="test", info={}, call=call) | over
        return run_model(MODEL, None, cases, **kwargs), calls
    return run

def test_one_record_per_case_and_repeat(go):
    path, calls = go()
    records = read_records(path)
    assert path.name == "r_m.jsonl" and len(records) == 4 and len(calls) == 4
    assert records[0]["parsed"]["target"] == "t_settings" and records[0]["hardware"] == "test"

def test_resume_skips_completed(go):
    go()
    _, calls = go()
    assert calls == []

def test_resume_retries_errors(go):
    go(lambda: result(error="down"))
    path, calls = go()
    assert len(calls) == 4 and len(read_records(path)) == 8

def test_resume_survives_half_written_line(go):
    path, _ = go()
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(lines[:3]) + '\n{"run_id": "r", "case', encoding="utf-8")
    _, calls = go()
    assert len(calls) == 1 and len(read_records(path)) == 4

def test_resume_refuses_changed_settings(go):
    go()
    with pytest.raises(ValueError, match="temperature"):
        go(temperature=0.7)
```

- [ ] **Step 2: Run to see them fail** (expected: import error)
- [ ] **Step 3: Implement `vce/runner.py`**

Done key: `(case_id, context_condition, repeat, input_hash)` with `error is None`. Refuse to resume if `temperature`, `prompt_sha` or `model` differ. Start on a new line if the file does not end with one. Flush after each record. Sequential, no concurrency. Print one progress line per call.

- [ ] **Step 4: Run to see them pass** (`.venv/bin/pytest -q`)
- [ ] **Step 5: Implement `run.py`**

Flags: `--model KEY` (repeatable, required), `--hardware` (default `VCE_HARDWARE` from `.env`, required one way or the other), `--condition` (default `whole_page`), `--repeats` (1), `--temperature` (0), `--run-id` (default `YYYY-MM-DDTHH-MM-SS_<hardware slug>`; pass an old one to resume), `--prompt` (`route_v1`), `--cases` (`cases/cases.jsonl`). Before each model's loop, make one unlogged warm-up call so model loading does not count as latency.

- [ ] **Step 6: Run both models over the cases**

Run: `.venv/bin/python run.py --model qwen3-1.7b-local --model qwen3-8b-local --hardware "M3 Pro 18GB"`
Expected: two files in `runs/`, 26 lines each, no errors.

- [ ] **Step 7: Commit** `feat: add resumable runner and first runs`. **Stop and show the user.**

---

### Task 5: Scorer and README (milestone 5)

**Files:**
- Create: `vce/scoring.py`, `score.py`, `README.md`
- Test: `tests/test_scoring.py`

**Interfaces:**
- Consumes: `load_cases`, `expected_for`, `input_hash`, `read_records`
- Produces: `score(records: list[dict], cases: list[Case]) -> tuple[DataFrame, DataFrame, DataFrame]` (summary, breakdown, failures)

**Rules**

- One summary row per `(run_id, model_key, context_condition)`, with `temperature`, `prompt_version`, `hardware`.
- Per `(case_id, repeat)` the last record without an error wins. Cases left with only errors count in `errors`. Records whose `input_hash` is present and differs count in `stale`. Both are excluded from metrics, as are unknown case ids. `missing` is cases with no scored record.
- Metric cells are strings `k/n (p%)` with one decimal, or `n/a` when n is 0.

| column | numerator | denominator |
| --- | --- | --- |
| `accuracy` | valid, route right, target accepted | all scored |
| `invalid` | not valid | all scored |
| `false_activation` | predicted `command` | expected `other` |
| `missed_command` | predicted `other` | expected `command` |
| `wrong_target` | both `command`, target not accepted | expected `command` |
| `forced_target` | predicted a real id | expected `none` or `ambiguous` |
| `stability` | all repeats gave the same (route, target) | cases with 2+ repeats |

- Invalid replies count as wrong for accuracy and add to no misroute column.
- Also `latency_p50_ms`, `latency_p95_ms` over records with `latency_source == "measured"`.
- Breakdown (columns `run_id, model_key, context_condition, dimension, value, accuracy`): accuracy by `tag`, `screen_type`, `set`, `route` and `kind` (`browser` if every accepted target starts `h_`, `page` for other real ids, `no_target` for `none`/`ambiguous`).
- Failures: one row per wrong record with case id, utterance, expected, got, raw output.

- [ ] **Step 1: Write the failing tests** with a hand-checked run

```python
# tests/test_scoring.py
import pytest
from vce.cases import Case
from vce.scoring import score

@pytest.fixture
def cases(case_dict):
    targets = [{"id": "t_a", "name": "A"}, {"id": "t_b", "name": "B"}]
    labels = {"k1": ("command", "t_a"), "k2": ("other", "none"), "k3": ("command", "ambiguous"),
              "k4": ("command", ["t_a", "t_b"]), "k5": ("command", "t_b"), "k6": ("other", "none")}
    return [Case(**case_dict(id=i, targets=targets, expected={"route": r, "target": t}))
            for i, (r, t) in labels.items()]

def record(case_id, route=None, target=None, **over):
    base = {"run_id": "r", "model_key": "m", "case_id": case_id, "context_condition": "whole_page",
            "repeat": 0, "temperature": 0, "prompt_version": "route_v1", "hardware": "h",
            "latency_ms": 100, "latency_source": "measured", "raw_output": "", "error": None,
            "valid": route is not None, "parsed": {"route": route, "target": target} if route else None}
    return base | over

RUN = [record("k1", error="down"), record("k1", "other", "none"), record("k2", "command", "t_a"),
       record("k3", "command", "t_a"), record("k4", "command", "t_b"), record("k5"),
       record("k6", "other", "none")]

def test_known_answers(cases):
    summary, breakdown, failures = score(RUN, cases)
    row = summary.iloc[0]
    assert row["accuracy"] == "2/6 (33.3%)"
    assert row["invalid"] == "1/6 (16.7%)"
    assert row["false_activation"] == "1/2 (50.0%)"
    assert row["missed_command"] == "1/4 (25.0%)"
    assert row["wrong_target"] == "1/4 (25.0%)"
    assert row["forced_target"] == "2/3 (66.7%)"
    assert row["stability"] == "n/a"
    assert (row["errors"], row["stale"], row["missing"]) == (0, 0, 0)
    assert sorted(failures["case_id"]) == ["k1", "k2", "k3", "k5"]
    assert {"tag", "screen_type", "set", "route", "kind"} >= set(breakdown["dimension"])

def test_stale_and_error_records_excluded(cases):
    row = score([record("k1", "command", "t_a", input_hash="old"), record("k2", error="down")], cases)[0].iloc[0]
    assert (row["stale"], row["errors"], row["missing"], row["accuracy"]) == (1, 1, 6, "n/a")

def test_stability(cases):
    run = [record("k1", "command", "t_a"), record("k1", "command", "t_a", repeat=1),
           record("k2", "other", "none"), record("k2", "command", "t_a", repeat=1)]
    assert score(run, cases)[0].iloc[0]["stability"] == "1/2 (50.0%)"
```

- [ ] **Step 2: Run to see them fail** (expected: import error)
- [ ] **Step 3: Implement `vce/scoring.py`**
- [ ] **Step 4: Run to see them pass** (`.venv/bin/pytest -q`)
- [ ] **Step 5: Implement `score.py`**: optional run file paths (default `runs/*.jsonl`), `--cases`, `--out results`. Writes `summary.csv`, `breakdown.csv`, `failures.csv` and prints the summary transposed (one column per run).
- [ ] **Step 6: Score the real runs**

Run: `.venv/bin/python score.py`
Expected: one column per model. Hand-check three failures against `runs/`.

- [ ] **Step 7: Write `README.md`**: setup on macOS and Windows, the three commands, how to add a model, resume, the probe findings, and that the logs may not support claims about effectiveness for people with ALS/MND.
- [ ] **Step 8: Commit** `feat: add scorer and README`. **Stop and show the user.**

---

## Later plans (not this one)

More models including OpenRouter (milestone 6), more cases and 60/150-target screens (7), confidence and calibration with plots (8), Jev and manual import (9), cost, shortlist, app set and viewport round (10).
