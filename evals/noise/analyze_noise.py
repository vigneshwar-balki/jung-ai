#!/usr/bin/env python3
"""
Noise study analysis — evals/noise/analyze_noise.py

Reads evals/noise/<date>/readings.jsonl, computes lead-gap deviation and
top-archetype stability for k=1 (single reading) and k=3 (median-of-3),
writes summary.json and summary.md, and recommends:

    M_SINGLE = ceil(P90 of k=3 lead-gap deviation)

No API calls — pure data analysis.

Metric definition
-----------------
For each brand we compute a "reference" score dict as the median of all
readings (the most stable estimate).  For each reading or triple we then
measure deviation = |lead_gap(subset) - lead_gap(reference)|, where
lead_gap = s1 - s2 (top score minus second score).  We pool deviations
across all brands to get percentiles.

Usage
-----
python -m evals.noise.analyze_noise evals/noise/<date>/readings.jsonl
"""

import argparse
import itertools
import json
import math
import pathlib
import statistics
import sys
from collections import defaultdict
from typing import Any

from jungai.schema import Archetype
from jungai.scoring import aggregate_median


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------


def load_readings(
    path: pathlib.Path,
) -> dict[str, list[dict[Archetype, int]]]:
    """
    Load readings.jsonl and group scores by brand.

    Returns brand -> list of score dicts [{Archetype: int}, ...],
    ordered by reading_idx ascending.
    """
    by_brand: dict[str, dict[int, dict[Archetype, int]]] = defaultdict(dict)
    with path.open() as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            scores = {Archetype(k): v for k, v in rec["scores"].items()}
            by_brand[rec["brand"]][rec["reading_idx"]] = scores

    result: dict[str, list[dict[Archetype, int]]] = {}
    for brand, readings_by_idx in by_brand.items():
        result[brand] = [readings_by_idx[i] for i in sorted(readings_by_idx)]
    return result


# ---------------------------------------------------------------------------
# Metric helpers (all pure — no I/O)
# ---------------------------------------------------------------------------


def _lead_gap(scores: dict[Archetype, int]) -> int:
    """Return s1 - s2 (top score minus second score)."""
    top2 = sorted(scores.values(), reverse=True)[:2]
    return top2[0] - top2[1]


def _top_archetype(scores: dict[Archetype, int]) -> Archetype:
    """Return the archetype with the highest score."""
    return max(scores, key=lambda a: scores[a])


def _p50(vals: list[int | float]) -> float:
    return statistics.median(vals) if vals else 0.0


def _p90(vals: list[int | float]) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = math.ceil(0.9 * len(s)) - 1
    return float(s[max(0, idx)])


def _pct_true(vals: list[bool]) -> float:
    if not vals:
        return 0.0
    return round(100.0 * sum(vals) / len(vals), 1)


# ---------------------------------------------------------------------------
# Core analysis
# ---------------------------------------------------------------------------


def compute_metrics(
    readings_by_brand: dict[str, list[dict[Archetype, int]]],
) -> dict[str, Any]:
    """
    Compute lead-gap deviation and top-archetype stability for k=1 and k=3.

    For each brand:
      - reference = aggregate_median(all readings)
      - k=1: deviation and same-top flag for each individual reading
      - k=3: deviation and same-top flag for each C(n,3) triple

    Returns a dict with pooled deviation lists and per-brand detail;
    suitable for passing to build_summary().
    """
    k1_devs: list[int] = []
    k3_devs: list[int] = []
    k1_same: list[bool] = []
    k3_same: list[bool] = []
    per_brand: list[dict[str, Any]] = []

    for brand, readings in readings_by_brand.items():
        ref = aggregate_median(readings)
        ref_gap = _lead_gap(ref)
        ref_top = _top_archetype(ref)

        # k=1 — one reading at a time
        b_k1_devs: list[int] = []
        b_k1_same: list[bool] = []
        for rd in readings:
            dev = abs(_lead_gap(rd) - ref_gap)
            same = _top_archetype(rd) == ref_top
            k1_devs.append(dev)
            k1_same.append(same)
            b_k1_devs.append(dev)
            b_k1_same.append(same)

        # k=3 — every C(n,3) triple
        b_k3_devs: list[int] = []
        b_k3_same: list[bool] = []
        for triple in itertools.combinations(range(len(readings)), 3):
            tri = aggregate_median([readings[i] for i in triple])
            dev = abs(_lead_gap(tri) - ref_gap)
            same = _top_archetype(tri) == ref_top
            k3_devs.append(dev)
            k3_same.append(same)
            b_k3_devs.append(dev)
            b_k3_same.append(same)

        per_brand.append(
            {
                "brand": brand,
                "readings_used": len(readings),
                "ref_top": ref_top.value,
                "ref_lead_gap": ref_gap,
                "k1_p90_deviation": _p90(b_k1_devs),
                "k1_stability_pct": _pct_true(b_k1_same),
                "k3_triples": len(b_k3_devs),
                "k3_p90_deviation": _p90(b_k3_devs),
                "k3_stability_pct": _pct_true(b_k3_same),
            }
        )

    return {
        "k1_devs": k1_devs,
        "k3_devs": k3_devs,
        "k1_same": k1_same,
        "k3_same": k3_same,
        "per_brand": per_brand,
    }


