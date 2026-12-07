"""Judge run records against the cases. Reads logs only and never calls a model."""
import hashlib
from collections import defaultdict
from dataclasses import dataclass

import pandas as pd

from vce.cases import SPECIAL_TARGETS, Case, Expected, expected_for, input_hash
from vce.records import setup_of

GROUP = ("setup", "model_key", "context_condition")
SUMMARY_COLUMNS = [
    *GROUP, "temperature", "prompt_version", "hardware", "scored", "errors", "stale", "missing",
    "accuracy", "invalid", "false_activation", "missed_command", "wrong_target", "forced_target",
    "stability", "latency_p50_ms", "latency_p95_ms",
]
BREAKDOWN_COLUMNS = [*GROUP, "dimension", "value", "accuracy"]
FAILURE_COLUMNS = [*GROUP, "run_id", "case_id", "repeat", "utterance", "expected", "got", "raw_output"]


def _share(flags) -> str:
    flags = list(flags)
    if not flags:
        return "n/a"
    return f"{sum(flags)}/{len(flags)} ({100 * sum(flags) / len(flags):.1f}%)"


def _answer(record: dict) -> tuple[str, str] | None:
    """(route, target), or None for an invalid reply."""
    if not record["valid"]:
        return None
    return record["parsed"]["route"], record["parsed"]["target"]


def _is_correct(answer, expected: Expected) -> bool:
    return answer is not None and answer[0] == expected.route and answer[1] in expected.accepted()


def _kind(expected: Expected) -> str:
    real = expected.accepted() - set(SPECIAL_TARGETS)
    if not real:
        return "no_target"
    return "browser" if all(t.startswith("h_") for t in real) else "page"


def tone(answer: tuple[str, str] | None, expected: Expected) -> str:
    """How an answer matters to the person: right, wrong but harmless, or a wrong action."""
    if _is_correct(answer, expected):
        return "right"
    would_run = answer is not None and answer[0] == "command" and answer[1] not in SPECIAL_TARGETS
    return "wrong_action" if would_run else "nothing_run"


@dataclass
class Group:
    """The records to score for one setup."""

    id: str
    first: dict
    rows: list[tuple[dict, Case, Expected]]
    failed: set[tuple[str, int]]
    stale: int


def select(records: list[dict], cases: list[Case]) -> list[Group]:
    """Per setup, the latest successful record of every (case, repeat)."""
    by_id = {case.id: case for case in cases}
    setups = defaultdict(list)
    for record in records:
        setups[setup_of(record)].append(record)

    groups = []
    for key, members in setups.items():
        condition = members[0]["context_condition"]
        latest, errored, stale = {}, set(), set()
        for record in sorted(members, key=lambda r: r.get("started_at") or ""):
            case = by_id.get(record["case_id"])
            if case is None:
                continue
            slot = (record["case_id"], record["repeat"])
            recorded = record.get("input_hash")
            if recorded and recorded != input_hash(case, condition):
                stale.add(slot)
            elif record["error"] is None:
                latest[slot] = record
            else:
                errored.add(slot)
        rows = [(latest[slot], by_id[slot[0]], expected_for(by_id[slot[0]], condition)) for slot in sorted(latest)]
        failed = errored - set(latest)
        groups.append(Group(
            id=hashlib.sha256(key.encode("utf-8")).hexdigest()[:8],
            first=members[0],
            rows=rows,
            failed=failed,
            stale=len(stale - set(latest) - failed),
        ))
    return groups


def labels(summary: pd.DataFrame) -> list[str]:
    """A short name per setup: the model, plus whatever tells its setups apart."""
    names = []
    for _, row in summary.iterrows():
        same_model = summary[summary["model_key"] == row["model_key"]]
        parts = [row["model_key"]]
        for column, text in (("context_condition", "{}"), ("temperature", "temp {}"),
                             ("prompt_version", "{}"), ("hardware", "{}")):
            if same_model[column].nunique(dropna=False) > 1:
                parts.append(text.format(row[column]))
        names.append(", ".join(parts))
    return [f"{name}, {setup}" if names.count(name) > 1 else name
            for name, setup in zip(names, summary["setup"])]


def _summarise(rows: list[tuple[dict, Case, Expected]]) -> dict:
    judged = [(_answer(record), expected) for record, _, expected in rows]
    commands = [(a, e) for a, e in judged if e.route == "command"]
    others = [a for a, e in judged if e.route == "other"]
    no_target = [a for a, e in judged if e.accepted() <= set(SPECIAL_TARGETS)]

    repeats = defaultdict(list)
    for record, case, _ in rows:
        repeats[case.id].append(_answer(record))

    latency = pd.Series(
        [r["latency_ms"] for r, _, _ in rows if r.get("latency_source") == "measured"], dtype=float
    )
    return {
        "accuracy": _share(_is_correct(a, e) for a, e in judged),
        "invalid": _share(a is None for a, _ in judged),
        "false_activation": _share(a is not None and a[0] == "command" for a in others),
        "missed_command": _share(a is not None and a[0] == "other" for a, _ in commands),
        "wrong_target": _share(
            a is not None and a[0] == "command" and a[1] not in e.accepted() for a, e in commands
        ),
        "forced_target": _share(a is not None and a[1] not in SPECIAL_TARGETS for a in no_target),
        "stability": _share(len(set(answers)) == 1 for answers in repeats.values() if len(answers) > 1),
        "latency_p50_ms": None if latency.empty else round(latency.quantile(0.5)),
        "latency_p95_ms": None if latency.empty else round(latency.quantile(0.95)),
    }


def _breakdown(rows: list[tuple[dict, Case, Expected]]) -> list[dict]:
    buckets = defaultdict(list)
    for record, case, expected in rows:
        correct = _is_correct(_answer(record), expected)
        keys = [("tag", tag) for tag in case.tags] + [
            ("screen_type", case.screen_type), ("set", case.case_set),
            ("route", expected.route), ("kind", _kind(expected)),
        ]
        for key in keys:
            buckets[key].append(correct)
    return [{"dimension": d, "value": v, "accuracy": _share(flags)} for (d, v), flags in sorted(buckets.items())]


def score(records: list[dict], cases: list[Case]) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Summary, breakdown and failure tables, one block per setup."""
    case_ids = {case.id for case in cases}
    summary, breakdown, failures = [], [], []
    for group in select(records, cases):
        head = {"setup": group.id} | {key: group.first[key] for key in GROUP[1:]}
        rows = group.rows
        summary.append(head | {
            key: group.first.get(key) for key in ("temperature", "prompt_version", "hardware")
        } | {
            "scored": len(rows),
            "errors": len(group.failed),
            "stale": group.stale,
            "missing": len(case_ids - {case.id for _, case, _ in rows}),
        } | _summarise(rows))
        breakdown += [head | row for row in _breakdown(rows)]

        for record, case, expected in rows:
            answer = _answer(record)
            if _is_correct(answer, expected):
                continue
            wanted = "|".join(sorted(expected.accepted()))
            failures.append(head | {
                "run_id": record.get("run_id"),
                "case_id": case.id,
                "repeat": record["repeat"],
                "utterance": case.utterance,
                "expected": f"{expected.route} -> {wanted}",
                "got": f"{answer[0]} -> {answer[1]}" if answer else "invalid",
                "raw_output": record.get("raw_output"),
            })

    return (
        pd.DataFrame(summary, columns=SUMMARY_COLUMNS),
        pd.DataFrame(breakdown, columns=BREAKDOWN_COLUMNS),
        pd.DataFrame(failures, columns=FAILURE_COLUMNS),
    )
