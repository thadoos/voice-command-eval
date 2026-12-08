import sys

import openai
import pytest

import add_google
from vce.models import load_models


def test_text_models_keeps_only_new_text_gemini():
    ids = ["models/gemini-3.8-flash", "models/gemini-3.5-flash-lite", "models/gemini-embedding-001",
           "models/gemini-3.8-flash-image", "models/gemini-3.8-flash-tts", "models/gemini-4-live",
           "models/gemini-omni-1.2-flash", "models/gemini-decision-1", "models/veo-3.1", "models/gemma-4"]
    assert add_google.text_models(ids, {"gemini-3.8-flash"}) == ["gemini-3.5-flash-lite"]


def test_new_config():
    config = add_google.new_config("gemini-x", taken={"gemini-x"})
    assert (config.key, config.model, config.provider) == ("gemini-x-2", "gemini-x", "gemini")
    assert (config.base_url, config.api_key_env) == (add_google.GEMINI_URL, "GEMINI_API_KEY")
    assert (config.tier, config.runs_on, config.context_length, config.max_tokens) == ("hosted", "hosted", 32768, 2048)
    assert config.logprobs is False


def attempts(works=lambda config: False, error="BadRequestError: no"):
    seen = []

    def attempt(config, case, system_prompt):
        seen.append((config.structured_output, config.extra_body["reasoning_effort"]))
        return (config, "ok") if works(config) else (None, f"the call failed: {error}")

    config, message = add_google.try_model(add_google.new_config("gemini-x", set()), None, "sys", attempt=attempt)
    return config, message, seen


def test_try_model_takes_the_lowest_thinking_accepted():
    config, message, seen = attempts(lambda c: c.extra_body["reasoning_effort"] == "minimal")
    assert config.extra_body == {"reasoning_effort": "minimal"} and "minimal" in message
    assert seen == [(True, "none"), (True, "minimal")]


def test_try_model_drops_the_schema_last():
    config, _, seen = attempts(lambda c: not c.structured_output)
    assert config.structured_output is False and len(seen) == 4


def test_try_model_stops_on_a_rate_limit():
    config, message, seen = attempts(error="RateLimitError: slow down")
    assert config is None and "slow down" in message and len(seen) == 1


@pytest.mark.parametrize("typed,price", [([""], None), (["0.3"], 0.3), (["$0.30"], 0.3), (["abc", "-1", "2"], 2.0)])
def test_ask_price(typed, price):
    queue = list(typed)
    assert add_google.ask_price("input", ask=lambda prompt: queue.pop(0)) == price
    assert not queue


@pytest.fixture
def script(monkeypatch, tmp_path):
    path = tmp_path / "models.yaml"
    path.write_text("- {key: a-local, provider: ollama, base_url: x, model: a, tier: mid, runs_on: mac}\n",
                    encoding="utf-8")
    monkeypatch.setattr(add_google, "MODELS", path)
    monkeypatch.setattr(sys, "argv", ["add_google.py"])
    monkeypatch.setattr(add_google, "load_dotenv", lambda *args: None)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(add_google, "list_models", lambda key: ["models/gemini-a", "models/gemini-b"])
    return path


def test_main_adds_what_works_and_carries_on(script, monkeypatch, capsys):
    monkeypatch.setattr(add_google, "try_model", lambda config, *args:
                        (None, "RateLimitError") if config.model == "gemini-a" else (config, "ok"))
    typed = ["all", "0.3", "2.5"]
    monkeypatch.setattr("builtins.input", lambda prompt: typed.pop(0))
    add_google.main()
    models = load_models(script)
    assert list(models) == ["a-local", "gemini-b"]
    assert (models["gemini-b"].input_price, models["gemini-b"].output_price) == (0.3, 2.5)
    assert "gemini-a not added: RateLimitError" in capsys.readouterr().out


def test_main_with_nothing_new(script, monkeypatch, capsys):
    monkeypatch.setattr(add_google, "list_models", lambda key: [])
    add_google.main()
    assert "nothing new" in capsys.readouterr().out


def test_main_without_a_key(script, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    with pytest.raises(SystemExit, match="GEMINI_API_KEY"):
        add_google.main()


def test_main_with_a_bad_key(script, monkeypatch):
    def refuse(key):
        raise openai.OpenAIError("API key not valid")

    monkeypatch.setattr(add_google, "list_models", refuse)
    with pytest.raises(SystemExit, match="cannot list models: API key not valid"):
        add_google.main()
