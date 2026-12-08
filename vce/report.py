"""Turn scored records into one self-contained HTML page."""
import base64
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

import pandas as pd

from vce.cases import Case, Expected, expected_for
from vce.scoring import answer_of, buckets, labels, select, share_flags, tone

ASSETS = Path(__file__).resolve().parent / "report_assets"
METRICS = ("accuracy", "invalid", "false_activation", "missed_command", "wrong_target", "forced_target",
           "stability", "latency_p50_ms", "latency_p95_ms", "scored", "errors", "stale", "missing",
           "cost_usd")
SHARES = {"accuracy": "accuracy", "falseActivation": "false_activation", "missedCommand": "missed_command",
          "wrongTarget": "wrong_target", "forcedTarget": "forced_target"}
FONTS = (("Figtree Variable", "300 900", "figtree-latin-wght-normal.woff2"),
         ("EB Garamond", "400", "eb-garamond-latin-400-normal.woff2"))
SEVERITY = {"right": 0, "nothing_run": 1, "wrong_action": 2}


def _plain(value):
    """pandas and numpy values as plain JSON values."""
    if pd.isna(value):
        return None
    value = value.item() if hasattr(value, "item") else value
    return int(value) if isinstance(value, float) and value.is_integer() else value


def model_parts(model_id: str) -> tuple[str, str, str]:
    """(family, version, size) of a model id such as "qwen3:8b"."""
    name, _, tag = model_id.split("/")[-1].partition(":")
    letters = re.match(r"[^\W\d_]+", name)
    return letters.group().capitalize() if letters else name, name[:1].upper() + name[1:], tag or "default"


def _words(answer: tuple[str, str] | None, case: Case) -> dict:
    if answer is None:
        return {"text": "Invalid reply", "sub": None}
    route, target = answer
    if route == "other":
        return {"text": "Not a command", "sub": None}
    if target == "none":
        return {"text": "No target", "sub": None}
    if target == "ambiguous":
        return {"text": "Ambiguous", "sub": None}
    found = next((t for t in case.targets if t.id == target), None)
    return {"text": found.name, "sub": found.context} if found else {"text": target, "sub": None}


def _expected_words(expected: Expected, case: Case) -> dict:
    words = [_words((expected.route, target), case) for target in sorted(expected.accepted())]
    text = " or ".join(dict.fromkeys(w["text"] for w in words))
    sub = " or ".join(sorted({w["sub"] for w in words if w["sub"]}))
    return {"text": text, "sub": sub or None}


def _result(case: Case, expected: Expected, scored: list[dict], failed: list[dict]) -> dict:
    """One setup's cell for one case: its commonest answer, and every reply."""
    replies = []
    for record in scored:
        answer = answer_of(record)
        replies.append(_words(answer, case) | {
            "repeat": record["repeat"],
            "tone": tone(answer, expected),
            "confidence": (record.get("parsed") or {}).get("confidence"),
            "latencyMs": record.get("latency_ms"),
            "raw": record.get("raw_output"),
            "error": None,
        })

    if scored:
        counts = Counter(answer_of(record) for record in scored)
        # On a tie the worse answer is shown, so repeats never flatter a model.
        common = max(counts, key=lambda a: (counts[a], SEVERITY[tone(a, expected)]))
        cell = _words(common, case) | {"tone": tone(common, expected), "key": "|".join(common or ("invalid",))}
    else:
        cell = {"text": "Error", "sub": None, "tone": "error", "key": "error"}

    replies += [{"repeat": r["repeat"], "tone": "error", "text": "Error", "sub": None, "confidence": None,
                 "latencyMs": None, "raw": r.get("raw_output"), "error": r["error"]} for r in failed]
    return cell | {
        "right": sum(reply["tone"] == "right" for reply in replies),
        "total": len(scored),
        "expected": _expected_words(expected, case),
        "replies": replies,
    }


