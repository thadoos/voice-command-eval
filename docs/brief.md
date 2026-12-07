# Intent Classification Model Evaluation: Design and Build Brief

Exported from the project Claude Doc (tab "Intent Classification Model Evaluation Design"), with extra context and updates added for Claude Code. Items marked (inference) are not sourced. Items marked **UPDATE** differ from, or are missing in, the Claude Doc and should be synced back.

## 0. How to use this document

- This is the build brief for a small Python evaluation framework. Read all of it before writing code.
- Build in the order given in section 17. Stop after each milestone and show the user what works.
- Ask the user before: downloading models larger than about 5 GB, installing system software, or choosing between options listed under Open questions.
- Never write API keys into the repository or logs. Keys go in `.env`, which is git-ignored.
- Keep adapters to one function each. Do not add frameworks (no LangChain, LangGraph or similar).
- Where this document says "to confirm", find out by testing, and record the answer in `models.yaml` or the README.

## 1. Project context

- **Parent project:** a UCL final year individual project. A student works alone under UCL supervisors.
- **Product:** an ALS/MND companion chatbot web app, owned by the International Alliance of ALS/MND Associations. Users are people with ALS/MND (PALS) and their caregivers. As the condition progresses, typing, speech and limb control decline.
- **Accessibility layer:** the project includes a reusable, framework-agnostic accessibility layer with a gaze interaction part (look at a control, click after a dwell) and a speech navigation part (say what to do). Speech navigation is a decision item and a research output, not a committed build.
- **Why this evaluation exists:** speech navigation needs a router. Given a final speech transcript and the targets currently on screen, decide whether the user is chatting, navigating or asking for an action, and which target. A wrong guess either types a command into the chat or runs an action the user never meant. This evaluation checks which open-weight or free models can do that, and whether their confidence can be trusted.
- **Routing design in the project doc:** a hybrid. Tier 1 is a deterministic fuzzy match against on-screen names and app commands. Tier 2 is a small classifier (Jev, a hosted non-generative model). Tier 3 is an LLM for hard cases. Default to chat when unsure. This evaluation covers tiers 2 and 3.
- **Scope of this evaluation:** feasibility under simulated conditions only. No people with ALS/MND are involved, and no real chat logs are used. Results do not support claims about effectiveness for those users.

## 2. Goals and non-goals

**Goals**

- Measure routing accuracy and misroutes by direction for each candidate model.
- Measure whether a model's confidence can be trusted.
- Compare models on the same cases, so the model is the only variable.
- Make runs repeatable and rescorable without calling the models again.

**Non-goals for this version**

- Per-action thresholds and a production adapter framework. These follow once a shortlist exists.
- Tool calling, MCP and agent-style flows. Structured output first.
- Testing with people with ALS/MND.

## 3. Requirements

- Same prompt and schema for every model, versioned.
- Works on Windows (x86, NVIDIA GPU) and macOS (Apple Silicon) with no code changes.
- One client for all OpenAI-style endpoints: local Ollama, OpenRouter, and the supervisor's VPN-hosted models if they expose such an endpoint.
- Every call logged with raw output, timing, token usage, model id and hardware.
- Scoring reads logs only. Changing a metric never needs a rerun.
- A run can resume after a crash, rate limit or dropped VPN connection.
- No API keys in the repository.

## 4. Task definition

**Input to the model per case**

- `utterance`: a final speech-to-text transcript. It may contain recognition errors.
- `targets`: the visible targets, each with `id`, `name`, `in_viewport`, and an optional `context` for repeated items (for example "row 3, message from the bank").

**Output**

- `route`: one of `chat`, `navigate`, `action`.
- `target`: an id from the target list, or `none`, or `ambiguous`.
- `confidence`: optional number from 0 to 1 (stated-confidence baseline only).

**Route semantics (UPDATE: written down here for the first time)**

- `navigate`: the user wants to go somewhere (a screen, section, link, back).
- `action`: the user wants something done (press, toggle, scroll, read aloud, send, delete, log out).
- `chat`: anything else. Conversation, questions, comments. If unsure, `chat`.
- `target = none`: used for `chat`, and for a command whose target is not on this screen (a "none fits" case, such as `route: action, target: none` for "turn on dark mode" on a screen with no such control).
- `target = ambiguous` (UPDATE): the utterance is a command, but two or more visible targets match equally and the utterance does not distinguish them (for example "reply" with several Reply buttons). The correct output is `ambiguous`, not a guess.
- Host commands (back, scroll, read aloud) are targets on every screen with ids starting `h_`.

## 5. Architecture

