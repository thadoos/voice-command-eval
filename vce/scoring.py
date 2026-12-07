"""Judge run records against the cases. Reads logs only and never calls a model."""
from collections import defaultdict

import pandas as pd

from vce.cases import SPECIAL_TARGETS, Case, Expected, expected_for, input_hash

GROUP = ("run_id", "model_key", "context_condition")
SUMMARY_COLUMNS = [
    *GROUP, "temperature", "prompt_version", "hardware", "scored", "errors", "stale", "missing",
    "accuracy", "invalid", "false_activation", "missed_command", "wrong_target", "forced_target",
    "stability", "latency_p50_ms", "latency_p95_ms",
]
BREAKDOWN_COLUMNS = [*GROUP, "dimension", "value", "accuracy"]
FAILURE_COLUMNS = [*GROUP, "case_id", "repeat", "utterance", "expected", "got", "raw_output"]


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


def _select(records: list[dict], cases: dict[str, Case], condition: str):
    """The records to score, plus counts of (case, repeat) lost to errors and of stale records."""
    latest, errored, stale = {}, set(), 0
    for record in records:
        case = cases.get(record["case_id"])
        if case is None:
            continue
        recorded = record.get("input_hash")
        if recorded and recorded != input_hash(case, condition):
            stale += 1
            continue
        slot = (record["case_id"], record["repeat"])
        if record["error"] is None:
            latest[slot] = record
        else:
            errored.add(slot)
    return list(latest.values()), len(errored - set(latest)), stale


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
    """Summary, breakdown and failure tables, one block per run, model and context condition."""
    by_id = {case.id: case for case in cases}
    groups = defaultdict(list)
    for record in records:
        groups[tuple(record[key] for key in GROUP)].append(record)

    summary, breakdown, failures = [], [], []
    for group, group_records in groups.items():
        head = dict(zip(GROUP, group))
        condition = head["context_condition"]
        chosen, errors, stale = _select(group_records, by_id, condition)
        rows = [(r, by_id[r["case_id"]], expected_for(by_id[r["case_id"]], condition)) for r in chosen]

        summary.append(head | {
            key: group_records[0].get(key) for key in ("temperature", "prompt_version", "hardware")
        } | {
            "scored": len(rows),
            "errors": errors,
            "stale": stale,
            "missing": len(set(by_id) - {r["case_id"] for r in chosen}),
        } | _summarise(rows))
        breakdown += [head | row for row in _breakdown(rows)]

        for record, case, expected in rows:
            answer = _answer(record)
            if _is_correct(answer, expected):
                continue
            wanted = "|".join(sorted(expected.accepted()))
            failures.append(head | {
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
