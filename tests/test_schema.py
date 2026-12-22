"""
Schema boundary tests for jungai/schema.py.

Tests live at the Pydantic validation layer: they verify that
ModelScoreResponse accepts valid input and rejects invalid input, that
the validators enforce the two scoring contracts (all 12 archetypes present,
each score 0–100), and that AnalysisResult enforces honest NOT_ENOUGH_SIGNAL
results plus run/evidence count constraints.

No API key is needed; no model is called.
"""

import pytest
from pydantic import ValidationError

from jungai.archetypes import ARCHETYPES
from jungai.schema import (
    Archetype,
    ArchetypeResult,
    AnalysisResult,
    ConfidenceBand,
    EvidenceSpan,
    ModelScoreResponse,
    VoiceLabel,
)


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


# ---------------------------------------------------------------------------
# Archetype enum — order matches archetypes module
# ---------------------------------------------------------------------------


class TestArchetypeEnumOrder:
    """
    The Archetype enum and archetypes.ARCHETYPES must declare the same 12
    names in the same order.

    Why: pipeline.py shuffles a copy of ARCHETYPES for prompt injection, and
    the UI addresses archetypes by their index in that list.  If the enum
    drifted from the list, dict[Archetype, int] scores would silently map
    to the wrong archetype definition — the worst kind of data-integrity bug.
    This test makes that drift a CI failure instead.
    """

    def test_enum_values_match_archetype_names_in_order(self) -> None:
        """[a.value for a in Archetype] must equal [a.name for a in ARCHETYPES]."""
        enum_names = [a.value for a in Archetype]
        data_names = [a.name for a in ARCHETYPES]
        assert enum_names == data_names, (
            "Archetype enum and archetypes.ARCHETYPES are out of sync.\n"
            f"  Enum:  {enum_names}\n"
            f"  Data:  {data_names}"
        )

    def test_exactly_twelve_archetypes(self) -> None:
        """Both sources expose exactly 12 archetypes."""
        assert len(list(Archetype)) == 12
        assert len(ARCHETYPES) == 12


# ---------------------------------------------------------------------------
# AnalysisResult — honest NOT_ENOUGH_SIGNAL, run floor, evidence floor
# ---------------------------------------------------------------------------


def _archetype_result(archetype: Archetype = Archetype.HERO) -> ArchetypeResult:
    """Return a minimal valid ArchetypeResult for use in AnalysisResult tests."""
    return ArchetypeResult(
        archetype=archetype,
        score=70,
        evidence=[],
        rationale="Test rationale.",
    )


_UNSET = object()  # sentinel so callers can pass explicit None without it being overridden


def _base_analysis_result_kwargs(
    label: VoiceLabel = VoiceLabel.SINGLE,
    runs: int = 3,
    dropped_evidence: int = 0,
    primary: ArchetypeResult | None | object = _UNSET,
    secondary: ArchetypeResult | None | object = _UNSET,
) -> dict:
    """
    Return keyword args for a minimal valid AnalysisResult.

    Callers override specific fields to probe boundaries.  When primary or
    secondary is left as _UNSET, the helper fills in sensible defaults: None
    for NOT_ENOUGH_SIGNAL labels, populated objects for all others.

    Why the sentinel: if the helper used None as the default, a test that
    explicitly passes primary=None to trigger a validation error would have
    its None silently replaced — the test would never raise and would give a
    false pass.  The sentinel lets the helper distinguish "caller didn't
    supply this" from "caller deliberately passed None".
    """
    if primary is _UNSET:
        primary = None if label == VoiceLabel.NOT_ENOUGH_SIGNAL else _archetype_result(Archetype.HERO)
    if secondary is _UNSET:
        secondary = None if label == VoiceLabel.NOT_ENOUGH_SIGNAL else _archetype_result(Archetype.SAGE)

    return dict(
        prompt_version="score_v1",
        model_id="claude-test",
        runs=runs,
        scores={a: 50 for a in Archetype},
        primary=primary,
        secondary=secondary,
        label=label,
        label_reason="Test label reason.",
        confidence=ConfidenceBand.HIGH,
        confidence_reason="Test confidence reason.",
        dropped_evidence=dropped_evidence,
    )


class TestAnalysisResultNotEnoughSignal:
    """
    AnalysisResult.primary and .secondary must be None when label is
    NOT_ENOUGH_SIGNAL, and must be set for all other labels.

    Why: a result that names a primary archetype but simultaneously says
    "not enough signal" contradicts itself and overclaims to the user
    (see AnalysisResult.primary_secondary_match_label docstring).
    """

    def test_not_enough_signal_with_none_primary_secondary_accepted(self) -> None:
        """The clean NES case: label is NES, both fields are None."""
        result = AnalysisResult(**_base_analysis_result_kwargs(
            label=VoiceLabel.NOT_ENOUGH_SIGNAL,
            primary=None,
            secondary=None,
        ))
        assert result.primary is None
        assert result.secondary is None

    def test_not_enough_signal_with_primary_set_raises(self) -> None:
        """NES + primary set → overclaim → validation error."""
        with pytest.raises(ValidationError, match="NOT_ENOUGH_SIGNAL"):
            AnalysisResult(**_base_analysis_result_kwargs(
                label=VoiceLabel.NOT_ENOUGH_SIGNAL,
                primary=_archetype_result(),
                secondary=None,
            ))

    def test_not_enough_signal_with_secondary_set_raises(self) -> None:
        """NES + secondary set → overclaim → validation error."""
        with pytest.raises(ValidationError, match="NOT_ENOUGH_SIGNAL"):
            AnalysisResult(**_base_analysis_result_kwargs(
                label=VoiceLabel.NOT_ENOUGH_SIGNAL,
                primary=None,
                secondary=_archetype_result(),
            ))

    def test_not_enough_signal_with_both_set_raises(self) -> None:
        """NES + both set → validation error."""
        with pytest.raises(ValidationError, match="NOT_ENOUGH_SIGNAL"):
            AnalysisResult(**_base_analysis_result_kwargs(
                label=VoiceLabel.NOT_ENOUGH_SIGNAL,
                primary=_archetype_result(),
                secondary=_archetype_result(Archetype.SAGE),
            ))

    def test_single_label_requires_primary_and_secondary(self) -> None:
        """SINGLE without primary → validation error."""
        with pytest.raises(ValidationError):
            AnalysisResult(**_base_analysis_result_kwargs(
                label=VoiceLabel.SINGLE,
                primary=None,
                secondary=None,
            ))

    def test_mixed_label_requires_primary_and_secondary(self) -> None:
        """MIXED without secondary → validation error."""
        with pytest.raises(ValidationError):
            AnalysisResult(**_base_analysis_result_kwargs(
                label=VoiceLabel.MIXED,
                primary=_archetype_result(),
                secondary=None,
            ))

    def test_confused_label_requires_primary_and_secondary(self) -> None:
        """CONFUSED without primary → validation error."""
        with pytest.raises(ValidationError):
            AnalysisResult(**_base_analysis_result_kwargs(
                label=VoiceLabel.CONFUSED,
                primary=None,
                secondary=_archetype_result(),
            ))