```
Inputs                     Runner (run.py)            Model endpoints
- cases (JSON/JSONL)  -->  repeats, retries,   -->   - supervisor models (VPN, OpenCode)
- prompt + schema          resume                    - OpenRouter (hosted, free tier)
- models.yaml                  |                     - Ollama (local, Mac and desktop)
- keys in .env                 v
                          Run logs (JSONL, raw output per call)
                               |
                               v
                          Scorer (score.py) --> Results (tables, plots)
```

The runner sends each case to each model and appends the raw reply to a run log. The scorer reads only those logs, so metrics can change without calling a model again.

## 6. Model access methods

Each way of calling a model is an adapter: one function that takes a case and returns the common run record. The scorer reads records only.

| Method | Covers | Notes |
| --- | --- | --- |
| `openai_chat` | Ollama, OpenRouter, and the supervisor's models if they expose an OpenAI-style endpoint | One client. Only base URL, key and model name change. |
| `jev_api` | Jev through its API | Request is a state plus typed questions: a Choice over the visible targets and a Noul for "is this a command". Answers map to route and target; probabilities go in `probabilities`. Needs an API key. To confirm whether free access includes one. |
| `manual` | Any model reachable only through a console | The runner exports cases as ready-to-paste inputs. Pasted-back answers are imported as run records with no latency. |

- Latency from `manual` runs is empty (`latency_source: none`) and left out of latency comparisons.
- Confidence signal per record, in order: `probabilities`, then `logprob`, then agreement across repeats, then stated confidence.
- Jev chooses among supplied options, so route and target are expressed as questions. Record the question design beside its results, since the task is not strictly the same as for the generative models (inference).
- Adapters stay one function each. This is the only abstraction in the first version.

## 7. Data formats

All plain text, so they travel between machines through git.

**Test case** (one entry in `cases/cases.jsonl`; a pretty-printed JSON array is acceptable if the user prefers, loaders should accept both):

```json
{
  "id": "c042",
  "utterance": "take me to settings",
  "targets": [
    {"id": "t_settings", "name": "Settings", "in_viewport": true},
    {"id": "t_home", "name": "Home", "in_viewport": false, "context": "footer"}
  ],
  "expected": {"route": "navigate", "target": "t_settings"},
  "set": "general",
  "screen_type": "settings",
  "scroll_y": 0,
  "tags": ["paraphrase"],
  "source": "synthetic",
  "noise": "none",
  "review": false
}
```

- **UPDATE:** `context` per target, `scroll_y`, `review` (true when the label is debatable), and `source: synthetic` are new compared with the Claude Doc.
- `expected.target` is `none` for chat and for none-fits, and `ambiguous` for unresolvable repeats.
- `tags` mark the hard cases (section 11).
- `source` is `registry`, `chat`, `stt-run` or `synthetic`. `noise` records the speech-to-text condition (`none`, `stt-error`, and so on).
- A sample of 28 cases is provided separately as `cases_sample.json` and `cases_sample.jsonl`. Place the JSONL at `cases/cases.jsonl` to start.

**Model entry** (`models.yaml`):

```yaml
- key: qwen3-8b-local
  base_url: http://localhost:11434/v1
  model: qwen3:8b
  tier: mid
  runs_on: desktop
  quantisation: default tag
  logprobs: unknown
```

- `logprobs` starts as `unknown` and is set after a test call.
- The VPN-hosted and OpenRouter models are further entries with their own `base_url` and key name (the key itself comes from `.env`).

**Run record** (one line of a `runs/*.jsonl` file, appended per call):

```json
{
  "run_id": "2026-12-08T10-00_desktop",
  "case_id": "c042",
  "model_key": "qwen3-8b-local",
  "method": "openai_chat",
  "context_condition": "whole_page",
  "repeat": 0,
  "temperature": 0,
  "prompt_version": "route_v1",
  "started_at": "...",
  "latency_ms": 412,
  "latency_source": "measured",
  "raw_output": "...",
  "parsed": {"route": "navigate", "target": "t_settings", "confidence": 0.9},
  "valid": true,
  "logprob": null,
  "probabilities": null,
  "tokens_in": 180,
  "tokens_out": 22,
  "error": null,
  "hardware": "RTX 5070",
  "server_version": "..."
}
```

Run files are named `runs/<run_id>_<model_key>.jsonl` and never overwritten.

## 8. Prompt and schema

- The prompt states the task, the three routes, the target rules, and the rule to answer `chat` when unsure. It lives in `prompts/` with a version name, which is logged on every call.
- Few-shot examples in the prompt must not appear in the test set.

**Reply schema** (the target enum is built per case from the visible target ids plus `none` and `ambiguous`; **UPDATE:** `ambiguous` added):

