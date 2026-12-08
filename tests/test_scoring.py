"""
Boundary and unit tests for jungai/scoring.py.

Every test in this file runs without an API key or model call.

Coverage strategy:
  - verify_evidence:   substring match (hit/miss), whitespace variants,
                       case sensitivity, punctuation, empty input.
  - aggregate_median:  single run, odd k, even k, ties.
  - voice_label:       every threshold, one point above/at/below each,
                       rule priority order.
  - confidence_band:   all three bands, boundary agreement fractions,
                       zero-span override, gap at/above/below M_SINGLE.
  - intended_match:    all three outcomes.
"""

import pytest

from jungai.schema import Archetype, ConfidenceBand, EvidenceSpan, VoiceLabel
from jungai.scoring import (
    DEFAULT_THRESHOLDS,
    Thresholds,
    aggregate_median,
    confidence_band,
    intended_match,
    verify_evidence,
    voice_label,
)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

T = DEFAULT_THRESHOLDS  # shorthand — tests that need custom values build one


def flat_scores(value: int = 0, override: dict[Archetype, int] | None = None) -> dict[Archetype, int]:
    """
    Return a scores dict with every archetype set to `value`.

    Pass override to set individual archetypes, e.g.:
        flat_scores(0, {Archetype.HERO: 70, Archetype.SAGE: 50})
    """
    base = {a: value for a in Archetype}
    if override:
        base.update(override)
    return base


def span(phrase: str, archetype: Archetype = Archetype.HERO) -> EvidenceSpan:
    """Return a minimal EvidenceSpan for the given phrase."""
    return EvidenceSpan(phrase=phrase, archetype=archetype, marker="test", strength=1)


# ---------------------------------------------------------------------------
# verify_evidence
# ---------------------------------------------------------------------------


class TestVerifyEvidence:
    """
    verify_evidence keeps verbatim substrings and drops everything else.

    The check is case-sensitive with whitespace normalised on both sides.
    """

    COPY = "We help people find courage and rise to the challenge every day."

    def test_exact_match_kept(self) -> None:
        """A phrase that appears verbatim is kept."""
        kept, dropped = verify_evidence(self.COPY, [span("rise to the challenge")])
        assert len(kept) == 1
        assert dropped == 0

    def test_phrase_not_present_dropped(self) -> None:
        """A phrase that doesn't appear anywhere is dropped."""
        kept, dropped = verify_evidence(self.COPY, [span("make the impossible real")])
        assert len(kept) == 0
        assert dropped == 1

    def test_case_mismatch_dropped(self) -> None:
        """
        The match is case-sensitive.

        Why: the model is instructed to quote verbatim; a case mismatch means
        it paraphrased rather than quoted (design doc §8.2).
        """
        kept, dropped = verify_evidence(self.COPY, [span("Rise To The Challenge")])
        assert len(kept) == 0
        assert dropped == 1

    def test_extra_leading_whitespace_in_phrase_still_matches(self) -> None:
        """
        Extra whitespace around the phrase is normalised before comparison.

        Why: model output sometimes adds spaces the original doesn't have;
        that's not meaningful paraphrasing, just formatting noise.
        """
        kept, dropped = verify_evidence(self.COPY, [span("  rise to the challenge  ")])
        assert len(kept) == 1
        assert dropped == 0

    def test_extra_internal_whitespace_in_phrase_matches(self) -> None:
        """Multiple internal spaces are collapsed to one before comparison."""
        kept, dropped = verify_evidence(self.COPY, [span("rise  to  the  challenge")])
        assert len(kept) == 1
        assert dropped == 0

    def test_extra_whitespace_in_copy_matches(self) -> None:
        """Whitespace normalisation applies to the copy too."""
        copy_with_gaps = "We help people find  courage and  rise to the challenge."
        kept, dropped = verify_evidence(copy_with_gaps, [span("rise to the challenge")])
        assert len(kept) == 1
        assert dropped == 0

    def test_punctuation_in_phrase_must_match_exactly(self) -> None:
        """
        Punctuation is not stripped — only whitespace is normalised.

        "rise to the challenge!" is NOT in the copy (no exclamation mark),
        so it should be dropped.
        """
        kept, dropped = verify_evidence(self.COPY, [span("rise to the challenge!")])
        assert len(kept) == 0
        assert dropped == 1

    def test_phrase_at_start_of_copy_matched(self) -> None:
        """Substring at position 0 is detected correctly."""
        kept, dropped = verify_evidence(self.COPY, [span("We help people")])
        assert len(kept) == 1
        assert dropped == 0

    def test_phrase_at_end_of_copy_matched(self) -> None:
        """Substring at the end of copy is detected correctly."""
        kept, dropped = verify_evidence(self.COPY, [span("every day.")])
        assert len(kept) == 1
        assert dropped == 0

    def test_empty_spans_list_returns_zero_dropped(self) -> None:
        """No spans to check — nothing to drop."""
        kept, dropped = verify_evidence(self.COPY, [])
        assert kept == []
        assert dropped == 0

    def test_empty_copy_drops_all(self) -> None:
        """Nothing can be a substring of empty copy."""
        kept, dropped = verify_evidence("", [span("rise to the challenge")])
        assert len(kept) == 0
        assert dropped == 1

    def test_mixed_kept_and_dropped(self) -> None:
        """Correctly partitions a list with both hits and misses."""
        spans = [
            span("rise to the challenge"),        # in copy
            span("make the impossible real"),      # not in copy
            span("find courage"),                  # in copy
        ]
        kept, dropped = verify_evidence(self.COPY, spans)
        assert len(kept) == 2
        assert dropped == 1
        assert kept[0].phrase == "rise to the challenge"
        assert kept[1].phrase == "find courage"

    def test_counts_match_total(self) -> None:
        """len(kept) + dropped_count must equal len(input spans)."""
        spans_in = [span(f"word{i}") for i in range(5)]
        kept, dropped = verify_evidence(self.COPY, spans_in)
        assert len(kept) + dropped == 5


