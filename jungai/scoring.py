"""
Pure scoring functions — no I/O, no model calls, no Streamlit imports.

These functions are the product's core claims: given scores and evidence,
they deterministically decide the label, confidence and match.  Being pure
means they're unit-testable without an API key and produce identical output
for identical inputs — essential for reproducible evals (design doc §5.3,
§8, §14).

All threshold constants live in Thresholds.  Every value is marked
PLACEHOLDER until the noise study and gold set supply measured replacements
(ADR-001).  Changing a constant here changes the label for every past and
future result, so each change must be accompanied by an eval run and a
CHANGELOG.md entry.
"""

import re
import statistics
from dataclasses import dataclass
from typing import Literal

from jungai.schema import Archetype, ConfidenceBand, EvidenceSpan, VoiceLabel


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Thresholds:
    """
    All numeric thresholds used in label and confidence logic.

    Frozen so a caller can't accidentally mutate a shared instance between
    runs.  Every value is a PLACEHOLDER — the right values come from:
      - M_SINGLE, M_MIXED : noise study (ADR-001, §13.2) — set to the 90th
        percentile of the median-of-3 gap statistic on the stability set.
      - S_LEAD, S_FLOOR   : human-judged calibration on the gold set (§13.4).
      - MIN_WORDS         : human judgment; a passage below this can't support
        a confident archetype reading.
    Design doc §8.3 has the full rationale.
    """

    M_SINGLE: int = 15
    # PLACEHOLDER: set by noise study / gold set (ADR-001)
    # Minimum gap between s1 and s2 to call the voice "Single".
    # Must exceed the 90th-percentile run-to-run swing of that gap.

    M_MIXED: int = 10
    # PLACEHOLDER: set by noise study / gold set (ADR-001)
    # Minimum gap between s2 and s3 to call the voice "Mixed".
    # Must exceed the 90th-percentile run-to-run swing of that gap.

    MIN_WORDS: int = 40
    # PLACEHOLDER: set by noise study / gold set (ADR-001)
    # Passages below this word count get "Not enough signal" regardless
    # of scores — too little text for the model to anchor evidence on.

    S_FLOOR: int = 30
    # PLACEHOLDER: set by noise study / gold set (ADR-001)
    # If the top score is below this, there is no dominant archetype —
    # return "Not enough signal" rather than a spurious label.

    S_LEAD: int = 50
    # PLACEHOLDER: set by noise study / gold set (ADR-001)
    # Minimum absolute score for an archetype to "lead" the passage.
    # Prevents labelling copy as "Single: Sage, 51" when most archetypes
    # cluster around 50 and there is no real signal.


# Default instance — used when callers don't pass a custom Thresholds.
DEFAULT_THRESHOLDS = Thresholds()


# ---------------------------------------------------------------------------
# Evidence verification
# ---------------------------------------------------------------------------


def _normalize_whitespace(text: str) -> str:
    """
    Collapse all runs of whitespace to a single space and strip ends.

    Why: model outputs sometimes include extra spaces, non-breaking spaces
    or newlines around a phrase that the original text doesn't have.
    Normalising both sides before the substring check catches those cases
    while still demanding the words themselves are verbatim.
    """
    return re.sub(r"\s+", " ", text).strip()


def verify_evidence(
    copy_text: str,
    spans: list[EvidenceSpan],
) -> tuple[list[EvidenceSpan], int]:
    """
    Keep only spans whose phrase is a verbatim substring of copy_text.

    Whitespace is normalised on both sides before the check (extra spaces
    around a word are not meaningful).  The match is case-sensitive because
    the model is instructed to quote verbatim, so a case mismatch means the
    model paraphrased rather than quoted.

    Args:
        copy_text: The original input as submitted by the user.
        spans: Evidence spans returned by one model call.

    Returns:
        A tuple of (kept_spans, dropped_count) where kept_spans contains
        only spans whose phrase appears verbatim in copy_text, and
        dropped_count is the number of spans that failed the check.

    Design doc §8.2: "Every quoted phrase is checked in code against the
    input (case-sensitive, normalized whitespace). Spans that aren't verbatim
    substrings are dropped and counted in dropped_evidence."
    """
    normalised_copy = _normalize_whitespace(copy_text)
    kept: list[EvidenceSpan] = []
    dropped = 0

    for span in spans:
        normalised_phrase = _normalize_whitespace(span.phrase)
        if normalised_phrase in normalised_copy:
            kept.append(span)
        else:
            dropped += 1

    return kept, dropped


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------


