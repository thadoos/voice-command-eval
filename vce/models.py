"""models.yaml, API clients and server details."""
import os
from pathlib import Path
from typing import Literal

import httpx2
import openai
import yaml
from pydantic import BaseModel, ConfigDict


class ModelConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    provider: Literal["ollama", "openrouter"]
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


def load_models(path: Path) -> dict[str, ModelConfig]:
    rows = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    models = {}
    for row in rows:
        model = ModelConfig(**row)
        if model.key in models:
            raise ValueError(f"duplicate model key: {model.key}")
        models[model.key] = model
    return models


def make_client(model: ModelConfig) -> openai.OpenAI:
    api_key = "ollama"  # Ollama ignores it, but the client requires one.
    if model.api_key_env:
        api_key = os.environ.get(model.api_key_env)
        if not api_key:
            raise ValueError(f"{model.key}: set {model.api_key_env} in .env")
    # Retries are done by the adapter, so that backoff never counts as latency.
    return openai.OpenAI(base_url=model.base_url, api_key=api_key, max_retries=0, timeout=120)


def server_info(model: ModelConfig) -> dict:
    """Version, digest and quantisation to pin in run records. None where unavailable."""
    info = {"server_version": None, "model_digest": None, "quantisation": model.quantisation}
    if model.provider != "ollama":
        return info
    root = model.base_url.rstrip("/").removesuffix("/v1")
    try:
        with httpx2.Client(base_url=root, timeout=10) as http:
            info["server_version"] = http.get("/api/version").raise_for_status().json().get("version")
            tags = http.get("/api/tags").raise_for_status().json().get("models", [])
            info["model_digest"] = next((t["digest"] for t in tags if t["name"] == model.model), None)
            shown = http.post("/api/show", json={"model": model.model}).raise_for_status().json()
            info["quantisation"] = shown.get("details", {}).get("quantization_level") or model.quantisation
    except (httpx2.HTTPError, ValueError) as error:
        print(f"warning: could not read server info for {model.key}: {error}")
    return info
