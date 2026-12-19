#!/usr/bin/env python3
"""
Accuracy evaluation runner — evals/accuracy/run_accuracy.py

Two evaluations:

  A. Gold set vs board labels (weak supervision)
     Run the production pipeline (k=3) on all 40 items in
     evals/datasets/gold_v1/sheet.csv.  Compare top archetype with
     reference_archetype from key.csv (the strategy board's brand-level
     hypothesis).  This is WEAK SUPERVISION — see summary.md for the full
     caveat.

  B. Known-answer synthetic texts (sanity check)
     Run the pipeline on 12 short texts written by the researcher to be
     unambiguously in one archetype each (no brand names).  Report how many
     return the intended archetype as top-1 and top-or-second.  These texts
     are synthetic and written for the test; this is a sanity check, not an
     accuracy benchmark.

Output (written to evals/accuracy/<date>/):
  results_gold.jsonl   — one JSON object per gold item
  results_known.jsonl  — one JSON object per known-answer item
  summary.json         — aggregate metrics (numbers only, from actual runs)
  summary.md           — written summary with caveats and data quality notes

Usage
-----
# dry-run with FakeClient — no API key required, checks script mechanics:
  python -m evals.accuracy.run_accuracy --dry-run

# real run — ANTHROPIC_API_KEY must be set:
  python -m evals.accuracy.run_accuracy

# real run with verbose progress:
  python -m evals.accuracy.run_accuracy --verbose
"""

import argparse
import csv
import datetime
import json
import logging
import pathlib
import random
import sys
import textwrap
from collections import Counter
from typing import Any

from jungai.client import FakeClient, ModelClient, get_client
from jungai.pipeline import AnalysisFailed, analyze
from jungai.schema import AnalysisRequest, Archetype, VoiceLabel

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_REPO = pathlib.Path(__file__).resolve().parent.parent.parent
_GOLD_SHEET = _REPO / "evals" / "datasets" / "gold_v1" / "sheet.csv"
_GOLD_KEY = _REPO / "evals" / "datasets" / "gold_v1" / "key.csv"
_KNOWN_TEXTS = _REPO / "evals" / "datasets" / "known_answer_v1" / "texts.csv"
_OUT_BASE = _REPO / "evals" / "accuracy"

logger = logging.getLogger(__name__)

# Pipeline calls per item (matches production default).
K = 3

# Minimum word count for a "normal" processing result (mirrors scoring.py).
MIN_WORDS = 40

# ---------------------------------------------------------------------------
# Fake response generation for --dry-run
# ---------------------------------------------------------------------------


def _fake_response(top_arch: str, seed: int) -> str:
    """
    Return a JSON string that parses as a valid ModelScoreResponse.

    Scores top_arch highest so the pipeline labels the item correctly,
    letting dry-run verify the script mechanics end-to-end.  Evidence is
    empty so the verbatim-verification step always passes (nothing to drop).
    """
    rng = random.Random(seed)
    scores: dict[str, int] = {}
    for a in Archetype:
        if a.value == top_arch:
            scores[a.value] = 72 + rng.randint(0, 10)
        else:
            scores[a.value] = rng.randint(10, 48)
    # Guarantee the intended archetype is the unique winner.
    max_other = max(v for k, v in scores.items() if k != top_arch)
    if scores[top_arch] <= max_other:
        scores[top_arch] = max_other + 20
    return json.dumps({"evidence": [], "scores": scores})


def _build_fake_client(
    gold_items: list[dict], known_items: list[dict]
) -> FakeClient:
    """
    Pre-queue K fake responses per item (gold then known).

    Gold items use reference_archetype as the fake top.
    Known items use intended_archetype as the fake top.
    NES candidates use their reference_archetype too — in dry-run mode their
    word counts may still trigger NOT_ENOUGH_SIGNAL from scoring.py, which
    is correct behaviour.
    """
    responses: list[str] = []
    for item in gold_items:
        top = item["reference_archetype"]
        for call_idx in range(K):
            seed = abs(hash((item["item_id"], call_idx, "gold"))) % (2**31)
            responses.append(_fake_response(top, seed))
    for item in known_items:
        top = item["intended_archetype"]
        for call_idx in range(K):
            seed = abs(hash((item["id"], call_idx, "known"))) % (2**31)
            responses.append(_fake_response(top, seed))
    return FakeClient(responses)


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------