class TestConfusedResultLayout:
    """Confused label shows top two archetypes (PRD: 'show top two with confidence').

    The schema guarantees primary and secondary for Confused, matching the
    Mixed layout.  A third archetype is available from result.scores for the
    'A third voice … also competes.' caption.
    """

    def test_confused_has_primary_and_secondary(self) -> None:
        """Confused AnalysisResult must carry primary and secondary (not None)."""
        result = AnalysisResult(**_base_analysis_result_kwargs(
            label=VoiceLabel.CONFUSED,
            primary=_archetype_result(Archetype.HERO),
            secondary=_archetype_result(Archetype.SAGE),
        ))
        assert result.primary is not None
        assert result.secondary is not None

    def test_confused_top_two_are_primary_and_secondary(self) -> None:
        """Primary/secondary are the two archetypes displayed in the A/B columns."""
        result = AnalysisResult(**_base_analysis_result_kwargs(
            label=VoiceLabel.CONFUSED,
            primary=_archetype_result(Archetype.HERO),
            secondary=_archetype_result(Archetype.SAGE),
        ))
        assert result.primary.archetype == Archetype.HERO
        assert result.secondary.archetype == Archetype.SAGE

    def test_third_arch_derivable_from_scores(self) -> None:
        """The third-place archetype can be derived from result.scores."""
        # Give MAGICIAN the third-highest score, HERO first, SAGE second.
        scores = {a: 10 for a in Archetype}
        scores[Archetype.HERO]     = 70
        scores[Archetype.SAGE]     = 60
        scores[Archetype.MAGICIAN] = 50
        kwargs = _base_analysis_result_kwargs(
            label=VoiceLabel.CONFUSED,
            primary=_archetype_result(Archetype.HERO),
            secondary=_archetype_result(Archetype.SAGE),
        )
        kwargs["scores"] = scores
        result = AnalysisResult(**kwargs)
        sorted_archs = sorted(result.scores, key=lambda a: result.scores[a], reverse=True)
        third = next(
            a for a in sorted_archs
            if a not in (result.primary.archetype, result.secondary.archetype)
        )
        assert third == Archetype.MAGICIAN

    def test_confused_confidence_is_set(self) -> None:
        """Confidence band is present on Confused results (shown like Mixed)."""
        result = AnalysisResult(**_base_analysis_result_kwargs(
            label=VoiceLabel.CONFUSED,
        ))
        assert result.confidence is not None
        assert result.confidence_reason != ""


class TestAnalysisResultRunsField:
    """AnalysisResult.runs must be ≥ 2 (pipeline stops below that)."""

    def test_runs_two_accepted(self) -> None:
        """Boundary value — 2 is the minimum and must be accepted."""
        result = AnalysisResult(**_base_analysis_result_kwargs(runs=2))
        assert result.runs == 2

    def test_runs_one_raises(self) -> None:
        """One below the minimum — must be rejected."""
        with pytest.raises(ValidationError):
            AnalysisResult(**_base_analysis_result_kwargs(runs=1))

    def test_runs_zero_raises(self) -> None:
        """Zero is clearly invalid — ensure ge=2 covers it."""
        with pytest.raises(ValidationError):
            AnalysisResult(**_base_analysis_result_kwargs(runs=0))

    def test_runs_three_accepted(self) -> None:
        """Normal case — k=3 is the design default."""
        result = AnalysisResult(**_base_analysis_result_kwargs(runs=3))
        assert result.runs == 3


class TestAnalysisResultDroppedEvidenceField:
    """AnalysisResult.dropped_evidence must be ≥ 0."""

    def test_dropped_zero_accepted(self) -> None:
        """Boundary value — zero dropped spans is the best case."""
        result = AnalysisResult(**_base_analysis_result_kwargs(dropped_evidence=0))
        assert result.dropped_evidence == 0

    def test_dropped_positive_accepted(self) -> None:
        """Any positive count is valid."""
        result = AnalysisResult(**_base_analysis_result_kwargs(dropped_evidence=5))
        assert result.dropped_evidence == 5

    def test_dropped_negative_raises(self) -> None:
        """A negative count is physically impossible — must be rejected."""
        with pytest.raises(ValidationError):
            AnalysisResult(**_base_analysis_result_kwargs(dropped_evidence=-1))
