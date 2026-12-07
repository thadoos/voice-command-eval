"""Test cases: types, loading, validation and context conditions."""
import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CONDITIONS = ("viewport_only", "whole_page", "flagged")
SPECIAL_TARGETS = ("none", "ambiguous")


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    in_viewport: bool = True
    context: str | None = None


class Screen(BaseModel):
    """One page at one scroll position, shared by the cases that are said on it."""

    model_config = ConfigDict(extra="forbid")

    screen_type: str
    scroll_y: int = 0
    targets: list[Target]


class Expected(BaseModel):
    model_config = ConfigDict(extra="forbid")

    route: Literal["command", "other"]
    target: str | list[str]

    def accepted(self) -> set[str]:
        return {self.target} if isinstance(self.target, str) else set(self.target)


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    utterance: str
    targets: list[Target]
    expected: Expected
    expected_by_condition: dict[str, Expected] = {}
    case_set: str = Field(alias="set")
    screen: str = ""
    screen_type: str
    scroll_y: int = 0
    tags: list[str] = []
    source: str
    noise: str = "none"
    review: bool = False


def targets_for(case: Case, condition: str) -> list[Target]:
    if condition not in CONDITIONS:
        raise ValueError(f"unknown context condition: {condition}")
    if condition == "viewport_only":
        return [t for t in case.targets if t.in_viewport]
    return list(case.targets)


def expected_for(case: Case, condition: str) -> Expected:
    return case.expected_by_condition.get(condition, case.expected)


def input_hash(case: Case, condition: str) -> str:
    """Fingerprint of what the model sees, so stale run records can be spotted."""
    exclude = None if condition == "flagged" else {"in_viewport"}
    seen = [t.model_dump(exclude=exclude) for t in targets_for(case, condition)]
    blob = json.dumps([case.utterance, seen], sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def _check(case: Case) -> None:
    ids = [t.id for t in case.targets]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise ValueError(f"case {case.id}: duplicate target ids {duplicates}")
    unknown = sorted(set(case.expected_by_condition) - set(CONDITIONS))
    if unknown:
        raise ValueError(f"case {case.id}: unknown conditions {unknown}")
    for condition in CONDITIONS:
        expected = expected_for(case, condition)
        accepted = expected.accepted()
        if expected.route == "other" and accepted != {"none"}:
            raise ValueError(f"case {case.id}: route 'other' needs target 'none'")
        visible = {t.id for t in targets_for(case, condition)} | set(SPECIAL_TARGETS)
        if not accepted or not accepted <= visible:
            raise ValueError(
                f"case {case.id}: expected target {sorted(accepted - visible)} is not sent under {condition}"
            )


def _from_screen(row: dict, folder: Path) -> dict:
    """The case row with its screen's type, scroll position and targets filled in."""
    own = [field for field in Screen.model_fields if field in row]
    if own:
        raise ValueError(f"{', '.join(own)} belongs in the screen file")
    name = row.get("screen")
    if not name:
        raise ValueError("needs a screen")
    path = folder / f"{name}.json"
    if not path.is_file():
        raise ValueError(f"no screen file for '{name}' in {folder}")
    return row | Screen(**json.loads(path.read_text(encoding="utf-8"))).model_dump()


def load_cases(path: Path, host_path: Path) -> list[Case]:
    """Load JSONL or a JSON array. Each case's targets come from its screen file, plus the host commands."""
    text = Path(path).read_text(encoding="utf-8")
    if text.lstrip().startswith("["):
        rows = json.loads(text)
    else:
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    host = json.loads(Path(host_path).read_text(encoding="utf-8"))

    cases, seen = [], set()
    for row in rows:
        try:
            full = _from_screen(row, Path(path).parent / "screens")
            case = Case(**(full | {"targets": full["targets"] + host}))
        except (KeyError, ValueError) as error:
            raise ValueError(f"case {row.get('id')}: {error}") from error
        if case.id in seen:
            raise ValueError(f"case {case.id}: duplicate case id")
        seen.add(case.id)
        _check(case)
        cases.append(case)
    return cases
