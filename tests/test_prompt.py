import json

import pytest

from vce.cases import Case
from vce.prompt import build_messages, build_schema, load_prompt, parse_reply

IDS = ["t_a", "t_b"]


def test_schema_enum():
    assert build_schema(IDS)["properties"]["target"]["enum"] == ["t_a", "t_b", "none", "ambiguous"]


@pytest.mark.parametrize("condition,shown", [("whole_page", False), ("viewport_only", False), ("flagged", True)])
def test_viewport_flag_only_in_flagged(case_dict, condition, shown):
    system, user = build_messages(load_prompt("route_v1"), Case(**case_dict()), condition)
    assert ("in_viewport" in json.loads(user["content"])["targets"][0]) is shown
    assert ("in_viewport" in system["content"]) is shown


@pytest.mark.parametrize("raw", [
    '{"route":"command","target":"t_a"}',
    '```json\n{"route":"command","target":"t_a"}\n```',
    '<think>\nhmm\n</think>\n{"route":"command","target":"t_a"}',
])
def test_parses(raw):
    assert parse_reply(raw, IDS).target == "t_a"


@pytest.mark.parametrize("raw", [
    None, "", "sure! t_a", "[]",
    '{"route":"command","target":"t_zzz"}',
    '{"route":"chat","target":"none"}',
    '{"route":"command","target":"t_a","confidence":2}',
    '{"route":"command"}',
])
def test_invalid(raw):
    assert parse_reply(raw, IDS) is None
