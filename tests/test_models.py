import json

import httpx2
import pytest

from vce.models import ModelConfig, oversized_prompt, server_info, unavailable, window_too_small

OLLAMA = ModelConfig(key="m", provider="ollama", base_url="http://x/v1", model="m", tier="small", runs_on="mac")
REMOTE = OLLAMA.model_copy(update={"provider": "openrouter"})
MESSAGES = [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}]


def transport(status=200, body=None, seen=None):
    def handle(request):
        if seen is not None:
            seen.append(json.loads(request.content))
        return httpx2.Response(status, json=body or {})
    return httpx2.MockTransport(handle)


def test_prompt_that_fits():
    seen = []
    assert oversized_prompt(OLLAMA, MESSAGES, transport(seen=seen)) is None
    assert seen[0]["truncate"] is False and seen[0]["options"]["num_predict"] == 1
    # A different start each time, so the check cannot warm the cache for the timed call.
    assert seen[0]["messages"][0]["content"] != "sys" and seen[0]["messages"][0]["content"].endswith("sys")


def test_prompt_that_does_not_fit():
    body = {"error": "request (28910 tokens) exceeds the available context size (4096 tokens)"}
    assert "28910 tokens" in oversized_prompt(OLLAMA, MESSAGES, transport(400, body))


def test_unverifiable_prompt_is_reported():
    def down(request):
        raise httpx2.ConnectError("refused")
    assert "refused" in oversized_prompt(OLLAMA, MESSAGES, httpx2.MockTransport(down))


def test_other_providers_are_not_checked():
    assert oversized_prompt(REMOTE, MESSAGES, transport(500)) is None


def test_server_info_reads_the_loaded_context_length():
    def handle(request):
        body = {"/api/version": {"version": "1"}, "/api/tags": {"models": [{"name": "m", "digest": "d"}]},
                "/api/show": {"details": {"quantization_level": "Q4"}},
                "/api/ps": {"models": [{"name": "m", "context_length": 8192}]}}[request.url.path]
        return httpx2.Response(200, json=body)
    info = server_info(OLLAMA, httpx2.MockTransport(handle))
    assert info == {"server_version": "1", "model_digest": "d", "quantisation": "Q4", "context_length": 8192}


def test_unavailable_models_are_named():
    reachable = {"server_version": "1", "model_digest": "d"}
    assert unavailable(OLLAMA, reachable) is None
    assert "serve.py" in unavailable(OLLAMA, reachable | {"server_version": None})
    assert "ollama pull m" in unavailable(OLLAMA, reachable | {"model_digest": None})
    assert unavailable(REMOTE, {"server_version": None, "model_digest": None}) is None


def test_untagged_model_name_matches_latest():
    def handle(request):
        body = {"/api/version": {"version": "1"}, "/api/tags": {"models": [{"name": "m:latest", "digest": "d"}]},
                "/api/show": {}, "/api/ps": {"models": [{"name": "m:latest", "context_length": 1}]}}[request.url.path]
        return httpx2.Response(200, json=body)
    info = server_info(OLLAMA, httpx2.MockTransport(handle))
    assert (info["model_digest"], info["context_length"]) == ("d", 1)


def test_prompt_that_does_not_fit_says_how_to_fix_it():
    assert "OLLAMA_CONTEXT_LENGTH" in oversized_prompt(OLLAMA, MESSAGES, transport(400, {"error": "too long"}))


@pytest.mark.parametrize("length", [4096, None])
def test_small_or_unknown_window_says_to_use_serve(length):
    assert "serve.py" in window_too_small(OLLAMA, {"context_length": length})


def test_large_window_or_hosted_model_is_fine():
    assert window_too_small(OLLAMA, {"context_length": 8192}) is None
    assert window_too_small(REMOTE, {}) is None


def test_gemini_entry_with_prices():
    config = ModelConfig(key="g", provider="gemini", base_url="x", model="gemini-x", tier="hosted",
                         runs_on="hosted", input_price=0.3, output_price=2.5)
    assert (config.input_price, config.output_price) == (0.3, 2.5)
    with pytest.raises(ValueError):
        ModelConfig(**config.model_dump() | {"input_price": -1})