# ---------------------------------------------------------------------------
# Output builders
# ---------------------------------------------------------------------------


def build_summary(raw: dict[str, Any]) -> dict[str, Any]:
    """Build the summary dict from compute_metrics() output."""
    k1 = raw["k1_devs"]
    k3 = raw["k3_devs"]
    k1_same = raw["k1_same"]
    k3_same = raw["k3_same"]

    k3_p90 = _p90(k3)
    m_single = math.ceil(k3_p90)

    return {
        "schema_version": "noise_v1",
        "total_brands": len(raw["per_brand"]),
        "total_readings": len(k1),
        "total_triples": len(k3),
        "k1": {
            "p50_lead_deviation": round(_p50(k1), 1),
            "p90_lead_deviation": round(_p90(k1), 1),
            "max_lead_deviation": int(max(k1)) if k1 else 0,
            "stability_pct": _pct_true(k1_same),
        },
        "k3": {
            "p50_lead_deviation": round(_p50(k3), 1),
            "p90_lead_deviation": round(k3_p90, 1),
            "max_lead_deviation": int(max(k3)) if k3 else 0,
            "stability_pct": _pct_true(k3_same),
        },
        "recommendation": {
            "M_SINGLE": m_single,
            "basis": (
                "ceil(P90 of k=3 lead-gap deviation across all brands and triples)"
            ),
        },
        "per_brand": raw["per_brand"],
    }


def build_markdown(summary: dict[str, Any]) -> str:
    """Render summary as a Markdown report."""
    k1 = summary["k1"]
    k3 = summary["k3"]
    rec = summary["recommendation"]

    rows = [
        "# Noise Study Summary",
        "",
        (
            f"**Brands:** {summary['total_brands']}  "
            f"**Readings:** {summary['total_readings']}  "
            f"**Triples (k=3):** {summary['total_triples']}"
        ),
        "",
        "## Lead-gap deviation (|measured − reference|)",
        "",
        "| Metric | k=1 (single) | k=3 (median-of-3) |",
        "| --- | --- | --- |",
        f"| P50 | {k1['p50_lead_deviation']} | {k3['p50_lead_deviation']} |",
        f"| P90 | {k1['p90_lead_deviation']} | {k3['p90_lead_deviation']} |",
        f"| Max | {k1['max_lead_deviation']} | {k3['max_lead_deviation']} |",
        "",
        "## Top-archetype stability",
        "",
        "| | k=1 | k=3 |",
        "| --- | --- | --- |",
        f"| Same top as reference (%) | {k1['stability_pct']} | {k3['stability_pct']} |",
        "",
        "## Recommendation",
        "",
        f"**`M_SINGLE = {rec['M_SINGLE']}`** ({rec['basis']})",
        "",
        "_Replace the `M_SINGLE = 15` placeholder in `jungai/scoring.py` after_",
        "_verifying this value against the gold set (ADR-001)._",
        "",
        "## Per-brand detail",
        "",
        "| Brand | Ref top | Ref gap | k1 P90 dev | k1 stability | k3 triples | k3 P90 dev | k3 stability |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for b in summary["per_brand"]:
        rows.append(
            f"| {b['brand']} | {b['ref_top']} | {b['ref_lead_gap']} "
            f"| {b['k1_p90_deviation']} | {b['k1_stability_pct']}% "
            f"| {b['k3_triples']} | {b['k3_p90_deviation']} | {b['k3_stability_pct']}% |"
        )
    return "\n".join(rows) + "\n"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "readings",
        type=pathlib.Path,
        help="Path to readings.jsonl (output of run_noise.py).",
    )
    p.add_argument(
        "--out-dir",
        type=pathlib.Path,
        default=None,
        help=(
            "Directory for summary.json and summary.md "
            "(default: same directory as readings.jsonl)."
        ),
    )
    return p.parse_args()


def main() -> None:
    args = _parse_args()
    out_dir = args.out_dir or args.readings.parent

    readings_by_brand = load_readings(args.readings)
    if not readings_by_brand:
        print(f"ERROR: no readings found in {args.readings}", file=sys.stderr)
        sys.exit(1)

    raw = compute_metrics(readings_by_brand)
    summary = build_summary(raw)

    summary_json_path = out_dir / "summary.json"
    summary_md_path = out_dir / "summary.md"

    summary_json_path.write_text(json.dumps(summary, indent=2))
    summary_md_path.write_text(build_markdown(summary))

    print(f"summary.json → {summary_json_path}", file=sys.stderr)
    print(f"summary.md   → {summary_md_path}", file=sys.stderr)
    print(
        f"\nRecommendation: M_SINGLE = {summary['recommendation']['M_SINGLE']}",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
