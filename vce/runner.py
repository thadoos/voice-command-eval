"""Work out which calls are still needed, make them, and log one record per call."""
import json
from datetime import datetime, timezone
from pathlib import Path

from vce.adapters import CallResult, openai_chat
from vce.cases import Case, input_hash
from vce.models import ModelConfig
from vce.prompt import load_prompt, prompt_sha
from vce.records import read_all, setup_of


def setup_for(model: ModelConfig, *, condition: str, temperature: float, prompt_version: str,
              hardware: str, info: dict) -> dict:
    """The record fields shared by every call made this way (see records.SETUP_KEYS)."""
    return {
        "model_key": model.key,
        "model": model.model,
        "model_digest": info.get("model_digest"),
        "model_settings": {
            "structured_output": model.structured_output,
            "max_tokens": model.max_tokens,
            "extra_body": model.extra_body,
        },
        "temperature": float(temperature),
        "prompt_sha": prompt_sha(prompt_version),
        "context_condition": condition,
        "hardware": hardware,
        "server_version": info.get("server_version"),
    }


def pending_calls(cases: list[Case], setup: dict, runs_dir: Path, repeats: int,
                  fresh: bool = False) -> list[tuple[Case, int, str]]:
    """(case, repeat, input hash) for every call with no successful record yet."""
    done = set()
    if not fresh:
        wanted = setup_of(setup)
        done = {(r["case_id"], r["repeat"], r["input_hash"])
                for r in read_all(Path(runs_dir).glob("*.jsonl"))
                if r.get("error") is None and setup_of(r) == wanted}
    pending = []
    for repeat in range(repeats):
        for case in cases:
            fingerprint = input_hash(case, setup["context_condition"])
            if (case.id, repeat, fingerprint) not in done:
                pending.append((case, repeat, fingerprint))
    return pending


def run_calls(model: ModelConfig, client, calls: list[tuple[Case, int, str]], *, setup: dict, run_id: str,
              runs_dir: Path, prompt_version: str, info: dict, blocked: dict[str, str] | None = None,
              call=openai_chat) -> Path | None:
    """Log the calls to a new file, runs_dir/<run_id>_<model key>.jsonl. Nothing to do, no file.

    Cases in `blocked` are logged with that error and not sent to the model.
    """
    if not calls:
        return None
    system_prompt = load_prompt(prompt_version)
    path = Path(runs_dir) / f"{run_id}_{model.key}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as file:
        for number, (case, repeat, fingerprint) in enumerate(calls, 1):
            started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            if blocked and case.id in blocked:
                result = CallResult(error=blocked[case.id])
            else:
                result = call(client, model, system_prompt, case, setup["context_condition"],
                              setup["temperature"], repeat)
            parsed = result.parsed.model_dump() if result.parsed else None
            record = setup | {
                "run_id": run_id,
                "case_id": case.id,
                "quantisation": info.get("quantisation"),
                "method": "openai_chat",
                "repeat": repeat,
                "seed": repeat,
                "prompt_version": prompt_version,
                "input_hash": fingerprint,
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
                "probabilities": None,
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
