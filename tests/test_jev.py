import json

import httpx2
import pytest

from vce.cases import Case
from vce.jev import build_request, jev_api, load_design
from vce.models import ModelConfig, make_client
from vce.prompt import FLAGGED_RULE

MODEL = ModelConfig(key="jev", provider="typesafe", base_url="https://api.typesafe.ai/v1", model="jev-1.14.0",
                    api_key_env="TYPESAFE_API_KEY", tier="hosted", runs_on="hosted", context_length=65536)
DESIGN = load_design("jev_v1")
V2 = load_design("jev_v2")


def body(p_command=0.9, choice="t_settings", probabilities=None, tokens_in=100):
    return {"model": "jev-1.14.0",
            "answers": {"is_command": {"type": "noul", "noul": p_command},
                        "target": {"type": "choice", "choice": choice, "confidence": 0.7,
                                   "probabilities": probabilities or {choice: 0.8, "none": 0.2}}},
            "usage": {"input_tokens": tokens_in, "output_tokens": 38}}


def body_v2(actionable=0.9, ambiguous=0.2, choice="t_settings"):
    reply = body(choice=choice)
    del reply["answers"]["is_command"]
    reply["answers"]["actionable"] = {"type": "noul", "noul": actionable}
    reply["answers"]["ambiguous"] = {"type": "noul", "noul": ambiguous}
    return reply


def call(case_dict, *outcomes, condition="whole_page", design=DESIGN, **over):
    """Each outcome is a JSON body, a (status, text) pair or an exception, used in turn."""
    left, sent, waits = list(outcomes), [], []

    def handle(request):
        sent.append(request)
        outcome = left.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        if isinstance(outcome, tuple):
            return httpx2.Response(outcome[0], text=outcome[1])
        return httpx2.Response(200, json=outcome)

    client = httpx2.Client(base_url=MODEL.base_url, transport=httpx2.MockTransport(handle))
    result = jev_api(client, MODEL, design, Case(**case_dict(**over)), condition, 0.0, 0, sleep=waits.append)
    return result, sent, waits


def test_request_shape(case_dict):
    _, sent, _ = call(case_dict, body())
    assert str(sent[0].url) == "https://api.typesafe.ai/v1/systemone"
    request = json.loads(sent[0].content)
    assert set(request) == {"model", "state", "questions"} and request["model"] == "jev-1.14.0"
    assert request["state"] == {"targets": [{"id": "t_settings", "name": "Settings"}], "utterance": "open settings"}
    assert request["questions"]["is_command"]["type"] == "noul"
    target = request["questions"]["target"]
    assert target["type"] == "choice" and list(target["criteria"]) == ["t_settings", "none", "ambiguous"]
    assert target["criteria"]["t_settings"] == {"name": "Settings"}


def test_conditions_follow_the_chat_prompt(case_dict):
    targets = [{"id": "t_a", "name": "A", "in_viewport": True}, {"id": "t_b", "name": "B", "in_viewport": False}]
    case = Case(**case_dict(targets=targets, expected={"route": "command", "target": "t_a"}))
    seen = build_request(MODEL, DESIGN, case, "viewport_only", 0.0, 0)
    assert list(seen["questions"]["target"]["criteria"]) == ["t_a", "none", "ambiguous"]
    flagged = build_request(MODEL, DESIGN, case, "flagged", 0.0, 0)
    assert flagged["questions"]["target"]["criteria"]["t_b"] == {"name": "B", "in_viewport": False}
    assert "in_viewport true" in flagged["questions"]["target"]["instructions"]
    assert "in_viewport true" not in seen["questions"]["target"]["instructions"]


def test_command(case_dict):
    result, _, _ = call(case_dict, body())
    assert (result.parsed.route, result.parsed.target) == ("command", "t_settings")
    assert result.parsed.confidence == pytest.approx(0.72)
    assert result.valid and result.error is None and result.latency_ms is not None
    assert (result.tokens_in, result.tokens_out) == (100, 38)
    assert result.probabilities == {"is_command": 0.9, "target": {"t_settings": 0.8, "none": 0.2}}
    assert json.loads(result.raw_output)["model"] == "jev-1.14.0"


@pytest.mark.parametrize("p_command", [0.5, 0.2])
def test_not_a_command_has_no_target(case_dict, p_command):
    result, _, _ = call(case_dict, body(p_command=p_command))
    assert (result.parsed.route, result.parsed.target) == ("other", "none")
    assert result.parsed.confidence == pytest.approx(1 - p_command)


def test_unoffered_choice_is_invalid_not_error(case_dict):
    result, _, _ = call(case_dict, body(choice="t_made_up"))
    assert result.parsed is None and not result.valid and result.error is None


def test_unexpected_shape_is_an_error(case_dict):
    result, _, _ = call(case_dict, {"surprise": True})
    assert "unreadable response" in result.error and "surprise" in result.raw_output and not result.valid


