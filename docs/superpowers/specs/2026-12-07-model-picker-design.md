# Model picker: design

## Intent

Choose which models to test without editing `models.yaml` by hand.

## Approaches

| Option | Trade-off |
| --- | --- |
| **Picker that probes new models and appends them to `models.yaml` (chosen)** | Settings stay on record in git and can be hand-tuned |
| Use any Ollama tag directly with default settings | Less code, but a model needing other settings fails or runs with thinking on |

## Behaviour

- `run.py` without `--model` lists the `models.yaml` entries, then pulled Ollama models that have no entry (embedding-only ones left out).
- Selection is typed: `1,3`, `1-3`, `1-2,4` or `all`. Empty input quits.
- A new model is probed with the first case: thinking off if it can think; reply schema, then without it if that fails; log probabilities recorded as returned. If it cannot give a valid reply, or thinking cannot be turned off, say why and add nothing.
- Its entry is appended to `models.yaml`; existing text is left untouched.
- `--model` works as before. Without a terminal, `--model` is required.

## Not now

Downloading models, adding hosted models, arrow-key checkboxes.
