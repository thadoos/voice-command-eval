# Report Compare tab - design

## Why
Pre-testing models to decide which one to use. The report needs to show key metrics (accuracy, latency, errors) side by side.

## Goals
- A **Compare** tab in `results/report.html` showing plain results.

## Not doing
- Latency limits, greying out, "best" badges, trade-off lines or any other recommendation.
- Outcome bars, context comparison and hardest cases. Revisit after the expanded test set.

## Approaches
- **A. One Compare tab (chosen):** scatter, sortable table, size chart. One screen for choosing a model.
- **B. All six charts:** more insight into why models fail, but noisy with 26 cases.
- **C. Two charts above the Metrics table:** smallest, but no sorting.

## Design
Controls: **Machine** and **Context** dropdowns (single choice, default RTX 4070 and `whole_page`). The existing model filter also applies.

1. **Accuracy vs latency scatter:** x = p50 latency, y = accuracy, one labelled dot per model.
2. **Table:** model, correct, wrongly ran, missed, wrong target, forced target, p50, p95. Click a header to sort; default is correct, highest first. Shares show percent and counts.
3. **Size chart:** x = model size in billions of parameters, one line per model version (Qwen3, Gemma4, ...). A dropdown picks y: accuracy, wrongly ran, missed, wrong target, forced target, p50, p95. A version with one size is a single dot.
4. **Heatmap:** rows are models, columns are case groups. A dropdown picks the grouping: tag, screen type, route or target kind. Each cell is shaded by accuracy and shows percent and counts, so small samples are visible.

## Calls made
- Compare is the first tab and opens by default.
- The scatter's latency axis is logarithmic, because values run from about 240 ms to 3600 ms.
- `e4b` is plotted at size 4.
- One machine at a time, so latencies are always comparable.

## Constraints
- Single offline file under the current CSP: hand-drawn SVG, no libraries.
- Light and dark themes, WCAG AA, versions told apart by marker shape as well as colour.
- Metrics other than accuracy are embedded as strings today, so `vce/report.py` must also embed numbers.
- Build on the uncommitted changes already in the report files.

## Left to the builder
Chart sizing, colours, tick marks, label collision handling and code layout.
