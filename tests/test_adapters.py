from types import SimpleNamespace

import httpx2
import openai
import pytest

from vce.adapters import _read_response, build_request, openai_chat
from vce.cases import Case
from vce.models import ModelConfig

MODEL = ModelConfig(key="m", provider="ollama", base_url="http://x/v1", model="m", tier="small", runs_on="mac")
DOWN = openai.APIConnectionError(request=httpx2.Request("POST", "http://x"))


def reply(content='{"route":"command","target":"t_settings"}', prompt_tokens=100):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop", logprobs=None)],
        usage=SimpleNamespace(prompt_tokens=prompt_tokens, completion_tokens=10))


class Fake:
    def __init__(self, *outcomes):
        self.outcomes, self.calls = list(outcomes), []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def call(client, case_dict, model=MODEL):
    waits = []
    result = openai_chat(client, model, "sys", Case(**case_dict()), "whole_page", 0.0, 0, sleep=waits.append)
    return result, waits


def test_success(case_dict):
    client = Fake(reply())
    result, _ = call(client, case_dict)
    assert result.valid and result.parsed.target == "t_settings" and result.error is None
    assert client.calls[0]["response_format"]["type"] == "json_schema"
    assert client.calls[0]["seed"] == 0


def test_retries_with_backoff(case_dict):
    result, waits = call(Fake(DOWN, DOWN, reply()), case_dict)
    assert result.valid and waits == [2, 4]


def test_gives_up_without_raising(case_dict):
    result, waits = call(Fake(*[DOWN] * 5), case_dict)
    assert result.error and not result.valid and waits == [2, 4, 8, 16]


def test_other_errors_not_retried(case_dict):
    result, waits = call(Fake(RuntimeError("bad request")), case_dict)
    assert "bad request" in result.error and waits == []


def test_no_choices_is_an_error(case_dict):
    result, _ = call(Fake(SimpleNamespace(choices=None, usage=None)), case_dict)
    assert result.error and not result.valid


def test_null_content_is_invalid_not_error(case_dict):
    result, _ = call(Fake(reply(content=None)), case_dict)
    assert result.error is None and not result.valid


def test_possible_truncation_is_an_error(case_dict):
    remote = MODEL.model_copy(update={"provider": "openrouter"})
    result, _ = call(Fake(reply(prompt_tokens=3900)), case_dict, remote)
    assert "truncat" in result.error


def test_ollama_truncation_is_not_guessed_from_token_counts(case_dict):
    # Ollama is checked exactly, before the run (vce.models.oversized_prompt).
    result, _ = call(Fake(reply(prompt_tokens=3900)), case_dict)
    assert result.error is None


def test_error_finish_reason_is_an_error(case_dict):
    response = reply(content="")
    response.choices[0].finish_reason = "error"
    result, _ = call(Fake(response), case_dict)
    assert result.error and not result.valid


def test_malformed_response_does_not_raise(case_dict):
    response = reply()
    response.choices[0].message = None
    result, _ = call(Fake(response), case_dict)
    assert result.error and not result.valid


@pytest.mark.parametrize("total,out", [(500, 400), (None, 20)])
def test_tokens_out_counts_thinking(total, out):
    choice = SimpleNamespace(message=SimpleNamespace(content='{"route":"other","target":"none"}'),
                             finish_reason="stop", logprobs=None)
    usage = SimpleNamespace(prompt_tokens=100, completion_tokens=20, total_tokens=total)
    model = ModelConfig(key="g", provider="gemini", base_url="x", model="gemini-x", tier="hosted",
                        runs_on="hosted", context_length=32768)
    result = _read_response(SimpleNamespace(choices=[choice], usage=usage), model, ["t_settings"], 5)
    assert (result.tokens_in, result.tokens_out) == (100, out)


def test_gemini_is_not_sent_fields_it_rejects(case_dict):
    model = ModelConfig(key="g", provider="gemini", base_url="x", model="gemini-x", tier="hosted",
                        runs_on="hosted", logprobs=False)
    request = build_request(model, "sys", Case(**case_dict()), "whole_page", 0.0, 1)
    assert not {"seed", "logprobs", "top_logprobs"} & set(request)
