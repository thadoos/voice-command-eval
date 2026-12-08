"""One function per way of calling a model."""
import hashlib
import json
import time
from dataclasses import dataclass

import openai

from vce.cases import Case, targets_for
from vce.models import ModelConfig
from vce.prompt import Parsed, build_messages, build_schema, parse_reply

RETRYABLE = (openai.RateLimitError, openai.APITimeoutError, openai.APIConnectionError, openai.InternalServerError)
BACKOFF_SECONDS = (2, 4, 8, 16)


@dataclass
class CallResult:
    raw_output: str | None = None
    reasoning: str | None = None
    parsed: Parsed | None = None
    valid: bool = False
    latency_ms: int | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    finish_reason: str | None = None
    logprobs_raw: list | None = None
    probabilities: dict | None = None
    error: str | None = None


def build_request(model: ModelConfig, system_prompt: str, case: Case, condition: str,
                  temperature: float, seed: int) -> dict:
    """Exactly what is sent for one call."""
    request = {
        "model": model.model,
        "messages": build_messages(system_prompt, case, condition),
        "temperature": temperature,
        "seed": seed,
        "max_tokens": model.max_tokens,
        "extra_body": model.extra_body,
    }
    if model.provider == "gemini":  # Google refuses the request if it has a seed
        del request["seed"]  # removed, not left out above: field order is part of request_sha
    if model.structured_output:
        schema = build_schema([t.id for t in targets_for(case, condition)])
        request["response_format"] = {"type": "json_schema", "json_schema": {"name": "route", "schema": schema}}
    if model.logprobs is not False:
        request |= {"logprobs": True, "top_logprobs": 5}
    return request


def request_sha(model: ModelConfig, request: dict) -> str:
    """Fingerprint of a call, so an earlier result is only reused for the very same request."""
    # Keys are not sorted: the order of schema properties and message fields can change a reply.
    blob = json.dumps([model.base_url, request])
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def openai_chat(client, model: ModelConfig, system_prompt: str, case: Case, condition: str,
                temperature: float, seed: int, sleep=time.sleep) -> CallResult:
    """Call an OpenAI-style endpoint. Failures are returned in `error`, never raised."""
    target_ids = [t.id for t in targets_for(case, condition)]
    request = build_request(model, system_prompt, case, condition, temperature, seed)

    waits = iter(BACKOFF_SECONDS)
    while True:
        started = time.perf_counter()
        try:
            response = client.chat.completions.create(**request)
            break
        except RETRYABLE as error:
            wait = next(waits, None)
            if wait is None:
                return CallResult(error=f"{type(error).__name__}: {error}")
            sleep(wait)
        except Exception as error:  # a run must carry on whatever the endpoint does
            return CallResult(error=f"{type(error).__name__}: {error}")
    latency_ms = round((time.perf_counter() - started) * 1000)

    try:
        return _read_response(response, model, target_ids, latency_ms)
    except Exception as error:  # an unexpected response shape must not stop a run
        return CallResult(latency_ms=latency_ms, error=f"unreadable response: {type(error).__name__}: {error}")


def _read_response(response, model: ModelConfig, target_ids: list[str], latency_ms: int) -> CallResult:
    if not response.choices:
        detail = getattr(response, "error", None)
        return CallResult(latency_ms=latency_ms, error=f"no choices in response: {detail}")
    choice, usage = response.choices[0], response.usage
    raw = choice.message.content
    parsed = parse_reply(raw, target_ids)
    # Total minus prompt, because thinking is billed as output but may be left out of completion_tokens.
    total = getattr(usage, "total_tokens", None)
    result = CallResult(
        raw_output=raw,
        reasoning=getattr(choice.message, "reasoning", None),
        parsed=parsed,
        valid=parsed is not None,
        latency_ms=latency_ms,
        tokens_in=usage.prompt_tokens if usage else None,
        tokens_out=(total - usage.prompt_tokens if total else usage.completion_tokens) if usage else None,
        finish_reason=choice.finish_reason,
        logprobs_raw=[t.model_dump() for t in choice.logprobs.content or []] if choice.logprobs else None,
    )
    if choice.finish_reason == "error":
        result.error = "the endpoint reported an error while generating"
        result.valid = False
    # Ollama is checked exactly before the run, since it under-reports a cut prompt.
    elif model.provider != "ollama" and result.tokens_in and result.tokens_in >= 0.9 * model.context_length:
        result.error = f"prompt may be truncated: {result.tokens_in} tokens, context {model.context_length}"
        result.valid = False
    return result
