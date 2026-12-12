"""
Tests for the noise study runner (run_noise.py) and analyzer (analyze_noise.py).

run_noise tests
---------------
- dry-run produces 12 × 9 = 108 readings
- each record has the right fields and score schema
- a failed reading (ModelError from FakeClient) is skipped, run continues

analyze_noise tests
-------------------
Uses 1 synthetic brand with 4 readings so the expected values can be
computed by hand and checked exactly.

Brand "TestBrand":
  r0: Hero=80, Ruler=50, rest=5  → lead gap = 30
  r1: Hero=70, Ruler=60, rest=5  → lead gap = 10
  r2: Hero=85, Ruler=45, rest=5  → lead gap = 40
  r3: Hero=75, Ruler=65, rest=5  → lead gap = 10

Reference (aggregate_median of all 4):
  Hero  = round(statistics.median([70, 75, 80, 85])) = round(77.5) = 78
  Ruler = round(statistics.median([45, 50, 60, 65])) = round(55.0) = 55
  rest  = 5
  ref_gap = 78 - 55 = 23

k=1 deviations (|reading_gap - ref_gap|):
  r0: |30 - 23| = 7
  r1: |10 - 23| = 13
  r2: |40 - 23| = 17
  r3: |10 - 23| = 13
  sorted: [7, 13, 13, 17]
  P90 = s[ceil(0.9*4)-1] = s[3] = 17

k=3 triples, C(4,3) = 4:
  (0,1,2): Hero=80, Ruler=50 → gap=30, dev= 7
  (0,1,3): Hero=75, Ruler=60 → gap=15, dev= 8
  (0,2,3): Hero=80, Ruler=50 → gap=30, dev= 7
  (1,2,3): Hero=75, Ruler=60 → gap=15, dev= 8
  sorted: [7, 7, 8, 8]
  P90 = s[3] = 8

M_SINGLE = ceil(8) = 8
"""

import json
import math
import pathlib

import pytest

from jungai.client import FakeClient, ModelError
from jungai.schema import Archetype

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _all_scores(**overrides: int) -> dict[str, int]:
    """All 12 archetypes at 5, then apply overrides."""
    base = {a.value: 5 for a in Archetype}
    base.update(overrides)
    return base


def _scores_response(scores: dict[str, int]) -> str:
    """Minimal valid ModelScoreResponse JSON for the given scores dict."""
    dominant = max(scores, key=lambda k: scores[k])
    return json.dumps(
        {
            "evidence": [
                {
                    "phrase": "dry run phrase",
                    "archetype": dominant,
                    "marker": "test marker",
                    "strength": 2,
                }
            ],
            "scores": scores,
        }
    )


# ---------------------------------------------------------------------------
# run_noise tests
# ---------------------------------------------------------------------------


class TestRunNoise:
    def test_dry_run_creates_readings_file(self, tmp_path: pathlib.Path) -> None:
        from evals.noise.run_noise import run

        result_path = run(dry_run=True, out_dir=tmp_path)
        assert result_path.exists()
        assert result_path.name == "readings.jsonl"

    def test_dry_run_produces_correct_record_count(
        self, tmp_path: pathlib.Path
    ) -> None:
        from evals.noise.run_noise import run, READINGS_PER_TEXT

        run(dry_run=True, out_dir=tmp_path)
        lines = [
            l
            for l in (tmp_path / "readings.jsonl").read_text().splitlines()
            if l.strip()
        ]
        assert len(lines) == 12 * READINGS_PER_TEXT

    def test_dry_run_record_schema(self, tmp_path: pathlib.Path) -> None:
        from evals.noise.run_noise import run

        run(dry_run=True, out_dir=tmp_path)
        lines = [
            l
            for l in (tmp_path / "readings.jsonl").read_text().splitlines()
            if l.strip()
        ]
        for line in lines:
            rec = json.loads(line)
            assert "brand" in rec
            assert "record_id" in rec
            assert "reading_idx" in rec
            assert "scores" in rec
            assert "verified_evidence_count" in rec
            assert len(rec["scores"]) == 12
            assert all(isinstance(v, int) for v in rec["scores"].values())
            assert all(0 <= v <= 100 for v in rec["scores"].values())

    def test_failed_reading_is_skipped(self, tmp_path: pathlib.Path) -> None:
        """ModelError on the first call → that record omitted; run completes."""
        from evals.noise.run_noise import run, READINGS_PER_TEXT, _make_fake_response

        total = 12 * READINGS_PER_TEXT
        responses: list = [ModelError("simulated failure")] + [
            _make_fake_response(i) for i in range(total - 1)
        ]
        client = FakeClient(responses)
        run(out_dir=tmp_path, client=client)

        lines = [
            l
            for l in (tmp_path / "readings.jsonl").read_text().splitlines()
            if l.strip()
        ]
        assert len(lines) == total - 1


