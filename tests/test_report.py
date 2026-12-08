import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from vce.cases import Case
from vce.report import build_data, model_parts, render_html
from vce.scoring import score

ASSETS = Path(__file__).parents[1] / "vce" / "report_assets"
HOSTILE = '</script><script>alert(1)</script><img src=x onerror=alert(2)>'


@pytest.fixture
def cases(case_dict):
    targets = [{"id": "t_a", "name": "Reply", "context": "row 1"}, {"id": "t_b", "name": "Reply", "context": "row 2"},
               {"id": "t_c", "name": "Send"}]
    labels = {"k1": ("command", "t_b"), "k2": ("other", "none"), "k3": ("command", ["t_a", "t_b"])}
    return [Case(**case_dict(id=i, targets=targets, expected={"route": r, "target": t}))
            for i, (r, t) in labels.items()]


def record(case_id, route=None, target=None, **over):
    base = {"run_id": "r", "model_key": "m", "case_id": case_id, "context_condition": "whole_page",
            "repeat": 0, "temperature": 0.0, "prompt_version": "route_v1", "hardware": "h",
            "latency_ms": 100, "latency_source": "measured", "raw_output": "raw", "error": None,
            "valid": route is not None,
            "parsed": {"route": route, "target": target, "confidence": 0.5} if route else None}
    return base | over


def data_for(records, cases):
    return build_data(records, cases, score(records, cases)[0])


def only_results(data, case_id):
    case = next(c for c in data["cases"] if c["id"] == case_id)
    return next(iter(case["results"].values()))


@pytest.mark.parametrize("answer,tone,text,sub", [
    (("command", "t_b"), "right", "Reply", "row 2"),
    (("command", "t_a"), "wrong_action", "Reply", "row 1"),
    (("other", "none"), "nothing_run", "Not a command", None),
    (("command", "none"), "nothing_run", "No target", None),
    (("command", "ambiguous"), "nothing_run", "Ambiguous", None),
    ((None, None), "nothing_run", "Invalid reply", None),
])
def test_answers_in_words(cases, answer, tone, text, sub):
    cell = only_results(data_for([record("k1", *answer)], cases), "k1")
    assert (cell["tone"], cell["text"], cell["sub"]) == (tone, text, sub)


def test_expected_in_words(cases):
    data = data_for([record("k1", "command", "t_b")], cases)
    words = {c["id"]: (c["expected"]["text"], c["expected"]["sub"]) for c in data["cases"]}
    assert words == {"k1": ("Reply", "row 2"), "k2": ("Not a command", None), "k3": ("Reply", "row 1 or row 2")}


def test_repeats_show_the_common_answer(cases):
    records = [record("k1", "command", "t_a"), record("k1", "command", "t_b", repeat=1),
               record("k1", "command", "t_a", repeat=2)]
    cell = only_results(data_for(records, cases), "k1")
    assert (cell["sub"], cell["right"], cell["total"], len(cell["replies"])) == ("row 1", 1, 3, 3)


def test_failed_calls_show_as_errors(cases):
    cell = only_results(data_for([record("k1", error="down")], cases), "k1")
    assert (cell["tone"], cell["text"], cell["replies"][0]["error"]) == ("error", "Error", "down")


def test_incomplete_setup_is_not_complete(cases):
    full = [record(i, "other", "none") for i in ("k1", "k2", "k3")]
    partial = [record("k2", "other", "none", model_key="n")]
    data = data_for(full + partial, cases)
    assert {s["model"]: s["complete"] for s in data["setups"]} == {"m": True, "n": False}


@pytest.mark.parametrize("model_id, parts", [
    ("qwen3:8b", ("Qwen", "Qwen3", "8b")),
    ("qwen3.5:9b", ("Qwen", "Qwen3.5", "9b")),
    ("gemma4:e4b", ("Gemma", "Gemma4", "e4b")),
    ("meta-llama/llama-3.1-8b-instruct", ("Llama", "Llama-3.1-8b-instruct", "default")),
    ("qwen3", ("Qwen", "Qwen3", "default")),
])
def test_model_parts(model_id, parts):
    assert model_parts(model_id) == parts


def test_setups_carry_family_version_and_size(cases):
    records = [record("k1", "command", "t_b", model_key="qwen3:8b"),
               record("k1", "command", "t_b", model_key="gemma4:e4b")]
    data = data_for(records, cases)
    assert data["setups"]
    for entry in data["setups"]:
        assert (entry["family"], entry["version"], entry["size"]) == model_parts(entry["modelId"] or entry["model"])


