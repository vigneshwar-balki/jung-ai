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
import math
import re
from pathlib import Path
from string import ascii_uppercase

import streamlit as st

from jungai.archetypes import ARCHETYPES, GROUP_BY_NAME
from jungai.schema import Archetype, ConfidenceBand, EvidenceSpan, VoiceLabel


# ---------------------------------------------------------------------------
# build_style_tag — pure, no Streamlit dependency
# ---------------------------------------------------------------------------


def _minify_css(css: str) -> str:
    """Strip comments, @import rules, and collapse whitespace to ONE line.

    Why this must be a true single line:
      st.markdown(unsafe_allow_html=True) passes the string through
      Streamlit's Markdown renderer before inserting it into the page.
      Any newline is treated as a paragraph break, so multi-line CSS
      leaks out of the <style> tag and renders as visible page text —
      the exact bug seen on Streamlit Cloud.

    Why @import is removed:
      Inter is now loaded via config.toml (font = "Inter:...GFontsURL"),
      so the @import inside the CSS is redundant.  More importantly,
      @import url(...) inside an st.markdown injection can confuse
      Streamlit Cloud's HTML sanitiser, causing the whole <style> block
      to be dropped or rendered as text.

    Steps (order matters):
      1. Remove /* ... */ block comments — DOTALL so they span lines.
      2. Remove @import ... ; rules — font loaded from config.toml.
      3. Collapse every whitespace run (spaces, tabs, newlines) to one space.
      4. Strip leading/trailing whitespace.
    """
    no_comments = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    no_imports  = re.sub(r"@import\s+[^;]+;", "", no_comments)
    return re.sub(r"\s+", " ", no_imports).strip()


