"""Run models over the cases and log every call. Calls already made the same way are skipped."""
import argparse
import os
import re
import sys
from datetime import datetime
from pathlib import Path

import httpx2
from dotenv import load_dotenv

from vce.adapters import openai_chat
from vce.cases import CONDITIONS, load_cases
from vce.hardware import detect_hardware
from vce.models import load_models, make_client, oversized_prompt, server_info, unavailable
from vce.picker import append_model, installed_models, menu, new_config, parse_selection, set_up
from vce.prompt import DEFAULT_PROMPT, build_messages, load_prompt
from vce.runner import pending_calls, run_calls, setup_for

ROOT = Path(__file__).resolve().parent


def pick_models(models: dict, case, system_prompt: str, path: Path) -> list[str]:
    """Show what can be run, ask, and set up any new picks. Returns models.yaml keys."""
    try:
        installed = installed_models()
    except httpx2.HTTPError as error:
        print(f"cannot reach Ollama ({error}). Start it with: ollama serve")
        installed = []
    rows = menu(installed, models)
    width = max((len(row["model"]) for row in rows), default=5)
    print(f"     {'Model':<{width}}  {'Size':>8}  Set up")
    for number, row in enumerate(rows, 1):
        if row["hosted"]:
            size = "hosted"
        else:
            size = f"{row['size'] / 1e9:.1f} GB" if row["size"] else "not here"
        print(f"{number:>3}  {row['model']:<{width}}  {size:>8}  {row['key'] or 'new'}")

    while True:
        text = input("Which to test? (e.g. 1,3 or 1-3 or all; Enter to quit): ")
        if not text.strip():
            return []
        try:
            picked = [rows[i] for i in parse_selection(text, len(rows))]
            break
        except ValueError as error:
            print(error)

    keys = []
    for row in picked:
        if row["key"]:
            keys.append(row["key"])
            continue
        print(f"setting up {row['model']} ...", flush=True)
        config, message = set_up(new_config(row["tag"], set(models)), case, system_prompt)
        if config is None:
            print(f"{row['model']} not added: {message}")
            continue
        append_model(path, config)
        models[config.key] = config
        keys.append(config.key)
        print(f"added {config.key} to {path.name} ({message})")
    return keys


def main() -> None:
    load_dotenv(ROOT / ".env")
    models = load_models(ROOT / "models.yaml")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", action="append", choices=models,
                        help="repeat for more models; leave out to pick from a list")
    parser.add_argument("--hardware", help="name for this machine (default: VCE_HARDWARE, else detected)")
    parser.add_argument("--condition", default="whole_page", choices=(*CONDITIONS, "all"),
                        help="which targets to send; 'all' runs each condition in turn")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--fresh", action="store_true", help="call everything again, ignoring earlier results")
    parser.add_argument("--prompt", default=DEFAULT_PROMPT)
    parser.add_argument("--cases", type=Path, default=ROOT / "cases" / "cases.jsonl")
    args = parser.parse_args()
    args.hardware = args.hardware or os.environ.get("VCE_HARDWARE") or detect_hardware()
    if not args.hardware:
        parser.error("could not detect this machine: give --hardware or set VCE_HARDWARE in .env")
    print(f"hardware: {args.hardware}")
    if args.repeats < 1:
        parser.error("--repeats must be at least 1")
    if not args.model and not sys.stdin.isatty():
        parser.error("give --model: there is no terminal to pick from")

    slug = re.sub(r"[^A-Za-z0-9]+", "-", args.hardware).strip("-")
    run_id = f"{datetime.now():%Y-%m-%dT%H-%M-%S}_{slug}"

    cases = load_cases(args.cases, ROOT / "cases" / "host_commands.json")
    system_prompt = load_prompt(args.prompt)
    keys = args.model or pick_models(models, cases[0], system_prompt, ROOT / "models.yaml")
    chosen = [(models[key], make_client(models[key])) for key in keys]
    runs_dir = ROOT / "runs"
    conditions = CONDITIONS if args.condition == "all" else (args.condition,)

    for model, client in chosen:
        info = server_info(model)
        reason = unavailable(model, info)
        if reason:
            print(f"{model.key}: {reason}")
            continue
        for condition in conditions:
            label = f"{model.key} ({condition})" if len(conditions) > 1 else model.key
            setup = setup_for(model, condition=condition, temperature=args.temperature,
                              prompt_version=args.prompt, hardware=args.hardware, info=info)
            calls = pending_calls(model, cases, setup, runs_dir, args.repeats, args.prompt, args.fresh)
            if not calls:
                print(f"{label}: nothing new to run")
                continue
            print(f"{label}: {len(calls)} of {len(cases) * args.repeats} calls to make")

            pending_cases = {call.case.id: call.case for call in calls}
            blocked = {}
            for case in pending_cases.values():
                problem = oversized_prompt(model, build_messages(system_prompt, case, condition))
                if problem:
                    blocked[case.id] = problem
            if blocked:
                print(f"warning: {label}: {len(blocked)} cases will be logged as errors: "
                      f"{next(iter(blocked.values()))}")
            # Unlogged warm-up, so that loading the model does not count as latency. It uses a small case
            # other than the first to be logged, so that call does not find its own prompt cached.
            others = [case for case in cases if case.id != calls[0].case.id] or cases
            warm_up = openai_chat(client, model, system_prompt, min(others, key=lambda c: len(c.targets)),
                                  condition, args.temperature, 0)
            if warm_up.error and warm_up.latency_ms is None:  # no response at all: do not log a run of errors
                print(f"{label}: not run, the endpoint failed: {warm_up.error}")
                continue
            # Read again now the model is loaded, for its context length.
            path = run_calls(model, client, calls, setup=setup,
                             run_id=run_id if len(conditions) == 1 else f"{run_id}_{condition}",
                             runs_dir=runs_dir, prompt_version=args.prompt, info=server_info(model), blocked=blocked)
            print(f"log: {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