def aggregate_median(
    runs: list[dict[Archetype, int]],
) -> dict[Archetype, int]:
    """
    Compute the per-archetype median score across k model runs.

    The median ignores a single wild run; a mean would be pulled toward it.
    This is why the design uses median rather than mean (design doc §8.1).

    Args:
        runs: List of score dicts, one per completed model call.  Each dict
              must contain all 12 Archetype keys with int values 0–100
              (enforced upstream by ModelScoreResponse.scores_in_range).

    Returns:
        A dict mapping each Archetype to its median score, rounded to the
        nearest integer.  Rounding keeps scores as integers throughout the
        pipeline — the label logic uses integer arithmetic.

    Raises:
        ValueError: If runs is empty (can't compute a median of nothing).
    """
    if not runs:
        raise ValueError("aggregate_median requires at least one run")

    return {
        archetype: round(statistics.median(run[archetype] for run in runs))
        for archetype in Archetype
    }


# ---------------------------------------------------------------------------
# Voice clarity label
# ---------------------------------------------------------------------------


def voice_label(
    scores: dict[Archetype, int],
    word_count: int,
    thresholds: Thresholds = DEFAULT_THRESHOLDS,
) -> tuple[VoiceLabel, str]:
    """
    Assign a voice clarity label and a code-generated reason sentence.

    Rules are evaluated in order; the first match wins (design doc §8.3).
    The reason is built from the actual numbers so it can never contradict
    the label — the model never writes this string.

    Rule order:
        0. Not enough signal — word count below MIN_WORDS, or s1 < S_FLOOR
        1. Single           — s1 − s2 ≥ M_SINGLE and s1 ≥ S_LEAD
        2. Mixed            — s1 − s2 < M_SINGLE and s2 − s3 ≥ M_MIXED
                              and s2 ≥ S_LEAD
        3. Confused         — otherwise (three or more archetypes compete,
                              or no archetype leads)

    Why "Not enough signal" is separate from "Confused" (design doc §8.3):
    Generic copy (a shipping policy) has no archetype at all — it isn't
    "confused", it's just not brand copy.  Telling a user their returns page
    has a "fractured personality" would be wrong.

    Args:
        scores: Per-archetype median scores (all 12 keys required).
        word_count: Word count of the original input, used for the MIN_WORDS
                    check.  Counted by the caller so this function stays pure.
        thresholds: Threshold constants.  Pass a custom instance in tests
                    to probe boundaries without changing the module default.

    Returns:
        (label, reason) where reason is a human-readable sentence built
        from the threshold values and actual scores.
    """
    sorted_scores = sorted(scores.values(), reverse=True)
    s1, s2, s3 = sorted_scores[0], sorted_scores[1], sorted_scores[2]
    top_archetype = max(scores, key=lambda a: scores[a])

    # Rule 0: Not enough signal
    if word_count < thresholds.MIN_WORDS:
        reason = (
            f"Not enough signal: the passage has {word_count} word(s), "
            f"below the {thresholds.MIN_WORDS}-word minimum for a confident reading."
        )
        return VoiceLabel.NOT_ENOUGH_SIGNAL, reason

    if s1 < thresholds.S_FLOOR:
        reason = (
            f"Not enough signal: the top score is {s1} ({top_archetype.value}), "
            f"below the {thresholds.S_FLOOR}-point floor — no archetype is present."
        )
        return VoiceLabel.NOT_ENOUGH_SIGNAL, reason

    # Rule 1: Single
    if s1 - s2 >= thresholds.M_SINGLE and s1 >= thresholds.S_LEAD:
        reason = (
            f"Single: {top_archetype.value} leads by {s1 - s2} points "
            f"(score {s1}, gap threshold {thresholds.M_SINGLE})."
        )
        return VoiceLabel.SINGLE, reason

    # Rule 2: Mixed
    if (
        s1 - s2 < thresholds.M_SINGLE
        and s2 - s3 >= thresholds.M_MIXED
        and s2 >= thresholds.S_LEAD
    ):
        second_archetype = sorted(scores, key=lambda a: scores[a], reverse=True)[1]
        reason = (
            f"Mixed: {top_archetype.value} ({s1}) and {second_archetype.value} ({s2}) "
            f"compete (gap {s1 - s2} < {thresholds.M_SINGLE}), "
            f"but {second_archetype.value} leads the rest by {s2 - s3} points "
            f"(threshold {thresholds.M_MIXED})."
        )
        return VoiceLabel.MIXED, reason

    # Rule 3: Confused (catch-all)
    reason = (
        f"Confused: no archetype leads clearly "
        f"(top score {s1}, gap to second {s1 - s2})."
    )
    return VoiceLabel.CONFUSED, reason


