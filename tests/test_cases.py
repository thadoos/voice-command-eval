import json
from pathlib import Path

import pytest

from vce.cases import expected_for, input_hash, load_cases, targets_for

ROOT = Path(__file__).parents[1]
HOST = ROOT / "cases" / "host_commands.json"


def real():
    return {c.id: c for c in load_cases(ROOT / "cases" / "cases.jsonl", HOST)}


def write(tmp_path, *cases, array=False):
    p = tmp_path / "c.jsonl"
    text = json.dumps(list(cases), indent=2) if array else "\n".join(map(json.dumps, cases))
    p.write_text(text, encoding="utf-8")
    return p


def test_real_cases_load_with_host_commands():
    cases = real()
    assert len(cases) == 26
    assert all({"h_back", "h_read_aloud"} <= {t.id for t in c.targets} for c in cases.values())


def test_json_array_loads(tmp_path, case_dict):
    assert load_cases(write(tmp_path, case_dict(), array=True), HOST)[0].id == "x1"


def test_viewport_only_filters_and_overrides():
    c = real()["c007"]
    assert "t_signout" not in {t.id for t in targets_for(c, "viewport_only")}
    assert expected_for(c, "viewport_only").target == "none"
    assert expected_for(c, "whole_page").accepted() == {"t_signout"}


def test_list_target_accepts_any_member():
    assert real()["c001"].expected.accepted() == {"t_home", "t_home_footer"}


def test_input_hash_changes_with_utterance(tmp_path, case_dict):
    a = load_cases(write(tmp_path, case_dict()), HOST)[0]
    b = load_cases(write(tmp_path, case_dict(utterance="open setting")), HOST)[0]
    assert input_hash(a, "whole_page") != input_hash(b, "whole_page")


@pytest.mark.parametrize("over", [
    {"expected": {"route": "command", "target": "t_missing"}},
    {"expected": {"route": "other", "target": "t_settings"}},
    {"targets": [{"id": "t_settings", "name": "Settings", "in_viewport": False}]},
])
def test_bad_labels_name_the_case(tmp_path, case_dict, over):
    with pytest.raises(ValueError, match="x1"):
        load_cases(write(tmp_path, case_dict(**over)), HOST)


def test_duplicate_case_ids_rejected(tmp_path, case_dict):
    with pytest.raises(ValueError, match="x1"):
        load_cases(write(tmp_path, case_dict(), case_dict()), HOST)
