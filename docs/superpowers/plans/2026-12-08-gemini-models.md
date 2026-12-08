# Gemini Models Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Register Gemini models picked from a live list, and estimate what their logged calls cost.

**Architecture:** A new root script `add_google.py` lists models through Google's OpenAI-compatible endpoint and reuses `parse_selection`, `set_up` and `append_model` from `vce/picker.py`. Registered models run through the existing adapter. `score.py` multiplies logged tokens by optional prices in `models.yaml`.

**Tech Stack:** Python >=3.11, `openai` 3.65.0, pydantic, pytest.

**Spec:** `docs/superpowers/specs/2026-12-08-gemini-models-design.md`

## Global Constraints

- No new dependencies. No real API calls in tests.
- Base URL: `https://generativelanguage.googleapis.com/v1beta/openai/`
- Key: `GEMINI_API_KEY`, from `.env`. Never printed, logged or committed.
- Prices are USD per 1M tokens, fields `input_price` and `output_price`.
- Never use the em dash; use `-`.
- Work on the current branch. No co-author line in commits.

## Review Focus

1. Rate limit while setting up a model: that model is not added, the reason is shown, the next pick still runs (Task 2).
2. Bad key when listing: a one-line message, no traceback (Task 2).
3. Price typed as `abc`, `-1` or `$0.30`: the first two are asked again, the last is accepted (Task 2).
4. Records from a model with no price, or no longer in `models.yaml`: scoring works, cost is blank (Task 3).
5. Every Gemini model already registered: says so and exits cleanly (Task 2).

---

### Task 1: Config fields and thinking-inclusive token count

**Files:**
- Modify: `vce/models.py:15-30` (`ModelConfig`), `vce/adapters.py` (`_read_response`, about line 97)
- Test: `tests/test_models.py`, `tests/test_adapters.py`

**Interfaces:**
- Produces: `ModelConfig.provider` accepts `"gemini"`; `ModelConfig.input_price: float | None = None` and `output_price: float | None = None` (both `>= 0`), declared last in the class; `CallResult.tokens_out` includes thinking tokens.

- [ ] **Step 1: Write the failing tests** (add any missing imports)

`tests/test_models.py`:

```python
def test_gemini_entry_with_prices():
    config = ModelConfig(key="g", provider="gemini", base_url="x", model="gemini-x", tier="hosted",
                         runs_on="hosted", input_price=0.3, output_price=2.5)
    assert (config.input_price, config.output_price) == (0.3, 2.5)
    with pytest.raises(ValueError):
        ModelConfig(**config.model_dump() | {"input_price": -1})
```

`tests/test_adapters.py`:

