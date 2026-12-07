import sys

import run
from vce.adapters import CallResult


def test_failed_warm_up_writes_no_log(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["run.py", "--model", "qwen3-8b-local", "--hardware", "test", "--fresh"])
    monkeypatch.setattr(run, "server_info", lambda model: {"server_version": "1", "model_digest": "d"})
    monkeypatch.setattr(run, "oversized_prompt", lambda model, messages: None)
    monkeypatch.setattr(run, "openai_chat", lambda *args: CallResult(error="NotFoundError: gone"))
    logged = []
    monkeypatch.setattr(run, "run_calls", lambda *args, **kwargs: logged.append(args))
    run.main()
    assert logged == [] and "gone" in capsys.readouterr().out
