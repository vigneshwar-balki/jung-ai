"""
Reusable Streamlit UI fragments for the JungAI app.

build_style_tag(css)
    Pure helper: wraps a CSS string in a <style> tag ready for injection.
    No Streamlit dependency — importable and testable without a running server.

result_label(label)
    Renders the VoiceLabel as a styled pill badge.

confidence_bar(score, band, reason, *, rank)
    Renders a custom HTML score bar for an archetype.

phrase_excerpt(copy_text, spans)
    Renders the pasted copy as inline HTML with verified evidence phrases
    underlined and labelled A, B, C … in order of appearance.

Accessibility contract:
  - Underline + letter tag together mark each phrase (never colour alone).
  - Each <span> carries an aria-label naming the letter and the phrase text.
  - The letter <sup> is aria-hidden so screen readers don't double-announce.
"""

import html
import json
import re
from pathlib import Path
from string import ascii_uppercase

import streamlit as st

from jungai.schema import ConfidenceBand, EvidenceSpan, VoiceLabel


# ---------------------------------------------------------------------------
# build_style_tag — pure, no Streamlit dependency
# ---------------------------------------------------------------------------


def _minify_css(css: str) -> str:
    """Strip comments and collapse whitespace so the CSS is a single line.

    Why: st.markdown processes content between <style> tags as Markdown.
    CSS block comments (/* ... */) become Markdown bullets; indented rules
    become code blocks; newlines create paragraphs.  Removing comments and
    collapsing all whitespace runs to a single space produces one flat line
    that Markdown cannot misinterpret as structured text.

    Steps (order matters):
      1. Remove /* ... */ comments — non-greedy, DOTALL so they span lines.
      2. Collapse every whitespace run (spaces, tabs, newlines) to one space.
      3. Strip leading/trailing whitespace.
    """
    no_comments = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    return re.sub(r"\s+", " ", no_comments).strip()


def build_style_tag(css: str) -> str:
    """Return minified css wrapped in a <style> tag for st.markdown injection.

    Minifies before wrapping so the injected string is one line with no
    newlines or comments that Markdown could interpret as bullets or code
    blocks (see _minify_css for the full explanation).

    Pure function — no Streamlit calls, no I/O.
    """
    return f"<style>{_minify_css(css)}</style>"


def load_theme_tag(css_path: Path) -> str | None:
    """Read the CSS file at css_path and return it wrapped in a <style> tag.

    Returns None when the file does not exist so the caller can skip the
    injection gracefully rather than raising.
    """
    if not css_path.is_file():
        return None
    css = css_path.read_text(encoding="utf-8")
    return build_style_tag(css)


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


def confidence_bar(
    score: int,
    band: ConfidenceBand | None = None,
    reason: str = "",
    *,
    rank: str = "primary",
) -> None:
    """Render a custom HTML score bar for an archetype.

    Args:
        score:  Archetype median score, 0–100.
        band:   Confidence band.  When provided (primary archetype), the band
                name and reason sentence are shown below the bar.
        reason: Code-generated reason sentence (design doc §8.4).
        rank:   "primary" → data-fill (#1a1a1a); "secondary" → data-fill-secondary (#8a8780).
                Controls bar colour only; does not affect whether band text is shown.

    Design doc §11.2: "Rank=Top uses data-fill, Rank=Second uses data-fill-secondary."
    White bar track keeps secondary bar above the 3:1 non-text contrast threshold
    (design doc §11.5 — data-fill-secondary on bg-muted is 2.98:1, just below; on
    white it clears 3:1).
    """
    clamped = max(0, min(100, score))
    css_fill = "jungai-score-fill--primary" if rank == "primary" else "jungai-score-fill--secondary"

    band_html = ""
    if band is not None:
        band_text = html.escape(f"{_BAND_TEXT[band]} — {reason}")
        band_html = f'<div class="jungai-band-label">{band_text}</div>'

    st.markdown(
        f'<div class="jungai-score-bar" role="img" aria-label="Score {clamped} out of 100">'
        f'  <div class="jungai-score-label">Score: {clamped} / 100</div>'
        f'  <div class="jungai-score-track">'
        f'    <div class="{html.escape(css_fill)} jungai-score-fill" style="width:{clamped}%"></div>'
        f"  </div>"
        f"{band_html}"
        f"</div>",
        unsafe_allow_html=True,
    )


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


# ---------------------------------------------------------------------------
# copy_to_clipboard
# ---------------------------------------------------------------------------


def copy_to_clipboard(text: str, label: str = "Copy results") -> None:
    """Render a button that copies *text* to the clipboard and shows 'Copied!'.

    Rendered inside a fixed-height iframe via st.components.v1.html so the
    JavaScript executes in a real browser context.  The button style matches
    the secondary button tokens from theme.css (white bg, #1a1a1a border,
    square corners, Inter font, 14px/600 weight).

    Clipboard write uses the modern navigator.clipboard API where available,
    with a document.execCommand fallback for HTTP contexts.
    """
    import streamlit.components.v1 as _components

    text_js = json.dumps(text)      # handles newlines, quotes, unicode
    label_js = json.dumps(label)
    label_safe = html.escape(label)

    snippet = (
        "<!DOCTYPE html><html><head><style>"
        "@import url('https://fonts.googleapis.com/css2?family=Inter:wght@600&display=swap');"
        "body{margin:0;padding:4px 0;}"
        "#jung-copy-btn{"
        "font-family:'Inter',system-ui,sans-serif;"
        "font-size:14px;font-weight:600;"
        "padding:6px 16px;"
        "background:#ffffff;color:#1a1a1a;"
        "border:1px solid #1a1a1a;border-radius:0;"
        "cursor:pointer;"
        "}"
        "#jung-copy-btn:hover{background:#f7f5f0;}"
        "</style></head><body>"
        f'<button id="jung-copy-btn" onclick="doCopy()">{label_safe}</button>'
        "<script>"
        f"var _lbl={label_js};"
        f"var _txt={text_js};"
        "function doCopy(){"
        "var btn=document.getElementById('jung-copy-btn');"
        "if(navigator.clipboard&&window.isSecureContext){"
        "navigator.clipboard.writeText(_txt).then(function(){_ok(btn);});"
        "}else{"
        "var ta=document.createElement('textarea');"
        "ta.value=_txt;ta.style.position='fixed';ta.style.opacity='0';"
        "document.body.appendChild(ta);ta.focus();ta.select();"
        "try{document.execCommand('copy');}catch(e){}"
        "document.body.removeChild(ta);_ok(btn);"
        "}"
        "}"
        "function _ok(btn){"
        "btn.textContent='Copied!';"
        "setTimeout(function(){btn.textContent=_lbl;},2000);"
        "}"
        "</script></body></html>"
    )
    _components.html(snippet, height=44)