def _load_gold() -> list[dict]:
    """
    Join sheet.csv and key.csv on item_id.

    Returns one dict per item with keys:
      item_id, excerpt, word_count, reference_archetype,
      is_nes_candidate, brand, source
    """
    sheet: dict[str, dict] = {}
    with _GOLD_SHEET.open(newline="") as fh:
        for row in csv.DictReader(fh):
            sheet[row["item_id"]] = row

    items: list[dict] = []
    with _GOLD_KEY.open(newline="") as fh:
        for row in csv.DictReader(fh):
            iid = row["item_id"]
            s = sheet[iid]
            items.append(
                {
                    "item_id": iid,
                    "excerpt": s["excerpt"],
                    "word_count": int(s["word_count"]),
                    "reference_archetype": row["reference_archetype"],
                    "is_nes_candidate": row["is_nes_candidate"] == "True",
                    "brand": row["brand"],
                    "source": row["source"],
                }
            )
    # Preserve key.csv ordering.
    return items


def _load_known() -> list[dict]:
    """Load known-answer synthetic texts from texts.csv."""
    items: list[dict] = []
    with _KNOWN_TEXTS.open(newline="") as fh:
        for row in csv.DictReader(fh):
            items.append(
                {
                    "id": row["id"],
                    "intended_archetype": row["intended_archetype"],
                    "text": row["text"],
                }
            )
    return items


# ---------------------------------------------------------------------------
# Evaluation A — gold set
# ---------------------------------------------------------------------------


def run_gold(
    client: ModelClient,
    items: list[dict],
    verbose: bool = False,
) -> list[dict]:
    """
    Run the production pipeline on each gold item.

    Returns one result dict per item.  On AnalysisFailed the dict records
    {"error": message, "top": null, ...} so downstream aggregation can
    separate errors from real mismatches.
    """
    results: list[dict] = []
    n = len(items)
    for i, item in enumerate(items, 1):
        if verbose:
            wc = item["word_count"]
            nes = " [NES]" if item["is_nes_candidate"] else ""
            print(
                f"[A] {i:2d}/{n}  {item['item_id']}  {item['reference_archetype']}"
                f"  {wc}w{nes}",
                flush=True,
            )
        try:
            req = AnalysisRequest(
                copy_text=item["excerpt"],
                whose_brand="organization",
                copy_type="",  # not provided in the dataset
            )
            result = analyze(req, client, k=K)
            results.append(
                {
                    "item_id": item["item_id"],
                    "brand": item["brand"],
                    "source": item["source"],
                    "reference_archetype": item["reference_archetype"],
                    "is_nes_candidate": item["is_nes_candidate"],
                    "word_count": item["word_count"],
                    "top": (
                        result.primary.archetype.value
                        if result.primary is not None
                        else None
                    ),
                    "second": (
                        result.secondary.archetype.value
                        if result.secondary is not None
                        else None
                    ),
                    "label": result.label.value,
                    "confidence": result.confidence.value,
                    "runs": result.runs,
                    "dropped_evidence": result.dropped_evidence,
                    "scores": {
                        a.value: v for a, v in result.scores.items()
                    },
                    "error": None,
                }
            )
        except AnalysisFailed as exc:
            logger.warning("AnalysisFailed %s: %s", item["item_id"], exc)
            results.append(
                {
                    "item_id": item["item_id"],
                    "brand": item["brand"],
                    "source": item["source"],
                    "reference_archetype": item["reference_archetype"],
                    "is_nes_candidate": item["is_nes_candidate"],
                    "word_count": item["word_count"],
                    "top": None,
                    "second": None,
                    "label": None,
                    "confidence": None,
                    "runs": 0,
                    "dropped_evidence": 0,
                    "scores": {},
                    "error": str(exc),
                }
            )
    return results


# ---------------------------------------------------------------------------
# Evaluation B — known-answer
# ---------------------------------------------------------------------------


