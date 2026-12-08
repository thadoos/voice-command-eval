"""Check that every screen's prompt fits each model's context window. Run after changing screens or prompts."""
import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

from vce.cases import load_cases
from vce.models import load_models, oversized_prompt, server_info, unavailable
from vce.prompt import DEFAULT_PROMPT, load_prompt
from vce.runner import blocked_cases

ROOT = Path(__file__).resolve().parent


def main(argv: list[str] | None = None) -> int:
    load_dotenv(ROOT / ".env")
    models = load_models(ROOT / "models.yaml")
    local = [key for key, model in models.items() if model.provider == "ollama"]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", action="append", choices=local,
                        help="repeat for more models; leave out to check every pulled Ollama model")
    parser.add_argument("--prompt", default=DEFAULT_PROMPT)
    parser.add_argument("--cases", type=Path, default=ROOT / "cases" / "cases.jsonl")
    args = parser.parse_args(argv)

    cases = load_cases(args.cases, ROOT / "cases" / "host_commands.json")
    system_prompt = load_prompt(args.prompt)
    checked, failed = 0, False
    for key in args.model or local:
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
