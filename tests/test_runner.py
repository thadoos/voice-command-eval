import itertools
import json

import pytest

from vce.adapters import CallResult
from vce.cases import Case
from vce.models import ModelConfig
from vce.prompt import Parsed
from vce.records import read_records
from vce.runner import blocked_cases, pending_calls, run_calls, setup_for

MODEL = ModelConfig(key="m", provider="ollama", base_url="http://x/v1", model="m", tier="small", runs_on="mac")
INFO = {"model_digest": "d1", "server_version": "1.0", "context_length": 4096}


def result(error=None):
    parsed = None if error else Parsed(route="command", target="t_settings")
    return CallResult(parsed=parsed, valid=error is None, latency_ms=5, error=error)


@pytest.fixture
def lab(tmp_path, case_dict):
    numbers = itertools.count(1)

    class Lab:
        dir = tmp_path
        cases = [Case(**case_dict()), Case(**case_dict(id="x2"))]

        def run(self, outcome=result, *, cases=None, model=MODEL, repeats=1, fresh=False,
                run_id=None, temperature=0.0, hardware="test", info=INFO):
            setup = setup_for(model, condition="whole_page", temperature=temperature,
                              prompt_version="route_v1", hardware=hardware, info=info)
            pending = pending_calls(model, cases or self.cases, setup, tmp_path, repeats, "route_v1", fresh)
            calls = []

            def call(client, model, system, case, *args, **kwargs):
                calls.append(case.id)
                return outcome()

            path = run_calls(model, None, pending, setup=setup, run_id=run_id or f"r{next(numbers)}",
                             runs_dir=tmp_path, prompt_version="route_v1", info=info, call=call)
            return path, calls

    return Lab()


def test_one_record_per_case_and_repeat(lab):
    path, calls = lab.run(repeats=2)
    records = read_records(path)
    assert path.name == "r1_m.jsonl" and len(records) == 4 and len(calls) == 4
    assert records[0]["parsed"]["target"] == "t_settings" and records[0]["hardware"] == "test"


def test_second_run_calls_nothing_and_writes_nothing(lab):
    lab.run()
    path, calls = lab.run()
    assert path is None and calls == [] and len(list(lab.dir.glob("*.jsonl"))) == 1


def test_only_new_or_edited_cases_are_called(lab, case_dict):
    lab.run()
    edited = Case(**case_dict(utterance="open the settings"))
    added = Case(**case_dict(id="x3"))
    _, calls = lab.run(cases=[edited, lab.cases[1], added])
    assert calls == ["x1", "x3"]


def test_more_repeats_call_only_the_new_ones(lab):
    lab.run()
    path, calls = lab.run(repeats=3)
    assert len(calls) == 4 and {r["repeat"] for r in read_records(path)} == {1, 2}


def test_failed_calls_are_retried(lab):
    lab.run(lambda: result(error="down"))
    _, calls = lab.run()
    assert calls == ["x1", "x2"]


@pytest.mark.parametrize("change", [
    {"temperature": 0.7},
    {"hardware": "desktop"},
    {"model": MODEL.model_copy(update={"extra_body": {"reasoning_effort": "high"}})},
    {"info": INFO | {"model_digest": "d2"}},
    {"info": INFO | {"server_version": "2.0"}},
])
def test_a_different_setup_calls_everything(lab, change):
    lab.run()
    _, calls = lab.run(**change)
    assert calls == ["x1", "x2"]


def test_context_length_alone_does_not_rerun(lab):
    lab.run()
    _, calls = lab.run(info=INFO | {"context_length": 8192})
    assert calls == []


def test_fresh_calls_everything(lab):
    lab.run()
    _, calls = lab.run(fresh=True)
    assert calls == ["x1", "x2"]


def test_half_written_line_does_not_hide_good_records(lab):
    path, _ = lab.run()
    with path.open("ab") as file:
        file.write(b'{"raw_output": "\xe2')
    _, calls = lab.run()
    assert calls == [] and len(read_records(path)) == 2


def test_never_appends_to_an_existing_log(lab):
    lab.run(run_id="same")
    with pytest.raises(FileExistsError):
        lab.run(run_id="same", fresh=True)


def test_server_context_length_is_recorded(lab):
    path, _ = lab.run(info=INFO | {"context_length": 8192})
    assert read_records(path)[0]["context_length"] == 8192


@pytest.mark.parametrize("change", [{"logprobs": False}, {"base_url": "http://elsewhere/v1"}])
def test_a_different_request_calls_everything(lab, change):
    lab.run()
    _, calls = lab.run(model=MODEL.model_copy(update=change))
    assert calls == ["x1", "x2"]


def test_a_changed_request_layout_calls_everything(lab, monkeypatch):
    lab.run()
    monkeypatch.setattr("vce.adapters.build_messages", lambda *args: [{"role": "user", "content": "new layout"}])
    _, calls = lab.run()
    assert calls == ["x1", "x2"]


def length_check(case_dict, limit):
    """Three cases on one screen, one on another, checked against a window of `limit` characters."""
    other = [{"id": "t_home", "name": "Home", "in_viewport": True}]
    cases = [Case(**case_dict(id="a", utterance="go")), Case(**case_dict(id="b", utterance="open settings")),
             Case(**case_dict(id="c", utterance="go on")),
             Case(**case_dict(id="d", targets=other, expected={"route": "command", "target": "t_home"}))]
    sent = []

    def check(model, messages):
        said = json.loads(messages[-1]["content"])["utterance"]
        sent.append(said)
        return "too long" if len(said) > limit else None

    return blocked_cases(MODEL, cases, "system", "whole_page", check), sent


def test_prompt_length_is_checked_once_per_screen(case_dict, capsys):
    blocked, sent = length_check(case_dict, limit=1000)
    assert blocked == {} and len(sent) == 2
    # The stand-in is longer than every utterance it speaks for.
    assert all(len(said) >= len("open settings") for said in sent)
    assert "screen 2/2" in capsys.readouterr().out


def test_a_screen_that_does_not_fit_is_checked_case_by_case(case_dict):
    blocked, sent = length_check(case_dict, limit=4)
    assert blocked == {"b": "too long", "c": "too long", "d": "too long"}
    assert len(sent) == 6


def test_hosted_models_are_not_checked(case_dict, capsys):
    hosted = MODEL.model_copy(update={"provider": "openrouter"})
    assert blocked_cases(hosted, [Case(**case_dict())], "system", "whole_page", lambda *a: 1 / 0) == {}
    assert capsys.readouterr().out == ""
