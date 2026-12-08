"""models.yaml, API clients and server details."""
import os
import uuid
from pathlib import Path
from typing import Literal

import httpx2
import openai
import yaml
from pydantic import BaseModel, ConfigDict, Field

MIN_CONTEXT = 8192  # the largest screens do not fit Ollama's 4096 default


class ModelConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    provider: Literal["ollama", "openrouter", "gemini", "typesafe"]
    base_url: str
    model: str
    api_key_env: str | None = None
    tier: str
    runs_on: str
    quantisation: str | None = None
    structured_output: bool = True
    logprobs: bool | Literal["unknown"] = "unknown"
    context_length: int = 4096
    max_tokens: int = 256
    extra_body: dict = {}
    input_price: float | None = Field(default=None, ge=0)  # USD per 1M tokens
    output_price: float | None = Field(default=None, ge=0)

    @property
    def hosted(self) -> bool:
        return self.provider != "ollama"


def load_models(path: Path) -> dict[str, ModelConfig]:
    rows = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    models = {}
    for row in rows:
        model = ModelConfig(**row)
        if model.key in models:
            raise ValueError(f"duplicate model key: {model.key}")
        models[model.key] = model
    return models


def make_client(model: ModelConfig) -> openai.OpenAI | httpx2.Client:
    api_key = "ollama"  # Ollama ignores it, but the client requires one.
    if model.api_key_env:
        api_key = os.environ.get(model.api_key_env)
        if not api_key:
            raise ValueError(f"{model.key}: set {model.api_key_env} in .env")
    if model.provider == "typesafe":
        return httpx2.Client(base_url=model.base_url, headers={"Authorization": f"Bearer {api_key}"}, timeout=120)
    # Retries are done by the adapter, so that backoff never counts as latency.
    return openai.OpenAI(base_url=model.base_url, api_key=api_key, max_retries=0, timeout=120)


def _ollama_root(model: ModelConfig) -> str:
    return model.base_url.rstrip("/").removesuffix("/v1")


def unavailable(model: ModelConfig, info: dict) -> str | None:
    """Why nothing can be run with this model, from its server_info. Only Ollama can be asked."""
    if model.provider != "ollama":
        return None
    if info["server_version"] is None:
        return f"cannot reach Ollama at {model.base_url}. Start it with serve.py"
    if info["model_digest"] is None:
        return f"{model.model} is not pulled. Pull it with: ollama pull {model.model}"
    return None


def window_too_small(model: ModelConfig, info: dict) -> str | None:
    """Why a run could silently cut prompts, from the server_info of a loaded model. Only Ollama does that."""
    if model.provider != "ollama":
        return None
    length = info.get("context_length")
    if length and length >= MIN_CONTEXT:
        return None
    return (f"Ollama's context window is {length or 'unknown'}, the largest screens need {MIN_CONTEXT}. "
            "Quit Ollama and start it with serve.py")


def _is_model(listed: str, wanted: str) -> bool:
    return listed == wanted or listed == f"{wanted}:latest"


def oversized_prompt(model: ModelConfig, messages: list[dict], transport=None) -> str | None:
    """Why this prompt cannot be trusted to arrive whole, or None if it fits.

    Ollama silently cuts a long prompt on its OpenAI endpoint and reports the shorter token
    count, so its native endpoint is asked to refuse instead. Run this before any timed calls.
    """
    if model.provider != "ollama":
        return None
    first, *rest = messages
    # A different opening each time, so the check never warms the prompt cache for a timed call.
    unique = f"[check {uuid.uuid4().hex[:8]}]\n"
    body = {
        "model": model.model,
        "messages": [first | {"content": unique + first["content"]}, *rest],
        "truncate": False,
        "stream": False,
        "think": False,
        "options": {"num_predict": 1},
    }
    try:
        with httpx2.Client(base_url=_ollama_root(model), timeout=120, transport=transport) as http:
            response = http.post("/api/chat", json=body)
    except httpx2.HTTPError as error:
        return f"prompt check failed: {error}"
    if response.is_success:
        return None
    hint = "if the prompt is too long, restart Ollama with serve.py, which sets OLLAMA_CONTEXT_LENGTH=8192"
    return f"prompt check failed: {response.text} ({hint})"


def server_info(model: ModelConfig, transport=None) -> dict:
    """Details to pin in run records, None where unavailable. Call once the model is loaded."""
    info = {"server_version": None, "model_digest": None, "quantisation": model.quantisation,
            "context_length": None}
    if model.provider != "ollama":
        return info
    try:
        with httpx2.Client(base_url=_ollama_root(model), timeout=10, transport=transport) as http:
            info["server_version"] = http.get("/api/version").raise_for_status().json().get("version")
            tags = http.get("/api/tags").raise_for_status().json().get("models", [])
            info["model_digest"] = next((t["digest"] for t in tags if _is_model(t["name"], model.model)), None)
            if info["model_digest"] is None:  # not pulled: unavailable() says so
                return info
            shown = http.post("/api/show", json={"model": model.model}).raise_for_status().json()
            info["quantisation"] = shown.get("details", {}).get("quantization_level") or model.quantisation
            loaded = http.get("/api/ps").raise_for_status().json().get("models", [])
            info["context_length"] = next(
                (m.get("context_length") for m in loaded if _is_model(m["name"], model.model)), None
            )
    except (httpx2.HTTPError, ValueError) as error:
        print(f"warning: could not read server info for {model.key}: {error}")
    return info
