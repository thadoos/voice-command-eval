# Adding Google Gemini models

## Intent

Run Gemini models through the eval, choosing which ones from a live list of what the API key can use. Also estimate what each run would cost.

## Approaches

1. Separate script that lists Google models and registers the picked ones. **Chosen**: keeps `run.py`'s menu about running, and Google's long list out of it.
2. A "browse Google models" option inside `run.py`'s picker. One command, but a busier picker.
3. Hand-written `models.yaml` rows. Least code, but no way to browse.

All three use Google's OpenAI-compatible endpoint through the existing client. Google's own SDK would add a dependency and a second adapter, so it is only a fallback if that endpoint fails.

## Design

New script `add_google.py`:

1. Loads `.env` and stops with a clear message if `GEMINI_API_KEY` is missing.
2. Lists models from `https://generativelanguage.googleapis.com/v1beta/openai/`, keeping Gemini text models (no embedding, image, audio or live ones) not already registered.
3. Takes a selection in the same format as `run.py` (`1-2,4`).
4. Tries one case on each pick with the lowest thinking level it accepts (`reasoning_effort` `none`, then `minimal`, then `low`), reusing `set_up` from `vce/picker.py`.
5. Appends each working model to `models.yaml` with `append_model`, and says why any other failed.

The registry is the existing `models.yaml` (not a separate Google file), so registered models appear in `run.py` as hosted with no change there.

Other changes:

- `vce/models.py`: allow `provider: gemini`.
- Gemini entries: `api_key_env: GEMINI_API_KEY`, `context_length: 32768`, `max_tokens: 2048` (thinking counts against it), `runs_on: hosted`.
- `.env.example`: add `GEMINI_API_KEY=`.
- `README.md`: how to use the script.
- Tests for the list filtering and registration, with no real API calls.

## Cost estimate

- The API returns token counts but no prices. `models.yaml` entries gain optional `input_price` and `output_price`, in USD per 1M tokens.
- `add_google.py` asks for both when it adds a model. Enter skips.
- Output tokens are recorded as total minus prompt tokens, so thinking is counted (for Ollama this is the same number as before).
- `score.py` adds an estimated cost per model to its results, from the prices in `models.yaml` at scoring time. It is blank when a model has no prices.
- It is the paid-tier price of the logged calls, even if they ran on the free tier. Warm-up and set-up calls are not counted.

## Not included

- Request pacing. Add it only if a real run hits rate limits.
- Changes to scoring or the report beyond the cost estimate.

## Caveats for results

- Latency includes network time, so it is not comparable with local models.
- Thinking cannot be turned off on Gemini 3 and 4.
- Google may silently ignore some parameters, such as `seed`.

## Left to the builder

The exact list filter, output wording and test layout.
