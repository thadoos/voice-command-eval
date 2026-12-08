# voice-command-eval

Measures how well a model routes a spoken utterance on a web page: is it a command, and if so for which target?

Results come from synthetic cases under simulated conditions. They do not support claims about effectiveness for people with ALS/MND.

Background: [brief](docs/brief.md), and [design](docs/superpowers/specs/2026-12-07-voice-command-eval-design.md), which overrides the brief where they differ.

## Setup

Needs Python 3.11 or newer and [Ollama](https://ollama.com) with the models in `models.yaml` pulled.

macOS:

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
cp .env.example .env
```

Windows:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
copy .env.example .env
```

The machine is detected (for example `M3 Pro 18GB`, or the NVIDIA card). To name it yourself, use `--hardware` or `VCE_HARDWARE` in `.env`. Hosted models are not tied to a machine, so their runs have none. API keys also go in `.env`, which is git-ignored.

If you get a connection error, start the model server with `serve.py` (see [Adding a model](#adding-a-model)).

## Commands

On Windows, use `.venv\Scripts\python` in place of `.venv/bin/python`.

To type just `python`, activate the environment once per terminal window (on Windows: `.venv\Scripts\activate`). Type `deactivate` to leave it.

```bash
source .venv/bin/activate
```

Every script lists its options with `--help`.

Send one case to one model and see the raw reply:

```bash
.venv/bin/python probe.py --model qwen3-8b-local --case c013
```

Run models over every case, writing one log per model to `runs/`. With no `--model`, you pick from a list (`1,3`, `1-3` or `all`):

```bash
.venv/bin/python run.py
```

Or name them:

```bash
.venv/bin/python run.py --model qwen3-1.7b-local --model qwen3-8b-local
```

Check that every screen fits the context window (optional, no results are logged). With no `--model`, you pick from every model you have pulled, including ones not run yet:

```bash
.venv/bin/python check.py
```

Score every log, writing tables and `results/report.html` (no model is called):

```bash
.venv/bin/python score.py
```

Open the report (on Windows: `start results\report.html`):

```bash
open results/report.html
```

Run the tests:

```bash
.venv/bin/pytest
```

### run.py options

| option | default |
| --- | --- |
| `--model` | pick from a list; repeat the option to name several |
| `--hardware` | `VCE_HARDWARE`, else detected |
| `--condition` | `flagged` (also `viewport_only`, `whole_page`, or `all`) |
| `--repeats` | 1 |
| `--temperature` | 0 |
| `--fresh` | off |
| `--prompt` | `route_v2` |
| `--jev-prompt` | `jev_v1` (Jev only) |
| `--cases` | `cases/cases.jsonl` |

`--condition` sets which targets the model is sent. The browser commands are always sent, and each condition is its own setup with its own column in the report. `all` runs the three below in turn.

| `--condition` | targets sent | told what is on screen |
| --- | --- | --- |
| `viewport_only` | on screen only | no |
| `whole_page` | all | no |
| `flagged` | all | yes, and to prefer on-screen ones when tied |

### score.py options

| option | default |
| --- | --- |
| log files, e.g. `runs/<file>.jsonl` | every log in `runs/` |
| `--cases` | `cases/cases.jsonl` |
| `--out` | `results/` |

### probe.py options

| option | default |
| --- | --- |
| `--model` | required |
| `--case` | `c001` |

### Reusing results

`run.py` only makes the calls that are missing: new or edited cases, extra repeats, and calls that failed. A result is only reused for exactly the same request. A model that cannot be reached is skipped. So running the same command again also resumes an interrupted run. Editing a label needs no rerun, just `score.py`.

Everything for a model is run again if its version or settings, the temperature, the prompt, the context condition, the hardware label or the Ollama version changes. Use `--fresh` to force it, for example for a hosted model that may have changed without notice.

Each run adds a new log to `runs/` holding only its new calls. Logs are never edited.

## The report

Open `results/report.html` in a browser. It is a single file, so it can be sent to someone else.

- **Compare** (opens first): one machine and context at a time - accuracy against latency, a sortable score table, scores by model size and accuracy by case group. Hosted models have no machine and appear beside whichever is selected. "Filter models" applies; the "Mode" toggles and "Sort" do not. For setups with prices, it also plots accuracy against estimated cost per run (one pass over all cases) or per call, following the Context choice. Hovering a model in a chart highlights its series and fades the rest, and over a point or its label a tooltip shows the exact values.
- **Results:** every case against every setup. Click a row for the screen's targets and each raw reply. Filter to misses or disagreements, or by tag.
- **Metrics:** all scores, and accuracy split by route, target kind, screen type, screen size, noise, tag and set.
- "Filter models" picks which setups are shown, grouped by model family, version, then size and machine. The "Mode" toggles choose which context conditions are shown, starting on `flagged` (when there are flagged results); none selected means all. "Clear filters" resets the models and case filters, and returns the mode to that default.
- When results come from more than one prompt, "Prompt" picks which to show (newest by default). Jev has its own question wording, so it is shown beside whichever is selected.
- "Not run" lists cases no shown setup has answered. Before any runs, the report still lists every case, for checking labels.
- "Sort" orders the columns by model (default), most correct (incomplete setups last) or fastest (times only compare fairly within one machine).
- Wide tables scroll by dragging, the arrow buttons or Shift + mouse wheel.
- "Full screen" shows the results table across the whole screen. Press Escape to leave.

| tone | meaning |
| --- | --- |
| sage, Right | correct |
| sand, Nothing run | wrong, but no command would have run |
| clay, Wrong action | a target would have run that should not have |

A **setup** is one model run one way. "Best" is only given to a setup that has run every case, with no failures and the same number of repeats each.

## Reading the scores

| column | meaning | out of |
| --- | --- | --- |
| `accuracy` | an accepted target and the right route (either route for `none`) | all scored |
| `invalid` | reply did not follow the schema | all scored |
| `false_activation` | ran a command when the person did not give one (the worse error) | expected `other` |
| `missed_command` | ignored a command | expected `command`, except where only `none` is accepted |
| `wrong_target` | knew it was a command, picked the wrong target | expected `command` |
| `forced_target` | picked a target when the answer was `none` or `ambiguous` | those cases |
| `stability` | same answer on every repeat | cases run 2+ times |

One column per setup. `errors` are calls that failed, `stale` are results whose case has since been edited and not rerun, and neither is scored. `missing` are cases never attempted. Compare latency only within one machine.

The estimated cost (`cost_usd`) is the paid-tier price of every logged call of a setup, at the prices in `models.yaml`, so reruns add up. Warm-up and set-up calls are not logged, and it is blank for models without prices.

`results/failures.csv` lists every wrong answer. `results/breakdown.csv` splits accuracy by tag, screen type, screen size (page targets), noise, set, route and target kind.

## Cases

One case per line in `cases/cases.jsonl`. Each names a `screen`, a file in `cases/screens/` holding its `screen_type`, `scroll_y` and targets. A different scroll position is a different screen. The browser commands in `cases/host_commands.json` are added to every case.

- `expected.route` is `command` or `other`. `other` always has target `none`.
- `expected.target` is a target id, `none`, `ambiguous`, or a list where any member is right (duplicates that do the same thing).
- `expected_by_condition` overrides `expected` for a context condition, for example when the target is off screen under `viewport_only`.
- `review: true` marks a debatable label.

## Adding a model

**Ollama:** `ollama pull <tag>`, then run `run.py` with no `--model` and pick it. It is tried on one case, and its settings are appended to `models.yaml`. A model that cannot give a valid reply, or whose thinking cannot be turned off, is not added.

**Hosted (OpenRouter), by hand:**

1. Add an entry to `models.yaml` with `provider: openrouter`, `base_url: https://openrouter.ai/api/v1` and `api_key_env: OPENROUTER_API_KEY`.
2. Run `probe.py` and set `logprobs` from the result. If the reply is not valid, try `structured_output: false`. If reasoning is present, adjust `extra_body`.

**Google Gemini:** put `GEMINI_API_KEY` in `.env`, then run:

```bash
python add_google.py
```

It lists the Gemini text models your key can use. Each one you pick is tried on one case with the least thinking it accepts, then added to `models.yaml`, and `run.py` shows it as hosted. You can also enter its input and output prices (USD per 1M tokens, from Google's pricing page) for the cost estimate; edit `models.yaml` when prices change. Latency includes network time, so do not compare it with local models, and thinking cannot be turned off on Gemini 3 and 4.

**Jev (TypeSafe):** put `TYPESAFE_API_KEY` in `.env`, then run:

```bash
python run.py --model jev-1.14
```

Jev is a classifier, not a chat model, so it gets questions instead of a prompt; `--prompt` does not apply to it. The default design, `prompts/jev_v1.json`, asks:

- `is_command`: is this a command? Only above 0.5 is it one, otherwise the target is `none`.
- `target`: a choice of the sent ids, `none` or `ambiguous`.

`--jev-prompt jev_v2` and `jev_v3` are experimental and did not beat v1 on the current cases. v2 asks `actionable`, `ambiguous` and `target` separately; v3 is the same with narrower `actionable` wording. The logged confidence is our own estimate (the product of the probabilities behind the answer, or 1 minus the first one for no command), and the raw probabilities are logged beside it. Input costs USD 0.042 per 1M tokens and output is free. Latency includes network time.

A prompt too long for the context window must never be scored:

- **Ollama** silently cuts it, so `run.py` runs nothing unless the window is at least 8192 (see below). `check.py` asks Ollama whether every screen's prompt fits; run it after adding screens, targets or a model, or changing the prompt. The window used is recorded in each run.
- **Other providers:** set `context_length` (default 4096). A call that uses 90% or more of it is logged as an error.

Start Ollama with the larger window by quitting the Ollama app and running this in its own terminal (on Windows: `.venv\Scripts\python serve.py`). Leave it open while you run models; Ctrl+C stops it.

```bash
.venv/bin/python serve.py
```

It uses 8192; `--context-length` changes that. The setting lasts only while it runs. `ollama ps` shows the window in use.

## Confirmed so far

2026-12-07, Ollama 0.40.21, `qwen3:1.7b` and `qwen3:8b` (Q4_K_M): the reply schema is enforced, token log probabilities are returned, and `reasoning_effort: none` turns thinking off.
