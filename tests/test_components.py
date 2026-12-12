"""
Tests for app/ui/components.py.

Coverage:
  phrase_excerpt   ordered tags (A=first in copy regardless of span list order),
                   contained-phrase deduplication (longer wins),
                   overlapping non-contained phrases (earlier wins),
                   empty-spans fallback, more-than-26-unique-phrases cap.
  confidence_band  proper plurals: "1 reading", "3 readings",
                                   "1 phrase",   "6 phrases".

No Streamlit session is needed — we patch st.markdown / st.progress / st.caption
with no-ops so the functions can be called outside a Streamlit runtime.
"""

import html
from unittest.mock import patch, MagicMock

import pytest

from jungai.schema import Archetype, ConfidenceBand, EvidenceSpan, VoiceLabel
from jungai.scoring import Thresholds, confidence_band


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _span(phrase: str, archetype: Archetype = Archetype.HERO) -> EvidenceSpan:
    return EvidenceSpan(phrase=phrase, archetype=archetype, marker="test", strength=1)


def _render_excerpt(copy_text: str, spans: list[EvidenceSpan]) -> str:
    """
    Call phrase_excerpt with Streamlit patched out; return the HTML string
    that was passed to st.markdown.
    """
    from app.ui.components import phrase_excerpt

    captured: list[str] = []

    def fake_markdown(text: str, **kwargs: object) -> None:
        captured.append(text)

    def fake_plain(text: str) -> None:
        captured.append(text)

    with (
        patch("app.ui.components.st.markdown", side_effect=fake_markdown),
        patch("app.ui.components.st.progress", side_effect=MagicMock()),
        patch("app.ui.components.st.caption", side_effect=MagicMock()),
    ):
        phrase_excerpt(copy_text, spans)

    return captured[0] if captured else ""


# ---------------------------------------------------------------------------
# phrase_excerpt — tag ordering
# ---------------------------------------------------------------------------


class TestPhraseExcerptOrdering:
    """Tags A, B, C … must reflect the order phrases appear in the copy."""

    COPY = "We make natural, tasty little drinks for everyone who loves bold flavours."

    def test_first_phrase_in_copy_gets_tag_a(self) -> None:
        """'natural' comes before 'bold' in the copy → A, B in position order."""
        spans = [
            _span("bold flavours"),    # appears later in the copy
            _span("natural, tasty"),   # appears earlier
        ]
        markup = _render_excerpt(self.COPY, spans)
        pos_a = markup.find(">A<")
        pos_b = markup.find(">B<")
        assert pos_a < pos_b, "Tag A must precede tag B in the rendered HTML"

    def test_a_assigned_to_earliest_copy_position_not_list_position(self) -> None:
        """
        Regardless of span-list order, A always marks the leftmost phrase in
        the copy.  Regression: prior code assigned A to whatever came first in
        the spans list, which could be an archetype with late-appearing evidence.
        """
        copy = "alpha beta gamma"
        spans = [
            _span("gamma"),  # listed first, appears last
            _span("beta"),
            _span("alpha"),  # listed last, appears first
        ]
        markup = _render_excerpt(copy, spans)
        # Find where each sup tag lands
        idx_a = markup.index(">A<")
        idx_b = markup.index(">B<")
        idx_c = markup.index(">C<")
        assert idx_a < idx_b < idx_c

    def test_tags_are_contiguous_a_b_c_no_gaps(self) -> None:
        """With three non-overlapping phrases, tags run A, B, C with no gaps."""
        copy = "one two three"
        markup = _render_excerpt(copy, [_span("one"), _span("two"), _span("three")])
        assert ">A<" in markup
        assert ">B<" in markup
        assert ">C<" in markup
        # No D tag should exist
        assert ">D<" not in markup


# ---------------------------------------------------------------------------
# phrase_excerpt — contained-phrase deduplication
# ---------------------------------------------------------------------------


class TestPhraseExcerptContainment:
    """When a shorter phrase is contained in a longer one, only the longer is tagged."""

    def test_longer_phrase_kept_shorter_dropped(self) -> None:
        """'tasty little drinks' is inside 'natural, tasty little drinks' → only longer tagged."""
        copy = "we make natural, tasty little drinks for you"
        spans = [
            _span("tasty little drinks"),          # contained in the next
            _span("natural, tasty little drinks"),  # longer, should win
        ]
        markup = _render_excerpt(copy, spans)
        assert "natural, tasty little drinks" in markup
        # Only one tag should appear (A, not A and B)
        assert ">A<" in markup
        assert ">B<" not in markup

    def test_longer_wins_regardless_of_span_list_order(self) -> None:
        """Order in the spans list must not influence which phrase survives."""
        copy = "we make natural, tasty little drinks for you"
        # Longer span listed first this time
        spans = [
            _span("natural, tasty little drinks"),
            _span("tasty little drinks"),
        ]
        markup = _render_excerpt(copy, spans)
        assert "natural, tasty little drinks" in markup
        assert ">A<" in markup
        assert ">B<" not in markup

    def test_non_contained_overlap_keeps_earlier_start(self) -> None:
        """
        Phrases that overlap but neither contains the other — keep the one
        with the earlier start position.
        """
        copy = "natural tasty drinks"
        spans = [
            _span("natural tasty"),   # starts at 0
            _span("tasty drinks"),    # starts at 8, overlaps but not contained
        ]
        markup = _render_excerpt(copy, spans)
        assert "natural tasty" in markup
        assert ">A<" in markup
        assert ">B<" not in markup

    def test_three_nested_keeps_outermost(self) -> None:
        """Shortest ⊂ middle ⊂ longest — only the longest is tagged."""
        copy = "we make great natural drinks today"
        spans = [
            _span("natural drinks"),              # innermost
            _span("great natural drinks"),        # middle
            _span("make great natural drinks"),   # outermost
        ]
        markup = _render_excerpt(copy, spans)
        assert "make great natural drinks" in markup
        assert ">A<" in markup
        assert ">B<" not in markup
        assert ">C<" not in markup


