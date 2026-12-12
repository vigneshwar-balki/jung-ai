#!/usr/bin/env python3
"""
Noise study runner — evals/noise/run_noise.py

Makes N=9 independent single-scoring reads of each of the 12 consistency
texts and writes every reading's raw scores + verified-evidence count to
evals/noise/<YYYY-MM-DD>/readings.jsonl.

Each reading uses its own fresh archetype shuffle (via a fresh random.Random)
to cancel position bias, matching the production pipeline's approach.
No two readings share state.

Usage
-----
# dry-run (no API key required):
python -m evals.noise.run_noise --dry-run

# real run (ANTHROPIC_API_KEY must be set):
python -m evals.noise.run_noise
"""

import argparse
import datetime
import json
import logging
import pathlib
import random
import sys

from jungai.client import FakeClient, ModelClient, get_client
from jungai.pipeline import _render_scoring_prompt, _score_one
from jungai.schema import AnalysisRequest, Archetype
from jungai.scoring import verify_evidence

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

READINGS_PER_TEXT = 9  # design doc §13.2

# Source files — resolved absolute so the script works regardless of CWD.
_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
_ANALYSIS_JSON = (
    _REPO_ROOT / "assignments/04-scale-and-intelligence/runs/analysis.json"
)
_REQUESTS_JSONL = (
    _REPO_ROOT / "assignments/04-scale-and-intelligence/inputs/requests.jsonl"
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------


def _load_brand_names(analysis_path: pathlib.Path) -> list[str]:
    """Return the 12 brand names from analysis.json consistency.per_text, in order."""
    data = json.loads(analysis_path.read_text())
    return [entry["brand"] for entry in data["consistency"]["per_text"]]


def _load_copy_texts(
    requests_path: pathlib.Path, brands: list[str]
) -> dict[str, dict]:
    """
    Load copy text and metadata for each brand from requests.jsonl.

    Matches by exact brand name, keeping the entry with the lowest repeat
    value (repeat == 0 is the canonical first occurrence).

    Returns brand -> {copy_text, whose_brand, copy_type, record_id, repeat}.
    Raises ValueError if any brand is not found.
    """
    by_brand: dict[str, dict] = {}
    with requests_path.open() as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            brand = record["brand"]
            if brand not in brands:
                continue
            repeat = record.get("repeat", 0)
            if brand not in by_brand or repeat < by_brand[brand]["repeat"]:
                by_brand[brand] = {
                    "copy_text": record["body"]["copy"],
                    "whose_brand": record["body"]["whose_brand"],
                    "copy_type": record["body"]["copy_type"],
                    "record_id": record["record_id"],
                    "repeat": repeat,
                }

    missing = set(brands) - set(by_brand)
    if missing:
        raise ValueError(
            f"Could not find copy text for brands: {sorted(missing)}"
        )
    return by_brand


# ---------------------------------------------------------------------------
# Fake responses for dry-run
# ---------------------------------------------------------------------------


def _make_fake_response(seed: int) -> str:
    """
    Return a valid ModelScoreResponse JSON string with pseudo-random scores.

    Uses a seeded RNG so results are reproducible; different seeds produce
    different score distributions so the analysis sees realistic variation.

    The evidence phrase ("dry run phrase") will not be found verbatim in real
    copy text, so verified_evidence_count will be 0 — expected in dry-run mode.
    """
    rng = random.Random(seed)
    archetypes = [a.value for a in Archetype]
    dominant_idx = rng.randint(0, 11)
    dominant_score = rng.randint(55, 85)
    second_score = max(0, dominant_score - rng.randint(5, 30))

    scores: dict[str, int] = {}
    for i, arch in enumerate(archetypes):
        if i == dominant_idx:
            scores[arch] = dominant_score
        elif i == (dominant_idx + 1) % 12:
            scores[arch] = second_score
        else:
            scores[arch] = rng.randint(10, 45)

    evidence = [
        {
            "phrase": "dry run phrase",
            "archetype": archetypes[dominant_idx],
            "marker": "test marker",
            "strength": 2,
        }
    ]
    return json.dumps({"evidence": evidence, "scores": scores})


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------


def run(
    *,
    dry_run: bool = False,
    out_dir: pathlib.Path | None = None,
    client: ModelClient | None = None,
) -> pathlib.Path:
    """
    Execute the noise study: len(brands) × READINGS_PER_TEXT readings.

    Args:
        dry_run: Use a pre-seeded FakeClient instead of the Anthropic API.
                 Ignored when client is provided.
        out_dir: Override output directory (default: evals/noise/<YYYY-MM-DD>/).
        client:  Inject a client directly — overrides dry_run; for tests only.
                 Pass a FakeClient to control responses precisely.

    Returns:
        Path to the readings.jsonl file written.
    """
    if out_dir is None:
        date_str = datetime.date.today().isoformat()
        out_dir = pathlib.Path("evals") / "noise" / date_str
    out_dir.mkdir(parents=True, exist_ok=True)
    output_path = out_dir / "readings.jsonl"

    brands = _load_brand_names(_ANALYSIS_JSON)
    copy_by_brand = _load_copy_texts(_REQUESTS_JSONL, brands)

    if client is None:
        if dry_run:
            total_calls = len(brands) * READINGS_PER_TEXT
            client = FakeClient(
                [_make_fake_response(seed=i) for i in range(total_calls)]
            )
        else:
            client = get_client("anthropic")

    written = 0
    failed = 0
    with output_path.open("w") as fh:
        for brand in brands:
            meta = copy_by_brand[brand]
            request = AnalysisRequest(
                copy_text=meta["copy_text"],
                whose_brand=meta["whose_brand"],
                copy_type=meta["copy_type"],
            )
            for reading_idx in range(READINGS_PER_TEXT):
                rng = random.Random()  # fresh unseeded instance per reading
                prompt = _render_scoring_prompt(request, rng)
                run_id = brands.index(brand) * READINGS_PER_TEXT + reading_idx
                resp = _score_one(client, prompt, run_id)

                if resp is None:
                    logger.warning(
                        "brand=%r reading=%d: scoring failed, skipping",
                        brand,
                        reading_idx,
                    )
                    failed += 1
                    continue

                verified, _ = verify_evidence(request.copy_text, resp.evidence)
                record = {
                    "brand": brand,
                    "record_id": meta["record_id"],
                    "reading_idx": reading_idx,
                    "scores": {a.value: v for a, v in resp.scores.items()},
                    "verified_evidence_count": len(verified),
                }
                fh.write(json.dumps(record) + "\n")
                written += 1

    print(
        f"Wrote {written} readings to {output_path}"
        + (f" ({failed} failed)" if failed else ""),
        file=sys.stderr,
    )
    return output_path


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Use FakeClient instead of the Anthropic API (no key required).",
    )
    p.add_argument(
        "--out-dir",
        type=pathlib.Path,
        default=None,
        help="Override output directory (default: evals/noise/<YYYY-MM-DD>/).",
    )
    return p.parse_args()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = _parse_args()
    run(dry_run=args.dry_run, out_dir=args.out_dir)
