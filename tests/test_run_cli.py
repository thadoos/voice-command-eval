import sys

import pytest

import run
from vce.adapters import CallResult


def stub_call(monkeypatch, call):
    real = run.adapter_for
    monkeypatch.setattr(run, "adapter_for", lambda model: real(model)._replace(call=call))


def test_failed_warm_up_writes_no_log(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["run.py", "--model", "qwen3-8b-local", "--hardware", "test", "--fresh"])
    monkeypatch.setattr(run, "server_info", lambda model: {"server_version": "1", "model_digest": "d", "context_length": 8192})
    stub_call(monkeypatch, lambda *args: CallResult(error="NotFoundError: gone"))
    logged = []
    monkeypatch.setattr(run, "run_calls", lambda *args, **kwargs: logged.append(args))
    run.main()
    assert logged == [] and "gone" in capsys.readouterr().out


def test_condition_all_runs_each_condition_into_its_own_log(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["run.py", "--model", "qwen3-8b-local", "--hardware", "test", "--fresh",
                                      "--condition", "all"])
    monkeypatch.setattr(run, "server_info", lambda model: {"server_version": "1", "model_digest": "d", "context_length": 8192})
    stub_call(monkeypatch, lambda *args: CallResult())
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
    stub_call(monkeypatch, lambda *args: CallResult())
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
    stub_call(monkeypatch, lambda *args: CallResult(latency_ms=1))
    seen = []
    monkeypatch.setattr(run, "run_calls", lambda *args, **kwargs: seen.append(kwargs) or run.ROOT / "runs" / "x.jsonl")
    run.main()
    assert seen[0]["setup"]["hardware"] is None and seen[0]["run_id"].endswith("_hosted")


@pytest.mark.parametrize("flags, design", [([], "jev_v1"), (["--jev-prompt", "jev_v2"], "jev_v2")])
def test_jev_keeps_its_own_design_beside_a_chat_model(monkeypatch, flags, design):
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    monkeypatch.setattr(run, "load_dotenv", lambda *args: None)
    monkeypatch.setattr(sys, "argv", ["run.py", "--model", "qwen3-8b-local", "--model", "jev-1.14",
                                      "--hardware", "test", "--fresh", "--prompt", "route_v1", *flags])
    monkeypatch.setattr(run, "server_info",
                        lambda model: {"server_version": "1", "model_digest": "d", "context_length": 8192})
    stub_call(monkeypatch, lambda *args: CallResult(latency_ms=1))
    seen = {}

    def record(model, *args, prompt_version, **kwargs):
        seen[model.key] = prompt_version
        return run.ROOT / "runs" / "x.jsonl"

    monkeypatch.setattr(run, "run_calls", record)
    run.main()
    assert seen == {"qwen3-8b-local": "route_v1", "jev-1.14": design}


@pytest.mark.parametrize("flag", ["--prompt", "--jev-prompt"])
def test_an_unknown_wording_stops_the_run(monkeypatch, flag):
    monkeypatch.setattr(sys, "argv", ["run.py", "--model", "qwen3-8b-local", "--hardware", "test", flag, "nope"])
    with pytest.raises(FileNotFoundError):
        run.main()


def test_runs_are_flagged_unless_told_otherwise(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["run.py", "--model", "qwen3-8b-local", "--hardware", "test", "--fresh"])
    monkeypatch.setattr(run, "server_info", lambda model: {"server_version": "1", "model_digest": "d", "context_length": 8192})
    stub_call(monkeypatch, lambda *args: CallResult())
    seen = []
    monkeypatch.setattr(run, "run_calls", lambda *args, **kwargs: seen.append(kwargs) or run.ROOT / "runs" / "x.jsonl")
    run.main()
    assert seen[0]["setup"]["context_condition"] == "flagged"