def _values(rows: list, summary_row: pd.Series) -> dict:
    """One setup's scores as numbers, for the charts. A share that applies to nothing is None."""
    flags = share_flags(rows)
    shares = {key: {"count": sum(flags[name]), "total": len(flags[name])} if flags[name] else None
              for key, name in SHARES.items()}
    return shares | {"latencyP50": _plain(summary_row["latency_p50_ms"]),
                     "latencyP95": _plain(summary_row["latency_p95_ms"]),
                     "costPerCall": _plain(summary_row["cost_per_call_usd"])}


def build_data(records: list[dict], cases: list[Case], summary: pd.DataFrame) -> dict:
    groups = {group.id: group for group in select(records, cases)}
    rows = {row["setup"]: row for _, row in summary.iterrows()}
    names = dict(zip(summary["setup"], labels(summary)))

    setups, results = [], {case.id: {} for case in cases}
    breakdown = []
    for setup_id, row in rows.items():
        group = groups[setup_id]
        correct = sum(tone(answer_of(r), expected) == "right" for r, _, expected in group.rows)
        family, version, size = model_parts(group.first.get("model") or row["model_key"])
        # Jev has its own question wording, so the Prompt filter does not apply to it.
        prompt = _plain(row["prompt_version"])
        setups.append({
            "id": setup_id,
            "label": names[setup_id],
            "model": row["model_key"],
            "modelId": group.first.get("model"),
            "family": family,
            "version": version,
            "size": size,
            "hardware": _plain(row["hardware"]),
            "prompt": None if str(prompt).startswith("jev_") else prompt,
            "temperature": _plain(row["temperature"]),
            "condition": row["context_condition"],
            "metrics": {name: _plain(row[name]) for name in METRICS},
            "accuracyValue": correct / len(group.rows) if group.rows else None,
            "values": _values(group.rows, row),
            "repeats": row["repeats"],
            "complete": bool(row["complete"]),
        })
        for case in cases:
            scored = [record for record, c, _ in group.rows if c.id == case.id]
            failed = [record for (case_id, _), record in sorted(group.failed.items()) if case_id == case.id]
            if scored or failed:
                expected = expected_for(case, row["context_condition"])
                results[case.id][setup_id] = _result(case, expected, scored, failed)
        breakdown += [{"setup": setup_id, "dimension": d, "value": v, "right": sum(flags), "total": len(flags)}
                      for (d, v), flags in buckets(group.rows)]

    return {
        "generated": datetime.now().strftime("%d %B %Y, %H:%M"),
        "setups": setups,
        "breakdown": breakdown,
        "cases": [{
            "id": case.id,
            "utterance": case.utterance,
            "screen": case.screen_type,
            "screenId": case.screen,
            "tags": case.tags,
            "review": case.review,
            "noise": case.noise,
            "expected": _expected_words(case.expected, case),
            "overrides": [{"condition": condition} | _expected_words(expected, case)
                          for condition, expected in case.expected_by_condition.items()],
            "targets": [{"id": t.id, "name": t.name, "context": t.context, "inViewport": t.in_viewport,
                         "expected": t.id in case.expected.accepted()} for t in case.targets],
            "results": results[case.id],
        } for case in cases],
    }


def _font_faces() -> str:
    faces = []
    for family, weight, name in FONTS:
        encoded = base64.b64encode((ASSETS / "fonts" / name).read_bytes()).decode("ascii")
        faces.append(f'@font-face{{font-family:"{family}";font-style:normal;font-display:swap;'
                     f'font-weight:{weight};src:url(data:font/woff2;base64,{encoded}) format("woff2")}}')
    return "\n".join(faces)


def render_html(data: dict) -> str:
    style = _font_faces() + "\n" + (ASSETS / "report.css").read_text(encoding="utf-8")
    script = (ASSETS / "report.js").read_text(encoding="utf-8")
    # "<" is escaped so that nothing a model wrote can close the script element.
    payload = json.dumps(data, allow_nan=False).replace("<", "\\u003c")
    return f"""<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; font-src data:">
<title>Voice Command Eval</title>
<style>
{style}
</style>
</head>
<body>
<main id="app"><noscript>This report needs JavaScript.</noscript></main>
<script type="application/json" id="data">{payload}</script>
<script>
{script}
</script>
</body>
</html>
"""
