# Jev adapter

## Intent

Evaluate Jev (TypeSafe's hosted classifier, router tier 2 in `docs/brief.md`) on the same cases and scorer as the other models, with latency and cost.

**Goals:** same case input, records, resume and report as other models. Probabilities logged.

**Non-goals:** calibration metrics, other Jev versions, OpenRouter access, manual import.

**Anti-goal:** existing runs no longer being reused.

## Approaches

| Option | Trade-off |
| --- | --- |
| **A. Adapter picked by provider, plain HTTP (chosen)** | One shared path for all models. Touches the shared runner. |
| B. Same, with `typesafe-sdk` | Less code, but a new dependency between us and the raw reply. |
| C. Separate `run_jev.py` | Runner untouched, but duplicated resume and logging can drift. |

## Design

**Model entry:** `provider: typesafe`, `model: jev-1.14.0` (pinned), `api_key_env: TYPESAFE_API_KEY`, `input_price: 0.042`, `output_price: 0`.

**Request:** `POST https://api.typesafe.ai/v1/systemone` using `httpx2` (already a dependency).

- `state`: the same targets and utterance JSON a chat model gets, filtered by the same condition.
- `is_command`: a yes/no (`noul`) question.
- `target`: a `choice` over the sent ids plus `none` and `ambiguous`.
- Question wording is taken from `route_v2` as closely as the format allows, including the flagged rule. It lives in `prompts/jev_v1.json`, and its version and hash are recorded like a prompt's.

**Answer mapping**

- `is_command` > 0.5 gives `command`, otherwise `other` (ties go to `other`, as the prompt says for unsure).
- `command`: target is the top choice. `other`: target is `none`.
- `probabilities`: both answers' full probabilities. `raw_output`: the whole response.
- `confidence`: `P(command) x P(top choice)` for a command, `1 - P(command)` for other. This is derived by us and assumes the two answers are independent.

**Runner:** the adapter is chosen by provider for building the request, calling, warm-up and `probe.py`. `method` is `jev_api`. No temperature or seed is sent. Request fingerprints and setup fields for existing models stay byte-identical.

**Latency and cost:** time of the successful attempt only, as now. Cost from returned token counts and the prices above. Latency includes the network.

**Failures:** retry rate limits, overload, server errors and timeouts with the current backoff, then log the error. A case with more than 255 options is logged as an error. An unknown choice counts as invalid.

**Docs:** `README.md` and `.env.example`.

## Checks

- Tests against a fake HTTP transport: request shape, mapping, errors, retries.
- A test pinning an existing model's request fingerprint.
- Then one live probe and one full `whole_page` run with your key.

## Left to the builder

Module layout, and how `--prompt` behaves when chat and Jev models run together.