# ---------------------------------------------------------------------------
# aggregate_median
# ---------------------------------------------------------------------------


class TestAggregateMedian:
    """aggregate_median returns per-archetype medians across k runs."""

    def test_single_run_returns_same_scores(self) -> None:
        """With one run, the median equals the input."""
        run = flat_scores(0, {Archetype.HERO: 70})
        result = aggregate_median([run])
        assert result[Archetype.HERO] == 70

    def test_three_runs_odd_median(self) -> None:
        """Median of [30, 50, 70] is 50."""
        runs = [
            flat_scores(0, {Archetype.SAGE: 30}),
            flat_scores(0, {Archetype.SAGE: 50}),
            flat_scores(0, {Archetype.SAGE: 70}),
        ]
        result = aggregate_median(runs)
        assert result[Archetype.SAGE] == 50

    def test_wild_outlier_ignored(self) -> None:
        """
        Median of [50, 55, 95] is 55 — the wild run (95) is not the median.

        This is the main reason the design uses median over mean (§8.1).
        A mean would be pulled to 66.7, misrepresenting the two stable runs.
        """
        runs = [
            flat_scores(0, {Archetype.REBEL: 50}),
            flat_scores(0, {Archetype.REBEL: 55}),
            flat_scores(0, {Archetype.REBEL: 95}),  # wild run
        ]
        result = aggregate_median(runs)
        assert result[Archetype.REBEL] == 55

    def test_two_runs_even_median_rounds(self) -> None:
        """Even-k: median of [40, 50] is 45.0, rounds to 45."""
        runs = [
            flat_scores(0, {Archetype.LOVER: 40}),
            flat_scores(0, {Archetype.LOVER: 50}),
        ]
        result = aggregate_median(runs)
        assert result[Archetype.LOVER] == 45

    def test_all_twelve_archetypes_in_result(self) -> None:
        """Result always has all 12 keys."""
        result = aggregate_median([flat_scores(50)])
        assert set(result.keys()) == set(Archetype)

    def test_tie_scores_stable(self) -> None:
        """When all three runs give the same score the median equals it."""
        runs = [flat_scores(60)] * 3
        result = aggregate_median(runs)
        for archetype in Archetype:
            assert result[archetype] == 60

    def test_empty_runs_raises(self) -> None:
        """aggregate_median requires at least one run."""
        with pytest.raises(ValueError, match="at least one run"):
            aggregate_median([])


