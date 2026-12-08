"""Score run logs and write tables and a report to results/. Never calls a model."""
import argparse
from pathlib import Path

from vce.cases import load_cases
from vce.models import load_models
from vce.records import read_all
from vce.report import build_data, render_html
from vce.scoring import labels, score

ROOT = Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="*", type=Path, help="run files (default: all of runs/)")
    parser.add_argument("--cases", type=Path, default=ROOT / "cases" / "cases.jsonl")
    parser.add_argument("--out", type=Path, default=ROOT / "results")
    args = parser.parse_args()

    paths = args.runs or sorted((ROOT / "runs").glob("*.jsonl"))
    records = read_all(paths)
    cases = load_cases(args.cases, ROOT / "cases" / "host_commands.json")

    unknown = sorted({r["case_id"] for r in records} - {c.id for c in cases})
    if unknown:
        print(f"warning: ignoring records for cases not in {args.cases.name}: {', '.join(unknown)}")

    prices = {key: (model.input_price, model.output_price)
              for key, model in load_models(ROOT / "models.yaml").items()
              if None not in (model.input_price, model.output_price)}
    summary, breakdown, failures = score(records, cases, prices)
    args.out.mkdir(parents=True, exist_ok=True)
    for name, table in (("summary", summary), ("breakdown", breakdown), ("failures", failures)):
        table.to_csv(args.out / f"{name}.csv", index=False, encoding="utf-8")
    report = args.out / "report.html"
    report.write_text(render_html(build_data(records, cases, summary)), encoding="utf-8")

    if records:
        shown = summary.astype(object).T
        shown.columns = labels(summary)
        print(shown.to_string())
    else:
        print("no run records found: the report lists the cases only")
    print(f"\ntables written to {args.out}\nreport: {report}")


if __name__ == "__main__":
    main()
