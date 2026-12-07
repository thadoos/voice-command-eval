"""What is sent to a model and how its reply is read."""
import hashlib
import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from vce.cases import SPECIAL_TARGETS, Case, targets_for

PROMPTS = Path(__file__).resolve().parents[1] / "prompts"
DEFAULT_PROMPT = "route_v2"
FLAGGED_RULE = (
    "Each target has an in_viewport flag. When two or more targets match equally, "
    "prefer the one with in_viewport true."
)


class Parsed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    route: Literal["command", "other"]
    target: str
    confidence: float | None = Field(default=None, ge=0, le=1)


def load_prompt(version: str) -> str:
    return (PROMPTS / f"{version}.md").read_text(encoding="utf-8").strip()


def build_schema(target_ids: list[str]) -> dict:
    schema = json.loads((PROMPTS / "route_schema.json").read_text(encoding="utf-8"))
    schema["properties"]["target"]["enum"] = [*target_ids, *SPECIAL_TARGETS]
    return schema


def build_messages(system_prompt: str, case: Case, condition: str) -> list[dict]:
    flagged = condition == "flagged"
    exclude = None if flagged else {"in_viewport"}
    targets = [t.model_dump(exclude=exclude, exclude_none=True) for t in targets_for(case, condition)]
    system = f"{system_prompt}\n\n{FLAGGED_RULE}" if flagged else system_prompt
    # Targets come first so calls on the same screen share a prompt prefix.
    user = json.dumps({"targets": targets, "utterance": case.utterance}, ensure_ascii=False)
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def parse_reply(raw: str | None, target_ids: list[str]) -> Parsed | None:
    """The parsed reply, or None if it is not valid JSON that follows the schema."""
    if not raw:
        return None
    text = re.sub(r"\A\s*<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        parsed = Parsed.model_validate_json(text)
    except ValidationError:
        return None
    return parsed if parsed.target in {*target_ids, *SPECIAL_TARGETS} else None


def prompt_sha(version: str) -> str:
    """Fingerprint of the prompt wording and schema, to catch edits made without a new version."""
    template = (PROMPTS / "route_schema.json").read_text(encoding="utf-8")
    blob = "\n".join([load_prompt(version), FLAGGED_RULE, template])
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]
