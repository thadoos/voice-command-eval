# Result reuse and HTML report: design

## Intent

Rerunning should only call a model for what is new or changed, and results should be readable at a glance: which model does best, and which cases it gets wrong.

## Approaches

| Option | For | Against |
| --- | --- | --- |
| **HTML file made by `score.py` (chosen)** | No server or new tools, easy to send | View only |
| Streamlit | Quick interaction | Heavy dependency, must be running |
| Custom web app | Anything possible | Second codebase |

## Result reuse

The run logs are the store. Nothing else is added.

- A **setup** is: model key, model id and digest, model settings, temperature, prompt fingerprint, context condition, hardware, server version.
- A call is skipped when any log holds a successful record with the same setup, case, repeat and request fingerprint (everything actually sent). Failed calls are retried. A model that cannot be reached is skipped and nothing is logged.
- Each run writes a new log holding only its new calls (no file if there are none). Logs are never edited.
- `--fresh` calls everything again. The newest record wins.
- This replaces resume: `--run-id` is removed, since rerunning the same command now resumes.
- Logs written before request fingerprints existed are still scored, but their calls are made once more.
- The scorer reports one row per setup, not per run.

## Report

`score.py` also writes `results/report.html`: one self-contained file that opens from disk. The CSVs stay.

It follows STT-Comparison-Prototype: the same colour tokens (light and dark by system setting), EB Garamond titles and Figtree text (font files and licences copied into this repo and embedded), pill header, segmented controls, comparison matrix, status pills.

**Compare view**
- A switch between **Results** and **Metrics** (all scores, and the split by tag, screen type, route and target kind).
- Results: one column per setup with accuracy large, "Best" badge, and the error counts and typical time underneath. One row per case.
- Each cell shows the answer in words (target name, not id) in one of three tones:

| tone | meaning |
| --- | --- |
| sage, "Right" | correct |
| sand, "Nothing run" | wrong, but no command would have run |
| clay, "Wrong action" | a target would have run that should not have |

- With repeats, the cell shows the most common answer and how many repeats were right.
- Filters: all, misses or disagreements; tag; which setups to show.

**Case view** (row click, as in the prototype): back link, the utterance, the screen's targets on the left, and each setup's answer, stated confidence, time and raw reply on the right.

**Constraints**
- Model output is untrusted: it is inserted as text, never as HTML.
- WCAG AA contrast, visible focus, and colour is never the only signal.

## Not now

Starting runs or editing labels from the page, charts and calibration plots, hosting.

## Left to the builder

Module layout, how the data is embedded, and phone-width details beyond what the prototype does.