# ---------------------------------------------------------------------------
# analyze_noise tests
# ---------------------------------------------------------------------------


def _write_readings(path: pathlib.Path, records: list[dict]) -> None:
    with path.open("w") as fh:
        for rec in records:
            fh.write(json.dumps(rec) + "\n")


@pytest.fixture
def synthetic_readings_path(tmp_path: pathlib.Path) -> pathlib.Path:
    """
    4 readings for "TestBrand" as described in the module docstring.
    Hero and Ruler are varying; all other archetypes stay at 5.
    """
    readings = [
        {
            "brand": "TestBrand",
            "record_id": "tb-1",
            "reading_idx": 0,
            "scores": _all_scores(Hero=80, Ruler=50),
            "verified_evidence_count": 1,
        },
        {
            "brand": "TestBrand",
            "record_id": "tb-1",
            "reading_idx": 1,
            "scores": _all_scores(Hero=70, Ruler=60),
            "verified_evidence_count": 1,
        },
        {
            "brand": "TestBrand",
            "record_id": "tb-1",
            "reading_idx": 2,
            "scores": _all_scores(Hero=85, Ruler=45),
            "verified_evidence_count": 1,
        },
        {
            "brand": "TestBrand",
            "record_id": "tb-1",
            "reading_idx": 3,
            "scores": _all_scores(Hero=75, Ruler=65),
            "verified_evidence_count": 1,
        },
    ]
    p = tmp_path / "readings.jsonl"
    _write_readings(p, readings)
    return p


class TestAnalyzeNoise:
    def test_k1_p90_deviation(
        self, synthetic_readings_path: pathlib.Path
    ) -> None:
        from evals.noise.analyze_noise import load_readings, compute_metrics, _p90

        raw = compute_metrics(load_readings(synthetic_readings_path))
        assert _p90(raw["k1_devs"]) == 17.0

    def test_k3_p90_deviation(
        self, synthetic_readings_path: pathlib.Path
    ) -> None:
        from evals.noise.analyze_noise import load_readings, compute_metrics, _p90

        raw = compute_metrics(load_readings(synthetic_readings_path))
        assert _p90(raw["k3_devs"]) == 8.0

    def test_m_single_recommendation(
        self, synthetic_readings_path: pathlib.Path
    ) -> None:
        from evals.noise.analyze_noise import (
            load_readings,
            compute_metrics,
            build_summary,
        )

        raw = compute_metrics(load_readings(synthetic_readings_path))
        summary = build_summary(raw)
        assert summary["recommendation"]["M_SINGLE"] == math.ceil(8.0)

    def test_stability_all_hero(
        self, synthetic_readings_path: pathlib.Path
    ) -> None:
        from evals.noise.analyze_noise import (
            load_readings,
            compute_metrics,
            build_summary,
        )

        raw = compute_metrics(load_readings(synthetic_readings_path))
        summary = build_summary(raw)
        assert summary["k1"]["stability_pct"] == 100.0
        assert summary["k3"]["stability_pct"] == 100.0

    def test_total_counts(self, synthetic_readings_path: pathlib.Path) -> None:
        from evals.noise.analyze_noise import (
            load_readings,
            compute_metrics,
            build_summary,
        )

        raw = compute_metrics(load_readings(synthetic_readings_path))
        summary = build_summary(raw)
        assert summary["total_brands"] == 1
        assert summary["total_readings"] == 4   # 4 individual readings
        assert summary["total_triples"] == 4    # C(4,3) = 4

    def test_summary_files_written(
        self, synthetic_readings_path: pathlib.Path, tmp_path: pathlib.Path
    ) -> None:
        from evals.noise.analyze_noise import (
            load_readings,
            compute_metrics,
            build_summary,
            build_markdown,
        )

        raw = compute_metrics(load_readings(synthetic_readings_path))
        summary = build_summary(raw)

        json_path = tmp_path / "summary.json"
        md_path = tmp_path / "summary.md"
        json_path.write_text(json.dumps(summary, indent=2))
        md_path.write_text(build_markdown(summary))

        loaded = json.loads(json_path.read_text())
        assert loaded["schema_version"] == "noise_v1"
        assert loaded["recommendation"]["M_SINGLE"] == 8

        md_text = md_path.read_text()
        assert "M_SINGLE = 8" in md_text
        assert "k=3" in md_text
        assert "TestBrand" in md_text
