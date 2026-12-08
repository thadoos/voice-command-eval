"""Pick Google models your API key can use, try each on one case, and add it to models.yaml."""
import argparse
import math
import os
import re
import sys
from pathlib import Path

import openai
from dotenv import load_dotenv

from vce.cases import load_cases
from vce.models import ModelConfig, load_models
from vce.picker import append_model, parse_selection, set_up
from vce.prompt import DEFAULT_PROMPT, load_prompt

ROOT = Path(__file__).resolve().parent
MODELS = ROOT / "models.yaml"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
KEY_ENV = "GEMINI_API_KEY"
NOT_TEXT = re.compile(r"-(embedding|image|tts|audio|live|omni|decision|robotics|computer-use)(-|$)")
EFFORTS = ("none", "minimal", "low")  # lowest first: not every model accepts every level


def list_models(api_key: str) -> list[str]:
    client = openai.OpenAI(base_url=GEMINI_URL, api_key=api_key, max_retries=0, timeout=30)
    return [model.id for model in client.models.list()]


def text_models(ids: list[str], registered: set[str]) -> list[str]:
    """Gemini models that reply in text and are not in models.yaml yet."""
    names = {name.removeprefix("models/") for name in ids}
    return sorted(n for n in names - registered if n.startswith("gemini-") and not NOT_TEXT.search(n))


def new_config(model_id: str, taken: set[str]) -> ModelConfig:
    key, number = model_id, 2
    while key in taken:
        key, number = f"{model_id}-{number}", number + 1
    return ModelConfig(key=key, provider="gemini", base_url=GEMINI_URL, model=model_id, api_key_env=KEY_ENV,
                       tier="hosted", runs_on="hosted", context_length=32768, max_tokens=2048,
                       logprobs=False)  # Google refuses logprobs


def try_model(config: ModelConfig, case, system_prompt: str, attempt=set_up) -> tuple[ModelConfig | None, str]:
    """Set up with the least thinking the model accepts, giving up the reply schema only if all are refused."""
    for structured_output in (True, False):
        for effort in EFFORTS:
            settings = config.model_copy(update={"structured_output": structured_output,
                                                 "extra_body": {"reasoning_effort": effort}})
            found, message = attempt(settings, case, system_prompt)
            if found:
                return found, f"{message}, thinking {effort}"
            if "BadRequestError" not in message:
                return None, message
    return None, message


def ask_price(label: str, ask=input) -> float | None:
    while True:
        text = ask(f"  {label} price, USD per 1M tokens (Enter to skip): ").strip().removeprefix("$")
        if not text:
            return None
        try:
            price = float(text)
        except ValueError:
            price = -1
        if price >= 0 and math.isfinite(price):
            return price
        print("  give a number, 0 or more")


def main() -> None:
    load_dotenv(ROOT / ".env")
    argparse.ArgumentParser(description=__doc__).parse_args()
    api_key = os.environ.get(KEY_ENV)
    if not api_key:
        sys.exit(f"set {KEY_ENV} in .env")
    if not sys.stdin.isatty():
        sys.exit("run this in a terminal: it asks which models to add")

    models = load_models(MODELS)
    try:
        listed = list_models(api_key)
    except openai.OpenAIError as error:
        sys.exit(f"cannot list models: {error}")
    names = text_models(listed, {m.model for m in models.values() if m.provider == "gemini"})
    if not names:
        print("nothing new to add")
        return
    for number, name in enumerate(names, 1):
        print(f"{number:>3}  {name}")

    while True:
        text = input("Which to add? (e.g. 1,3 or 1-3 or all; Enter to quit): ")
        if not text.strip():
            return
        try:
            picked = [names[i] for i in parse_selection(text, len(names))]
            break
        except ValueError as error:
            print(error)

    cases = load_cases(ROOT / "cases" / "cases.jsonl", ROOT / "cases" / "host_commands.json")
    system_prompt = load_prompt(DEFAULT_PROMPT)
    for name in picked:
        print(f"setting up {name} ...", flush=True)
        config, message = try_model(new_config(name, set(models)), cases[0], system_prompt)
        if config is None:
            print(f"{name} not added: {message}")
            continue
        config = config.model_copy(update={"input_price": ask_price("input", ask=input),
                                           "output_price": ask_price("output", ask=input)})
        append_model(MODELS, config)
        models[config.key] = config
        print(f"added {config.key} to {MODELS.name} ({message})")


if __name__ == "__main__":
    main()
