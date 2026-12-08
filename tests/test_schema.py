"""
Schema boundary tests for jungai/schema.py.

Tests live at the Pydantic validation layer: they verify that
ModelScoreResponse accepts valid input and rejects invalid input, and that
the validators enforce the two scoring contracts (all 12 archetypes present,
each score 0–100).

No API key is needed; no model is called.
"""

import pytest
from pydantic import ValidationError

from jungai.schema import Archetype, ConfidenceBand, EvidenceSpan, ModelScoreResponse


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def all_twelve_scores(override: dict[Archetype, int] | None = None) -> dict[Archetype, int]:
    """
    Return a valid scores dict with every archetype set to 50.

    Pass override to change specific values, e.g.:
        all_twelve_scores({Archetype.HERO: 95, Archetype.SAGE: 20})
    """
    base = {a: 50 for a in Archetype}
    if override:
        base.update(override)
    return base


def minimal_span(archetype: Archetype = Archetype.HERO) -> EvidenceSpan:
    """Return the smallest valid EvidenceSpan."""
    return EvidenceSpan(
        phrase="rise to the challenge",
        archetype=archetype,
        marker="challenge framing",
        strength=2,
    )


# ---------------------------------------------------------------------------
# ModelScoreResponse — valid cases
# ---------------------------------------------------------------------------


class TestModelScoreResponseValid:
    """ModelScoreResponse should accept well-formed model output."""

    def test_all_zero_scores_accepted(self) -> None:
        """Scores of exactly 0 are valid — the model may assign no signal."""
        resp = ModelScoreResponse(
            evidence=[],
            scores=all_twelve_scores({a: 0 for a in Archetype}),
        )
        assert resp.scores[Archetype.HERO] == 0

    def test_all_hundred_scores_accepted(self) -> None:
        """Scores of exactly 100 are valid — both endpoints are inclusive."""
        resp = ModelScoreResponse(
            evidence=[],
            scores=all_twelve_scores({a: 100 for a in Archetype}),
        )
        assert resp.scores[Archetype.SAGE] == 100

    def test_with_evidence_spans(self) -> None:
        """Evidence spans are stored alongside scores."""
        span = minimal_span(Archetype.HERO)
        resp = ModelScoreResponse(
            evidence=[span],
            scores=all_twelve_scores({Archetype.HERO: 80}),
        )
        assert len(resp.evidence) == 1
        assert resp.evidence[0].phrase == "rise to the challenge"

    def test_all_twelve_archetypes_in_enum(self) -> None:
        """Confirm the enum has exactly 12 members."""
        assert len(list(Archetype)) == 12


# ---------------------------------------------------------------------------
# ModelScoreResponse — missing archetype
# ---------------------------------------------------------------------------


class TestModelScoreResponseMissingArchetypes:
    """
    A scores dict with fewer than 12 keys must be rejected.

    Why: a missing key means the model decided to skip an archetype rather
    than score it zero — that would silently skew the median and break
    confidence logic (see ModelScoreResponse docstring).
    """

    def test_missing_one_archetype_raises(self) -> None:
        """Remove one key — validation must fail."""
        scores = all_twelve_scores()
        del scores[Archetype.REBEL]
        with pytest.raises(ValidationError, match="missing"):
            ModelScoreResponse(evidence=[], scores=scores)

    def test_missing_all_archetypes_raises(self) -> None:
        """Empty dict is the worst case — must fail clearly."""
        with pytest.raises(ValidationError):
            ModelScoreResponse(evidence=[], scores={})

    def test_missing_first_archetype_raises(self) -> None:
        """Missing the first enum member (Innocent) is caught."""
        scores = all_twelve_scores()
        del scores[Archetype.INNOCENT]
        with pytest.raises(ValidationError, match="Innocent"):
            ModelScoreResponse(evidence=[], scores=scores)

    def test_missing_last_archetype_raises(self) -> None:
        """Missing the last enum member (Ruler) is caught."""
        scores = all_twelve_scores()
        del scores[Archetype.RULER]
        with pytest.raises(ValidationError, match="Ruler"):
            ModelScoreResponse(evidence=[], scores=scores)


# ---------------------------------------------------------------------------
# ModelScoreResponse — out-of-range scores
# ---------------------------------------------------------------------------


class TestModelScoreResponseOutOfRange:
    """
    Scores outside 0–100 must be rejected.

    Why: out-of-range values indicate the model misread the schema; better
    to retry than propagate a number that produces a wrong label.
    """

    def test_score_of_101_raises(self) -> None:
        """Just above the upper bound."""
        with pytest.raises(ValidationError, match="out of 0"):
            ModelScoreResponse(
                evidence=[],
                scores=all_twelve_scores({Archetype.HERO: 101}),
            )

    def test_score_of_minus_1_raises(self) -> None:
        """Just below the lower bound."""
        with pytest.raises(ValidationError):
            ModelScoreResponse(
                evidence=[],
                scores=all_twelve_scores({Archetype.SAGE: -1}),
            )

    def test_score_of_exactly_0_accepted(self) -> None:
        """Boundary value — 0 is inclusive."""
        resp = ModelScoreResponse(
            evidence=[],
            scores=all_twelve_scores({Archetype.LOVER: 0}),
        )
        assert resp.scores[Archetype.LOVER] == 0

    def test_score_of_exactly_100_accepted(self) -> None:
        """Boundary value — 100 is inclusive."""
        resp = ModelScoreResponse(
            evidence=[],
            scores=all_twelve_scores({Archetype.CREATOR: 100}),
        )
        assert resp.scores[Archetype.CREATOR] == 100

    def test_multiple_bad_scores_reported_together(self) -> None:
        """All out-of-range values should be reported in one error."""
        with pytest.raises(ValidationError):
            ModelScoreResponse(
                evidence=[],
                scores=all_twelve_scores({Archetype.HERO: 110, Archetype.SAGE: -5}),
            )


# ---------------------------------------------------------------------------
# EvidenceSpan — field constraints
# ---------------------------------------------------------------------------


class TestEvidenceSpanFields:
    """EvidenceSpan enforces field-level constraints."""

    def test_strength_1_accepted(self) -> None:
        """Lower bound of strength."""
        span = EvidenceSpan(phrase="x", archetype=Archetype.HERO, marker="m", strength=1)
        assert span.strength == 1

    def test_strength_3_accepted(self) -> None:
        """Upper bound of strength."""
        span = EvidenceSpan(phrase="x", archetype=Archetype.HERO, marker="m", strength=3)
        assert span.strength == 3

    def test_strength_0_raises(self) -> None:
        """Below lower bound."""
        with pytest.raises(ValidationError):
            EvidenceSpan(phrase="x", archetype=Archetype.HERO, marker="m", strength=0)

    def test_strength_4_raises(self) -> None:
        """Above upper bound."""
        with pytest.raises(ValidationError):
            EvidenceSpan(phrase="x", archetype=Archetype.HERO, marker="m", strength=4)

    def test_phrase_max_length_200_accepted(self) -> None:
        """Phrase exactly at the max_length boundary."""
        phrase = "a" * 200
        span = EvidenceSpan(phrase=phrase, archetype=Archetype.SAGE, marker="m", strength=1)
        assert len(span.phrase) == 200

    def test_phrase_201_chars_raises(self) -> None:
        """One over the max_length boundary."""
        with pytest.raises(ValidationError):
            EvidenceSpan(phrase="a" * 201, archetype=Archetype.SAGE, marker="m", strength=1)
