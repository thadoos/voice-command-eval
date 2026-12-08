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


def pick(monkeypatch, typed, pulled=("qwen3:1.7b", "qwen3:8b")):
    """Run check.py with no --model at a terminal, with only `pulled` installed. Returns (exit, models checked)."""
    checked = []
    tags = [{"name": name, "size": 1, "capabilities": [], "parameter_size": "8B"} for name in pulled]
    monkeypatch.setattr(check.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda prompt: typed)
    monkeypatch.setattr(check, "installed_models", lambda: tags)
    monkeypatch.setattr(check, "server_info", lambda model: READY)
    monkeypatch.setattr(check, "oversized_prompt", lambda model, messages: checked.append(model.model))
    return check.main([]), set(checked)


def test_lists_only_pulled_models_and_checks_the_picks(monkeypatch, capsys):
    assert pick(monkeypatch, "2") == (0, {"qwen3:8b"})
    out = capsys.readouterr().out
    assert "qwen3:1.7b" in out and "qwen3:14b" not in out


def test_a_pulled_model_not_yet_added_can_be_checked(monkeypatch, capsys):
    before = (check.ROOT / "models.yaml").read_bytes()
    assert pick(monkeypatch, "all", pulled=("llama9:3b",)) == (0, {"llama9:3b"})
    assert "new" in capsys.readouterr().out
    assert (check.ROOT / "models.yaml").read_bytes() == before


def test_all_means_every_pulled_model(monkeypatch):
    assert pick(monkeypatch, "all") == (0, {"qwen3:1.7b", "qwen3:8b"})


def test_enter_quits_without_checking(monkeypatch):
    assert pick(monkeypatch, "") == (0, set())


def test_says_so_when_nothing_is_pulled(monkeypatch):
    with pytest.raises(SystemExit, match="no models are pulled"):
        pick(monkeypatch, "all", pulled=())


def test_says_so_when_ollama_cannot_be_reached(monkeypatch):
    def down():
        raise check.httpx2.ConnectError("refused")

    monkeypatch.setattr(check.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(check, "installed_models", down)
    with pytest.raises(SystemExit, match="serve.py"):
        check.main([])
