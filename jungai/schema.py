"""
Pydantic data contracts for every boundary in the JungAI v2 pipeline.

Design doc §6.  Field names follow the worked example's handoff schema where
possible so existing eval data stays comparable across versions.

Rule of thumb for readers: if data crosses a module boundary (UI → engine,
engine → model, model → scoring), it passes through one of these models.
That means a malformed model response can never reach the UI — the schema
rejects it at the edge (design doc §5.3, "The UI never sees raw model text").
"""

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from jungai.archetypes import ARCHETYPE_NAMES


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class Archetype(str, Enum):
    """
    The 12 Jungian archetypes as a string enum.

    Inherits from str so values compare equal to plain strings — handy for
    JSON serialisation and dict keys.  The declaration order mirrors
    archetypes.ARCHETYPES exactly (design doc §6: "Fixed order, matching the
    Figma reference list and the strategy board").
    """

    INNOCENT = "Innocent"
    EVERYMAN = "Everyman"
    HERO = "Hero"
    REBEL = "Rebel"
    EXPLORER = "Explorer"
    SAGE = "Sage"
    MAGICIAN = "Magician"
    LOVER = "Lover"
    JESTER = "Jester"
    CAREGIVER = "Caregiver"
    CREATOR = "Creator"
    RULER = "Ruler"


class ConfidenceBand(str, Enum):
    """Explainable confidence tier — a band, not a percentage.

    A percentage would imply a calibrated probability we don't yet have data
    to support (design doc §8.4).  The band + a code-generated reason sentence
    give users enough to act on without overclaiming.
    """

    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class VoiceLabel(str, Enum):
    """
    Voice clarity label for a scored passage.

    Four states, evaluated in the order defined in scoring.py (design doc §8.3).
    "Not enough signal" is proposed pending Prof. Harris sign-off (open decision
    #3); it is included here so the schema is ready when the decision lands.
    """

    SINGLE = "Single"
    MIXED = "Mixed"
    CONFUSED = "Confused"
    NOT_ENOUGH_SIGNAL = "Not enough signal"


# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------


class AnalysisRequest(BaseModel):
    """What the UI hands to pipeline.analyze().

    Hard limits are enforced here (and mirrored in the UI counter) so the
    pipeline never receives input that can't be scored — design doc §10.
    """

    copy_text: str = Field(
        min_length=1,
        max_length=5000,
        description="Raw brand copy to score.  Brand name should be masked as [brand] by the UI.",
    )
    whose_brand: Literal["personal", "organization"] = Field(
        description="Determines wording in rationale ('this writing' vs 'this brand's writing').",
    )
    copy_type: str = Field(
        description="Track-specific label (e.g. 'LinkedIn About', 'homepage hero').  "
                    "Injected into the prompt for context.",
    )
    intended_archetype: Archetype | None = Field(
        default=None,
        description="Archetype the user believes their copy expresses.  "
                    "None when the user skips the dropdown.",
    )


# ---------------------------------------------------------------------------
# Model output
# ---------------------------------------------------------------------------


class EvidenceSpan(BaseModel):
    """
    One quoted signal phrase from the input, attributed to an archetype.

    The phrase must be a verbatim substring of copy_text — verified by
    scoring.verify_evidence() after the model returns, not here.  Pydantic
    can't check that without the original text, so we validate it at the
    boundary where the text is available.
    """

    phrase: str = Field(
        max_length=200,
        description="Verbatim substring of the scored copy, ≤15 words per prompt instruction.",
    )
    archetype: Archetype
    marker: str = Field(
        description="Short label for the signal type, e.g. 'challenge framing', 'nurturing tone'.",
    )
    strength: int = Field(
        ge=1,
        le=3,
        description="Signal strength: 1 = weak, 2 = moderate, 3 = strong.",
    )


