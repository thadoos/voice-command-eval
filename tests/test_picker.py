import sys

import httpx2
import pytest

import run
from vce.adapters import CallResult
from vce.cases import Case
from vce.models import ModelConfig, load_models
from vce.picker import append_model, installed_models, menu, new_config, parse_selection, set_up
from vce.prompt import Parsed

OLD = ModelConfig(key="a-local", provider="ollama", base_url="http://localhost:11434/v1", model="a:8b",
                  tier="mid", runs_on="mac")
TAG = {"name": "b:1.7b", "size": 1_400_000_000, "parameter_size": "1.7B", "capabilities": ["completion", "thinking"]}


@pytest.mark.parametrize("text,chosen", [
    ("1,3", [0, 2]), ("1-3", [0, 1, 2]), ("1-2, 4", [0, 1, 3]), ("all", [0, 1, 2, 3]), (" 2,2 ", [1]),
])
def test_selection(text, chosen):
    assert parse_selection(text, 4) == chosen


@pytest.mark.parametrize("text", ["0", "5", "a", "3-1", "1,,x", "-2"])
def test_bad_selection(text):
    with pytest.raises(ValueError):
        parse_selection(text, 4)


def test_installed_models_leave_out_embedding_only():
    def handle(request):
        if request.url.path == "/api/tags":
            return httpx2.Response(200, json={"models": [
                {"name": "chat:1b", "size": 5, "details": {"parameter_size": "1B"}},
                {"name": "embed:1b", "size": 5, "details": {}}]})
        wanted = "embedding" if b"embed" in request.content else "completion"
        return httpx2.Response(200, json={"capabilities": [wanted]})

    found = installed_models(httpx2.MockTransport(handle))
    assert [m["name"] for m in found] == ["chat:1b"] and found[0]["parameter_size"] == "1B"


def test_menu_lists_entries_then_new_models():
    rows = menu([TAG, {"name": "a:8b", "size": 5, "capabilities": []}], {"a-local": OLD})
    assert [(r["model"], r["key"], r["size"]) for r in rows] == [("a:8b", "a-local", 5), ("b:1.7b", None, 1_400_000_000)]


def test_new_config():
    config = new_config(TAG, taken={"b-1.7b-local"})
    assert (config.key, config.model, config.tier) == ("b-1.7b-local-2", "b:1.7b", "small")
    assert config.extra_body == {"reasoning_effort": "none"}
    plain = new_config(TAG | {"capabilities": ["completion"], "parameter_size": "27B"}, taken=set())
    assert (plain.key, plain.tier, plain.extra_body) == ("b-1.7b-local", "large", {})


def good(**over):
    base = dict(raw_output="{}", parsed=Parsed(route="other", target="none"), valid=True, latency_ms=1,
                logprobs_raw=[{}])
    return CallResult(**(base | over))


def bad(**over):
    return good(parsed=None, valid=False, raw_output="banana", **over)


def try_set_up(case_dict, *results):
    queue, seen = list(results), []

    def call(client, model, *args):
        seen.append(model)
        return queue.pop(0)

    config, message = set_up(new_config(TAG, taken=set()), Case(**case_dict()), "sys", client=None, call=call)
    return config, message, seen


def test_set_up_records_what_works(case_dict):
    config, _, _ = try_set_up(case_dict, good())
    assert (config.structured_output, config.logprobs) == (True, True)
    config, _, _ = try_set_up(case_dict, good(logprobs_raw=None))
    assert config.logprobs is False


def test_set_up_falls_back_without_the_schema(case_dict):
    config, _, seen = try_set_up(case_dict, bad(), good())
    assert config.structured_output is False and seen[1].structured_output is False


def test_set_up_drops_logprobs_if_the_request_is_refused(case_dict):
    config, _, seen = try_set_up(case_dict, good(valid=False, error="BadRequestError: logprobs"), good(logprobs_raw=None))
    assert config.logprobs is False and seen[1].logprobs is False


@pytest.mark.parametrize("results,why", [
    ([bad(), bad()], "banana"),
    ([good(reasoning="hmm")], "thinking"),
    ([CallResult(error="APIConnectionError: refused")], "refused"),
])
def test_set_up_adds_nothing_when_it_cannot_work(case_dict, results, why):
    config, message, _ = try_set_up(case_dict, *results)
    assert config is None and why in message


def test_append_keeps_the_file_and_loads(tmp_path):
    path = tmp_path / "models.yaml"
    path.write_text("# my note\n- {key: a-local, provider: ollama, base_url: x, model: 'a:8b', tier: mid, runs_on: mac}",
                    encoding="utf-8")
    append_model(path, new_config(TAG, taken=set()))
    assert path.read_text(encoding="utf-8").startswith("# my note\n")
    models = load_models(path)
    assert list(models) == ["a-local", "b-1.7b-local"] and models["b-1.7b-local"] == new_config(TAG, taken=set())


def test_without_a_terminal_a_model_must_be_named(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["run.py", "--hardware", "test"])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    with pytest.raises(SystemExit):
        run.main()
    assert "--model" in capsys.readouterr().err
