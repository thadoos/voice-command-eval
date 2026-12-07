"""Choose models to run, and set up new Ollama ones in models.yaml."""
import platform
import re
from pathlib import Path

import httpx2
import yaml

from vce.adapters import openai_chat
from vce.cases import Case
from vce.models import ModelConfig, make_client

OLLAMA_URL = "http://localhost:11434"


def installed_models(transport=None) -> list[dict]:
    """Pulled Ollama models that can generate text. Raises httpx2.HTTPError if Ollama is not running."""
    found = []
    with httpx2.Client(base_url=OLLAMA_URL, timeout=10, transport=transport) as http:
        for tag in http.get("/api/tags").raise_for_status().json().get("models", []):
            shown = http.post("/api/show", json={"model": tag["name"]}).raise_for_status().json()
            capabilities = shown.get("capabilities", [])
            if "completion" in capabilities:
                found.append({
                    "name": tag["name"],
                    "size": tag.get("size"),
                    "parameter_size": tag.get("details", {}).get("parameter_size"),
                    "capabilities": capabilities,
                })
    return found


def menu(installed: list[dict], configured: dict[str, ModelConfig]) -> list[dict]:
    """One row per models.yaml entry, then one per pulled model without an entry."""
    sizes = {m["name"]: m["size"] for m in installed}
    rows = [{"model": c.model, "key": key, "size": sizes.get(c.model) if c.provider == "ollama" else None,
             "hosted": c.provider != "ollama", "tag": None} for key, c in configured.items()]
    known = {c.model for c in configured.values() if c.provider == "ollama"}
    known |= {f"{name}:latest" for name in known}
    rows += [{"model": m["name"], "key": None, "size": m["size"], "hosted": False, "tag": m}
             for m in installed if m["name"] not in known]
    return rows


def parse_selection(text: str, count: int) -> list[int]:
    """'1-2,4' or 'all' to zero-based positions."""
    if text.strip().lower() == "all":
        return list(range(count))
    chosen = []
    for part in text.split(","):
        match = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", part)
        if not match:
            raise ValueError(f"cannot read '{part.strip()}'")
        first, last = int(match[1]), int(match[2] or match[1])
        if not 1 <= first <= last <= count:
            raise ValueError(f"'{part.strip()}' is not within 1 to {count}")
        chosen += [n - 1 for n in range(first, last + 1)]
    return list(dict.fromkeys(chosen))


def new_config(tag: dict, taken: set[str]) -> ModelConfig:
    stem = re.sub(r"[^A-Za-z0-9.]+", "-", tag["name"].removesuffix(":latest")).strip("-") + "-local"
    key, number = stem, 2
    while key in taken:
        key, number = f"{stem}-{number}", number + 1
    billions = re.fullmatch(r"([\d.]+)B", tag.get("parameter_size") or "")
    size = float(billions[1]) if billions else 0
    return ModelConfig(
        key=key,
        provider="ollama",
        base_url=f"{OLLAMA_URL}/v1",
        model=tag["name"],
        tier="small" if size < 5 else "mid" if size < 20 else "large",
        runs_on={"Darwin": "mac", "Windows": "desktop"}.get(platform.system(), platform.system().lower()),
        extra_body={"reasoning_effort": "none"} if "thinking" in tag["capabilities"] else {},
    )


def set_up(config: ModelConfig, case: Case, system_prompt: str, client=None,
           call=openai_chat) -> tuple[ModelConfig | None, str]:
    """Try one case and record what works. Returns (None, why) if the model cannot be used."""
    client = client or (make_client(config) if call is openai_chat else None)

    def ask(settings):
        return call(client, settings, system_prompt, case, "whole_page", 0.0, 0)

    result = ask(config)
    if result.error and result.latency_ms is None and "BadRequest" not in result.error:
        return None, f"the call failed: {result.error}"
    if result.error:
        config = config.model_copy(update={"logprobs": False})
        result = ask(config)
    if not result.error and not result.valid:
        config = config.model_copy(update={"structured_output": False})
        result = ask(config)
    if result.error:
        return None, f"the call failed: {result.error}"
    if result.reasoning:
        return None, "its thinking could not be turned off"
    if not result.valid:
        return None, f"it did not give a valid reply: {result.raw_output!r}"

    config = config.model_copy(update={"logprobs": bool(result.logprobs_raw)})
    detail = f"reply schema {'on' if config.structured_output else 'off'}, " \
             f"log probabilities {'yes' if config.logprobs else 'no'}"
    return config, detail


def append_model(path: Path, config: ModelConfig) -> None:
    """Add an entry to the end of models.yaml, leaving the rest of the file as it is."""
    required = {"key", "provider", "base_url", "model", "tier", "runs_on", "logprobs"}
    entry = config.model_dump(exclude_defaults=True) | config.model_dump(include=required)
    ordered = {name: entry[name] for name in ModelConfig.model_fields if name in entry}
    text = Path(path).read_text(encoding="utf-8")
    separator = "" if not text or text.endswith("\n") else "\n"
    block = yaml.safe_dump([ordered], sort_keys=False)
    Path(path).write_text(text + separator + block, encoding="utf-8")
