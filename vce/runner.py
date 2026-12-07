"""Call a model on every case, append one record per call, and resume safely."""
import json
from datetime import datetime, timezone
from pathlib import Path

from vce.adapters import CallResult, openai_chat
from vce.cases import Case, input_hash
from vce.models import ModelConfig
from vce.prompt import load_prompt, prompt_sha


def read_records(path: Path) -> list[dict]:
    records = []
    # Decoded line by line: a crash can cut a line in the middle of a character.
    for number, line in enumerate(Path(path).read_bytes().split(b"\n"), 1):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line.decode("utf-8")))
        except (UnicodeDecodeError, json.JSONDecodeError):
            print(f"warning: skipping unreadable line {number} of {path}")
    return records


def _check_same_settings(records: list[dict], current: dict, path: Path) -> None:
    for record in records:
        for key, value in current.items():
            if value is not None and record.get(key) != value:
                raise ValueError(
                    f"{path.name}: {key} was {record.get(key)!r}, now {value!r}. Start a new run instead."
                )


def run_model(model: ModelConfig, client, cases: list[Case], *, run_id: str, runs_dir: Path, condition: str,
              repeats: int, temperature: float, prompt_version: str, hardware: str, info: dict,
              blocked: dict[str, str] | None = None, call=openai_chat) -> Path:
    """Append records to runs_dir/<run_id>_<model key>.jsonl, skipping calls that already succeeded.

    Cases in `blocked` are logged with that error and not sent to the model.
    """
    system_prompt = load_prompt(prompt_version)
    settings = {
        "model": model.model,
        "model_digest": info.get("model_digest"),
        "model_settings": {
            "structured_output": model.structured_output,
            "max_tokens": model.max_tokens,
            "extra_body": model.extra_body,
        },
        "temperature": temperature,
        "prompt_sha": prompt_sha(prompt_version),
        "hardware": hardware,
        "server_version": info.get("server_version"),
        "context_length": info.get("context_length") or model.context_length,
    }

    path = Path(runs_dir) / f"{run_id}_{model.key}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = read_records(path) if path.exists() else []
    _check_same_settings(existing, settings, path)
    done = {(r["case_id"], r["context_condition"], r["repeat"], r["input_hash"])
            for r in existing if r["error"] is None}

    todo = []
    for repeat in range(repeats):
        for case in cases:
            fingerprint = input_hash(case, condition)
            if (case.id, condition, repeat, fingerprint) not in done:
                todo.append((case, repeat, fingerprint))

    unfinished_line = path.exists() and path.stat().st_size > 0 and not path.read_bytes().endswith(b"\n")
    with path.open("a", encoding="utf-8", newline="\n") as file:
        if unfinished_line:
            file.write("\n")
        for number, (case, repeat, fingerprint) in enumerate(todo, 1):
            started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            if blocked and case.id in blocked:
                result = CallResult(error=blocked[case.id])
            else:
                result = call(client, model, system_prompt, case, condition, temperature, repeat)
            parsed = result.parsed.model_dump() if result.parsed else None
            record = settings | {
                "run_id": run_id,
                "case_id": case.id,
                "model_key": model.key,
                "quantisation": info.get("quantisation"),
                "method": "openai_chat",
                "context_condition": condition,
                "repeat": repeat,
                "seed": repeat,
                "prompt_version": prompt_version,
                "input_hash": fingerprint,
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
            print(f"[{model.key}] {number}/{len(todo)} {case.id}: {outcome}", flush=True)
    return path
