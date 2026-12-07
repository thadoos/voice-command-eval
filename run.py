"""Run models over the cases and log every call. Pass an old --run-id to resume it."""
import argparse
import os
import re
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from vce.adapters import openai_chat
from vce.cases import CONDITIONS, load_cases
from vce.models import load_models, make_client, oversized_prompt, server_info
from vce.prompt import build_messages, load_prompt
from vce.runner import run_model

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
    parser.add_argument("--run-id", help="resume this run")
    parser.add_argument("--prompt", default="route_v1")
    parser.add_argument("--cases", type=Path, default=ROOT / "cases" / "cases.jsonl")
    args = parser.parse_args()
    if not args.hardware:
        parser.error("give --hardware or set VCE_HARDWARE in .env")
    if args.repeats < 1:
        parser.error("--repeats must be at least 1")

    slug = re.sub(r"[^A-Za-z0-9]+", "-", args.hardware).strip("-")
    run_id = args.run_id or f"{datetime.now():%Y-%m-%dT%H-%M-%S}_{slug}"
    if re.search(r'[\\/:*?"<>|]', run_id):
        parser.error("--run-id must be usable in a file name")

    cases = load_cases(args.cases, ROOT / "cases" / "host_commands.json")
    chosen = [(models[key], make_client(models[key])) for key in args.model]
    system_prompt = load_prompt(args.prompt)
    print(f"run id: {run_id}")

    for model, client in chosen:
        blocked = {}
        for case in cases:
            problem = oversized_prompt(model, build_messages(system_prompt, case, args.condition))
            if problem:
                blocked[case.id] = problem
        if blocked:
            print(f"warning: {model.key}: {len(blocked)} cases will be logged as errors: {next(iter(blocked.values()))}")
        # Unlogged warm-up, so that loading the model does not count as latency. It uses the last
        # case, so that the first logged call does not find its own prompt already cached.
        warm_up = openai_chat(client, model, system_prompt, cases[-1], args.condition, args.temperature, 0)
        if warm_up.error:
            print(f"warning: {model.key} warm-up failed: {warm_up.error}")
        path = run_model(model, client, cases, run_id=run_id, runs_dir=ROOT / "runs", condition=args.condition,
                         repeats=args.repeats, temperature=args.temperature, prompt_version=args.prompt,
                         hardware=args.hardware, info=server_info(model), blocked=blocked)
        print(f"log: {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