def run_known(
    client: ModelClient,
    items: list[dict],
    verbose: bool = False,
) -> list[dict]:
    """
    Run the production pipeline on each known-answer text.

    Records top1_hit and top2_hit (whether the intended archetype appears
    as primary or as primary/secondary respectively).
    """
    results: list[dict] = []
    n = len(items)
    for i, item in enumerate(items, 1):
        if verbose:
            wc = len(item["text"].split())
            print(
                f"[B] {i:2d}/{n}  {item['id']}  intended={item['intended_archetype']}"
                f"  {wc}w",
                flush=True,
            )
        try:
            req = AnalysisRequest(
                copy_text=item["text"],
                whose_brand="organization",
                copy_type="brand copy",
            )
            result = analyze(req, client, k=K)
            top = (
                result.primary.archetype.value
                if result.primary is not None
                else None
            )
            second = (
                result.secondary.archetype.value
                if result.secondary is not None
                else None
            )
            intended = item["intended_archetype"]
            results.append(
                {
                    "id": item["id"],
                    "intended_archetype": intended,
                    "top": top,
                    "second": second,
                    "label": result.label.value,
                    "confidence": result.confidence.value,
                    "runs": result.runs,
                    "dropped_evidence": result.dropped_evidence,
                    "top1_hit": top == intended,
                    "top2_hit": top == intended or second == intended,
                    "error": None,
                }
            )
        except AnalysisFailed as exc:
            logger.warning("AnalysisFailed %s: %s", item["id"], exc)
            results.append(
                {
                    "id": item["id"],
                    "intended_archetype": item["intended_archetype"],
                    "top": None,
                    "second": None,
                    "label": None,
                    "confidence": None,
                    "runs": 0,
                    "dropped_evidence": 0,
                    "top1_hit": False,
                    "top2_hit": False,
                    "error": str(exc),
                }
            )
    return results


# ---------------------------------------------------------------------------
# Summary computation
# ---------------------------------------------------------------------------


