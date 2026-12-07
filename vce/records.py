"""Run logs: reading them, and what makes two records comparable."""
import json
from pathlib import Path

# Records that agree on all of these were produced the same way, so they can be reused and scored together.
SETUP_KEYS = (
    "model_key", "model", "model_digest", "model_settings", "temperature", "prompt_sha",
    "context_condition", "hardware", "server_version",
)


def setup_of(record: dict) -> str:
    return json.dumps([record.get(key) for key in SETUP_KEYS], sort_keys=True)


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


def read_all(paths) -> list[dict]:
    """Every record in the given logs, oldest first, so that later records win."""
    records = [record for path in sorted(paths) for record in read_records(path)]
    return sorted(records, key=lambda record: record.get("started_at") or "")
