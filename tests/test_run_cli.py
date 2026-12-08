import sys

import pytest

import run
from vce.adapters import CallResult


def test_failed_warm_up_writes_no_log(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["run.py", "--model", "qwen3-8b-local", "--hardware", "test", "--fresh"])
    monkeypatch.setattr(run, "server_info", lambda model: {"server_version": "1", "model_digest": "d", "context_length": 8192})
    monkeypatch.setattr(run, "openai_chat", lambda *args: CallResult(error="NotFoundError: gone"))
    logged = []
    monkeypatch.setattr(run, "run_calls", lambda *args, **kwargs: logged.append(args))
    run.main()
    assert logged == [] and "gone" in capsys.readouterr().out


def test_condition_all_runs_each_condition_into_its_own_log(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["run.py", "--model", "qwen3-8b-local", "--hardware", "test", "--fresh",
                                      "--condition", "all"])
    monkeypatch.setattr(run, "server_info", lambda model: {"server_version": "1", "model_digest": "d", "context_length": 8192})
    monkeypatch.setattr(run, "openai_chat", lambda *args: CallResult())
    logged = []

    def record(*args, setup, run_id, **kwargs):
        logged.append((setup["context_condition"], run_id))
        return run.ROOT / "runs" / f"{run_id}.jsonl"

    monkeypatch.setattr(run, "run_calls", record)
    run.main()
    assert [condition for condition, _ in logged] == ["viewport_only", "whole_page", "flagged"]
    assert len({run_id for _, run_id in logged}) == 3  # one log file each: run_calls never overwrites


def test_a_small_context_window_runs_nothing(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["run.py", "--model", "qwen3-8b-local", "--hardware", "test", "--fresh"])
    monkeypatch.setattr(run, "server_info",
                        lambda model: {"server_version": "1", "model_digest": "d", "context_length": 4096})
    monkeypatch.setattr(run, "openai_chat", lambda *args: CallResult())
    logged = []
    monkeypatch.setattr(run, "run_calls", lambda *args, **kwargs: logged.append(args))
    run.main()
    out = capsys.readouterr().out
    assert logged == [] and "4096" in out and "serve.py" in out


@pytest.mark.parametrize("hardware", ["test", None])
def test_hosted_runs_have_no_machine(monkeypatch, hardware):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("VCE_HARDWARE", raising=False)
    monkeypatch.setattr(run, "load_dotenv", lambda *args: None)
    monkeypatch.setattr(run, "detect_hardware", lambda: hardware)
    monkeypatch.setattr(sys, "argv", ["run.py", "--model", "gemini-3.8-flash", "--fresh"])
    monkeypatch.setattr(run, "openai_chat", lambda *args: CallResult(latency_ms=1))
    seen = []
    monkeypatch.setattr(run, "run_calls", lambda *args, **kwargs: seen.append(kwargs) or run.ROOT / "runs" / "x.jsonl")
    run.main()
    assert seen[0]["setup"]["hardware"] is None and seen[0]["run_id"].endswith("_hosted")