def _compute_summary(
    gold_results: list[dict],
    known_results: list[dict],
    model_id: str,
    date: str,
    dry_run: bool,
) -> dict:
    """
    Compute aggregate metrics.  All numbers come from actual run results.

    Gold metrics split NES candidates from archetype items:
    - Archetype items (36): top-1 and top-2 match against reference_archetype.
    - NES candidates (4): how many got NOT_ENOUGH_SIGNAL label.

    Data quality note — items below MIN_WORDS:
    Several items whose word_count < MIN_WORDS will receive NOT_ENOUGH_SIGNAL
    regardless of content.  These are flagged in the per-item results and
    counted here separately so callers can interpret the numbers correctly.
    """
    # Split gold into archetype items and NES candidates.
    arch_items = [r for r in gold_results if not r["is_nes_candidate"]]
    nes_items = [r for r in gold_results if r["is_nes_candidate"]]

    # Items too short to process (will always get NES regardless of content).
    short_arch = [r for r in arch_items if r["word_count"] < MIN_WORDS]
    short_nes = [r for r in nes_items if r["word_count"] < MIN_WORDS]

    # Gold — archetype items (exclude errors).
    arch_ok = [r for r in arch_items if r["error"] is None]
    top1 = sum(1 for r in arch_ok if r["top"] == r["reference_archetype"])
    top2 = sum(
        1
        for r in arch_ok
        if r["top"] == r["reference_archetype"]
        or r["second"] == r["reference_archetype"]
    )
    # Exclude short items from accuracy denominator for a "fair" rate.
    arch_ok_long = [r for r in arch_ok if r["word_count"] >= MIN_WORDS]
    top1_long = sum(
        1 for r in arch_ok_long if r["top"] == r["reference_archetype"]
    )
    top2_long = sum(
        1
        for r in arch_ok_long
        if r["top"] == r["reference_archetype"]
        or r["second"] == r["reference_archetype"]
    )

    # Gold — NES candidates.
    nes_ok = [r for r in nes_items if r["error"] is None]
    nes_got_nes = sum(
        1 for r in nes_ok if r["label"] == VoiceLabel.NOT_ENOUGH_SIGNAL.value
    )

    # Label distribution (all gold items that completed).
    gold_ok = [r for r in gold_results if r["error"] is None]
    label_dist = dict(Counter(r["label"] for r in gold_ok))

    # Known-answer.
    known_ok = [r for r in known_results if r["error"] is None]
    top1_k = sum(1 for r in known_ok if r["top1_hit"])
    top2_k = sum(1 for r in known_ok if r["top2_hit"])

    n_arch = len(arch_items)
    n_arch_long = len(arch_ok_long)
    n_nes = len(nes_items)
    n_gold = len(gold_results)
    n_known = len(known_results)

    return {
        "date": date,
        "model_id": model_id,
        "dry_run": dry_run,
        "k": K,
        "gold": {
            "n_total": n_gold,
            "n_archetype_items": n_arch,
            "n_nes_candidates": n_nes,
            "n_archetype_items_below_min_words": len(short_arch),
            "n_nes_candidates_below_min_words": len(short_nes),
            "n_errors": sum(1 for r in gold_results if r["error"]),
            # All archetype items (denominator = 36).
            "top1_match_all": top1,
            "top1_pct_all": (
                round(top1 / n_arch * 100, 1) if n_arch else None
            ),
            "top2_match_all": top2,
            "top2_pct_all": (
                round(top2 / n_arch * 100, 1) if n_arch else None
            ),
            # Long archetype items only (word_count >= MIN_WORDS).
            "n_archetype_items_long": n_arch_long,
            "top1_match_long": top1_long,
            "top1_pct_long": (
                round(top1_long / n_arch_long * 100, 1)
                if n_arch_long
                else None
            ),
            "top2_match_long": top2_long,
            "top2_pct_long": (
                round(top2_long / n_arch_long * 100, 1)
                if n_arch_long
                else None
            ),
            # NES candidates.
            "nes_candidates_got_nes": nes_got_nes,
            "nes_candidates_total": len(nes_ok),
            # Label distribution (all gold items that completed).
            "label_distribution": label_dist,
        },
        "known": {
            "n_total": n_known,
            "n_errors": sum(1 for r in known_results if r["error"]),
            "top1_match": top1_k,
            "top1_pct": (
                round(top1_k / n_known * 100, 1) if n_known else None
            ),
            "top2_match": top2_k,
            "top2_pct": (
                round(top2_k / n_known * 100, 1) if n_known else None
            ),
        },
    }


# ---------------------------------------------------------------------------
# Summary writing
# ---------------------------------------------------------------------------


