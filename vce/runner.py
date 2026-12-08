"""Work out which calls are still needed, make them, and log one record per call."""
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

from vce.adapters import request_sha
from vce.cases import Case, input_hash
from vce.models import ModelConfig
from vce.prompt import build_messages
from vce.providers import adapter_for
from vce.records import read_all, setup_of


def setup_for(model: ModelConfig, *, condition: str, temperature: float, prompt_version: str,
              hardware: str | None, info: dict) -> dict:
    """The record fields shared by every call made this way (see records.SETUP_KEYS)."""
    adapter = adapter_for(model)
    return {
        "model_key": model.key,
        "model": model.model,
        "model_digest": info.get("model_digest"),
        "model_settings": {
            "structured_output": model.structured_output,
            "max_tokens": model.max_tokens,
            "extra_body": model.extra_body,
        },
        "temperature": float(temperature) if adapter.takes_temperature else 0.0,
        "prompt_sha": adapter.prompt_sha(prompt_version),
        "context_condition": condition,
        "hardware": hardware,
        "server_version": info.get("server_version"),
    }


class Call(NamedTuple):
    case: Case
    repeat: int
    input_hash: str  # what the model sees of the case, for spotting edited cases when scoring
    request_sha: str  # the whole request, for deciding whether an earlier result can be reused


def pending_calls(model: ModelConfig, cases: list[Case], setup: dict, runs_dir: Path, repeats: int,
                  prompt_version: str, fresh: bool = False) -> list[Call]:
    """Every call with no successful record of the same setup and request."""
    done = set()
    if not fresh:
        wanted = setup_of(setup)
        done = {(r["case_id"], r["repeat"], r.get("request_sha"))
                for r in read_all(Path(runs_dir).glob("*.jsonl"))
                if r.get("error") is None and setup_of(r) == wanted}
    adapter = adapter_for(model)
    system_prompt = adapter.load_prompt(prompt_version)
    condition = setup["context_condition"]
    pending = []
    for repeat in range(repeats):
        for case in cases:
            request = adapter.build_request(model, system_prompt, case, condition, setup["temperature"], repeat)
            sha = request_sha(model, request)
            if (case.id, repeat, sha) not in done:
                pending.append(Call(case, repeat, input_hash(case, condition), sha))
    return pending


def blocked_cases(model: ModelConfig, cases: list[Case], system_prompt: str, condition: str, check) -> dict[str, str]:
    """Why each case that would not arrive whole is blocked, by case id.

    `check` is vce.models.oversized_prompt. Cases on one screen differ only by the utterance, so each screen
    is checked once with a stand-in longer than any of them, and case by case only if that does not fit.
    """
    if model.provider != "ollama":
        return {}
    screens = {}
    for case in cases:
        blank = case.model_copy(update={"utterance": ""})
        screens.setdefault(build_messages(system_prompt, blank, condition)[-1]["content"], []).append(case)

    blocked = {}
    for number, group in enumerate(screens.values(), 1):
        print(f"\r[{model.key}] checking prompt lengths: screen {number}/{len(screens)}", end="", flush=True)
        # A token is at least one byte, so this is at least as many tokens as any utterance here.
        stand_in = group[0].model_copy(update={"utterance": " x" * max(len(c.utterance.encode()) for c in group)})
        if not check(model, build_messages(system_prompt, stand_in, condition)):
            continue
        for case in group:
            problem = check(model, build_messages(system_prompt, case, condition))
            if problem:
                blocked[case.id] = problem
    if screens:
        print()
    return blocked


def run_calls(model: ModelConfig, client, calls: list[Call], *, setup: dict, run_id: str,
              runs_dir: Path, prompt_version: str, info: dict,
              call=None) -> Path | None:
    """Log the calls to a new file, runs_dir/<run_id>_<model key>.jsonl. Nothing to do, no file."""
    if not calls:
        return None
    adapter = adapter_for(model)
    call = call or adapter.call
    system_prompt = adapter.load_prompt(prompt_version)
    path = Path(runs_dir) / f"{run_id}_{model.key}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as file:
        for number, (case, repeat, fingerprint, sha) in enumerate(calls, 1):
            started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            result = call(client, model, system_prompt, case, setup["context_condition"],
                          setup["temperature"], repeat)
            parsed = result.parsed.model_dump() if result.parsed else None
            record = setup | {
                "run_id": run_id,
                "case_id": case.id,
                "quantisation": info.get("quantisation"),
                "method": adapter.method,
                "repeat": repeat,
                "seed": repeat,
                "prompt_version": prompt_version,
                "input_hash": fingerprint,
                "request_sha": sha,
                "context_length": info.get("context_length") or model.context_length,
                "started_at": started_at,
                "latency_ms": result.latency_ms,
                "latency_source": "none" if result.latency_ms is None else "measured",
                "raw_output": result.raw_output,
                "reasoning": result.reasoning,
                "parsed": parsed,
                "valid": result.valid,
                "finish_reason": result.finish_reason,
                "logprobs_raw": result.logprobs_raw,
                "probabilities": result.probabilities,
                "tokens_in": result.tokens_in,
                "tokens_out": result.tokens_out,
                "error": result.error,
            }
            file.write(json.dumps(record) + "\n")
            file.flush()
            if result.error:
                outcome = f"ERROR {result.error}"
            elif parsed:
                outcome = f"{parsed['route']} -> {parsed['target']} ({result.latency_ms} ms)"
            else:
                outcome = "invalid reply"
            print(f"[{model.key}] {number}/{len(calls)} {case.id}: {outcome}", flush=True)
    return path