# ---------------------------------------------------------------------------
# voice_label
# ---------------------------------------------------------------------------


class TestVoiceLabel:
    """
    voice_label boundary tests for every threshold.

    Uses a custom Thresholds to avoid coupling tests to the placeholder
    values, which will change after the noise study.  The custom values are:
        MIN_WORDS=10, S_FLOOR=30, S_LEAD=50, M_SINGLE=15, M_MIXED=10
    """

    T = Thresholds(MIN_WORDS=10, S_FLOOR=30, S_LEAD=50, M_SINGLE=15, M_MIXED=10)

    # --- Not enough signal: word count ---

    def test_word_count_at_min_words_is_enough(self) -> None:
        """Exactly at MIN_WORDS — passes the word-count gate."""
        scores = flat_scores(0, {Archetype.HERO: 80, Archetype.SAGE: 60, Archetype.REBEL: 20})
        label, _ = voice_label(scores, word_count=self.T.MIN_WORDS, thresholds=self.T)
        assert label != VoiceLabel.NOT_ENOUGH_SIGNAL

    def test_word_count_one_below_min_words_not_enough_signal(self) -> None:
        """One word below MIN_WORDS — forced to Not enough signal."""
        scores = flat_scores(0, {Archetype.HERO: 80})
        label, _ = voice_label(scores, word_count=self.T.MIN_WORDS - 1, thresholds=self.T)
        assert label == VoiceLabel.NOT_ENOUGH_SIGNAL

    def test_word_count_zero_not_enough_signal(self) -> None:
        """Empty input is Never enough signal."""
        label, _ = voice_label(flat_scores(50), word_count=0, thresholds=self.T)
        assert label == VoiceLabel.NOT_ENOUGH_SIGNAL

    # --- Not enough signal: S_FLOOR ---

    def test_s1_at_floor_is_not_enough_signal(self) -> None:
        """
        s1 exactly at S_FLOOR triggers Not enough signal.

        Rule 0 fires when s1 < S_FLOOR. At S_FLOOR the condition is false,
        so the word count gate alone controls — but with MIN_WORDS satisfied,
        this passes through to Single (gap check).
        """
        scores = flat_scores(0, {Archetype.HERO: self.T.S_FLOOR})
        # Word count OK; s1 == S_FLOOR → not < S_FLOOR → passes through.
        label, _ = voice_label(scores, word_count=self.T.MIN_WORDS, thresholds=self.T)
        # s1=30, s2=0 → gap=30 ≥ M_SINGLE=15 and s1=30 < S_LEAD=50 → Single requires s1 ≥ S_LEAD.
        # Falls to Confused.
        assert label == VoiceLabel.CONFUSED

    def test_s1_one_below_floor_not_enough_signal(self) -> None:
        """One point below S_FLOOR triggers Not enough signal."""
        scores = flat_scores(0, {Archetype.HERO: self.T.S_FLOOR - 1})
        label, _ = voice_label(scores, word_count=self.T.MIN_WORDS, thresholds=self.T)
        assert label == VoiceLabel.NOT_ENOUGH_SIGNAL

    # --- Single ---

    def test_single_at_exact_boundaries(self) -> None:
        """
        s1 − s2 = M_SINGLE exactly, s1 = S_LEAD exactly → Single.

        Both conditions are ≥ so equality is a hit.
        """
        s1 = self.T.S_LEAD                   # 50
        s2 = s1 - self.T.M_SINGLE            # 35
        scores = flat_scores(0, {Archetype.HERO: s1, Archetype.SAGE: s2})
        label, _ = voice_label(scores, word_count=self.T.MIN_WORDS, thresholds=self.T)
        assert label == VoiceLabel.SINGLE

    def test_single_gap_one_below_not_single(self) -> None:
        """Gap one below M_SINGLE — Single is not awarded."""
        s1 = self.T.S_LEAD                   # 50
        s2 = s1 - (self.T.M_SINGLE - 1)     # 36
        scores = flat_scores(0, {Archetype.HERO: s1, Archetype.SAGE: s2})
        label, _ = voice_label(scores, word_count=self.T.MIN_WORDS, thresholds=self.T)
        assert label != VoiceLabel.SINGLE

    def test_single_s1_one_below_lead_not_single(self) -> None:
        """s1 one below S_LEAD — Single is not awarded even with large gap."""
        s1 = self.T.S_LEAD - 1              # 49
        s2 = s1 - self.T.M_SINGLE           # 34
        scores = flat_scores(0, {Archetype.HERO: s1, Archetype.SAGE: s2})
        label, _ = voice_label(scores, word_count=self.T.MIN_WORDS, thresholds=self.T)
        assert label != VoiceLabel.SINGLE

    def test_single_reason_contains_archetype_name(self) -> None:
        """The reason sentence names the winning archetype."""
        s1, s2 = 70, 50
        scores = flat_scores(0, {Archetype.HERO: s1, Archetype.SAGE: s2})
        _, reason = voice_label(scores, word_count=self.T.MIN_WORDS, thresholds=self.T)
        assert "Hero" in reason

    # --- Mixed ---

    def test_mixed_at_exact_boundaries(self) -> None:
        """
        s1 − s2 = M_SINGLE − 1 (gap too small for Single),
        s2 − s3 = M_MIXED exactly, s2 = S_LEAD exactly → Mixed.
        """
        s2 = self.T.S_LEAD                   # 50
        s1 = s2 + self.T.M_SINGLE - 1       # 64 (gap too small for Single)
        s3 = s2 - self.T.M_MIXED            # 40
        scores = flat_scores(0, {
            Archetype.HERO: s1,
            Archetype.SAGE: s2,
            Archetype.REBEL: s3,
        })
        label, _ = voice_label(scores, word_count=self.T.MIN_WORDS, thresholds=self.T)
        assert label == VoiceLabel.MIXED

    def test_mixed_s2_gap_one_below_not_mixed(self) -> None:
        """s2 − s3 one below M_MIXED — Mixed is not awarded, falls to Confused."""
        s2 = self.T.S_LEAD                   # 50
        s1 = s2 + self.T.M_SINGLE - 1       # 64
        s3 = s2 - (self.T.M_MIXED - 1)     # 41
        scores = flat_scores(0, {
            Archetype.HERO: s1,
            Archetype.SAGE: s2,
            Archetype.REBEL: s3,
        })
        label, _ = voice_label(scores, word_count=self.T.MIN_WORDS, thresholds=self.T)
        assert label == VoiceLabel.CONFUSED

    def test_mixed_s2_one_below_lead_not_mixed(self) -> None:
        """s2 one below S_LEAD — Mixed is not awarded even with correct gaps."""
        s2 = self.T.S_LEAD - 1              # 49
        s1 = s2 + self.T.M_SINGLE - 1      # 63
        s3 = s2 - self.T.M_MIXED           # 39
        scores = flat_scores(0, {
            Archetype.HERO: s1,
            Archetype.SAGE: s2,
            Archetype.REBEL: s3,
        })
        label, _ = voice_label(scores, word_count=self.T.MIN_WORDS, thresholds=self.T)
        assert label == VoiceLabel.CONFUSED

    # --- Confused ---

    def test_confused_when_all_scores_equal(self) -> None:
        """
        Equal scores — no archetype leads, so Confused.

        This is not "Not enough signal" because word count and S_FLOOR are
        satisfied; the copy has signal but it's incoherent.
        """
        # All 12 at S_LEAD so S_FLOOR check passes; word count OK.
        scores = flat_scores(self.T.S_LEAD)
        label, _ = voice_label(scores, word_count=self.T.MIN_WORDS, thresholds=self.T)
        assert label == VoiceLabel.CONFUSED

    # --- Rule priority ---

    def test_not_enough_signal_wins_over_single_on_low_word_count(self) -> None:
        """
        Rule 0 fires before rule 1.

        Even if the gap would qualify for Single, Not enough signal wins
        because the word count is too low.
        """
        s1 = self.T.S_LEAD + 10            # easily qualifies for Single if word count passed
        s2 = s1 - self.T.M_SINGLE - 5
        scores = flat_scores(0, {Archetype.HERO: s1, Archetype.SAGE: s2})
        label, _ = voice_label(
            scores, word_count=self.T.MIN_WORDS - 1, thresholds=self.T
        )
        assert label == VoiceLabel.NOT_ENOUGH_SIGNAL


