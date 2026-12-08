"""Calling Jev, TypeSafe's classifier: a case becomes a yes/no question and a choice of target."""
import hashlib
import json
import time

import httpx2

from vce.adapters import BACKOFF_SECONDS, CallResult
from vce.cases import Case
from vce.models import ModelConfig
from vce.prompt import FLAGGED_RULE, PROMPTS, Parsed, build_messages

DEFAULT_DESIGN = "jev_v1"
MAX_OPTIONS = 255


def _design_text(version: str) -> str:
    return (PROMPTS / f"{version}.json").read_text(encoding="utf-8")


def load_design(version: str) -> dict:
    """The wording of the two questions."""
    return json.loads(_design_text(version))


def design_sha(version: str) -> str:
    """Fingerprint of the question wording, to catch edits made without a new version."""
    blob = "\n".join([_design_text(version), FLAGGED_RULE])
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def build_request(model: ModelConfig, design: dict, case: Case, condition: str,
                  temperature: float, seed: int) -> dict:
    """Exactly what is sent for one call. Jev takes no temperature or seed."""
    # The same targets and utterance a chat model gets.
    state = json.loads(build_messages("", case, condition)[-1]["content"])
    options = {t["id"]: {k: v for k, v in t.items() if k != "id"} for t in state["targets"]}
    instructions = design["target"]["instructions"]
    if condition == "flagged":
        instructions = f"{instructions} {FLAGGED_RULE}"
    return {
        "model": model.model,
        "state": state,
        "questions": {
            "is_command": {"type": "noul", **design["is_command"]},
            "target": {"type": "choice", "instructions": instructions,
                       "criteria": options | design["target"]["options"]},
        },
    }


def jev_api(client, model: ModelConfig, design: dict, case: Case, condition: str,
            temperature: float, seed: int, sleep=time.sleep) -> CallResult:
    """Ask Jev about one case. Failures are returned in `error`, never raised."""
    request = build_request(model, design, case, condition, temperature, seed)
    options = request["questions"]["target"]["criteria"]
    if len(options) > MAX_OPTIONS:
        return CallResult(error=f"{len(options)} options: Jev takes at most {MAX_OPTIONS}")

    waits = iter(BACKOFF_SECONDS)
    while True:
        started = time.perf_counter()
        try:
            response = client.post("systemone", json=request)
        except httpx2.TransportError as error:
            failure = f"{type(error).__name__}: {error}"
        except Exception as error:  # a run must carry on whatever the endpoint does
            return CallResult(error=f"{type(error).__name__}: {error}")
        else:
            if response.is_success:
                break
            failure = f"HTTP {response.status_code}: {response.text[:500]}"
            if response.status_code != 429 and response.status_code < 500:
                return CallResult(error=failure)
        wait = next(waits, None)
        if wait is None:
            return CallResult(error=failure)
        sleep(wait)
    latency_ms = round((time.perf_counter() - started) * 1000)

    try:
        return _read_response(response, model, options, latency_ms)
    except Exception as error:  # an unexpected response shape must not stop a run
        return CallResult(raw_output=response.text, latency_ms=latency_ms,
                          error=f"unreadable response: {type(error).__name__}: {error}")


def _read_response(response, model: ModelConfig, options: dict, latency_ms: int) -> CallResult:
    body = response.json()
    answers, usage = body["answers"], body["usage"]
    p_command, target = answers["is_command"]["noul"], answers["target"]
    parsed = None
    if p_command <= 0.5:  # unsure means "other", as the chat prompt asks
        parsed = Parsed(route="other", target="none", confidence=1 - p_command)
    elif target["choice"] in options:
        # Our own estimate: it treats the two answers as independent.
        confidence = p_command * target["probabilities"][target["choice"]]
        parsed = Parsed(route="command", target=target["choice"], confidence=confidence)
    result = CallResult(
        raw_output=response.text,
        parsed=parsed,
        valid=parsed is not None,
        latency_ms=latency_ms,
        tokens_in=usage["input_tokens"],
        tokens_out=usage["output_tokens"],
        probabilities={"is_command": p_command, "target": target["probabilities"]},
    )
    if result.tokens_in >= 0.9 * model.context_length:
        result.error = f"prompt may be truncated: {result.tokens_in} tokens, context {model.context_length}"
        result.valid = False
    return result