# ---------------------------------------------------------------------------
# Confidence band
# ---------------------------------------------------------------------------


def confidence_band(
    top_archetype: Archetype,
    scores: dict[Archetype, int],
    run_tops: list[Archetype],
    verified_span_count: int,
    thresholds: Thresholds = DEFAULT_THRESHOLDS,
) -> tuple[ConfidenceBand, str]:
    """
    Assign a confidence band and a code-generated reason sentence.

    Three inputs feed confidence (design doc §8.4):
      - Agreement: how many of the k runs share the top archetype.
      - Margin:    s1 − s2 relative to the noise threshold (M_SINGLE).
      - Evidence:  verified spans for the primary archetype.

    Band criteria:
      High   — all k runs agree; gap ≥ M_SINGLE; ≥ 2 verified spans.
      Medium — ≥ 2/3 of runs agree; gap ≥ M_SINGLE.
      Low    — anything else, or zero verified spans for the primary.

    The reason is built from the same numbers as the band, so it can't
    contradict it — the model never writes this string.

    Args:
        top_archetype: The primary archetype from aggregate_median.
        scores: Per-archetype median scores.
        run_tops: The top archetype from each individual model run, used
                  to measure agreement across k runs.
        verified_span_count: Number of verified evidence spans for
                             top_archetype specifically.
        thresholds: Threshold constants.

    Returns:
        (band, reason) where reason is a human-readable sentence.
    """
    k = len(run_tops)
    agreements = sum(1 for t in run_tops if t == top_archetype)
    # Fraction of runs that agreed on the top archetype.
    agreement_fraction = agreements / k if k > 0 else 0.0

    sorted_scores = sorted(scores.values(), reverse=True)
    s1, s2 = sorted_scores[0], sorted_scores[1]
    gap = s1 - s2

    # Zero verified spans forces Low regardless of agreement or margin.
    # The user would see a claim with no evidence — that shouldn't be High.
    if verified_span_count == 0:
        reason = (
            f"Low: no verified evidence phrases support {top_archetype.value} "
            f"(all spans were dropped by the verbatim check)."
        )
        return ConfidenceBand.LOW, reason

    all_agree = agreements == k
    majority_agree = agreement_fraction >= 2 / 3
    gap_clear = gap >= thresholds.M_SINGLE

    _readings = lambda n: "reading" if n == 1 else "readings"
    _phrases = lambda n: "phrase" if n == 1 else "phrases"

    if all_agree and gap_clear and verified_span_count >= 2:
        reason = (
            f"High: all {k} {_readings(k)} agreed, "
            f"{top_archetype.value} leads by {gap} points, "
            f"and {verified_span_count} {_phrases(verified_span_count)} support it."
        )
        return ConfidenceBand.HIGH, reason

    if majority_agree and gap_clear:
        reason = (
            f"Medium: {agreements}/{k} {_readings(agreements)} agreed, "
            f"{top_archetype.value} leads by {gap} points."
        )
        return ConfidenceBand.MEDIUM, reason

    # Low: fell through all higher bands.
    parts: list[str] = []
    if not majority_agree:
        parts.append(f"only {agreements}/{k} {_readings(agreements)} agreed")
    if not gap_clear:
        parts.append(
            f"gap to second place is {gap} (below the {thresholds.M_SINGLE}-point threshold)"
        )
    if verified_span_count < 2:
        parts.append(f"only {verified_span_count} verified {_phrases(verified_span_count)}")
    reason = "Low: " + "; ".join(parts) + "."
    return ConfidenceBand.LOW, reason


# ---------------------------------------------------------------------------
# Intended-archetype comparison
# ---------------------------------------------------------------------------


def intended_match(
    intended: Archetype,
    primary: Archetype,
    secondary: Archetype,
) -> Literal["match", "secondary", "mismatch"]:
    """
    Compare the user's intended archetype with the scored result.

    Shown only when the user chose an intended archetype from the dropdown
    (design doc §8.5, §11.2 "Compared with what you intended").

    Args:
        intended: The archetype the user believes their copy expresses.
        primary: The top archetype from scoring.
        secondary: The second archetype from scoring.

    Returns:
        "match"     — intended equals primary.
        "secondary" — intended equals secondary (the voice is there, not leading).
        "mismatch"  — intended is neither; the copy doesn't express the intent.
    """
    if intended == primary:
        return "match"
    if intended == secondary:
        return "secondary"
    return "mismatch"
