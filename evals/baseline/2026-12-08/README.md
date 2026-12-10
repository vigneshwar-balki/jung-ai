# Baseline Reproduction — 2026-12-08

## What was run

Full reproduction of the A4 stability study. The worked-example engine was
checked out at commit `cf8cce2` in a git worktree so the production branch was
untouched. All 61 requests were scored with `claude-haiku-5-5` via `claude -p`
(headless Claude Code on the developer's own login — no API key).

| Item | Value |
|---|---|
| Date | 2026-12-08 |
| Engine commit | `cf8cce2` (worked example, unmodified) |
| Model | `claude-haiku-5-5` (via `claude -p`) |
| Requests | 61 |
| Distinct brands | 37 |
| Concurrency | 4 (s10 and s50 stages) |
| Ledger | `model-calls-2026-12-08.jsonl` (134 lines = 134 model calls) |
| Total cost (CLI-reported) | $0.0841 |

Stages: s1 (1 brand, smoke test), s10 (10 brands, A4 set), s50 (50 brands,
full breadth including 3 reruns of the 12 A4 brands). All 61 requests passed
the JSON contract (`contract_pass: 61`).

---

## Comparison: original A4 result vs. this reproduction

The original A4 result (commit `cf8cce2`, 2026-11-30) used the same 12 texts
and same engine. Numbers below are drawn from the original assignment report
and from `analysis.json`.

| Metric | Original (A4) | Reproduction (Dec 8) |
|---|---|---|
| Top archetype stable across all 3 runs | 8 / 12 | 8 / 12 |
| Label stable across all 3 runs | 5 / 12 | 7 / 12 |
| Both top and label stable | 4 / 12 | 6 / 12 |
| Median largest-score swing (any archetype) | 22.5 | 20.0 |
| Max largest-score swing | 42 | 36 |

The reproduction is slightly more stable (label 7 vs 5, both 6 vs 4, swing
20 vs 22.5). Same engine, same model, different run date — normal variation.
The core finding holds: judgment is unstable enough to require aggregation.

---

## Top-two gap swing (consistency set, 12 texts × 3 runs)

The top-two gap (`lead_over_second`) is what the voice label is computed from.
Swing in that gap across 3 runs:

| Metric | Value |
|---|---|
| Median gap swing | 7 points |
| Max gap swing | 16 points (Lonely Planet) |
| Texts with gap swing > 15 | 1 of 12 |

The worked example used a fixed 15-point label margin. With a median gap
swing of 7 and a max of 16, a single run sitting near the 15-point boundary
can flip the label — which is exactly what happened (5 texts changed label
across 3 runs in the original; 5 again here). This measurement sets the
target for `M_SINGLE` in v2: the margin must exceed the 90th-percentile
swing of the gap, not an arbitrary constant. See ADR-001.

---

## Label distribution (first run per brand, 37 brands)

| Label | Count |
|---|---|
| Confused | 22 |
| Single | 13 |
| Mixed | 2 |

Confused dominates at 59 % of first-run labels. The worked example's 15-point
margin is tight enough that many passages with a genuine leading archetype
(top score 50–65) fall into Confused because the gap doesn't clear 15. This
is the "labels on a cliff" finding: threshold placement determines whether
most results read as Confused or as Single/Mixed, and the threshold was not
calibrated to noise.

---

## Known data-quality caveat

`analysis.json`'s `model_calls.total_real_calls` field (140) appears to be
read from the old project-level `model-calls.jsonl` ledger rather than the
`JUNG_LEDGER`-redirected `model-calls-2026-12-08.jsonl` file. The count in
`model-calls-2026-12-08.jsonl` is 134 lines (all `"outcome": "ok"`,
`"model": "claude-haiku-5-5"`). The 6-call discrepancy is unresolved; the
per-request and consistency data in `analysis.json` are unaffected.
