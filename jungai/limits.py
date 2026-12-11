"""
Input limits and rate-cap functions for the JungAI Streamlit app.

MIN_WORDS / MAX_CHARS are mirrored in the UI counter so the Analyze button
can disable itself before the pipeline is called.

Per-session cap:  SESSION_CAP analyses — the caller passes
                  st.session_state["analysis_count"] as a plain int.
Shared daily cap: DAILY_CAP analyses across all sessions — the caller passes
                  the count from a st.cache_resource dict as a plain int.

Keeping this module free of Streamlit imports means it is unit-testable
without a running server and importable by the pipeline if needed.
"""

MIN_WORDS: int = 40
MAX_CHARS: int = 5000
SESSION_CAP: int = 10
DAILY_CAP: int = 200


def check_copy(text: str) -> tuple[bool, str]:
    """
    Check character and word-count limits on the pasted copy.

    Character check comes first so an absurdly long paste fails fast.

    Returns:
        (ok, reason) — ok is True when the text is within limits.
        reason is a user-facing explanation when ok is False, empty string when ok is True.
    """
    chars = len(text)
    if chars > MAX_CHARS:
        return False, (
            f"Paste is {chars:,} characters — please trim to {MAX_CHARS:,} or fewer."
        )
    words = len(text.split())
    if words < MIN_WORDS:
        return False, (
            f"Paste is {words} word(s) — add more copy to reach the {MIN_WORDS}-word minimum."
        )
    return True, ""


def check_session_cap(count: int) -> tuple[bool, str]:
    """
    Check whether the per-session analysis cap has been reached.

    Args:
        count: Number of analyses already completed this session
               (st.session_state["analysis_count"] in the app).

    Returns:
        (ok, reason)
    """
    if count >= SESSION_CAP:
        return False, (
            f"You've reached the {SESSION_CAP}-analysis limit for this session. "
            "Open a new tab to continue."
        )
    return True, ""


def check_daily_cap(count: int) -> tuple[bool, str]:
    """
    Check whether the shared daily analysis cap has been reached.

    Args:
        count: Total analyses run today across all sessions
               (from a st.cache_resource counter in the app).

    Returns:
        (ok, reason)
    """
    if count >= DAILY_CAP:
        return False, "Daily analysis limit reached. Please try again tomorrow."
    return True, ""