@pytest.mark.parametrize("failure", [(429, "slow down"), (529, "overloaded"), (500, "oops"),
                                     httpx2.ConnectError("down")])
def test_retries(case_dict, failure):
    result, _, waits = call(case_dict, failure, failure, body())
    assert result.valid and waits == [2, 4]


def test_gives_up_without_raising(case_dict):
    result, _, waits = call(case_dict, *[(429, "slow down")] * 5)
    assert "429" in result.error and result.latency_ms is None and waits == [2, 4, 8, 16]


def test_bad_key_is_not_retried(case_dict):
    result, _, waits = call(case_dict, (401, "bad key"))
    assert "401" in result.error and "bad key" in result.error and waits == []


def test_too_many_options_is_not_sent(case_dict):
    targets = [{"id": f"t_{i}", "name": str(i), "in_viewport": True} for i in range(254)]
    result, sent, _ = call(case_dict, targets=targets, expected={"route": "command", "target": "t_0"})
    assert "255" in result.error and sent == []


def test_possible_truncation_is_an_error(case_dict):
    result, _, _ = call(case_dict, body(tokens_in=60000))
    assert "truncat" in result.error and not result.valid


def test_v2_request_shape(case_dict):
    _, sent, _ = call(case_dict, body_v2(), design=V2)
    questions = json.loads(sent[0].content)["questions"]
    assert list(questions) == ["actionable", "ambiguous", "target"]
    for name in ("actionable", "ambiguous"):
        assert questions[name] == {"type": "noul", **V2[name]}
    assert questions["target"]["type"] == "choice"
    assert list(questions["target"]["criteria"]) == ["t_settings", "none"]


@pytest.mark.parametrize("condition", ["viewport_only", "whole_page", "flagged"])
def test_v2_flagged_rule_placement(case_dict, condition):
    questions = build_request(MODEL, V2, Case(**case_dict()), condition, 0.0, 0)["questions"]
    ruled = [name for name, q in questions.items() if FLAGGED_RULE in q["instructions"]]
    assert ruled == (["ambiguous", "target"] if condition == "flagged" else [])


@pytest.mark.parametrize("actionable, ambiguous, route, target, confidence", [
    (0.2, 0.9, "other", "none", 0.8),
    (0.5, 0.9, "other", "none", 0.5),
    (0.9, 0.7, "command", "ambiguous", 0.63),
    (0.9, 0.2, "command", "t_settings", 0.9 * 0.8 * 0.8),
    (0.9, 0.5, "command", "t_settings", 0.9 * 0.5 * 0.8),
])
def test_v2_mapping(case_dict, actionable, ambiguous, route, target, confidence):
    result, _, _ = call(case_dict, body_v2(actionable, ambiguous), design=V2)
    assert (result.parsed.route, result.parsed.target) == (route, target)
    assert result.parsed.confidence == pytest.approx(confidence)
    assert result.valid and result.error is None
    assert result.probabilities == {"actionable": actionable, "ambiguous": ambiguous,
                                    "target": {"t_settings": 0.8, "none": 0.2}}


@pytest.mark.parametrize("choice", ["ambiguous", "t_made_up"])
def test_v2_unoffered_choice_is_invalid_not_error(case_dict, choice):
    result, _, _ = call(case_dict, body_v2(choice=choice), design=V2)
    assert result.parsed is None and not result.valid and result.error is None


@pytest.mark.parametrize("actionable", [0.9, 0.2])
@pytest.mark.parametrize("answer", [None, {}, {"noul": None}])
def test_v2_bad_ambiguous_answer_is_an_error(case_dict, actionable, answer):
    reply = body_v2(actionable)
    if answer is None:
        del reply["answers"]["ambiguous"]
    else:
        reply["answers"]["ambiguous"] = answer
    result, _, _ = call(case_dict, reply, design=V2)
    assert "unreadable response" in result.error and result.parsed is None and not result.valid


def test_v2_too_many_options_is_not_sent(case_dict):
    targets = [{"id": f"t_{i}", "name": str(i), "in_viewport": True} for i in range(255)]
    result, sent, _ = call(case_dict, design=V2, targets=targets, expected={"route": "command", "target": "t_0"})
    assert "256 options" in result.error and sent == []


def test_v2_possible_truncation_is_an_error(case_dict):
    reply = body_v2()
    reply["usage"]["input_tokens"] = 60000
    result, _, _ = call(case_dict, reply, design=V2)
    assert "truncat" in result.error and not result.valid


def test_client_carries_the_key(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    assert make_client(MODEL).headers["authorization"] == "Bearer test-key"
    monkeypatch.delenv("TYPESAFE_API_KEY")
    with pytest.raises(ValueError, match="TYPESAFE_API_KEY"):
        make_client(MODEL)
