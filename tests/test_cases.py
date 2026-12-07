import json
from pathlib import Path

import pytest

from vce.cases import expected_for, input_hash, load_cases, targets_for

ROOT = Path(__file__).parents[1]
HOST = ROOT / "cases" / "host_commands.json"
SCREEN_FIELDS = ("screen_type", "scroll_y", "targets")


def real():
    return {c.id: c for c in load_cases(ROOT / "cases" / "cases.jsonl", HOST)}


def write_screen(tmp_path, name, screen):
    folder = tmp_path / "screens"
    folder.mkdir(exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps(screen), encoding="utf-8")


def write_rows(tmp_path, *rows, array=False):
    p = tmp_path / "c.jsonl"
    text = json.dumps(list(rows), indent=2) if array else "\n".join(map(json.dumps, rows))
    p.write_text(text, encoding="utf-8")
    return p


def write(tmp_path, *cases, array=False):
    """Split each full case dict into a screen file and a case row naming it."""
    rows = []
    for number, case in enumerate(cases):
        write_screen(tmp_path, f"s{number}", {key: case[key] for key in SCREEN_FIELDS if key in case})
        rows.append({k: v for k, v in case.items() if k not in SCREEN_FIELDS} | {"screen": f"s{number}"})
    return write_rows(tmp_path, *rows, array=array)


def test_real_cases_load_with_host_commands():
    cases = real()
    assert {f"c{number:03}" for number in range(1, 27)} <= set(cases)
    assert all({"h_back", "h_read_aloud"} <= {t.id for t in c.targets} for c in cases.values())


def test_case_takes_targets_from_its_screen(tmp_path, case_dict):
    case = load_cases(write(tmp_path, case_dict(scroll_y=40)), HOST)[0]
    assert (case.screen, case.screen_type, case.scroll_y) == ("s0", "settings", 40)
    assert [t.id for t in case.targets][:2] == ["t_settings", "h_back"]


@pytest.mark.parametrize("field, value", [("targets", []), ("screen_type", "settings"), ("scroll_y", 0)])
def test_case_listing_screen_fields_is_rejected(tmp_path, case_dict, field, value):
    write_screen(tmp_path, "s1", {"screen_type": "settings", "targets": case_dict()["targets"]})
    row = {k: v for k, v in case_dict().items() if k not in SCREEN_FIELDS} | {"screen": "s1", field: value}
    with pytest.raises(ValueError, match=f"x1.*{field}"):
        load_cases(write_rows(tmp_path, row), HOST)


@pytest.mark.parametrize("over, wanted", [({"screen": "nowhere"}, "x1.*nowhere"), ({}, "x1.*screen")])
def test_unknown_or_missing_screen_names_the_case(tmp_path, case_dict, over, wanted):
    row = {k: v for k, v in case_dict().items() if k not in SCREEN_FIELDS} | over
    with pytest.raises(ValueError, match=wanted):
        load_cases(write_rows(tmp_path, row), HOST)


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
