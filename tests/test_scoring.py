import pytest

from vce.cases import Case
from vce.scoring import score


@pytest.fixture
def cases(case_dict):
    targets = [{"id": "t_a", "name": "A"}, {"id": "t_b", "name": "B"}]
    labels = {"k1": ("command", "t_a"), "k2": ("other", "none"), "k3": ("command", "ambiguous"),
              "k4": ("command", ["t_a", "t_b"]), "k5": ("command", "t_b"), "k6": ("other", "none")}
    return [Case(**case_dict(id=i, targets=targets, expected={"route": r, "target": t}))
            for i, (r, t) in labels.items()]


def record(case_id, route=None, target=None, **over):
    base = {"run_id": "r", "model_key": "m", "case_id": case_id, "context_condition": "whole_page",
            "repeat": 0, "temperature": 0, "prompt_version": "route_v1", "hardware": "h",
            "latency_ms": 100, "latency_source": "measured", "raw_output": "", "error": None,
            "valid": route is not None, "parsed": {"route": route, "target": target} if route else None}
    return base | over


# Hand-checked: k1 missed, k2 false activation, k3 guessed, k4 right, k5 invalid, k6 right.
RUN = [record("k1", error="down"), record("k1", "other", "none"), record("k2", "command", "t_a"),
       record("k3", "command", "t_a"), record("k4", "command", "t_b"), record("k5"),
       record("k6", "other", "none")]


def test_known_answers(cases):
    summary, breakdown, failures = score(RUN, cases)
    row = summary.iloc[0]
    assert row["accuracy"] == "2/6 (33.3%)"
    assert row["invalid"] == "1/6 (16.7%)"
    assert row["false_activation"] == "1/2 (50.0%)"
    assert row["missed_command"] == "1/4 (25.0%)"
    assert row["wrong_target"] == "1/4 (25.0%)"
    assert row["forced_target"] == "2/3 (66.7%)"
    assert row["stability"] == "n/a"
    assert (row["errors"], row["stale"], row["missing"]) == (0, 0, 0)
    assert sorted(failures["case_id"]) == ["k1", "k2", "k3", "k5"]
    assert {"tag", "screen_type", "set", "route", "kind"} >= set(breakdown["dimension"])


def test_stale_and_error_records_excluded(cases):
    row = score([record("k1", "command", "t_a", input_hash="old"), record("k2", error="down")], cases)[0].iloc[0]
    assert (row["stale"], row["errors"], row["missing"], row["accuracy"]) == (1, 1, 6, "n/a")


def test_stability(cases):
    run = [record("k1", "command", "t_a"), record("k1", "command", "t_a", repeat=1),
           record("k2", "other", "none"), record("k2", "command", "t_a", repeat=1)]
    assert score(run, cases)[0].iloc[0]["stability"] == "1/2 (50.0%)"
