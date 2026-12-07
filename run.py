"""Run models over the cases and log every call. Calls already made the same way are skipped."""
import argparse
import os
import re
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from vce.adapters import openai_chat
from vce.cases import CONDITIONS, load_cases
from vce.models import load_models, make_client, oversized_prompt, server_info, unavailable
from vce.prompt import build_messages, load_prompt
from vce.runner import pending_calls, run_calls, setup_for

ROOT = Path(__file__).resolve().parent


def main() -> None:
    load_dotenv(ROOT / ".env")
    models = load_models(ROOT / "models.yaml")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", action="append", required=True, choices=models, help="repeat for more models")
    parser.add_argument("--hardware", default=os.environ.get("VCE_HARDWARE"), help="or VCE_HARDWARE in .env")
    parser.add_argument("--condition", default="whole_page", choices=CONDITIONS)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--fresh", action="store_true", help="call everything again, ignoring earlier results")
    parser.add_argument("--prompt", default="route_v1")
    parser.add_argument("--cases", type=Path, default=ROOT / "cases" / "cases.jsonl")
    args = parser.parse_args()
    if not args.hardware:
        parser.error("give --hardware or set VCE_HARDWARE in .env")
    if args.repeats < 1:
        parser.error("--repeats must be at least 1")

    slug = re.sub(r"[^A-Za-z0-9]+", "-", args.hardware).strip("-")
    run_id = f"{datetime.now():%Y-%m-%dT%H-%M-%S}_{slug}"

    cases = load_cases(args.cases, ROOT / "cases" / "host_commands.json")
    chosen = [(models[key], make_client(models[key])) for key in args.model]
    system_prompt = load_prompt(args.prompt)
    runs_dir = ROOT / "runs"

    for model, client in chosen:
        info = server_info(model)
        reason = unavailable(model, info)
        if reason:
            print(f"{model.key}: {reason}")
            continue
        setup = setup_for(model, condition=args.condition, temperature=args.temperature,
                          prompt_version=args.prompt, hardware=args.hardware, info=info)
        calls = pending_calls(model, cases, setup, runs_dir, args.repeats, args.prompt, args.fresh)
        if not calls:
            print(f"{model.key}: nothing new to run")
            continue
        print(f"{model.key}: {len(calls)} of {len(cases) * args.repeats} calls to make")

        pending_cases = {call.case.id: call.case for call in calls}
        blocked = {}
        for case in pending_cases.values():
            problem = oversized_prompt(model, build_messages(system_prompt, case, args.condition))
            if problem:
                blocked[case.id] = problem
        if blocked:
            print(f"warning: {model.key}: {len(blocked)} cases will be logged as errors: {next(iter(blocked.values()))}")
        # Unlogged warm-up, so that loading the model does not count as latency. It uses a small case
        # other than the first to be logged, so that call does not find its own prompt cached.
        others = [case for case in cases if case.id != calls[0].case.id] or cases
        warm_up = openai_chat(client, model, system_prompt, min(others, key=lambda c: len(c.targets)),
                              args.condition, args.temperature, 0)
        if warm_up.error and warm_up.latency_ms is None:  # no response at all: do not log a run of errors
            print(f"{model.key}: not run, the endpoint failed: {warm_up.error}")
            continue
        # Read again now the model is loaded, for its context length.
        path = run_calls(model, client, calls, setup=setup, run_id=run_id, runs_dir=runs_dir,
                         prompt_version=args.prompt, info=server_info(model), blocked=blocked)
        print(f"log: {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
