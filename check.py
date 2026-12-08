"""Check that every screen's prompt fits each model's context window. Run after changing screens or prompts."""
import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

from vce.cases import load_cases
from vce.models import load_models, oversized_prompt, server_info, unavailable
from vce.picker import parse_selection
from vce.prompt import DEFAULT_PROMPT, load_prompt
from vce.runner import blocked_cases

ROOT = Path(__file__).resolve().parent


def pick_models(models: dict, keys: list[str]) -> list[str]:
    """List the pulled models and ask which to check."""
    reasons = {key: unavailable(models[key], server_info(models[key])) for key in keys}
    pulled = [key for key in keys if not reasons[key]]
    if not pulled:
        sys.exit(next(iter(reasons.values()), "no Ollama models in models.yaml"))
    for number, key in enumerate(pulled, 1):
        print(f"{number:>3}  {models[key].model}")
    while True:
        text = input("Which to check? (e.g. 1,3 or 1-3 or all; Enter to quit): ")
        if not text.strip():
            return []
        try:
            return [pulled[i] for i in parse_selection(text, len(pulled))]
        except ValueError as error:
            print(error)


def main(argv: list[str] | None = None) -> int:
    load_dotenv(ROOT / ".env")
    models = load_models(ROOT / "models.yaml")
    local = [key for key, model in models.items() if model.provider == "ollama"]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", action="append", choices=local,
                        help="repeat for more models; leave out to pick from a list (with no terminal, all are checked)")
    parser.add_argument("--prompt", default=DEFAULT_PROMPT)
    parser.add_argument("--cases", type=Path, default=ROOT / "cases" / "cases.jsonl")
    args = parser.parse_args(argv)

    cases = load_cases(args.cases, ROOT / "cases" / "host_commands.json")
    system_prompt = load_prompt(args.prompt)
    checked, failed = 0, False
    keys = args.model
    if not keys:
        keys = pick_models(models, local) if sys.stdin.isatty() else local
        if not keys:
            return 0
    for key in keys:
        model = models[key]
        reason = unavailable(model, server_info(model))
        if reason:
            print(f"{key}: not checked, {reason}")
            continue
        checked += 1
        # `flagged` sends the most, so a screen that fits it fits the other conditions too.
        blocked = blocked_cases(model, cases, system_prompt, "flagged", oversized_prompt)
        window = server_info(model).get("context_length")  # known once the model is loaded
        if blocked:
            failed = True
            print(f"{key}: {len(blocked)} cases do not fit in {window}: {', '.join(blocked)}\n"
                  f"  {next(iter(blocked.values()))}")
        else:
            print(f"{key}: all {len(cases)} cases fit in {window}")
    return 1 if failed or not checked else 0


if __name__ == "__main__":
    sys.exit(main())
