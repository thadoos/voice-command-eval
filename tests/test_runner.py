import pytest

from vce.adapters import CallResult
from vce.cases import Case
from vce.models import ModelConfig
from vce.prompt import Parsed
from vce.runner import read_records, run_model

MODEL = ModelConfig(key="m", provider="ollama", base_url="http://x/v1", model="m", tier="small", runs_on="mac")


def result(error=None):
    parsed = None if error else Parsed(route="command", target="t_settings")
    return CallResult(raw_output=None, reasoning=None, parsed=parsed, valid=error is None, latency_ms=5,
                      tokens_in=1, tokens_out=1, finish_reason="stop", logprobs_raw=None, error=error)


@pytest.fixture
def go(tmp_path, case_dict):
    cases = [Case(**case_dict()), Case(**case_dict(id="x2"))]

    def run(outcome=result, model=MODEL, **over):
        calls = []

        def call(client, model, system, case, *args, **kwargs):
            calls.append(case.id)
            return outcome()

        kwargs = dict(run_id="r", runs_dir=tmp_path, condition="whole_page", repeats=2, temperature=0.0,
                      prompt_version="route_v1", hardware="test", info={}, call=call) | over
        return run_model(model, None, cases, **kwargs), calls

    return run


def test_one_record_per_case_and_repeat(go):
    path, calls = go()
    records = read_records(path)
    assert path.name == "r_m.jsonl" and len(records) == 4 and len(calls) == 4
    assert records[0]["parsed"]["target"] == "t_settings" and records[0]["hardware"] == "test"


def test_resume_skips_completed(go):
    go()
    _, calls = go()
    assert calls == []


def test_resume_retries_errors(go):
    go(lambda: result(error="down"))
    path, calls = go()
    assert len(calls) == 4 and len(read_records(path)) == 8


def test_resume_survives_half_written_line(go):
    path, _ = go()
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(lines[:3]) + '\n{"run_id": "r", "case', encoding="utf-8")
    _, calls = go()
    assert len(calls) == 1 and len(read_records(path)) == 4


def test_resume_refuses_changed_settings(go):
    go()
    with pytest.raises(ValueError, match="temperature"):
        go(temperature=0.7)


def test_resume_refuses_changed_model_settings(go):
    go()
    with pytest.raises(ValueError, match="model_settings"):
        go(model=MODEL.model_copy(update={"extra_body": {"reasoning_effort": "high"}}))


def test_resume_refuses_another_machine(go):
    go()
    with pytest.raises(ValueError, match="hardware"):
        go(hardware="desktop")


def test_resume_survives_line_cut_inside_a_character(go):
    path, _ = go()
    with path.open("ab") as file:
        file.write(b'{"raw_output": "\xe2')
    _, calls = go()
    assert calls == [] and len(read_records(path)) == 4


def test_blocked_case_is_logged_without_calling(go):
    path, calls = go(blocked={"x1": "prompt does not fit"})
    errors = [r["error"] for r in read_records(path) if r["case_id"] == "x1"]
    assert calls == ["x2", "x2"] and errors == ["prompt does not fit"] * 2


def test_server_context_length_is_recorded(go):
    path, _ = go(info={"context_length": 8192})
    assert read_records(path)[0]["context_length"] == 8192