def test_jev_is_not_tied_to_a_chat_prompt(cases):
    records = [record("k1", "command", "t_b", prompt_version="route_v2"),
               record("k1", "command", "t_b", model_key="jev", prompt_version="jev_v1", method="jev_api")]
    data = data_for(records, cases)
    assert {s["model"]: s["prompt"] for s in data["setups"]} == {"m": "route_v2", "jev": None}


def test_setups_carry_numeric_values(cases):
    records = [record("k1", "command", "t_b"), record("k2", "command", "t_a"),
               record("k3", "other", "none", latency_ms=300)]
    assert data_for(records, cases)["setups"][0]["values"] == {
        "accuracy": {"count": 1, "total": 3},
        "falseActivation": {"count": 1, "total": 1},
        "missedCommand": {"count": 1, "total": 2},
        "wrongTarget": {"count": 0, "total": 2},
        "forcedTarget": {"count": 1, "total": 1},
        "latencyP50": 100,
        "latencyP95": 280,
        "costPerCall": None,
    }


def test_values_that_do_not_apply_are_null(cases):
    values = data_for([record("k1", "command", "t_b", latency_source="none")], cases)["setups"][0]["values"]
    assert [values[key] for key in ("falseActivation", "forcedTarget", "latencyP50", "latencyP95")] == [None] * 4


def test_hostile_output_stays_data(cases):
    page = render_html(data_for([record("k1", "command", "t_b", raw_output=HOSTILE)], cases))
    assert HOSTILE not in page and "<img" not in page
    payload = re.search(r'<script type="application/json" id="data">(.*?)</script>', page, re.S).group(1)

    def reject(constant):
        raise ValueError(constant)

    data = json.loads(payload, parse_constant=reject)
    assert only_results(data, "k1")["replies"][0]["raw"] == HOSTILE


def test_page_is_self_contained(cases):
    page = render_html(data_for([record("k1", error="down")], cases))
    assert page.count("data:font/woff2;base64,") == 2
    assert not re.search(r"https?://", page)
    assert "Content-Security-Policy" in page


def test_script_never_writes_html():
    script = (ASSETS / "report.js").read_text(encoding="utf-8")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", script)


def test_report_lists_cases_with_no_runs(cases):
    data = data_for([], cases)
    assert data["setups"] == [] and [c["id"] for c in data["cases"]] == ["k1", "k2", "k3"]


def test_score_writes_a_report_with_no_logs(tmp_path):
    log = tmp_path / "empty.jsonl"
    log.write_text("", encoding="utf-8")
    script = Path(__file__).parents[1] / "score.py"
    done = subprocess.run([sys.executable, str(script), str(log), "--out", str(tmp_path)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "report.html").is_file()


def test_overrides_are_in_words(case_dict):
    case = Case(**case_dict(screen="s1", expected_by_condition={"viewport_only": {"route": "command", "target": "none"}}))
    entry = data_for([], [case])["cases"][0]
    assert entry["screenId"] == "s1"
    assert entry["overrides"] == [{"condition": "viewport_only", "text": "No target", "sub": None}]


def test_in_page_links_change_the_hash_themselves():
    # A bare "#..." link leaves the page when the report is embedded in a preview.
    script = (ASSETS / "report.js").read_text(encoding="utf-8")
    assert script.count("href:") == 1


def test_report_carries_the_cost(cases):
    run = [record("k1", "command", "t_a", tokens_in=1_000_000, tokens_out=100_000)]
    prices = {run[0]["model_key"]: (0.30, 2.50)}
    data = build_data(run, cases, score(run, cases, prices)[0])
    assert data["setups"][0]["metrics"]["cost_usd"] == 0.55


def test_report_carries_the_cost_per_call(cases):
    runs = [record("k1", "command", "t_a", tokens_in=1_000_000, tokens_out=0),
            record("k1", "command", "t_a", tokens_in=3_000_000, tokens_out=0, repeat=1)]
    data = build_data(runs, cases, score(runs, cases, {"m": (0.5, 0)})[0])
    assert data["setups"][0]["values"]["costPerCall"] == 1.0
    assert data_for(runs, cases)["setups"][0]["values"]["costPerCall"] is None
