import pandas as pd
import pytest

from vce.cases import Case, Expected, input_hash
from vce.scoring import labels, score, size_bucket, tone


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
    assert set(breakdown["dimension"]) == {"screen_type", "screen_size", "noise", "set", "route", "kind"}


def test_stale_and_error_records_excluded(cases):
    row = score([record("k1", "command", "t_a", input_hash="old"), record("k2", error="down")], cases)[0].iloc[0]
    assert (row["stale"], row["errors"], row["missing"], row["accuracy"]) == (1, 1, 4, "n/a")


def test_stability(cases):
    run = [record("k1", "command", "t_a"), record("k1", "command", "t_a", repeat=1),
           record("k2", "other", "none"), record("k2", "command", "t_a", repeat=1)]
    assert score(run, cases)[0].iloc[0]["stability"] == "1/2 (50.0%)"


def test_two_runs_of_one_setup_give_one_row(cases):
    run = [record("k1", "command", "t_a"), record("k2", "other", "none", run_id="r2")]
    summary = score(run, cases)[0]
    assert len(summary) == 1 and summary.iloc[0]["scored"] == 2


def test_superseded_stale_record_is_not_counted(cases):
    current = input_hash(cases[0], "whole_page")
    run = [record("k1", "command", "t_a", input_hash="old"),
           record("k1", "command", "t_a", input_hash=current, run_id="r2")]
    row = score(run, cases)[0].iloc[0]
    assert (row["stale"], row["scored"]) == (0, 1)


def test_different_setups_get_distinct_labels(cases):
    run = [record("k1", "command", "t_a", model_digest="d1"), record("k1", "command", "t_a", model_digest="d2")]
    summary = score(run, cases)[0]
    assert len(summary) == 2 and len(set(labels(summary))) == 2


def test_labels_name_what_differs(cases):
    run = [record("k1", "command", "t_a"), record("k1", "command", "t_a", hardware="desktop"),
           record("k1", "command", "t_a", model_key="n")]
    assert labels(score(run, cases)[0]) == ["m, h", "m, desktop", "n"]


@pytest.mark.parametrize("answer,expected,wanted", [
    (("command", "t_a"), ("command", "t_a"), "right"),
    (("other", "none"), ("command", "t_a"), "nothing_run"),
    (("command", "none"), ("command", "t_a"), "nothing_run"),
    (("command", "ambiguous"), ("command", "t_a"), "nothing_run"),
    (None, ("command", "t_a"), "nothing_run"),
    (("other", "t_a"), ("command", "t_b"), "nothing_run"),
    (("command", "t_a"), ("command", "t_b"), "wrong_action"),
    (("command", "t_a"), ("other", "none"), "wrong_action"),
])
def test_tone(answer, expected, wanted):
    assert tone(answer, Expected(route=expected[0], target=expected[1])) == wanted


def score_one(case_dict, expected, answer):
    case = Case(**case_dict(targets=[{"id": "t_a", "name": "A"}],
                            expected={"route": expected[0], "target": expected[1]}))
    summary, _, failures = score([record("x1", *answer)], [case])
    return summary.iloc[0], failures


@pytest.mark.parametrize("expected,answer", [
    (("command", "none"), ("other", "none")),
    (("other", "none"), ("command", "none")),
])
def test_no_action_answers_are_the_same(case_dict, expected, answer):
    row, failures = score_one(case_dict, expected, answer)
    assert row["accuracy"] == "1/1 (100.0%)"
    assert failures.empty
    assert tone(answer, Expected(route=expected[0], target=expected[1])) == "right"


def test_command_none_for_other_is_not_a_false_activation(case_dict):
    row, _ = score_one(case_dict, ("other", "none"), ("command", "none"))
    assert row["false_activation"] == "0/1 (0.0%)"


def test_command_ambiguous_for_other_is_still_a_false_activation(case_dict):
    row, _ = score_one(case_dict, ("other", "none"), ("command", "ambiguous"))
    assert (row["accuracy"], row["false_activation"]) == ("0/1 (0.0%)", "1/1 (100.0%)")


def test_other_for_a_real_target_is_still_missed(case_dict):
    row, failures = score_one(case_dict, ("command", "t_a"), ("other", "none"))
    assert (row["accuracy"], row["missed_command"]) == ("0/1 (0.0%)", "1/1 (100.0%)")
    assert len(failures) == 1


def test_other_with_a_real_target_for_command_none_is_wrong(case_dict):
    row, failures = score_one(case_dict, ("command", "none"), ("other", "t_a"))
    assert row["accuracy"] == "0/1 (0.0%)"
    assert len(failures) == 1


@pytest.mark.parametrize("answer", [("other", "none"), ("other", "t_a")])
def test_none_only_commands_cannot_be_missed(case_dict, answer):
    row, _ = score_one(case_dict, ("command", "none"), answer)
    assert row["missed_command"] == "n/a"


def all_cases(**over):
    return [record(i, "other", "none", **over) for i in ("k1", "k2", "k3", "k4", "k5", "k6")]


@pytest.mark.parametrize("extra,repeats,complete", [
    ([], "1", True),
    (all_cases(repeat=1), "2", True),
    ([record("k1", "other", "none", repeat=1)], "1-2", False),
    ([record("k1", error="down", repeat=1)], "1", False),
])
def test_complete_needs_even_repeats_and_no_failures(cases, extra, repeats, complete):
    row = score(all_cases() + extra, cases)[0].iloc[0]
    assert (row["repeats"], row["complete"]) == (repeats, complete)


@pytest.mark.parametrize("count, bucket", [
    (10, "up to 10"), (11, "11-40"), (40, "11-40"), (41, "41-100"), (100, "41-100"), (101, "over 100"),
])
def test_size_bucket_edges(count, bucket):
    assert size_bucket(count) == bucket


def test_breakdown_by_page_targets_and_noise(case_dict):
    targets = [{"id": f"t_{n}", "name": str(n)} for n in range(10)] + [{"id": "h_back", "name": "Go back"}]
    case = Case(**case_dict(targets=targets + [{"id": "t_x", "name": "X"}], noise="stt-error",
                            expected={"route": "command", "target": "t_x"}))
    breakdown = score([record("x1", "command", "t_x")], [case])[1]
    found = set(zip(breakdown["dimension"], breakdown["value"]))
    assert {("screen_size", "11-40"), ("noise", "stt-error")} <= found  # 11 page targets: h_ ids do not count


def test_cost_counts_every_logged_call(cases):
    used = {"tokens_in": 1_000_000, "tokens_out": 100_000}
    run = [record("k1", "command", "t_a", **used), record("k2", error="cut", **used), record("k3", error="refused")]
    assert score(run, cases, {"m": (0.30, 2.50)})[0].iloc[0]["cost_usd"] == 1.1


@pytest.mark.parametrize("prices", [None, {"another": (1, 1)}])
def test_cost_is_blank_without_a_price(cases, prices):
    run = [record("k1", "command", "t_a", tokens_in=10, tokens_out=5)]
    assert pd.isna(score(run, cases, prices)[0].iloc[0]["cost_usd"])


def test_cost_is_blank_without_token_counts(cases):
    assert pd.isna(score([record("k1", "command", "t_a")], cases, {"m": (1, 1)})[0].iloc[0]["cost_usd"])


def test_labels_call_a_missing_machine_hosted(cases):
    run = [record("k1", "command", "t_a"), record("k1", "command", "t_a", hardware=None)]
    assert sorted(labels(score(run, cases)[0])) == ["m, h", "m, hosted"]