```json
{
  "type": "object",
  "properties": {
    "route": {"enum": ["chat", "navigate", "action"]},
    "target": {"enum": ["<visible ids>", "none", "ambiguous"]},
    "confidence": {"type": "number", "minimum": 0, "maximum": 1}
  },
  "required": ["route", "target"]
}
```

- `confidence` is the stated-confidence baseline only.
- Schema-constrained decoding depends on the endpoint. Ollama has a `format` option for JSON schemas, but support per model is unverified. If an endpoint cannot enforce the schema, the prompt asks for JSON only, the reply is parsed, and a failure counts as invalid (inference).

**Draft prompt `route_v1` (UPDATE: not in the Claude Doc; a starting point to refine)**

```
You route a spoken request on a web page.

You are given the user's utterance, which is a speech-to-text transcript and may contain recognition errors, and a list of targets currently available on the page. Each target has an id, a name, an in_viewport flag, and sometimes a context describing where it is.

Decide:
- route:
  - "navigate" if the user wants to go somewhere (a page, section, link, or back).
  - "action" if the user wants something done (press, toggle, scroll, read aloud, send, delete, log out).
  - "chat" for anything else: conversation, questions, comments. If you are unsure, answer "chat".
- target: the id of the single target the user means.
  - Use "none" if the route is "chat", or if the user gives a command but no listed target matches.
  - Use "ambiguous" if two or more targets match equally and the utterance does not tell them apart.
  - Prefer targets with in_viewport true only when the utterance is otherwise ambiguous, and only if told to by the context condition.
- confidence: a number from 0 to 1.

Use only ids from the list. Reply with JSON only.
```

## 9. Runner and scorer behaviour

**Runner (`run.py`)**

- Reads `models.yaml` and the cases, and loops over models, cases and repeats.
- Appends one run record per call, including failures, instead of stopping.
- Retries with backoff on rate limits and timeouts, then logs the error.
- Skips combinations already in the run file, so it can resume.
- Keeps concurrency low, since free tiers are rate-limited.
- Takes the machine's hardware label as a setting.

**Scorer (`score.py`)**

- Reads run files and cases, and writes tables and plots to `results/`.
- Never calls a model.
- Reports per model, per tag, per screen type, per set and per hardware.
- Report counts next to percentages.

## 10. Metric definitions

| Metric | Definition |
| --- | --- |
| Accuracy | Share of cases with the correct route and the exact expected target string (including `none` and `ambiguous`). Invalid replies count as wrong. |
| Invalid rate | Share of replies that fail to parse or break the schema. |
| Chat run as command | Expected chat, predicted navigate or action. The worse direction. |
| Command typed as chat | Expected navigate or action, predicted chat. |
| Wrong target | Correct command route, wrong target id. |
| False activation | Predicted navigate or action when the expected route is chat. Also counted: a predicted real target where `none` or `ambiguous` was expected. |
| Stability | Share of cases where all repeats give the same answer. |
| Latency | Median and 95th percentile, per model and per hardware. Compared only within one machine. Excludes `latency_source: none`. |
| Calibration | Accuracy within confidence bins compared with the bins' confidence. |

Expected calibration error, with answers split into bins by confidence:

```latex
\mathrm{ECE} = \sum_{b} \frac{n_b}{N} \left| \mathrm{acc}_b - \mathrm{conf}_b \right|
```

- n_b is the number of answers in bin b, N the total, acc_b the accuracy in the bin and conf_b its mean confidence.
- Also report accuracy and misroute rate above a few candidate confidence cut-offs, since the cut-off for running an action automatically is what matters.

## 11. Test case considerations

The test set is app-agnostic: it tests the routing task on fixtures, not on our app's own actions. Each fixture is a screen: a list of visible targets, with no real page behind it.

- **Screen types:** content-heavy (article, blog index, news page), shop listing, dashboard, settings page, form, inbox or list with repeated items, nested menus, chat screen.
- **Size:** vary the target list, for example about 5, 20, 60 and 150 targets, to see whether accuracy falls as the list grows. Jev's Choice question allows at most 255 options.
- **Confusing navigation** (each as a `tags` value):
  - Near-duplicate names: "Settings" and "Account settings", "Save" and "Save as".
  - The same name in two places: a header "Home" and a footer "Home".
  - Sound-alike transcription errors: "sign in" and "sign up", "next" and "text".
  - Synonyms: "log out" and "sign out", "preferences" and "settings".
  - Icon-only or vague labels: a target named "menu" or "more".
  - Numbers and ordinals: "page 2" and "2 comments", "the second link".
  - Partial matches: only part of a long link title is spoken.
  - Repeated items: "reply" with several matching rows.
  - Page text versus command: the user says a phrase that matches a headline or link title, but means chat or reading aloud.
  - Not on this screen: a valid command with no matching target, so the answer is `none`.