def _write_summary_md(summary: dict, out_dir: pathlib.Path) -> None:
    """Write summary.md with numbers from the run and full caveats."""
    g = summary["gold"]
    k = summary["known"]
    dr = " *(dry run — FakeClient, not real results)*" if summary["dry_run"] else ""
    model = summary["model_id"]
    date = summary["date"]

    pct = lambda num, den: (
        f"{round(num / den * 100, 1):.1f}%" if den else "n/a"
    )

    md = textwrap.dedent(f"""\
    # Accuracy Evaluation — {date}{dr}

    **Model:** {model}
    **Pipeline k:** {summary["k"]} (parallel scoring calls per item)
    **Date:** {date}
    {"**Mode: DRY RUN (FakeClient) — these numbers are from synthetic fake responses, not from the model.**" if summary["dry_run"] else ""}

    ---

    ## Evaluation A — Gold set vs board labels (weak supervision)

    ### What this measures

    The pipeline ran on all {g["n_total"]} items in `evals/datasets/gold_v1/sheet.csv`.
    The "correct" label is `reference_archetype` from `key.csv`, which is the
    **strategy board's hypothesis about the brand's intended archetype** — not a
    ground-truth label for the specific excerpt.  This is weak supervision.

    Key limitations (documented in `evals/datasets/gold_v1/README.md`):

    - The reference archetype describes a brand's *intended* archetype, not what
      the specific excerpt expresses.  Several items are functional copy (shipping
      notices, app-store meta, podcast show notes) that express little brand voice.
    - Labelers who recognise the brand from content clues may assign its well-known
      archetype rather than reading the text.  Brand name masking (`[brand]`) is
      partial — product portfolios and campaign names may still identify the brand.
    - **{g["n_archetype_items_below_min_words"]} of the 36 archetype-labelled items**
      have fewer than {MIN_WORDS} words and will receive "Not enough signal" from the
      pipeline regardless of content (word count below `MIN_WORDS`).  These are
      included in the "all" row and excluded from the "long items only" row.

    ### Results

    **Archetype items (n={g["n_archetype_items"]}, reference_archetype from board)**

    | Metric | n | % |
    |---|---|---|
    | Top-1 match (all 36 items) | {g["top1_match_all"]} | {g["top1_pct_all"]}% |
    | Top-2 match (all 36 items) | {g["top2_match_all"]} | {g["top2_pct_all"]}% |
    | Top-1 match (long items only, ≥{MIN_WORDS}w, n={g["n_archetype_items_long"]}) | {g["top1_match_long"]} | {g["top1_pct_long"]}% |
    | Top-2 match (long items only) | {g["top2_match_long"]} | {g["top2_pct_long"]}% |

    **NES candidates (n={g["n_nes_candidates"]})**

    | Metric | n |
    |---|---|
    | Got "Not enough signal" label | {g["nes_candidates_got_nes"]} / {g["nes_candidates_total"]} |
    | Below MIN_WORDS ({MIN_WORDS}) | {g["n_nes_candidates_below_min_words"]} |

    Note: 1 of the 4 NES candidates (G035, TOMS, 114 words) contains a mix of T&C
    boilerplate and Caregiver brand copy.  Whether it gets NES or Caregiver depends
    on how much functional text dilutes the archetype signal.  See the gold set README.

    **Label distribution (all {g["n_total"]} gold items)**

    {chr(10).join(f"- {label}: {count}" for label, count in sorted(g["label_distribution"].items()))}

    **Errors:** {g["n_errors"]} items failed with AnalysisFailed (fewer than 2 valid runs).

    ---

    ## Evaluation B — Known-answer synthetic texts (sanity check)

    ### What this measures

    12 short texts (60–90 words each) written by the researcher to be **deliberately
    and unambiguously in one archetype** each.  No brand names.  One text per
    archetype, anchored to the core_motivation and motto from `jungai/archetypes.py`.

    **This is a sanity check, not an accuracy benchmark.**  These texts are easier
    than real brand copy: they are single-archetype, have no brand identity signals
    to confuse the model, and were written specifically to be as unambiguous as
    possible.  High accuracy here is a minimum bar; it does not predict accuracy on
    real-world copy.

    ### Results

    | Metric | n | % |
    |---|---|---|
    | Intended archetype as top-1 | {k["top1_match"]} / {k["n_total"]} | {k["top1_pct"]}% |
    | Intended archetype as top-1 or top-2 | {k["top2_match"]} / {k["n_total"]} | {k["top2_pct"]}% |

    **Errors:** {k["n_errors"]} items failed with AnalysisFailed.

    ---

    ## Interpretation notes

    1. **Weak supervision ceiling:** The board's reference archetypes are brand-level
       hypotheses, not excerpt-level ground truth.  Human expert agreement on these
       excerpts would likely be below 100% — the model is compared against a noisy
       label, not a perfect one.  Top-1 accuracy of 50–70% against board labels may
       reflect label noise as much as model error.

    2. **Short items:** {g["n_archetype_items_below_min_words"]} archetype-labelled
       items and {g["n_nes_candidates_below_min_words"]} NES candidates are below
       MIN_WORDS={MIN_WORDS}.  The pipeline correctly returns "Not enough signal" for
       these; they are not model errors, but data selection issues.  The "long items
       only" row gives a cleaner accuracy signal.

    3. **Functional copy:** Several items in the gold set are promotional, navigational,
       or functional (app-store listings, shipping notices, podcast show-notes).  These
       texts may not express the brand's archetype even if the brand is well-known for
       one.  This is documented as a known limitation of the gold set.

    4. **Sanity check passing rate:** The known-answer eval should achieve ≥ 9/12 on
       top-1 to confirm the pipeline is functioning.  Below 8/12 would suggest a
       prompt or scoring problem worth investigating.

    ---

    *Numbers in this file come only from actual pipeline runs; no estimates or
    projections are included.*
    """)

    (out_dir / "summary.md").write_text(md, encoding="utf-8")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the JungAI accuracy evaluation (gold set + known-answer)."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Use FakeClient instead of the real API (no key required).",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Print per-item progress.",
    )
    parser.add_argument(
        "--date",
        default=datetime.date.today().isoformat(),
        help="Output subdirectory name (default: today's date, YYYY-MM-DD).",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.WARNING,
        format="%(levelname)s  %(name)s  %(message)s",
        stream=sys.stderr,
    )

    out_dir = _OUT_BASE / args.date
    out_dir.mkdir(parents=True, exist_ok=True)

    # --- Load data ---
    print("Loading datasets…", flush=True)
    gold_items = _load_gold()
    known_items = _load_known()
    print(
        f"  {len(gold_items)} gold items  |  {len(known_items)} known-answer items",
        flush=True,
    )

    # --- Build client ---
    if args.dry_run:
        print("Dry-run mode: using FakeClient (no API calls).", flush=True)
        client: ModelClient = _build_fake_client(gold_items, known_items)
        model_id = "fake"
    else:
        print("Building AnthropicClient from ANTHROPIC_API_KEY…", flush=True)
        client = get_client()
        model_id = getattr(client, "_model", "unknown")

    total_calls = (len(gold_items) + len(known_items)) * K
    print(
        f"Running evaluations — {total_calls} API calls total "
        f"({len(gold_items)} gold × {K} + {len(known_items)} known × {K}).",
        flush=True,
    )

    # --- Evaluation A ---
    print("\n=== A: Gold set vs board labels ===", flush=True)
    gold_results = run_gold(client, gold_items, verbose=args.verbose)

    # --- Evaluation B ---
    print("\n=== B: Known-answer sanity check ===", flush=True)
    known_results = run_known(client, known_items, verbose=args.verbose)

    # --- Write per-item results ---
    gold_path = out_dir / "results_gold.jsonl"
    with gold_path.open("w") as fh:
        for r in gold_results:
            fh.write(json.dumps(r) + "\n")
    print(f"\nWrote {gold_path.relative_to(_REPO)}", flush=True)

    known_path = out_dir / "results_known.jsonl"
    with known_path.open("w") as fh:
        for r in known_results:
            fh.write(json.dumps(r) + "\n")
    print(f"Wrote {known_path.relative_to(_REPO)}", flush=True)

    # --- Compute and write summary ---
    summary = _compute_summary(
        gold_results, known_results, model_id, args.date, args.dry_run
    )

    summary_json_path = out_dir / "summary.json"
    summary_json_path.write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print(f"Wrote {summary_json_path.relative_to(_REPO)}", flush=True)

    _write_summary_md(summary, out_dir)
    print(f"Wrote {(out_dir / 'summary.md').relative_to(_REPO)}", flush=True)

    # --- Quick console report ---
    g = summary["gold"]
    k = summary["known"]
    print(
        f"\n--- Quick results ---\n"
        f"[A] Gold top-1 (all 36):  {g['top1_match_all']}/{g['n_archetype_items']}"
        f"  ({g['top1_pct_all']}%)\n"
        f"[A] Gold top-2 (all 36):  {g['top2_match_all']}/{g['n_archetype_items']}"
        f"  ({g['top2_pct_all']}%)\n"
        f"[A] Gold top-1 (long, n={g['n_archetype_items_long']}): "
        f"{g['top1_match_long']}/{g['n_archetype_items_long']}"
        f"  ({g['top1_pct_long']}%)\n"
        f"[A] NES candidates got NES: {g['nes_candidates_got_nes']}/{g['nes_candidates_total']}\n"
        f"[A] Label dist: {g['label_distribution']}\n"
        f"[B] Known top-1: {k['top1_match']}/{k['n_total']}  ({k['top1_pct']}%)\n"
        f"[B] Known top-2: {k['top2_match']}/{k['n_total']}  ({k['top2_pct']}%)\n"
        f"\nFull results in {out_dir.relative_to(_REPO)}",
        flush=True,
    )


if __name__ == "__main__":
    main()
