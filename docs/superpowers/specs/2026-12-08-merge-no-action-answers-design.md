# Score "no action" answers as the same

## Intent
`command/none` (a request nothing matches) and `other/none` (not a request) both mean nothing runs. The assistant stays silent in both cases, so confusing them should not count as an error.

In the 22 full runs, this swap is 85 of 873 errors, 76 of them `command/none` answered `other`.

## Goals
- Target `none` is correct under either route wherever `none` is accepted.
- Every metric agrees with that rule.

## Non-goals
- No changes to prompts, schema, cases or run logs. No reruns.
- Not removing `route`.

## Anti-goals
- Forgiving an answer that would run something.
- Treating `other` as fine for a command that has a real target.

## Approaches
1. **Scoring only (chosen):** old runs stay comparable and the split can still be analysed from the logs. The prompt keeps a distinction that is no longer scored.
2. **Remove `route`:** simpler task, but needs new prompts, relabelled cases and full reruns.
3. **Keep as is:** only worth it if the assistant replied differently to the two.

## Design
Changes are in `vce/scoring.py`.

| Item | New rule |
|------|----------|
| Correct | Answer target is accepted, and either the route matches or the answer target is `none` |
| `false_activation` | Expected `other`, answered `command` with a target other than `none` |
| `missed_command` | Answered `other` and not correct. Counted over commands that accept more than just `none` |
| `wrong_target`, `forced_target`, `invalid` | Unchanged |

- `ambiguous` still counts as a false activation, as it does now.
- `missed_command` drops the `none`-only commands from its denominator, since there is nothing to miss. This is my call.
- The route breakdown and the "Not a command" / "No target" answer labels stay.
- The failures table no longer lists these swaps.

## Also update
- Metric descriptions in `vce/report_assets/report.js` and `README.md`.
- Tests in `tests/test_scoring.py` and `tests/test_report.py`.
- Regenerate `results/`.

## Left to the builder
Exact wording of labels and docs, and any other place that compares routes directly.