- **Host-level commands:** a small fixed set available on every screen (back, scroll, read aloud), included in every fixture.
- **Content-heavy shortlist condition:** for large fixtures, run on the full list and again on a shortlist of likely matches with numbers overlaid (a speech-navigation idea). Compare accuracy and cost.
- **Same utterance, different screens:** include pairs, so the right answer changes with the screen.
- **Balance:** a mix of chat, navigate, action and none-fits cases, and a good share of chat that sounds like a command. Report per route, not only overall.
- **Writing and labelling:** write a spread by hand first, then use an LLM to propose variations, and have the user check every label. Do not use a model under test to label its own test set. Keep few-shot prompt examples out of the test set.
- **Realism (UPDATE):** some sample fixtures and utterances are artificial (for example "open display"). Over time, model real page types and collect natural phrasings from real people.
- **Coverage:** track cases per screen type, per size and per confusion tag in a grid, and fill gaps before running the full set.

## 12. App-specific test set

A second, smaller set built from our own app, run after the general set has produced a shortlist.

| | General set | App set |
| --- | --- | --- |
| Question | Which models can do the routing task at all? | How do the shortlisted models behave on our app? |
| Used for | Picking the shortlist | Choosing what to ship and setting thresholds |
| Built from | App-agnostic fixtures | The real action registry and real screens |
| Run on | All candidate models | The shortlist only |

- Include the differences between PALS and caregiver accounts.
- More cases per action, with the phrasings real users would say (inference).
- Realistic companion-chatbot messages, written or generated synthetically. No real chat logs.
- More noisy and impaired-speech transcripts.
- Weight consequential actions (send, delete) more heavily, and use this set to test confirm thresholds.
- Same case format with `set: app`. Possibly 50 to 100 cases, a few hundred at most (inference).
- Report separately. Do not tune prompts on this set after the shortlist is decided. Keep some cases back.

## 13. Viewport and page context conditions

| Condition | Input to the model | Expected effect (inference) |
| --- | --- | --- |
| Viewport only | Only the targets currently on screen | Smallest input and fastest. Cannot reach off-screen targets. |
| Whole page | Every target on the page | Reach without scrolling. Larger input, more duplicates. |
| Flagged | Every target with an `in_viewport` flag; the prompt prefers in-viewport targets when ambiguous | Reach plus a tie-break. Unproven, adds input. |

- **First round:** whole page only (inference).
- Every fixture carries `in_viewport` per target and a scroll position, so later conditions need no rewriting of cases.
- **Follow-up round:** the three conditions on the shortlist only (2 to 4 models), same cases and prompt apart from the target list. Records carry `context_condition`.
- Include cases where the answer is on screen, off screen, duplicated on and off screen, or off screen while a similar target is on screen.
- "In viewport" starts as "any part visible" (inference).
- Metrics: reach (share of off-screen requests resolved correctly), accuracy on near-duplicates per condition, input tokens, latency and cost on large fixtures.
- The trade-off is speed against reach. Viewport only may be acceptable if a scroll-to command or automatic scrolling after a match covers reach (inference).

## 14. Confidence extraction

1. **Token log probabilities:** the probability of the chosen route and target, if the endpoint returns them. Check per model with a test call and record the result in `models.yaml`.
2. **Agreement across repeats:** the share of repeats giving the modal answer. At temperature zero most models repeat themselves, so this needs sampling at a non-zero temperature (inference). Run accuracy at temperature zero and agreement as a separate set of runs.
3. **Stated confidence:** the number in the JSON. Baseline only, expected to be overconfident (inference).

- When a model has none of the first two, report accuracy and the stated baseline, and mark calibration as limited.
- A classifier such as Jev returns probabilities directly, so it is scored with the same code through its own adapter.

## 15. Repository layout and portability

```
intent-eval/
  cases/cases.jsonl
  prompts/route_v1.md
  prompts/route_schema.json
  models.yaml
  run.py
  score.py
  runs/            one file per run, never overwritten
  results/
  .env             keys, git-ignored
  pyproject.toml
  README.md
```

- Python 3.11 or newer, in a virtual environment with pinned dependencies.
- Libraries: `openai` or `httpx` for calls, `pydantic` for validation, `pandas` for scoring, `matplotlib` for plots.
- Use `pathlib` for paths and open files as UTF-8 explicitly. No shell scripts: commands live in Python or the README.
- Only the model runtime differs between machines: Ollama uses Metal on the Mac and CUDA on the desktop.
- Add a few unit tests for the scorer, using a hand-made run file with known answers.

