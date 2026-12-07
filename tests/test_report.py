import json
import re
from pathlib import Path

import pytest

from vce.cases import Case
from vce.report import build_data, render_html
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