def build_style_tag(css: str) -> str:
    """Return css wrapped in a single-line <style> tag for st.markdown injection.

    Strips comments, removes @import rules, and collapses all whitespace so
    the entire output is ONE line.  Streamlit's Markdown renderer treats any
    newline as a paragraph break, so a multi-line string would render the CSS
    as visible page text instead of applying it as styles.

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
        "body{margin:0;padding:0;display:flex;align-items:center;height:38px;}"
        "#jung-copy-btn{"
        "font-family:'Inter',system-ui,sans-serif;"
        "font-size:14px;font-weight:600;"
        "padding:6px 16px;"
        "height:38px;box-sizing:border-box;"
        "background:#ffffff;color:#1a1a1a;"
        "border:1px solid #1a1a1a;border-radius:0;"
        "cursor:pointer;white-space:nowrap;"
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
    _components.html(snippet, height=38)


# ---------------------------------------------------------------------------
# build_archetype_wheel_svg / archetype_wheel
# ---------------------------------------------------------------------------


def build_archetype_wheel_svg(
    scores: dict,
    primary_archetype: "Archetype | None" = None,
    secondary_archetype: "Archetype | None" = None,
    *,
    max_r: int = 150,
    label_r: int = 182,
    cx: int = 220,
    cy: int = 220,
) -> str:
    """Build an inline SVG archetype wheel (radar/spoke chart).

    Pure function — no Streamlit dependency.

    Spokes follow the ARCHETYPES fixed order and are never re-sorted.
    Spoke length = max_r * score / 100.
    Primary archetype → #1a1a1a, secondary → #8a8780, others → #d9d6cf.
    Labels on every spoke.  Accessible via <title>/<desc> and a visually-
    hidden table of all 12 scores.  Scales to 100% width on mobile via
    width="100%" on the SVG root.

    Returns an HTML string: a positioned <div> containing the SVG and the
    hidden table.
    """
    n = len(ARCHETYPES)
    vw = cx * 2   # 440
    vh = cy * 2   # 440

    # Concentric reference rings at 25 / 50 / 75 / 100 % of max_r.
    rings: list[str] = []
    for pct in [25, 50, 75, 100]:
        r = max_r * pct / 100
        stroke_col = "#1a1a1a" if pct == 100 else "#d9d6cf"
        sw = "0.75" if pct == 100 else "0.5"
        rings.append(
            f'<circle cx="{cx}" cy="{cy}" r="{r:.1f}" '
            f'fill="none" stroke="{stroke_col}" stroke-width="{sw}"/>'
        )

    # Spoke axis guide-lines (full max_r length, very light, drawn first).
    axes: list[str] = []
    for i in range(n):
        angle_rad = math.radians(-90 + i * 360 / n)
        ax = cx + max_r * math.cos(angle_rad)
        ay = cy + max_r * math.sin(angle_rad)
        axes.append(
            f'<line x1="{cx}" y1="{cy}" x2="{ax:.2f}" y2="{ay:.2f}" '
            f'stroke="#ece9e3" stroke-width="0.5"/>'
        )

    spokes: list[str] = []
    labels_svg: list[str] = []
    table_rows: list[str] = []

    for i, archetype_def in enumerate(ARCHETYPES):
        try:
            arch_enum = Archetype(archetype_def.name)
        except ValueError:
            continue

        score = max(0, min(100, scores.get(arch_enum, 0)))
        angle_rad = math.radians(-90 + i * 360 / n)

        if primary_archetype is not None and arch_enum == primary_archetype:
            stroke_col, sw, dot_r = "#1a1a1a", "3", "4"
        elif secondary_archetype is not None and arch_enum == secondary_archetype:
            stroke_col, sw, dot_r = "#8a8780", "2", "3"
        else:
            stroke_col, sw, dot_r = "#d9d6cf", "1.5", "2.5"

        spoke_len = max_r * score / 100
        ex = cx + spoke_len * math.cos(angle_rad)
        ey = cy + spoke_len * math.sin(angle_rad)

        spokes.append(
            f'<line x1="{cx}" y1="{cy}" x2="{ex:.2f}" y2="{ey:.2f}" '
            f'stroke="{stroke_col}" stroke-width="{sw}" stroke-linecap="round"/>'
        )
        if score > 0:
            spokes.append(
                f'<circle cx="{ex:.2f}" cy="{ey:.2f}" r="{dot_r}" '
                f'fill="{stroke_col}"/>'
            )

        # Label: text-anchor depends on which side of the wheel.
        # Label colour uses the archetype's motivation-group ink so the
        # grouping is visible on the wheel without relying on color alone
        # (the group name is always readable in the reference screen).
        lx = cx + label_r * math.cos(angle_rad)
        ly = cy + label_r * math.sin(angle_rad)
        cos_a = math.cos(angle_rad)
        anchor = "start" if cos_a > 0.15 else ("end" if cos_a < -0.15 else "middle")
        name_safe = html.escape(archetype_def.name)
        group_info = GROUP_BY_NAME.get(getattr(archetype_def, "group", ""))
        label_fill = group_info.ink if group_info else "#4a4a4a"

        labels_svg.append(
            f'<text x="{lx:.2f}" y="{ly:.2f}" '
            f'font-family="Inter, system-ui, sans-serif" font-size="11" '
            f'fill="{label_fill}" text-anchor="{anchor}" dominant-baseline="middle">'
            f'{name_safe}'
            f'</text>'
        )

        table_rows.append(
            f'<tr><td>{name_safe}</td>'
            f'<td>{html.escape(str(score))}</td></tr>'
        )

    svg_body = "".join(rings) + "".join(axes) + "".join(spokes) + "".join(labels_svg)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vw} {vh}" '
        f'width="100%" style="max-width:{vw}px;display:block;" '
        f'role="img" aria-labelledby="jungai-wheel-title" '
        f'aria-describedby="jungai-wheel-desc">'
        f'<title id="jungai-wheel-title">Archetype voice wheel</title>'
        f'<desc id="jungai-wheel-desc">Radar chart of all 12 archetype scores. '
        f'Primary archetype shown in black, secondary in grey.</desc>'
        + svg_body
        + '</svg>'
    )

    # Visually-hidden table: provides all 12 scores to screen readers.
    hidden_table = (
        '<table aria-label="Archetype scores" '
        'style="position:absolute;width:1px;height:1px;overflow:hidden;'
        'clip:rect(0,0,0,0);white-space:nowrap;border:0;">'
        '<thead><tr><th>Archetype</th><th>Score out of 100</th></tr></thead>'
        '<tbody>'
        + "".join(table_rows)
        + '</tbody></table>'
    )

    return (
        '<div style="position:relative;margin:16px auto;max-width:420px;">'
        + svg
        + hidden_table
        + '</div>'
    )


def archetype_wheel(
    scores: dict,
    primary_archetype: "Archetype | None" = None,
    secondary_archetype: "Archetype | None" = None,
) -> None:
    """Render the archetype voice wheel on the result screen."""
    st.markdown(
        build_archetype_wheel_svg(scores, primary_archetype, secondary_archetype),
        unsafe_allow_html=True,
    )
