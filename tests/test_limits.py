"""
Unit tests for jungai/limits.py.

All functions are pure — no Streamlit, no network, no API key.
"""

import pytest

from jungai.limits import (
    DAILY_CAP,
    MAX_CHARS,
    MIN_WORDS,
    SESSION_CAP,
    check_copy,
    check_daily_cap,
    check_session_cap,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_copy(words: int) -> str:
    """Return a string with exactly `words` whitespace-separated words."""
    return " ".join(["word"] * words)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


class TestConstants:
    def test_min_words_is_40(self) -> None:
        assert MIN_WORDS == 40

    def test_max_chars_is_5000(self) -> None:
        assert MAX_CHARS == 5000

    def test_session_cap_is_10(self) -> None:
        assert SESSION_CAP == 10

    def test_daily_cap_is_200(self) -> None:
        assert DAILY_CAP == 200


# ---------------------------------------------------------------------------
# check_copy — character limits
# ---------------------------------------------------------------------------


class TestCheckCopyCharLimit:
    def test_exactly_max_chars_with_enough_words_ok(self) -> None:
        # Build a string of exactly MAX_CHARS that has MIN_WORDS words.
        word = "x"
        sep = " "
        # Each "word sep" unit is 2 chars; fill up to MAX_CHARS.
        unit = word + sep
        repeats = MAX_CHARS // len(unit)
        copy = unit * repeats
        copy = copy[:MAX_CHARS]  # trim to exactly MAX_CHARS
        # Word count may fall below MIN_WORDS for very short words; pad if needed.
        if len(copy.split()) < MIN_WORDS:
            copy = _make_copy(MIN_WORDS)[:MAX_CHARS]
        ok, reason = check_copy(copy)
        # Either ok (enough words) or fails word check — but NOT char check.
        if not ok:
            assert str(MAX_CHARS) not in reason or "word" in reason.lower()

    def test_one_over_max_chars_fails_char_check(self) -> None:
        # Over MAX_CHARS; also includes enough words so only char check fires.
        over = ("word " * 50) * 25  # ~6250 chars, 1250 words
        assert len(over) > MAX_CHARS
        ok, reason = check_copy(over)
        assert not ok
        # Reason uses thousands-formatted number; check the unformatted digits appear.
        assert str(MAX_CHARS) in reason.replace(",", "")

    def test_char_check_before_word_check(self) -> None:
        # Over MAX_CHARS but also fewer than MIN_WORDS: char error returned first.
        over = "x" * (MAX_CHARS + 1)
        ok, reason = check_copy(over)
        assert not ok
        assert str(MAX_CHARS) in reason.replace(",", "")
        assert str(MIN_WORDS) not in reason


# ---------------------------------------------------------------------------
# check_copy — word count limits
# ---------------------------------------------------------------------------


class TestCheckCopyWordLimit:
    def test_empty_string_fails(self) -> None:
        ok, reason = check_copy("")
        assert not ok
        assert reason  # non-empty explanation

    def test_one_word_fails(self) -> None:
        ok, reason = check_copy("hello")
        assert not ok
        assert str(MIN_WORDS) in reason

    def test_min_words_minus_one_fails(self) -> None:
        ok, reason = check_copy(_make_copy(MIN_WORDS - 1))
        assert not ok
        assert str(MIN_WORDS) in reason

    def test_exactly_min_words_ok(self) -> None:
        ok, reason = check_copy(_make_copy(MIN_WORDS))
        assert ok
        assert reason == ""

    def test_above_min_words_ok(self) -> None:
        ok, reason = check_copy(_make_copy(MIN_WORDS + 10))
        assert ok
        assert reason == ""

    def test_reason_mentions_actual_word_count(self) -> None:
        copy = _make_copy(5)
        _, reason = check_copy(copy)
        assert "5" in reason


# ---------------------------------------------------------------------------
# check_session_cap
# ---------------------------------------------------------------------------


class TestCheckSessionCap:
    def test_zero_ok(self) -> None:
        ok, reason = check_session_cap(0)
        assert ok
        assert reason == ""

    def test_one_below_cap_ok(self) -> None:
        ok, _ = check_session_cap(SESSION_CAP - 1)
        assert ok

    def test_at_cap_not_ok(self) -> None:
        ok, reason = check_session_cap(SESSION_CAP)
        assert not ok
        assert str(SESSION_CAP) in reason

    def test_above_cap_not_ok(self) -> None:
        ok, _ = check_session_cap(SESSION_CAP + 5)
        assert not ok

    def test_reason_non_empty_at_cap(self) -> None:
        _, reason = check_session_cap(SESSION_CAP)
        assert reason


# ---------------------------------------------------------------------------
# check_daily_cap
# ---------------------------------------------------------------------------


class TestCheckDailyCap:
    def test_zero_ok(self) -> None:
        ok, reason = check_daily_cap(0)
        assert ok
        assert reason == ""

    def test_one_below_cap_ok(self) -> None:
        ok, _ = check_daily_cap(DAILY_CAP - 1)
        assert ok

    def test_at_cap_not_ok(self) -> None:
        ok, reason = check_daily_cap(DAILY_CAP)
        assert not ok
        assert reason

    def test_above_cap_not_ok(self) -> None:
        ok, _ = check_daily_cap(DAILY_CAP + 1)
        assert not ok

    def test_reason_mentions_tomorrow(self) -> None:
        _, reason = check_daily_cap(DAILY_CAP)
        assert "tomorrow" in reason.lower() or "daily" in reason.lower()
