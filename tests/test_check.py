import pytest

import check

READY = {"server_version": "1", "model_digest": "d", "context_length": 8192}


def run_check(monkeypatch, problem=None, info=READY):
    monkeypatch.setattr(check, "server_info", lambda model: info)
    monkeypatch.setattr(check, "oversized_prompt", lambda model, messages: problem)
    return check.main(["--model", "qwen3-8b-local"])


def test_reports_that_everything_fits(monkeypatch, capsys):
    assert run_check(monkeypatch) == 0
    assert "all 209 cases fit in 8192" in capsys.readouterr().out


def test_lists_what_does_not_fit(monkeypatch, capsys):
    assert run_check(monkeypatch, problem="prompt too long") == 1
    out = capsys.readouterr().out
    assert "209 cases do not fit" in out and "c001" in out and "prompt too long" in out


@pytest.mark.parametrize("info", [{"server_version": None, "model_digest": None},
                                  {"server_version": "1", "model_digest": None}])
def test_fails_when_nothing_could_be_checked(monkeypatch, info):
    assert run_check(monkeypatch, info=info) == 1