```python
@pytest.mark.parametrize("total,out", [(500, 400), (None, 20)])
def test_tokens_out_counts_thinking(total, out):
    choice = SimpleNamespace(message=SimpleNamespace(content='{"route":"other","target":"none"}'),
                             finish_reason="stop", logprobs=None)
    usage = SimpleNamespace(prompt_tokens=100, completion_tokens=20, total_tokens=total)
    model = ModelConfig(key="g", provider="gemini", base_url="x", model="gemini-x", tier="hosted",
                        runs_on="hosted", context_length=32768)
    result = _read_response(SimpleNamespace(choices=[choice], usage=usage), model, ["t_settings"], 5)
    assert (result.tokens_in, result.tokens_out) == (100, out)
```

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_models.py tests/test_adapters.py -v` - expect the new tests to FAIL.

- [ ] **Step 3: Implement.** Widen the `provider` literal and add the two fields with `Field(default=None, ge=0)`. In `_read_response`, `tokens_out` is `total_tokens - prompt_tokens` when `getattr(usage, "total_tokens", None)` is set, else `completion_tokens`.

- [ ] **Step 4: Run** `.venv/bin/pytest -q` - expect all PASS.

- [ ] **Step 5: Commit**

```bash
git add vce/models.py vce/adapters.py tests/test_models.py tests/test_adapters.py docs/superpowers
git commit -m "feat: allow gemini models and count thinking tokens"
```

---

### Task 2: `add_google.py`

**Files:**
- Create: `add_google.py`, `tests/test_add_google.py`
- Modify: `.env.example`, `README.md` (the "Adding a model" section)

**Interfaces:**
- Consumes: Task 1's fields; `parse_selection(text, count) -> list[int]`, `set_up(config, case, system_prompt) -> tuple[ModelConfig | None, str]`, `append_model(path, config)` from `vce.picker`; `load_models`, `load_cases(path, host_path)`, `load_prompt(DEFAULT_PROMPT)`.
- Produces, in `add_google.py`:
  - `GEMINI_URL: str`, `ROOT: Path`, `MODELS: Path = ROOT / "models.yaml"`
  - `list_models(api_key: str) -> list[str]` - `client.models.list()` ids, `max_retries=0`, `timeout=30`
  - `text_models(ids: list[str], registered: set[str]) -> list[str]`
  - `new_config(model_id: str, taken: set[str]) -> ModelConfig`
  - `try_model(config, case, system_prompt, attempt=set_up) -> tuple[ModelConfig | None, str]`
  - `ask_price(label: str, ask=input) -> float | None`
  - `main() -> None`

- [ ] **Step 1: Write the failing tests** in `tests/test_add_google.py`

```python
import sys

import openai
import pytest

import add_google
from vce.models import load_models


def test_text_models_keeps_only_new_text_gemini():
    ids = ["models/gemini-3.8-flash", "models/gemini-3.5-flash-lite", "models/gemini-embedding-001",
           "models/gemini-3.8-flash-image", "models/gemini-3.8-flash-tts", "models/gemini-4-live",
           "models/gemini-omni-1.2-flash", "models/gemini-decision-1", "models/veo-3.1", "models/gemma-4"]
    assert add_google.text_models(ids, {"gemini-3.8-flash"}) == ["gemini-3.5-flash-lite"]


def test_new_config():
    config = add_google.new_config("gemini-x", taken={"gemini-x"})
    assert (config.key, config.model, config.provider) == ("gemini-x-2", "gemini-x", "gemini")
    assert (config.base_url, config.api_key_env) == (add_google.GEMINI_URL, "GEMINI_API_KEY")
    assert (config.tier, config.runs_on, config.context_length, config.max_tokens) == ("hosted", "hosted", 32768, 2048)


def attempts(works=lambda config: False, error="BadRequestError: no"):
    seen = []

    def attempt(config, case, system_prompt):
        seen.append((config.structured_output, config.extra_body["reasoning_effort"]))
        return (config, "ok") if works(config) else (None, f"the call failed: {error}")

    config, message = add_google.try_model(add_google.new_config("gemini-x", set()), None, "sys", attempt=attempt)
    return config, message, seen


def test_try_model_takes_the_lowest_thinking_accepted():
    config, message, seen = attempts(lambda c: c.extra_body["reasoning_effort"] == "minimal")
    assert config.extra_body == {"reasoning_effort": "minimal"} and "minimal" in message
    assert seen == [(True, "none"), (True, "minimal")]


def test_try_model_drops_the_schema_last():
    config, _, seen = attempts(lambda c: not c.structured_output)
    assert config.structured_output is False and len(seen) == 4


def test_try_model_stops_on_a_rate_limit():
    config, message, seen = attempts(error="RateLimitError: slow down")
    assert config is None and "slow down" in message and len(seen) == 1


@pytest.mark.parametrize("typed,price", [([""], None), (["0.3"], 0.3), (["$0.30"], 0.3), (["abc", "-1", "2"], 2.0)])
def test_ask_price(typed, price):
    queue = list(typed)
    assert add_google.ask_price("input", ask=lambda prompt: queue.pop(0)) == price
    assert not queue