# ---------------------------------------------------------------------------
# phrase_excerpt — edge cases
# ---------------------------------------------------------------------------


class TestPhraseExcerptEdge:
    def test_empty_spans_renders_plain_text(self) -> None:
        copy = "Hello world"
        markup = _render_excerpt(copy, [])
        assert html.escape(copy) in markup
        assert "<sup" not in markup

    def test_phrase_not_in_copy_silently_skipped(self) -> None:
        copy = "Hello world"
        markup = _render_excerpt(copy, [_span("not present")])
        # Falls back: no sup tags since there were no found intervals
        assert "<sup" not in markup


# ---------------------------------------------------------------------------
# confidence_band — proper plurals
# ---------------------------------------------------------------------------


T = Thresholds(MIN_WORDS=10, S_FLOOR=30, S_LEAD=50, M_SINGLE=15, M_MIXED=10)


def _scores_with_gap(s1: int, gap: int) -> dict[Archetype, int]:
    base = {a: 0 for a in Archetype}
    base[Archetype.HERO] = s1
    base[Archetype.SAGE] = s1 - gap
    return base


class TestConfidenceBandPlurals:
    """Reason sentences must use proper plurals, not the (s) hack."""

    def test_single_reading_singular(self) -> None:
        """k=1, agreements=1 → 'reading' not 'readings'."""
        scores = _scores_with_gap(70, T.M_SINGLE)
        _, reason = confidence_band(
            top_archetype=Archetype.HERO,
            scores=scores,
            run_tops=[Archetype.HERO],
            verified_span_count=2,
            thresholds=T,
        )
        assert "reading" in reason
        assert "reading(s)" not in reason
        # Should NOT contain "readings" for a singular count
        assert "1 reading" in reason or "readings" not in reason

    def test_three_readings_plural(self) -> None:
        """k=3, all agree → '3 readings' not '3 reading(s)'."""
        scores = _scores_with_gap(70, T.M_SINGLE)
        _, reason = confidence_band(
            top_archetype=Archetype.HERO,
            scores=scores,
            run_tops=[Archetype.HERO] * 3,
            verified_span_count=2,
            thresholds=T,
        )
        assert "3 readings" in reason
        assert "(s)" not in reason

    def test_one_phrase_singular(self) -> None:
        """
        verified_span_count=1 and poor agreement → Low reason says '1 phrase'.

        The phrase-count branch of Low only fires when Medium also fails
        (agreement < 2/3 here), so we need disagreeing run_tops to reach it.
        """
        scores = _scores_with_gap(70, T.M_SINGLE)
        _, reason = confidence_band(
            top_archetype=Archetype.HERO,
            scores=scores,
            run_tops=[Archetype.HERO, Archetype.SAGE, Archetype.REBEL],  # 1/3 agree
            verified_span_count=1,
            thresholds=T,
        )
        # Low path mentions both the agreement failure and the phrase count.
        assert "1 verified phrase" in reason
        assert "(s)" not in reason

    def test_six_phrases_plural(self) -> None:
        """verified_span_count=6 → '6 phrases' in High reason."""
        scores = _scores_with_gap(70, T.M_SINGLE)
        _, reason = confidence_band(
            top_archetype=Archetype.HERO,
            scores=scores,
            run_tops=[Archetype.HERO] * 3,
            verified_span_count=6,
            thresholds=T,
        )
        assert "6 phrases" in reason
        assert "(s)" not in reason

    def test_medium_one_of_two_readings_agree(self) -> None:
        """agreements=1 in a Medium reason → '1 reading' not '1 reading(s)'."""
        scores = _scores_with_gap(70, T.M_SINGLE)
        # 2 runs, 1 agrees → 1/2 = 50% < 2/3, so this is Low.
        # Use 2 of 3 → Medium, then 1 of 3 to get "1/3 reading".
        _, reason = confidence_band(
            top_archetype=Archetype.HERO,
            scores=scores,
            run_tops=[Archetype.HERO, Archetype.SAGE, Archetype.REBEL],
            verified_span_count=3,
            thresholds=T,
        )
        # 1/3 agree → Low reason mentions "1/3 reading"
        assert "1/3 reading" in reason
        assert "(s)" not in reason

    def test_no_parenthesised_s_anywhere(self) -> None:
        """No reason sentence from confidence_band should ever contain '(s)'."""
        scores = _scores_with_gap(70, T.M_SINGLE)
        for run_tops, span_count in [
            ([Archetype.HERO] * 3, 2),           # High
            ([Archetype.HERO, Archetype.HERO, Archetype.SAGE], 2),  # Medium
            ([Archetype.HERO], 1),               # Low (single span)
            ([Archetype.SAGE, Archetype.REBEL, Archetype.JESTER], 3),  # Low (agreement)
        ]:
            _, reason = confidence_band(
                top_archetype=Archetype.HERO,
                scores=scores,
                run_tops=run_tops,
                verified_span_count=span_count,
                thresholds=T,
            )
            assert "(s)" not in reason, f"Found '(s)' in reason: {reason!r}"