## 16. Reproducibility

- Pin the exact model id and tag, quantisation, Ollama version and prompt version in every run record.
- Record the hardware and date. Compare latency only within one machine.
- Same model and settings on both machines should give the same answers. Check on a small subset, since backends can differ numerically (inference).
- Free-tier and hosted models can change without notice, so record the date and rerun if a model id is replaced.
- Never overwrite a run file. Corrections go in a new run.

## 17. Build order and milestones

1. Install Ollama on the desktop. Pull one small model and call it from a short script. Check schema-constrained output (`format`) and whether log probabilities come back.
2. Confirm how to call the supervisor's models from a script, and whether they return log probabilities. Needs the user's endpoint details.
3. Start with the sample cases (about 28). Write them into `cases/cases.jsonl` and extend toward 50 to 100, with the hard cases.
4. Write the prompt and schema, and the `openai_chat` runner. Test with one model.
5. Write the scorer and check it on a hand-made run file.
6. Add the other OpenAI-style endpoints (more Ollama models, the VPN models, OpenRouter) as `models.yaml` rows.
7. Grow the test set, using what the first runs show. Add noisy transcripts from the speech-to-text runs.
8. Add confidence handling (log probabilities, agreement runs, calibration).
9. Add Jev (API adapter if a key is available, otherwise manual import).
10. Add latency and cost reporting, pick the shortlist, then the app set and the viewport follow-up round.

**Definition of done for steps 1 to 5:** one model runs over the sample cases from the command line, run logs are written, and `score.py` prints accuracy, invalid rate and misroutes by direction, verified against a hand-checked run file.

## 18. Environment and candidate models

| Endpoint | Needs | Used for |
| --- | --- | --- |
| Supervisor's models over VPN | UCL VPN connection and the OpenCode configuration. Whether the endpoint can be called from a script is to confirm. | First models to test |
| Ollama (local) | Install on the desktop, and on the Mac if needed. Pull each model by tag. | Small and mid-size models, and any model to run locally |
| OpenRouter | A free account and an API key. Free models are rate-limited. | Models that cannot run locally or over the VPN |

**Machines**

- Desktop: Windows, RTX 5070 (12 GB VRAM, to confirm). Suited to models up to about 14B at 4-bit.
- Mac: M3 Pro, 18 GB unified memory. Models up to about 9B comfortably, and some 12 to 14B.
- Neither runs 26 to 30B class models well. Use the VPN models or OpenRouter for those.
- Memory rule of thumb (inference): a quantised model needs about 0.5 to 0.7 GB per billion parameters, plus overhead.

**Candidate models** (names change quickly; confirm each tag on Ollama or OpenRouter, and pin the exact id and date)

- **Supervisor's models (first):** Qwen 3.8 27B at Q3, Gemma 4 12B, Gemma 4 26B, via OpenCode on the UCL VPN. To check: script access, log probabilities, structured output.
- **Local first round (suggested, from a library listing on 7 Dec 2026, tags unverified):** Qwen3.5 small sizes and 9B, Gemma 4 E4B and 12B. Qwen3 8B only as an older baseline.
- **Large ceiling via OpenRouter:** a strong open-weight model, to be chosen.
- **Classifier:** Jev (hosted, early access).

## 19. Risks and open questions

- **Simulated speech:** noisy transcripts come from the author's speech or simulation, so they only stress-test the models.
- **Small test set:** 50 to 100 cases give indicative results, not strong statistics. Report counts beside percentages.
- **Label subjectivity:** some chat-like commands are ambiguous (the sample flags c019 and c028). A second pass over labels would help.
- **VPN route:** does it expose log probabilities and schema-constrained output, and can it be called from a script rather than only through OpenCode?
- **Schema support:** which endpoints enforce the schema, and which only follow it by prompt?
- **Agreement runs:** which temperature and how many repeats? A starting guess is 5 repeats at a moderate temperature (inference).
- **Jev access:** can it be called through an API with a key on the free tier, or only through the console? If console only, results come from the manual import path.
- **Misroute target:** the decision rule needs a number set in advance (for example chat run as a command under X%). Not yet set.
- **Parameters:** parameterised commands ("set text size to 3") are out of scope for the first version (inference).
- **Repo location:** a separate repo or a folder in the project repo, to decide.

**Decision rule (suggested):** pick the cheapest setup that meets a misroute target set in advance. If privacy requires on-device or self-hosted processing, include a local model as a setup.
