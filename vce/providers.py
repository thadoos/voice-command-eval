"""Which adapter calls which provider."""
from collections.abc import Callable
from typing import NamedTuple

from vce import adapters, jev
from vce.models import ModelConfig
from vce.prompt import load_prompt, prompt_sha


class Adapter(NamedTuple):
    method: str  # logged on every record
    takes_temperature: bool  # if not, the recorded setup ignores --temperature
    load_prompt: Callable  # version -> the system prompt, or Jev's question design
    prompt_sha: Callable  # version -> fingerprint of that wording
    build_request: Callable  # (model, prompt, case, condition, temperature, seed) -> dict
    call: Callable  # (client, model, prompt, case, condition, temperature, seed) -> CallResult


CHAT = Adapter("openai_chat", True, load_prompt, prompt_sha, adapters.build_request, adapters.openai_chat)
JEV = Adapter("jev_api", False, jev.load_design, jev.design_sha, jev.build_request, jev.jev_api)


def adapter_for(model: ModelConfig) -> Adapter:
    return JEV if model.provider == "typesafe" else CHAT


def prompt_version_for(model: ModelConfig, chat_prompt: str, jev_design: str = jev.DEFAULT_DESIGN) -> str:
    """The wording to use: --prompt names a chat prompt, and --jev-prompt Jev's question design."""
    return jev_design if model.provider == "typesafe" else chat_prompt