@pytest.fixture
def script(monkeypatch, tmp_path):
    path = tmp_path / "models.yaml"
    path.write_text("- {key: a-local, provider: ollama, base_url: x, model: a, tier: mid, runs_on: mac}\n",
                    encoding="utf-8")
    monkeypatch.setattr(add_google, "MODELS", path)
    monkeypatch.setattr(add_google, "load_dotenv", lambda *args: None)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(add_google, "list_models", lambda key: ["models/gemini-a", "models/gemini-b"])
    return path


def test_main_adds_what_works_and_carries_on(script, monkeypatch, capsys):
    monkeypatch.setattr(add_google, "try_model", lambda config, *args:
                        (None, "RateLimitError") if config.model == "gemini-a" else (config, "ok"))
    typed = ["all", "0.3", "2.5"]
    monkeypatch.setattr("builtins.input", lambda prompt: typed.pop(0))
    add_google.main()
    models = load_models(script)
    assert list(models) == ["a-local", "gemini-b"]
    assert (models["gemini-b"].input_price, models["gemini-b"].output_price) == (0.3, 2.5)
    assert "gemini-a not added: RateLimitError" in capsys.readouterr().out


def test_main_with_nothing_new(script, monkeypatch, capsys):
    monkeypatch.setattr(add_google, "list_models", lambda key: [])
    add_google.main()
    assert "nothing new" in capsys.readouterr().out


