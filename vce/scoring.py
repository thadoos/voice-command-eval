"""Judge run records against the cases. Reads logs only and never calls a model."""
import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass

import pandas as pd

from vce.cases import SPECIAL_TARGETS, Case, Expected, expected_for, input_hash
from vce.records import setup_of

GROUP = ("setup", "model_key", "context_condition")
SUMMARY_COLUMNS = [
    *GROUP, "temperature", "prompt_version", "hardware", "scored", "errors", "stale", "missing", "repeats", "complete",
    "accuracy", "invalid", "false_activation", "missed_command", "wrong_target", "forced_target",
    "stability", "latency_p50_ms", "latency_p95_ms", "cost_usd",
    "cost_per_call_usd",
]
BREAKDOWN_COLUMNS = [*GROUP, "dimension", "value", "accuracy"]
FAILURE_COLUMNS = [*GROUP, "run_id", "case_id", "repeat", "utterance", "expected", "got", "raw_output"]


def _share(flags) -> str:
    flags = list(flags)
    if not flags:
        return "n/a"
    return f"{sum(flags)}/{len(flags)} ({100 * sum(flags) / len(flags):.1f}%)"


def answer_of(record: dict) -> tuple[str, str] | None:
    """(route, target), or None for an invalid reply."""
    if not record["valid"]:
        return None
    return record["parsed"]["route"], record["parsed"]["target"]


def _is_correct(answer, expected: Expected) -> bool:
    # "none" means nothing runs under either route.
    return (answer is not None and answer[1] in expected.accepted()
            and (answer[0] == expected.route or answer[1] == "none"))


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
    failed: dict[tuple[str, int], dict]  # slot -> its last failed record
    stale: set[tuple[str, int]]  # slots whose only results predate an edit to the case
    records: list[dict]  # every logged call, including failed and superseded ones


def select(records: list[dict], cases: list[Case]) -> list[Group]:
    """Per setup, the latest successful record of every (case, repeat)."""
    by_id = {case.id: case for case in cases}
    setups = defaultdict(list)
    for record in records:
        setups[setup_of(record)].append(record)

    groups = []
    for key, members in setups.items():
        condition = members[0]["context_condition"]
        latest, errored, stale = {}, {}, set()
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
                errored[slot] = record
        rows = [(latest[slot], by_id[slot[0]], expected_for(by_id[slot[0]], condition)) for slot in sorted(latest)]
        failed = {slot: record for slot, record in errored.items() if slot not in latest}
        groups.append(Group(
            id=hashlib.sha256(key.encode("utf-8")).hexdigest()[:8],
            first=members[0],
            rows=rows,
            failed=failed,
            stale=stale - set(latest) - set(failed),
            records=members,
        ))
    return groups


def labels(summary: pd.DataFrame) -> list[str]:
    """A short name per setup: the model, plus whatever tells its setups apart."""
    summary = summary.fillna({"hardware": "hosted"})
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


def share_flags(rows: list[tuple[dict, Case, Expected]]) -> dict[str, list[bool]]:
    """Per share metric, one flag for every reply it applies to."""
    judged = [(answer_of(record), expected) for record, _, expected in rows]
    commands = [(a, e) for a, e in judged if e.route == "command"]
    others = [a for a, e in judged if e.route == "other"]
    no_target = [a for a, e in judged if e.accepted() <= set(SPECIAL_TARGETS)]
    return {
        "accuracy": [_is_correct(a, e) for a, e in judged],
        "invalid": [a is None for a, _ in judged],
        "false_activation": [a is not None and a[0] == "command" and a[1] != "none" for a in others],
        "missed_command": [a is not None and a[0] == "other" and not _is_correct(a, e)
                           for a, e in commands if e.accepted() != {"none"}],
        "wrong_target": [a is not None and a[0] == "command" and a[1] not in e.accepted() for a, e in commands],
        "forced_target": [a is not None and a[1] not in SPECIAL_TARGETS for a in no_target],
    }


def _summarise(rows: list[tuple[dict, Case, Expected]]) -> dict:
    repeats = defaultdict(list)
    for record, case, _ in rows:
        repeats[case.id].append(answer_of(record))

    latency = pd.Series(
        [r["latency_ms"] for r, _, _ in rows if r.get("latency_source") == "measured"], dtype=float
    )
    return {name: _share(flags) for name, flags in share_flags(rows).items()} | {
        "stability": _share(len(set(answers)) == 1 for answers in repeats.values() if len(answers) > 1),
        "latency_p50_ms": None if latency.empty else round(latency.quantile(0.5)),
        "latency_p95_ms": None if latency.empty else round(latency.quantile(0.95)),
    }


def size_bucket(page_targets: int) -> str:
    for limit, name in ((10, "up to 10"), (40, "11-40"), (100, "41-100")):
        if page_targets <= limit:
            return name
    return "over 100"


def buckets(rows: list[tuple[dict, Case, Expected]]) -> list[tuple[tuple[str, str], list[bool]]]:
    """Right or wrong per (dimension, value), for the breakdown tables."""
    found = defaultdict(list)
    for record, case, expected in rows:
        correct = _is_correct(answer_of(record), expected)
        keys = [("tag", tag) for tag in case.tags] + [
            ("screen_type", case.screen_type), ("set", case.case_set), ("noise", case.noise),
            ("screen_size", size_bucket(sum(not t.id.startswith("h_") for t in case.targets))),
            ("route", expected.route), ("kind", _kind(expected)),
        ]
        for key in keys:
            found[key].append(correct)
    return sorted(found.items())


def _costs(records: list[dict], price: tuple[float, float] | None) -> dict:
    """USD for the tokens of these calls, in total and per call, at (input, output) prices per 1M tokens."""
    counted = sum(r.get("tokens_in") is not None for r in records)
    if price is None or not counted:
        return {"cost_usd": None, "cost_per_call_usd": None}
    total = sum((r.get("tokens_in") or 0) * price[0] + (r.get("tokens_out") or 0) * price[1] for r in records) / 1e6
    return {"cost_usd": round(total, 4), "cost_per_call_usd": round(total / counted, 10)}


def score(records: list[dict], cases: list[Case],
          prices: dict[str, tuple[float, float]] | None = None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Summary, breakdown and failure tables, one block per setup."""
    case_ids = {case.id for case in cases}
    summary, breakdown, failures = [], [], []
    for group in select(records, cases):
        head = {"setup": group.id} | {key: group.first[key] for key in GROUP[1:]}
        rows = group.rows
        # "Missing" means never attempted: failed and out-of-date cases have their own columns.
        attempted = {case.id for _, case, _ in rows} | {case_id for case_id, _ in [*group.failed, *group.stale]}
        missing = len(case_ids - attempted)
        per_case = Counter(case.id for _, case, _ in rows)
        low, high = min(per_case.values(), default=0), max(per_case.values(), default=0)
        summary.append(head | {
            key: group.first.get(key) for key in ("temperature", "prompt_version", "hardware")
        } | {
            "scored": len(rows),
            "errors": len(group.failed),
            "stale": len(group.stale),
            "missing": missing,
            "repeats": str(low) if low == high else f"{low}-{high}",
            # Only a complete setup can be compared fairly with another.
            "complete": not (group.failed or group.stale) and set(per_case) == case_ids and low == high,
        } | _summarise(rows) | _costs(group.records, (prices or {}).get(head["model_key"])))
        breakdown += [head | {"dimension": d, "value": v, "accuracy": _share(flags)}
                      for (d, v), flags in buckets(rows)]

        for record, case, expected in rows:
            answer = answer_of(record)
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
