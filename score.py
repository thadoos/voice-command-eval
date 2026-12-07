"""Score run logs and write tables to results/. Never calls a model."""
import argparse
from pathlib import Path

from vce.cases import load_cases
from vce.runner import read_records
from vce.scoring import score

ROOT = Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="*", type=Path, help="run files (default: all of runs/)")
    parser.add_argument("--cases", type=Path, default=ROOT / "cases" / "cases.jsonl")
    parser.add_argument("--out", type=Path, default=ROOT / "results")
    args = parser.parse_args()

    paths = args.runs or sorted((ROOT / "runs").glob("*.jsonl"))
    records = [record for path in paths for record in read_records(path)]
    if not records:
        parser.error("no run records found")
    cases = load_cases(args.cases, ROOT / "cases" / "host_commands.json")

    unknown = sorted({r["case_id"] for r in records} - {c.id for c in cases})
    if unknown:
        print(f"warning: ignoring records for cases not in {args.cases.name}: {', '.join(unknown)}")

    summary, breakdown, failures = score(records, cases)
    args.out.mkdir(parents=True, exist_ok=True)
    for name, table in (("summary", summary), ("breakdown", breakdown), ("failures", failures)):
        table.to_csv(args.out / f"{name}.csv", index=False, encoding="utf-8")

    shown = summary.astype(object).T
    shown.columns = summary["model_key"]
    shown.columns.name = None
    print(shown.to_string())
    print(f"\ntables written to {args.out}")


if __name__ == "__main__":
    main()
