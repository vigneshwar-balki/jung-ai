"""
Reusable Streamlit UI fragments for the JungAI app.

result_label(label)
    Renders the VoiceLabel as a styled H2 heading.

confidence_bar(score, band, reason)
    Renders a labelled progress bar for an archetype score plus the
    confidence band name and its reason sentence as a caption.

phrase_excerpt(copy_text, spans)
    Renders the pasted copy as inline HTML with verified evidence phrases
    underlined and labelled A, B, C … in order of appearance.

Accessibility contract:
  - Underline + letter tag together mark each phrase (never colour alone).
  - Each <span> carries an aria-label naming the letter and the phrase text.
  - The letter <sup> is aria-hidden so screen readers don't double-announce.
"""

import html
from string import ascii_uppercase

import streamlit as st

from jungai.schema import ConfidenceBand, EvidenceSpan, VoiceLabel


# ---------------------------------------------------------------------------
# result_label
# ---------------------------------------------------------------------------


def result_label(label: VoiceLabel) -> None:
    """Render the voice label as an H2 heading."""
    st.markdown(
        f"<h2>{html.escape(label.value)}</h2>",
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# confidence_bar
# ---------------------------------------------------------------------------

_BAND_TEXT: dict[ConfidenceBand, str] = {
    ConfidenceBand.HIGH: "High confidence",
    ConfidenceBand.MEDIUM: "Medium confidence",
    ConfidenceBand.LOW: "Low confidence",
}


def confidence_bar(score: int, band: ConfidenceBand, reason: str) -> None:
    """
    Render a labelled progress bar for an archetype score.

    The bar shows the raw score (0–100); band name and reason appear as a
    caption below it.
    """
    clamped = max(0, min(100, score))
    st.progress(clamped / 100, text=f"Score: {clamped} / 100")
    st.caption(f"{_BAND_TEXT[band]} — {html.escape(reason)}")


# ---------------------------------------------------------------------------
# phrase_excerpt
# ---------------------------------------------------------------------------


def phrase_excerpt(copy_text: str, spans: list[EvidenceSpan]) -> None:
    """
    Render copy_text with verified evidence phrases underlined and tagged A, B, …

    Phrases are matched as verbatim substrings of copy_text (first occurrence).
    Overlapping matches are skipped.  Unique phrases are lettered in
    first-appearance order across the spans list.

    If spans is empty the copy is rendered as plain escaped text.
    """
    if not spans:
        st.markdown(
            f'<p style="white-space:pre-wrap;">{html.escape(copy_text)}</p>',
            unsafe_allow_html=True,
        )
        return

    # Assign A, B, C … to unique phrases in first-appearance order.
    letter_map: dict[str, str] = {}
    next_idx = 0
    for span in spans:
        if span.phrase not in letter_map and next_idx < len(ascii_uppercase):
            letter_map[span.phrase] = ascii_uppercase[next_idx]
            next_idx += 1

    # Collect (start, end, letter) for each phrase's first occurrence.
    intervals: list[tuple[int, int, str]] = []
    for phrase, letter in letter_map.items():
        pos = copy_text.find(phrase)
        if pos >= 0:
            intervals.append((pos, pos + len(phrase), letter))

    # Sort by start; drop any that overlap an already-accepted interval.
    intervals.sort()
    accepted: list[tuple[int, int, str]] = []
    for start, end, letter in intervals:
        if accepted and start < accepted[-1][1]:
            continue
        accepted.append((start, end, letter))

    # Build the HTML output piece by piece.
    parts: list[str] = []
    cursor = 0
    for start, end, letter in accepted:
        parts.append(html.escape(copy_text[cursor:start]))
        phrase_safe = html.escape(copy_text[start:end])
        aria = html.escape(f"Evidence phrase {letter}: {copy_text[start:end]}")
        parts.append(
            f'<span style="text-decoration:underline;" aria-label="{aria}">'
            f"{phrase_safe}"
            f'<sup aria-hidden="true">{letter}</sup>'
            f"</span>"
        )
        cursor = end
    parts.append(html.escape(copy_text[cursor:]))

    markup = (
        '<p style="white-space:pre-wrap;line-height:1.75;font-size:0.95rem;">'
        + "".join(parts)
        + "</p>"
    )
    st.markdown(markup, unsafe_allow_html=True)