class ModelScoreResponse(BaseModel):
    """
    What one model call must return.  Anything that doesn't parse is invalid
    and triggers a retry (design doc §9).

    Two validators enforce the core scoring contract:
    - all 12 archetypes must be present in scores (completeness)
    - every score must be 0–100 (range)
    These can't be expressed as simple field constraints because the dict key
    set is dynamic, so we use a model_validator.
    """

    evidence: list[EvidenceSpan] = Field(
        description="Signal phrases quoted verbatim from the input, before verification.",
    )
    scores: dict[Archetype, int] = Field(
        description="One score per archetype, 0–100.  All 12 keys required.",
    )

    @model_validator(mode="after")
    def all_twelve_archetypes_present(self) -> "ModelScoreResponse":
        """
        Reject responses that omit any archetype.

        A missing key means the model decided to skip an archetype rather than
        score it zero — that's a silent failure that would skew the median and
        break confidence logic downstream.
        """
        present = {a.value for a in self.scores}
        missing = ARCHETYPE_NAMES - present
        if missing:
            raise ValueError(
                f"scores dict is missing {len(missing)} archetype(s): "
                + ", ".join(sorted(missing))
            )
        return self

    @model_validator(mode="after")
    def scores_in_range(self) -> "ModelScoreResponse":
        """
        Reject any score outside 0–100.

        Out-of-range scores indicate the model misread the schema; better to
        retry than to propagate a number that will produce a wrong label.
        """
        bad = {a.value: v for a, v in self.scores.items() if not (0 <= v <= 100)}
        if bad:
            raise ValueError(
                f"scores out of 0–100 range: "
                + ", ".join(f"{k}={v}" for k, v in bad.items())
            )
        return self


# ---------------------------------------------------------------------------
# Pipeline output
# ---------------------------------------------------------------------------


class ArchetypeResult(BaseModel):
    """Fully scored result for one archetype (primary or secondary)."""

    archetype: Archetype
    score: int = Field(description="Median score across k model runs.")
    evidence: list[EvidenceSpan] = Field(
        description="Verified spans only — unverified spans are dropped before this is built.",
    )
    rationale: str = Field(
        description="One sentence explaining the score, generated by the explanation step "
                    "using only verified evidence (design doc §7).",
    )


class AnalysisResult(BaseModel):
    """
    The complete output of one pipeline.analyze() call.

    This is the only object the UI ever sees; it contains everything needed
    to render every result screen (design doc §5.3).
    """

    schema_version: Literal["2.0"] = "2.0"
    prompt_version: str = Field(description="e.g. 'score_v1' — links result to the prompt file.")
    model_id: str = Field(description="Provider model ID as returned by the API.")
    runs: int = Field(
        ge=2,
        description="Number of k scoring calls that actually completed. "
                    "Pipeline stops and surfaces an error screen if fewer than 2 succeed (design doc §9).",
    )
    scores: dict[Archetype, int] = Field(description="Median score per archetype across k runs.")
    primary: ArchetypeResult | None = Field(
        default=None,
        description="Top archetype result. None when label is NOT_ENOUGH_SIGNAL — "
                    "see validator primary_secondary_match_label.",
    )
    secondary: ArchetypeResult | None = Field(
        default=None,
        description="Second archetype result. None when label is NOT_ENOUGH_SIGNAL — "
                    "see validator primary_secondary_match_label.",
    )
    label: VoiceLabel
    label_reason: str = Field(
        description="Human-readable explanation of the label, built by scoring.py from "
                    "the threshold numbers — never written by the model (design doc §8.3).",
    )
    confidence: ConfidenceBand
    confidence_reason: str = Field(
        description="Human-readable explanation of the confidence band, built by scoring.py "
                    "— never written by the model (design doc §8.4).",
    )
    intended_match: Literal["match", "secondary", "mismatch"] | None = Field(
        default=None,
        description="None when the user didn't choose an intended archetype.",
    )
    dropped_evidence: int = Field(
        ge=0,
        description="Count of spans rejected by verify_evidence() — shown to the user "
                    "as a trust signal.",
    )

    @model_validator(mode="after")
    def primary_secondary_match_label(self) -> "AnalysisResult":
        """
        Enforce that primary/secondary are present iff the label has signal.

        When label is NOT_ENOUGH_SIGNAL the pipeline has no confident archetype
        reading — there is nothing honest to put in primary or secondary.
        A result that names an archetype ("primary: Hero") but simultaneously
        says "not enough signal" would contradict itself and overclaim to the
        user.  Forcing them to None here makes that impossible to construct.

        Conversely, any other label (Single, Mixed, Confused) means scoring
        did identify archetypes — both fields are required so the UI always
        has what it needs to render the result screen without null-checks.
        """
        is_no_signal = self.label == VoiceLabel.NOT_ENOUGH_SIGNAL

        if is_no_signal:
            if self.primary is not None or self.secondary is not None:
                raise ValueError(
                    "primary and secondary must be None when label is NOT_ENOUGH_SIGNAL — "
                    "naming an archetype on a passage with no signal would overclaim."
                )
        else:
            if self.primary is None or self.secondary is None:
                raise ValueError(
                    "primary and secondary are required for labels Single, Mixed, and Confused. "
                    "They may only be None when label is NOT_ENOUGH_SIGNAL."
                )
        return self
