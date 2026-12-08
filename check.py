"""Check that every screen's prompt fits each model's context window. Run after changing screens or prompts."""
import argparse
import sys
from pathlib import Path

import httpx2
from dotenv import load_dotenv

from vce.cases import load_cases
from vce.models import load_models, oversized_prompt, server_info, unavailable
from vce.picker import installed_models, menu, new_config, parse_selection
from vce.prompt import DEFAULT_PROMPT, load_prompt
from vce.runner import blocked_cases

ROOT = Path(__file__).resolve().parent


def pick_models(models: dict) -> list[str]:
    """List every pulled model and ask which to check. Ones not in models.yaml are added to `models` only."""
    try:
        installed = installed_models()
    except httpx2.HTTPError as error:
        sys.exit(f"cannot reach Ollama ({error}). Start it with serve.py")
    rows = [row for row in menu(installed, models) if row["size"] and not row["hosted"]]
    if not rows:
        sys.exit("no models are pulled. Pull one with: ollama pull <model>")
    for number, row in enumerate(rows, 1):
        print(f"{number:>3}  {row['model']}{'' if row['key'] else '  (new)'}")
    while True:
        text = input("Which to check? (e.g. 1,3 or 1-3 or all; Enter to quit): ")
        if not text.strip():
            return []
        try:
            picked = [rows[i] for i in parse_selection(text, len(rows))]
            break
        except ValueError as error:
            print(error)

    keys = []
    for row in picked:
        key = row["key"]
        if not key:  # checking does not need it in models.yaml; run.py adds it there
            config = new_config(row["tag"], set(models))
            models[config.key] = config
            key = config.key
        keys.append(key)
    return keys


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
        keys = pick_models(models) if sys.stdin.isatty() else local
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