def test_main_without_a_key(script, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    with pytest.raises(SystemExit, match="GEMINI_API_KEY"):
        add_google.main()


def test_main_with_a_bad_key(script, monkeypatch):
    def refuse(key):
        raise openai.OpenAIError("API key not valid")

    monkeypatch.setattr(add_google, "list_models", refuse)
    with pytest.raises(SystemExit, match="cannot list models: API key not valid"):
        add_google.main()
```

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_add_google.py -v` - expect FAIL, `No module named 'add_google'`.

- [ ] **Step 3: Implement `add_google.py`**, following the layout of `run.py` (docstring, `ROOT`, `main`).
  - `text_models`: strip `models/`; keep ids starting `gemini-`; drop those matching `-(embedding|image|tts|audio|live|omni|decision|robotics|computer-use)(-|$)` and those in `registered`; sorted, no duplicates.
  - `new_config`: key is the model id, with `-2`, `-3` ... if taken.
  - `try_model`: for `structured_output` in `(True, False)`, for effort in `("none", "minimal", "low")`: call `attempt` with a `model_copy` setting both (`extra_body={"reasoning_effort": effort}`). Return the first success, appending `, thinking {effort}` to its message. Return at once on a failure whose message lacks `BadRequestError`.
  - `ask_price`: blank returns `None`; strip a leading `$`; ask again until a number `>= 0`. The prompt names the label and "USD per 1M tokens, Enter to skip".
  - `main`, in order: `load_dotenv(ROOT / ".env")`; `sys.exit` if no key ("set GEMINI_API_KEY in .env") or stdin is not a terminal; list, turning `openai.OpenAIError` into `sys.exit(f"cannot list models: {error}")`; `registered` is the model ids of `gemini` entries; print "nothing new to add" and return if empty; print a numbered list; ask until `parse_selection` accepts (Enter quits); for each pick call `try_model` with `cases[0]`, print `"{id} not added: {message}"` or ask both prices (`input`, `output`), `append_model(MODELS, config)` and print `"added {key} to models.yaml ({message})"`.
  - Pass the builtin `input` at call time (`ask_price(label, ask=input)`), so tests can replace it.

- [ ] **Step 4: Run** `.venv/bin/pytest -q` - expect all PASS.

- [ ] **Step 5: Docs.** Add `GEMINI_API_KEY=` to `.env.example`. In `README.md` under "Adding a model", add a **Google Gemini** paragraph: put the key in `.env`, run `python add_google.py`, pick, optionally enter prices from Google's pricing page (edit `models.yaml` when prices change), then `run.py` as usual. Note that latency includes network time and thinking cannot be turned off on Gemini 3 and 4.

- [ ] **Step 6: Commit**

```bash
git add add_google.py tests/test_add_google.py .env.example README.md
git commit -m "feat: add script to register Google models"
```

---

### Task 3: Estimated cost in `score.py` and the report

**Files:**
- Modify: `vce/scoring.py` (`SUMMARY_COLUMNS`, `Group`, `select`, `score`), `score.py`, `vce/report.py:15` (`METRICS`), `vce/report_assets/report.js:41` (`METRIC_ROWS`), `README.md`
- Test: `tests/test_scoring.py`, `tests/test_report.py`

**Interfaces:**
- Consumes: `ModelConfig.input_price`, `ModelConfig.output_price`.
- Produces: `Group.records: list[dict]` (every record of the setup); `score(records, cases, prices: dict[str, tuple[float, float]] | None = None)`; summary column `cost_usd`, last, rounded to 4 places.

- [ ] **Step 1: Write the failing tests**

`tests/test_scoring.py`:

```python
def test_cost_counts_every_logged_call(cases):
    used = {"tokens_in": 1_000_000, "tokens_out": 100_000}
    run = [record("k1", "command", "t_a", **used), record("k2", error="cut", **used), record("k3", error="refused")]
    assert score(run, cases, {"m": (0.30, 2.50)})[0].iloc[0]["cost_usd"] == 1.1


@pytest.mark.parametrize("prices", [None, {"another": (1, 1)}])
def test_cost_is_blank_without_a_price(cases, prices):
    run = [record("k1", "command", "t_a", tokens_in=10, tokens_out=5)]
    assert pd.isna(score(run, cases, prices)[0].iloc[0]["cost_usd"])


def test_cost_is_blank_without_token_counts(cases):
    assert pd.isna(score([record("k1", "command", "t_a")], cases, {"m": (1, 1)})[0].iloc[0]["cost_usd"])
```

`tests/test_report.py`:

```python
def test_report_carries_the_cost(cases):
    run = [record("k1", "command", "t_a", tokens_in=1_000_000, tokens_out=100_000)]
    data = build_data(run, cases, score(run, cases, {"m": (0.30, 2.50)})[0])
    assert data["setups"][0]["metrics"]["cost_usd"] == 0.55
```

(If that file's `record` helper uses another `model_key` than `m`, key the price on it.)

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_scoring.py tests/test_report.py -v` - expect the new tests to FAIL.

- [ ] **Step 3: Implement.**
  - Cost is the sum over `group.records` of `(tokens_in or 0) * input + (tokens_out or 0) * output`, divided by 1e6. `None` if the model has no price or no record has `tokens_in`.
  - `score.py` builds `prices` from `load_models(ROOT / "models.yaml")`, only for entries with both prices, and passes it to `score`.
  - Add `"cost_usd"` to `METRICS`, and `["cost_usd", "Estimated cost, paid tier (USD)"]` to `METRIC_ROWS`.
  - `README.md`: one line saying the cost is the paid-tier price of every logged call of a setup (reruns add up), without warm-up or set-up calls.

- [ ] **Step 4: Run** `.venv/bin/pytest -q` - expect all PASS. Then `.venv/bin/python score.py --out "$(mktemp -d)"` - expect exit 0 and a blank `cost_usd` for the local models.

- [ ] **Step 5: Commit**

```bash
git add vce/scoring.py score.py vce/report.py vce/report_assets/report.js README.md tests/test_scoring.py tests/test_report.py
git commit -m "feat: estimate the cost of logged calls"
```

---

## After the tasks (needs the user's key)

- Run `.venv/bin/python add_google.py`, then `.venv/bin/python probe.py --model <key>`. Check the reply is valid, and compare `tokens_out` with AI Studio's usage to confirm thinking is counted.
