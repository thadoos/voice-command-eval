"""Send one case to one model and show what comes back."""
import argparse
from pathlib import Path

from dotenv import load_dotenv

from vce.adapters import openai_chat
from vce.cases import load_cases
from vce.models import load_models, make_client, oversized_prompt, server_info
from vce.prompt import DEFAULT_PROMPT, build_messages, load_prompt

ROOT = Path(__file__).resolve().parent


def main() -> None:
    models = load_models(ROOT / "models.yaml")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, choices=models)
    parser.add_argument("--case", default="c001")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")

    cases = {c.id: c for c in load_cases(ROOT / "cases" / "cases.jsonl", ROOT / "cases" / "host_commands.json")}
    if args.case not in cases:
        parser.error(f"unknown case id: {args.case}")
    model, case = models[args.model], cases[args.case]
    system_prompt = load_prompt(DEFAULT_PROMPT)
    problem = oversized_prompt(model, build_messages(system_prompt, case, "whole_page"))
    result = openai_chat(make_client(model), model, system_prompt, case, "whole_page", 0.0, 0)

    print(f"utterance:   {case.utterance!r}")
    print(f"expected:    {case.expected.route} -> {case.expected.target}")
    print(f"prompt fits: {problem or 'yes'}")
    print(f"error:       {result.error}")
    print(f"valid:       {result.valid}")
    print(f"raw output:  {result.raw_output!r}")
    print(f"logprobs:    {'yes' if result.logprobs_raw else 'no'}")
    print(f"reasoning:   {'present' if result.reasoning else 'none'}")
    print(f"tokens:      {result.tokens_in} in, {result.tokens_out} out")
    print(f"latency:     {result.latency_ms} ms")
    print(f"server:      {server_info(model)}")


if __name__ == "__main__":
    main()