# ---------------------------------------------------------------------------
# confidence_band
# ---------------------------------------------------------------------------


class TestConfidenceBand:
    """confidence_band boundary tests for all three bands."""

    T = Thresholds(MIN_WORDS=10, S_FLOOR=30, S_LEAD=50, M_SINGLE=15, M_MIXED=10)

    def _scores_with_gap(self, s1: int, gap: int) -> dict[Archetype, int]:
        """Helper: scores where HERO=s1, SAGE=s1-gap, rest=0."""
        return flat_scores(0, {Archetype.HERO: s1, Archetype.SAGE: s1 - gap})

    # --- High ---

    def test_high_all_agree_gap_clear_two_spans(self) -> None:
        """All criteria met → High."""
        scores = self._scores_with_gap(70, self.T.M_SINGLE)  # gap = M_SINGLE exactly
        band, _ = confidence_band(
            top_archetype=Archetype.HERO,
            scores=scores,
            run_tops=[Archetype.HERO] * 3,
            verified_span_count=2,
            thresholds=self.T,
        )
        assert band == ConfidenceBand.HIGH

    def test_high_requires_at_least_two_spans(self) -> None:
        """Only one verified span — cannot be High."""
        scores = self._scores_with_gap(70, self.T.M_SINGLE)
        band, _ = confidence_band(
            top_archetype=Archetype.HERO,
            scores=scores,
            run_tops=[Archetype.HERO] * 3,
            verified_span_count=1,
            thresholds=self.T,
        )
        assert band != ConfidenceBand.HIGH

    def test_high_requires_all_runs_agree(self) -> None:
        """Two of three agree — cannot be High (must be Medium at best)."""
        scores = self._scores_with_gap(70, self.T.M_SINGLE)
        band, _ = confidence_band(
            top_archetype=Archetype.HERO,
            scores=scores,
            run_tops=[Archetype.HERO, Archetype.HERO, Archetype.SAGE],
            verified_span_count=3,
            thresholds=self.T,
        )
        assert band != ConfidenceBand.HIGH

    # --- Medium ---

    def test_medium_two_of_three_agree_gap_clear(self) -> None:
        """2/3 agreement, gap clear → Medium."""
        scores = self._scores_with_gap(70, self.T.M_SINGLE)
        band, _ = confidence_band(
            top_archetype=Archetype.HERO,
            scores=scores,
            run_tops=[Archetype.HERO, Archetype.HERO, Archetype.SAGE],
            verified_span_count=2,
            thresholds=self.T,
        )
        assert band == ConfidenceBand.MEDIUM

    def test_medium_gap_at_m_single_exactly(self) -> None:
        """Gap exactly at M_SINGLE — just clears the threshold."""
        scores = self._scores_with_gap(70, self.T.M_SINGLE)
        band, _ = confidence_band(
            top_archetype=Archetype.HERO,
            scores=scores,
            run_tops=[Archetype.HERO, Archetype.HERO, Archetype.SAGE],
            verified_span_count=1,
            thresholds=self.T,
        )
        assert band == ConfidenceBand.MEDIUM

    def test_medium_to_low_at_gap_below_m_single(self) -> None:
        """Gap one below M_SINGLE — Medium drops to Low."""
        scores = self._scores_with_gap(70, self.T.M_SINGLE - 1)
        band, _ = confidence_band(
            top_archetype=Archetype.HERO,
            scores=scores,
            run_tops=[Archetype.HERO, Archetype.HERO, Archetype.SAGE],
            verified_span_count=3,
            thresholds=self.T,
        )
        assert band == ConfidenceBand.LOW

    # --- Low: zero spans ---

    def test_zero_spans_forces_low_regardless_of_agreement(self) -> None:
        """
        Zero verified spans → Low, even if all runs agree and gap is large.

        Why: showing a High-confidence result with no evidence would be the
        "decorative confidence" the brief warns against (design doc §8.2).
        """
        scores = self._scores_with_gap(90, 40)
        band, reason = confidence_band(
            top_archetype=Archetype.HERO,
            scores=scores,
            run_tops=[Archetype.HERO] * 3,
            verified_span_count=0,
            thresholds=self.T,
        )
        assert band == ConfidenceBand.LOW
        assert "no verified evidence" in reason

    # --- Low: poor agreement ---

    def test_one_of_three_agree_is_low(self) -> None:
        """Only 1/3 runs agree — below the 2/3 majority threshold."""
        scores = self._scores_with_gap(70, self.T.M_SINGLE)
        band, _ = confidence_band(
            top_archetype=Archetype.HERO,
            scores=scores,
            run_tops=[Archetype.HERO, Archetype.SAGE, Archetype.REBEL],
            verified_span_count=3,
            thresholds=self.T,
        )
        assert band == ConfidenceBand.LOW

    # --- Reason sentence ---

    def test_reason_contains_archetype_name(self) -> None:
        """The reason names the top archetype regardless of band."""
        scores = self._scores_with_gap(70, self.T.M_SINGLE)
        _, reason = confidence_band(
            top_archetype=Archetype.HERO,
            scores=scores,
            run_tops=[Archetype.HERO] * 3,
            verified_span_count=2,
            thresholds=self.T,
        )
        assert "Hero" in reason

    def test_reason_contains_run_count(self) -> None:
        """High reason names how many runs agreed."""
        scores = self._scores_with_gap(70, self.T.M_SINGLE)
        _, reason = confidence_band(
            top_archetype=Archetype.HERO,
            scores=scores,
            run_tops=[Archetype.HERO] * 3,
            verified_span_count=2,
            thresholds=self.T,
        )
        assert "3" in reason


# ---------------------------------------------------------------------------
# intended_match
# ---------------------------------------------------------------------------


class TestIntendedMatch:
    """intended_match maps (intended, primary, secondary) to a string."""

    def test_match_when_intended_equals_primary(self) -> None:
        result = intended_match(Archetype.HERO, Archetype.HERO, Archetype.SAGE)
        assert result == "match"

    def test_secondary_when_intended_equals_secondary(self) -> None:
        result = intended_match(Archetype.SAGE, Archetype.HERO, Archetype.SAGE)
        assert result == "secondary"

    def test_mismatch_when_intended_is_neither(self) -> None:
        result = intended_match(Archetype.REBEL, Archetype.HERO, Archetype.SAGE)
        assert result == "mismatch"

    def test_primary_takes_precedence_over_secondary(self) -> None:
        """When intended equals primary, result is "match", not "secondary"."""
        result = intended_match(Archetype.HERO, Archetype.HERO, Archetype.HERO)
        assert result == "match"

    def test_all_twelve_archetypes_as_intended(self) -> None:
        """Every archetype can be a valid intended choice."""
        for archetype in Archetype:
            result = intended_match(archetype, archetype, Archetype.SAGE)
            assert result == "match"
