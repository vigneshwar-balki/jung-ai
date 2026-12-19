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

_LABEL_CSS_CLASS: dict[VoiceLabel, str] = {
    VoiceLabel.SINGLE: "jungai-label--single",
    VoiceLabel.MIXED: "jungai-label--mixed",
    VoiceLabel.CONFUSED: "jungai-label--confused",
    VoiceLabel.NOT_ENOUGH_SIGNAL: "jungai-label--not-enough-signal",
}


def result_label(label: VoiceLabel) -> None:
    """Render the voice label as a styled pill badge.

    Uses CSS classes defined in app/ui/theme.css — four variants:
    Single (inverse fill), Mixed (outline), Confused (muted), Not enough signal (muted).
    Text is ARIA role="status" so screen readers announce the result.
    """
    css_class = _LABEL_CSS_CLASS.get(label, "jungai-label--confused")
    st.markdown(
        f'<p><span class="jungai-label {html.escape(css_class)}" role="status">'
        f"{html.escape(label.value)}"
        f"</span></p>",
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

    # Collect unique phrases and find their first position in the copy.
    seen: set[str] = set()
    candidates: list[tuple[int, int, str]] = []  # (start, end, phrase)
    for span in spans:
        if span.phrase not in seen:
            seen.add(span.phrase)
            pos = copy_text.find(span.phrase)
            if pos >= 0:
                candidates.append((pos, pos + len(span.phrase), span.phrase))

    # Remove phrases that are entirely contained within a longer candidate —
    # the longer phrase is strictly more informative and should take the tag.
    phrases_in_candidates = {phrase for _, _, phrase in candidates}
    candidates = [
        (s, e, p)
        for s, e, p in candidates
        if not any(
            other != p and p in other
            for other in phrases_in_candidates
        )
    ]

    # Sort by position in copy, then by length descending so the longer phrase
    # wins when two start at the same offset.
    candidates.sort(key=lambda t: (t[0], -(t[1] - t[0])))

    # Drop remaining overlaps (keep the earlier / longer one already sorted).
    accepted_phrases: list[tuple[int, int, str]] = []
    for start, end, phrase in candidates:
        if accepted_phrases and start < accepted_phrases[-1][1]:
            continue
        accepted_phrases.append((start, end, phrase))

    # Assign A, B, C … in position order (order of appearance in the copy).
    accepted: list[tuple[int, int, str]] = [
        (s, e, ascii_uppercase[i])
        for i, (s, e, _) in enumerate(accepted_phrases)
        if i < len(ascii_uppercase)
    ]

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
