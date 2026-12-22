# streamlit_app.py
#
# Entry point for Streamlit Cloud deployment.
#
# Why this file lives at the repo root:
#   Streamlit Cloud adds the directory containing the entry file to sys.path.
#   Placing this file at the repo root means `import jungai` and `import app`
#   both resolve without any path manipulation — the same layout that works
#   for local `streamlit run streamlit_app.py`.

import base64
import datetime
import html
import os
from pathlib import Path

import streamlit as st

from app.ui.components import (
    archetype_wheel,
    build_style_tag,
    confidence_bar,
    copy_to_clipboard,
    load_theme_tag,
    phrase_excerpt,
    result_label,
)
from jungai.client import AuthError, BudgetExceeded, RateLimited, get_client
from jungai.limits import (
    DAILY_CAP,
    MAX_CHARS,
    MIN_WORDS,
    SESSION_CAP,
    check_copy,
    check_daily_cap,
    check_session_cap,
)
from jungai.archetypes import ARCHETYPES, GROUP_BY_NAME, MOTIVATION_GROUPS
from jungai.pipeline import AnalysisFailed, analyze
from jungai.schema import AnalysisRequest, Archetype, ConfidenceBand, VoiceLabel

# ---------------------------------------------------------------------------
# Site URL placeholder — replace with real URL before launch.
# ---------------------------------------------------------------------------
_SITE_URL = "#"

_MARK_PATH = Path(__file__).parent / "app" / "ui" / "logo-mark.svg"


@st.cache_resource
def _logo_mark_uri() -> str:
    """Return logo-mark.svg as a base64 data URI (cached across reruns)."""
    if not _MARK_PATH.is_file():
        return ""
    return "data:image/svg+xml;base64," + base64.b64encode(
        _MARK_PATH.read_bytes()
    ).decode()


# ---------------------------------------------------------------------------
# Shared daily counter — resets at midnight, shared across all sessions.
# st.cache_resource keeps this dict alive across reruns in the same process.
# ---------------------------------------------------------------------------


@st.cache_resource
def _daily_counter() -> dict:
    """Single mutable dict shared across all Streamlit sessions."""
    return {"date": str(datetime.date.today()), "count": 0}


def _daily_count() -> int:
    ctr = _daily_counter()
    if ctr["date"] != str(datetime.date.today()):
        ctr["date"] = str(datetime.date.today())
        ctr["count"] = 0
    return ctr["count"]


def _increment_daily() -> None:
    ctr = _daily_counter()
    today = str(datetime.date.today())
    if ctr["date"] != today:
        ctr["date"] = today
        ctr["count"] = 0
    ctr["count"] += 1


# ---------------------------------------------------------------------------
# Sample copy texts — used by the "Try a sample" buttons on the Paste screen.
#
# Chosen to exercise four distinct result paths:
#   MAYA  — Maya's consulting brand copy (Figma wireframe specifies this sample);
#            Hero-toned voice that typically scores Single or Mixed → Hero/Sage.
#   LINKEDIN — A personal LinkedIn About section in an Explorer voice.
#   SINGLE — Outdoor gear brand in an Explorer Single voice (~65 words, clear lead).
#   MIXED  — Fitness-tech brand where Hero and Magician compete (~68 words).
#   SHORT  — A returns policy (< MIN_WORDS) demonstrating Not enough signal.
# ---------------------------------------------------------------------------

_SAMPLE_MAYA = (
    "Twenty years working with brand teams taught me that content problems are "
    "usually identity problems. When AI-generated posts swing from playful to "
    "authoritative in the same week, the brand isn't confused — the team is. "
    "Jung AI gives you a reading of your copy against all twelve archetypal "
    "voices, so you know whether it sounds like you, not just whether it "
    "sounds good."
)

_SAMPLE_LINKEDIN = (
    "I spend my days helping people figure out what they actually want to do "
    "with their lives — then finding the courage to go do it. For fifteen years "
    "I've worked as a career coach, mostly with people at a crossroads: changing "
    "industries, returning after a break, or stepping into leadership for the "
    "first time. I believe the best career advice is the kind that makes you "
    "stop waiting for permission. My clients don't just find new jobs. They "
    "find themselves."
)

_SAMPLE_SINGLE = (
    "We make gear for the long haul. Every jacket is designed for the trail, "
    "the summit and the descent — built to last years, not seasons. We test in "
    "the backcountry so you don't have to guess. The planet is our only "
    "customer, and we answer to it first. If it isn't essential, we don't make "
    "it. If we make it, it endures."
)

_SAMPLE_MIXED = (
    "You were built to push further. Our technology doesn't just track your "
    "performance — it transforms it. Whether you're crossing a finish line for "
    "the first time or chasing a personal record, every tool we make exists to "
    "help you do what you thought was impossible. The body is capable of more "
    "than the mind believes. We build the technology to prove it."
)

_SAMPLE_SHORT = (
    "Free returns on all orders within 30 days. Items must be in their original "
    "condition with tags attached. Contact our support team to initiate a return. "
    "Refunds are processed within five to seven business days."
)


# ---------------------------------------------------------------------------
# Copy type options — depend on whose_brand (PRD §4.1).
# Personal track: six personal-brand contexts.
# Organization track: five brand contexts.
# Sample buttons set a matching option so the selectbox always shows a
# valid value after the sample is loaded.
# ---------------------------------------------------------------------------

_COPY_TYPE_OPTIONS: dict[str, list[str]] = {
    "personal": [
        "LinkedIn headline",
        "LinkedIn About",
        "Résumé summary",
        "Portfolio bio",
        "Cover letter",
        "Social post",
    ],
    "organization": [
        "Website",
        "Ad",
        "Social post",
        "Mission statement",
        "Email",
    ],
}


# ---------------------------------------------------------------------------
# Session state initialisation
# ---------------------------------------------------------------------------


def _init() -> None:
    defaults: dict = {
        "screen": "paste",
        "copy_text": "",
        "whose_brand": "organization",
        "copy_type": "",
        "brand_name": "",
        "intended_archetype": None,
        "result": None,
        "error_msg": None,
        "analysis_count": 0,
        "reference_from": "paste",  # which screen to return to from reference
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val


# ---------------------------------------------------------------------------
# Tool header — shared across all tool screens
# ---------------------------------------------------------------------------

_STEP_LABELS: dict[str, str] = {
    "paste":      "Step 1 of 3: Paste",
    "analyzing":  "Step 2 of 3: Analyzing",
    "result":     "Step 3 of 3: Result",
    "reference":  "Archetype reference",
    "error":      "Step 1 of 3: Paste",
}


def _tool_header(screen: str) -> None:
    """Render the Figma tool header: logo mark · 'JungAI' · step label · Back to site."""
    step_label = _STEP_LABELS.get(screen, "")
    uri = _logo_mark_uri()
    if uri:
        logo_img = (
            f'<img src="{uri}" width="32" height="32" alt="" aria-hidden="true"'
            f' style="vertical-align:middle;margin-right:6px;">'
        )
    else:
        logo_img = ""
    st.markdown(
        f'<div class="jungai-tool-header">'
        f'  <span class="jungai-tool-header__brand">{logo_img}JungAI</span>'
        f'  <span class="jungai-tool-header__step">{html.escape(step_label)}</span>'
        f'  <a class="jungai-tool-header__back" href="{_SITE_URL}">Back to site</a>'
        f'</div>',
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Screen: paste
# ---------------------------------------------------------------------------


def _screen_paste() -> None:
    _tool_header("paste")

    # Title + intro (Figma exact strings)
    st.title("What archetype does your copy express?")
    st.write(
        "Paste copy and JungAI will score it against all 12 archetypes. "
        "It works for personal and organizational brands."
    )
    if st.button("What are the 12 archetypes?", key="ref_from_paste_top", type="tertiary"):
        st.session_state["reference_from"] = "paste"
        st.session_state["screen"] = "reference"
        st.rerun()

    st.divider()

    # --- Main form column + side panel ---
    form_col, side_col = st.columns([2, 1], gap="large")

    with form_col:
        # Whose brand? — Figma labels
        whose_brand: str = st.radio(
            "Whose brand?",
            options=["personal", "organization"],
            format_func=lambda v: "Me (personal brand)" if v == "personal" else "My organization",
            index=0 if st.session_state["whose_brand"] == "personal" else 1,
            horizontal=True,
            help="The questions are worded for your choice. The scoring is the same for both.",
        )
        st.caption("The questions are worded for your choice. The scoring is the same for both.")

        # What are you testing? — Copy available; rest planned
        st.markdown("**What are you testing?**")
        st.markdown(
            '<div class="jungai-panel-muted" style="margin-bottom:8px;">'
            '<label style="display:block;margin-bottom:4px;">'
            '<input type="radio" checked disabled style="margin-right:6px;">Copy</label>'
            '<label style="display:block;color:#8a8780;margin-bottom:2px;">'
            '<input type="radio" disabled style="margin-right:6px;">Images &nbsp;<em>· Planned</em></label>'
            '<label style="display:block;color:#8a8780;margin-bottom:2px;">'
            '<input type="radio" disabled style="margin-right:6px;">Visual identity &nbsp;<em>· Planned</em></label>'
            '<label style="display:block;color:#8a8780;">'
            '<input type="radio" disabled style="margin-right:6px;">Video and sound &nbsp;<em>· Planned</em></label>'
            '</div>',
            unsafe_allow_html=True,
        )
        st.caption(
            "Copy is available now. Images, visual identity, and video and sound are planned."
        )

        # Name field
        brand_name: str = st.text_input(
            "Name",
            value=st.session_state["brand_name"],
            placeholder="Your name, or your company or product",
        )

        # What kind of copy is it? — Figma label + per-track helper
        _ct_options = _COPY_TYPE_OPTIONS[whose_brand]
        _ct_current = st.session_state["copy_type"]
        _ct_idx = _ct_options.index(_ct_current) if _ct_current in _ct_options else 0
        copy_type: str = st.selectbox(
            "What kind of copy is it?",
            options=_ct_options,
            index=_ct_idx,
            help=(
                "Me: LinkedIn headline or About section, résumé summary, portfolio bio, "
                "cover letter. My organization: website, ad, social post, mission statement, email."
            ),
        )

        # Paste your copy + counter
        copy_text: str = st.text_area(
            "Paste your copy",
            value=st.session_state["copy_text"],
            height=200,
            placeholder="Paste text here",
        )
        char_count = len(copy_text)
        if char_count > MAX_CHARS:
            st.markdown(
                f'<span style="color:var(--color-accent,#7a0000);font-size:0.875rem;">'
                f"{char_count:,} / {MAX_CHARS:,}"
                f"</span>",
                unsafe_allow_html=True,
            )
        else:
            st.caption(f"{char_count:,} / {MAX_CHARS:,}")

        # Which archetype do you intend? — Figma label + "Not sure / skip"
        archetype_options: list[Archetype | None] = [None] + list(Archetype)
        archetype_labels: list[str] = ["Not sure / skip"] + [a.value for a in Archetype]
        current_intended = st.session_state["intended_archetype"]
        try:
            intended_index = archetype_options.index(current_intended)
        except ValueError:
            intended_index = 0

        intended_sel: int = st.selectbox(
            "Which archetype do you intend? (optional)",
            options=range(len(archetype_options)),
            format_func=lambda i: archetype_labels[i],
            index=intended_index,
        )
        intended_archetype: Archetype | None = archetype_options[intended_sel]
        # Quiz link — disabled until quiz is built
        st.caption("Not sure? Take the quiz — coming soon")

        # Limit checks
        copy_ok, copy_reason = check_copy(copy_text)
        session_ok, session_reason = check_session_cap(st.session_state["analysis_count"])
        daily_ok, daily_reason = check_daily_cap(_daily_count())
        disabled = not (copy_ok and session_ok and daily_ok)

        if not session_ok:
            st.warning(session_reason)
        elif not daily_ok:
            st.warning(daily_reason)
        elif copy_text.strip() and not copy_ok:
            st.warning(copy_reason)

        if st.button("Analyze my copy", disabled=disabled, type="primary"):
            st.session_state.update(
                {
                    "screen": "analyzing",
                    "copy_text": copy_text,
                    "whose_brand": whose_brand,
                    "copy_type": copy_type,
                    "brand_name": brand_name,
                    "intended_archetype": intended_archetype,
                    "error_msg": None,
                    "result": None,
                }
            )
            st.rerun()

        st.caption("Personal copy isn't saved.")

    with side_col:
        st.markdown("**What to paste**")
        st.markdown(
            "Use real, published copy. More text gives a clearer read; "
            "very short copy may not carry enough signal."
        )
        st.caption("Try a sample:")
        if st.button("My LinkedIn About", key="sample_linkedin"):
            st.session_state.update({
                "copy_text": _SAMPLE_LINKEDIN,
                "whose_brand": "personal",
                "copy_type": "LinkedIn About",
                "brand_name": "",
            })
            st.rerun()
        if st.button("Single voice", key="sample_single",
                     help="Outdoor gear brand — expected: Single → Explorer"):
            st.session_state.update({
                "copy_text": _SAMPLE_SINGLE,
                "whose_brand": "organization",
                "copy_type": "Website",
                "brand_name": "",
            })
            st.rerun()
        if st.button("Mixed voices", key="sample_mixed",
                     help="Fitness-tech brand — expected: Mixed → Hero + Magician"):
            st.session_state.update({
                "copy_text": _SAMPLE_MIXED,
                "whose_brand": "organization",
                "copy_type": "Website",
                "brand_name": "",
            })
            st.rerun()
        if st.button("Not enough signal", key="sample_short",
                     help="Returns policy snippet — expected: Not enough signal"):
            st.session_state.update({
                "copy_text": _SAMPLE_SHORT,
                "whose_brand": "organization",
                "copy_type": "Website",
                "brand_name": "",
            })
            st.rerun()


# ---------------------------------------------------------------------------
# Screen: analyzing
# ---------------------------------------------------------------------------


def _screen_analyzing() -> None:
    _tool_header("analyzing")

    # ARIA live region — screen readers announce progress (WCAG 4.1.3).
    st.markdown(
        '<div role="status" aria-live="polite" aria-atomic="true" '
        'style="position:absolute;width:1px;height:1px;overflow:hidden;'
        'clip:rect(0,0,0,0);white-space:nowrap;">'
        "Reading your copy against all 12 archetypes. About 10 seconds."
        "</div>",
        unsafe_allow_html=True,
    )

    # Figma exact strings + expected wait
    st.write("Reading your copy against all 12 archetypes")
    st.caption("Comparing phrases to the reference data")
    st.caption("Expected wait: about 10 seconds")

    # Cancel link — returns to paste with copy preserved
    if st.button("Cancel and edit my copy"):
        st.session_state["screen"] = "paste"
        st.rerun()

    request = AnalysisRequest(
        copy_text=st.session_state["copy_text"],
        whose_brand=st.session_state["whose_brand"],
        copy_type=st.session_state["copy_type"],
        intended_archetype=st.session_state["intended_archetype"],
    )

    with st.spinner("Reading your copy against all 12 archetypes…"):
        try:
            client = get_client()
            result = analyze(request, client)
            # Increment counters only on success.
            _increment_daily()
            st.session_state["analysis_count"] += 1
            st.session_state.update({"screen": "result", "result": result})

        except AnalysisFailed:
            st.session_state.update(
                {
                    "screen": "error",
                    "error_msg": (
                        "We couldn't get a reliable reading. Please try again."
                    ),
                }
            )
        except RateLimited:
            st.session_state.update(
                {
                    "screen": "error",
                    "error_msg": (
                        "The model is busy right now. "
                        "Wait a moment and try again."
                    ),
                }
            )
        except BudgetExceeded:
            st.session_state.update(
                {
                    "screen": "error",
                    "error_msg": (
                        "Analysis limit reached for today. "
                        "Please try again tomorrow."
                    ),
                }
            )
        except (AuthError, EnvironmentError):
            st.session_state.update(
                {
                    "screen": "error",
                    "error_msg": "Authentication error. Please contact support.",
                }
            )
        except Exception:
            # Catch-all: surface a friendly message, never exception details.
            st.session_state.update(
                {
                    "screen": "error",
                    "error_msg": "Something went wrong. Please try again.",
                }
            )

    st.rerun()


# ---------------------------------------------------------------------------
# Screen: result — helpers
# ---------------------------------------------------------------------------

_CONF_NAMES: dict[ConfidenceBand, str] = {
    ConfidenceBand.HIGH: "High confidence",
    ConfidenceBand.MEDIUM: "Medium confidence",
    ConfidenceBand.LOW: "Low confidence",
}

# Motivation lookup for the one-line meaning shown under each archetype heading.
_ARCH_MOTIVATION: dict[str, str] = {
    a.name: a.core_motivation for a in ARCHETYPES
}


def _build_result_text(result) -> str:  # result: AnalysisResult
    """Build the plain-text clipboard summary for the Copy results button.

    Format: label + reason, primary/secondary with scores, confidence + reason,
    top phrases.  For Confused: top-three by score instead of primary/secondary.
    """
    lines = [f"Jung AI — {result.label.value}", result.label_reason, ""]

    if result.label == VoiceLabel.CONFUSED:
        p = result.primary
        s = result.secondary
        if p:
            lines += [f"A: {p.archetype.value} — {p.score}/100", f"  {p.rationale}", ""]
        if s:
            lines += [f"B: {s.archetype.value} — {s.score}/100", f"  {s.rationale}", ""]
        # Third-place voice
        sorted_archs = sorted(result.scores, key=lambda a: result.scores[a], reverse=True)
        third = next(
            (a for a in sorted_archs if a not in (p.archetype if p else None, s.archetype if s else None)),
            None,
        )
        if third:
            lines.append(f"A third voice, {third.value}, also competes.")
    elif result.label != VoiceLabel.NOT_ENOUGH_SIGNAL:
        p = result.primary
        s = result.secondary
        if p:
            lines += [
                f"Primary: {p.archetype.value} — {p.score}/100",
                f"  {p.rationale}",
                "",
            ]
        if s:
            lines += [
                f"Secondary: {s.archetype.value} — {s.score}/100",
                f"  {s.rationale}",
                "",
            ]
        conf_text = _CONF_NAMES.get(result.confidence, str(result.confidence))
        lines.append(f"Confidence: {conf_text} — {result.confidence_reason}")

        all_spans = list(p.evidence if p else []) + list(s.evidence if s else [])
        seen: set[str] = set()
        phrases: list[str] = []
        for span in all_spans:
            if span.phrase not in seen:
                seen.add(span.phrase)
                phrases.append(span.phrase)
        if phrases:
            lines += ["", "Top phrases:"] + [f'  "{ph}"' for ph in phrases[:6]]

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Screen: result
# ---------------------------------------------------------------------------


def _confidence_line(band: ConfidenceBand, reason: str) -> None:
    """Render 'Confidence [value]' in Figma's format: label prominent, reason as caption."""
    conf_text = _CONF_NAMES.get(band, str(band))
    st.markdown(
        f'<div class="jungai-confidence-block">'
        f'<span class="jungai-confidence-label">Confidence</span> '
        f'<span class="jungai-confidence-value">{html.escape(conf_text)}</span>'
        f'</div>',
        unsafe_allow_html=True,
    )
    if reason:
        st.caption(reason)


def _intent_block(result, primary, secondary) -> None:
    """Render 'Compared with what you intended' per Figma structured rows."""
    if result.intended_match is None:
        return
    intended = st.session_state["intended_archetype"]
    if intended is None:
        return

    # Determine reads-as label and badge per Figma
    if result.intended_match == "match":
        reads_as = primary.archetype.value
        badge = "Matches A" if result.label == VoiceLabel.MIXED else "Match"
        badge_class = "jungai-intent-badge--match"
    elif result.intended_match == "secondary":
        reads_as = secondary.archetype.value if result.label == VoiceLabel.MIXED else primary.archetype.value
        badge = "Matches B" if result.label == VoiceLabel.MIXED else "Matches second"
        badge_class = "jungai-intent-badge--secondary"
    else:
        reads_as = primary.archetype.value
        badge = "Doesn't match"
        badge_class = "jungai-intent-badge--mismatch"

    st.markdown(
        f'<div class="jungai-intent-block">'
        f'  <div class="jungai-intent-row">'
        f'    <span class="jungai-intent-key">You intended</span>'
        f'    <span class="jungai-intent-val">{html.escape(intended.value)}</span>'
        f'  </div>'
        f'  <div class="jungai-intent-row">'
        f'    <span class="jungai-intent-key">Your copy reads as</span>'
        f'    <span class="jungai-intent-val">{html.escape(reads_as)}</span>'
        f'  </div>'
        f'  <div class="jungai-intent-row">'
        f'    <span class="jungai-intent-badge {html.escape(badge_class)}">'
        f'{html.escape(badge)}'
        f'    </span>'
        f'  </div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def _screen_result() -> None:
    result = st.session_state["result"]
    _tool_header("result")

    # Title: "Result for {name}" or "Result for your copy"
    brand_name = st.session_state.get("brand_name", "").strip()
    title_name = brand_name if brand_name else "your copy"
    st.title(f"Result for {title_name}")

    result_label(result.label)

    # --- Not-enough-signal ---
    if result.label == VoiceLabel.NOT_ENOUGH_SIGNAL:
        st.info(
            f"Try a longer passage — at least {MIN_WORDS} words. "
            "Very short or generic copy doesn't carry enough archetypal signal "
            "for a confident reading."
        )
        if st.button("Analyze more copy", type="primary"):
            st.session_state["screen"] = "paste"
            st.rerun()
        return

    primary = result.primary
    assert primary is not None
    secondary = result.secondary
    assert secondary is not None

    # Main content + side panel
    main_col, side_col = st.columns([2, 1], gap="large")

    with main_col:
        if result.label == VoiceLabel.MIXED:
            # Mixed: two columns A / B per Figma 8:129
            st.write(result.label_reason)
            col1, col2 = st.columns(2)
            with col1:
                st.markdown(f"**A — {primary.archetype.value}**")
                st.caption(_ARCH_MOTIVATION.get(primary.archetype.value, ""))
                _confidence_line(result.confidence, result.confidence_reason)
                confidence_bar(primary.score, result.confidence, result.confidence_reason)
                st.write(primary.rationale)
                if primary.evidence:
                    st.caption("Phrases pointing here")
                    phrase_excerpt(st.session_state["copy_text"], list(primary.evidence))
            with col2:
                st.markdown(f"**B — {secondary.archetype.value}**")
                st.caption(_ARCH_MOTIVATION.get(secondary.archetype.value, ""))
                _confidence_line(result.confidence, "")
                confidence_bar(secondary.score, rank="secondary")
                st.write(secondary.rationale)
                if secondary.evidence:
                    st.caption("Phrases pointing here")
                    phrase_excerpt(st.session_state["copy_text"], list(secondary.evidence))

        elif result.label == VoiceLabel.CONFUSED:
            # PRD: "show top two archetypes with confidence" — same layout as Mixed.
            st.write(result.label_reason)

            # Top two: A = primary, B = secondary (schema guarantees both for Confused)
            col1, col2 = st.columns(2)
            with col1:
                st.markdown(f"**A — {primary.archetype.value}**")
                st.caption(_ARCH_MOTIVATION.get(primary.archetype.value, ""))
                _confidence_line(result.confidence, result.confidence_reason)
                confidence_bar(primary.score, result.confidence, result.confidence_reason)
                st.write(primary.rationale)
            with col2:
                st.markdown(f"**B — {secondary.archetype.value}**")
                st.caption(_ARCH_MOTIVATION.get(secondary.archetype.value, ""))
                _confidence_line(result.confidence, "")
                confidence_bar(secondary.score, rank="secondary")
                st.write(secondary.rationale)

            # Third-place archetype line (sorted by score, skip A and B)
            sorted_archs = sorted(result.scores, key=lambda a: result.scores[a], reverse=True)
            third_arch = next(
                (a for a in sorted_archs if a not in (primary.archetype, secondary.archetype)),
                None,
            )
            if third_arch is not None:
                st.caption(f"A third voice, {third_arch.value}, also competes.")

            # Phrases behind each archetype — A = primary, B = secondary
            conf_all_spans = list(primary.evidence) + list(secondary.evidence)
            if conf_all_spans:
                st.markdown("**The phrases behind each archetype**")
                st.caption(
                    f"A\u00a0=\u00a0{primary.archetype.value}, solid underline.\u2002"
                    f"B\u00a0=\u00a0{secondary.archetype.value}, dotted underline.\u2002"
                    "Each phrase carries a letter tag, so meaning never depends on "
                    "color\u00a0(WCAG\u00a01.4.1)."
                )
                phrase_excerpt(st.session_state["copy_text"], conf_all_spans)

            st.info(
                "Several archetypal voices compete in this copy — no single voice leads "
                "clearly. Consider focusing your message around one primary archetype "
                "and revising phrases that pull in a different direction."
            )
            rev_col, copy_col = st.columns([1, 1])
            with rev_col:
                if st.button("Revise and re-test", type="primary",
                             use_container_width=True):
                    st.session_state["screen"] = "paste"
                    st.rerun()
            with copy_col:
                copy_to_clipboard(_build_result_text(result))
            # Wheel below Figma-specified result content
            archetype_wheel(result.scores, primary.archetype, secondary.archetype)
            return

        else:
            # Single
            st.markdown("**Top archetype**")
            st.subheader(primary.archetype.value)
            st.caption(_ARCH_MOTIVATION.get(primary.archetype.value, ""))
            st.write(result.label_reason)
            _confidence_line(result.confidence, result.confidence_reason)
            confidence_bar(primary.score, result.confidence, result.confidence_reason)
            # "Why" — collapsible on phone, open on desktop
            with st.expander("Why", expanded=True):
                st.write(primary.rationale)

            st.markdown(f"**Second: {secondary.archetype.value}**")
            st.caption(_ARCH_MOTIVATION.get(secondary.archetype.value, ""))
            _confidence_line(result.confidence, "")
            confidence_bar(secondary.score, rank="secondary")
            st.write(secondary.rationale)

        # --- The phrases behind each archetype (Single only; Mixed shows per-column) ---
        all_spans = list(primary.evidence) + list(secondary.evidence)
        if all_spans and result.label != VoiceLabel.MIXED:
            st.divider()
            st.markdown("**The phrases behind each archetype**")
            # Legend — Figma exact string
            p_name = primary.archetype.value
            s_name = secondary.archetype.value
            st.caption(
                f"A\u00a0=\u00a0{p_name}, solid underline.\u2002"
                f"B\u00a0=\u00a0{s_name}, dotted underline.\u2002"
                "Each phrase carries a letter tag, so meaning never depends on "
                "color\u00a0(WCAG\u00a01.4.1)."
            )
            phrase_excerpt(st.session_state["copy_text"], all_spans)

        if result.dropped_evidence > 0:
            st.caption(
                f"{result.dropped_evidence} quoted phrase(s) could not be verified "
                "verbatim in your copy and were excluded from scoring."
            )

        # --- Compared with what you intended (phone: collapsible) ---
        if result.intended_match is not None:
            st.divider()
            with st.expander("Compared with what you intended", expanded=True):
                _intent_block(result, primary, secondary)
                # Mixed: "The phrases under B are pulling away..." when
                # the user intended A (match) or neither (mismatch).
                if (
                    result.label == VoiceLabel.MIXED
                    and result.intended_match in ("match", "mismatch")
                ):
                    st.caption(
                        "The phrases under B are pulling your copy away from "
                        "the archetype you chose."
                    )

        # --- Phone: What Single/Mixed/Confused mean ---
        with st.expander("What Single, Mixed and Confused mean", expanded=False):
            st.markdown(
                "**Single \u00b7 one archetype clearly leads**  \n"
                "One archetype clearly leads your copy. Readers are likely to get "
                "a consistent impression of the brand.\n\n"
                "**Mixed \u00b7 two archetypes share the lead**  \n"
                "Your copy is pulling in two directions, so readers may get two "
                "different impressions of the brand.\n\n"
                "**Confused \u00b7 no archetype leads**  \n"
                "Several archetypal voices compete with no single voice leading clearly."
            )

    with side_col:
        st.markdown("**What the labels mean**")
        st.markdown(
            "**Single \u00b7 one archetype clearly leads**  \n"
            "One archetype clearly leads your copy.\n\n"
            "**Mixed \u00b7 two archetypes share the lead**  \n"
            "Your copy is pulling in two directions.\n\n"
            "**Confused \u00b7 no archetype leads**  \n"
            "Several voices compete; no single one leads."
        )
        if st.button("The 12 archetypes", key="ref_from_result"):
            st.session_state["reference_from"] = "result"
            st.session_state["screen"] = "reference"
            st.rerun()

    # --- Wheel below Figma-specified result content ---
    archetype_wheel(result.scores, primary.archetype, secondary.archetype)

    # --- Action buttons ---
    st.divider()
    act_col, copy_col, alt_col = st.columns([3, 2, 2])
    with act_col:
        if st.button("Analyze more copy", type="primary",
                     use_container_width=True):
            st.session_state["screen"] = "paste"
            st.rerun()
    with copy_col:
        copy_to_clipboard(_build_result_text(result))
    with alt_col:
        # "See a Mixed result" on Single, "See a Single result" on Mixed
        if result.label == VoiceLabel.SINGLE:
            st.button("See a Mixed result", disabled=True,
                      use_container_width=True,
                      help="Run a Mixed-voice sample to see how Mixed looks.")
        elif result.label == VoiceLabel.MIXED:
            st.button("See a Single result", disabled=True,
                      use_container_width=True,
                      help="Run a Single-voice sample to see how Single looks.")
        else:
            if st.button("Revise and re-test", use_container_width=True):
                st.session_state["screen"] = "paste"
                st.rerun()


# ---------------------------------------------------------------------------
# Screen: reference
# ---------------------------------------------------------------------------


def _screen_reference() -> None:
    """Archetype reference screen — Figma 9:206.

    Archetypes are listed grouped under their Mark & Pearson motivation group.
    A "Group by motivation" filter (All / Independence / Mastery / Belonging /
    Stability) narrows the display.  Each item carries a 4px left bar in the
    group ink on the group tint so the grouping is always visible — never
    relies on color alone.
    """
    _tool_header("reference")
    st.title("The 12 Archetypes")
    st.caption(
        "Jungian brand archetypes — based on Margaret Mark and Carol Pearson, "
        "\u2018The Hero and the Outlaw\u2019 (2001)."
    )

    if st.button("\u2190 Back"):
        st.session_state["screen"] = st.session_state.get("reference_from", "paste")
        st.rerun()

    st.divider()

    # --- Group by motivation filter (Figma site page) ---
    filter_options = ["All"] + [g.name for g in MOTIVATION_GROUPS]
    selected_group = st.radio(
        "Group by motivation",
        options=filter_options,
        horizontal=True,
    )

    groups_to_show = (
        MOTIVATION_GROUPS
        if selected_group == "All"
        else tuple(g for g in MOTIVATION_GROUPS if g.name == selected_group)
    )

    # --- Render archetypes grouped and styled ---
    for group in groups_to_show:
        archs_in_group = [a for a in ARCHETYPES if a.group == group.name]
        ink = group.ink
        tint = group.tint
        gname_safe = html.escape(group.name)

        # Group header strip
        st.markdown(
            f'<div style="border-left:4px solid {ink};background:{tint};'
            f'padding:5px 12px;margin:16px 0 6px 0;">'
            f'<span style="font-family:var(--font-family);font-weight:700;'
            f'font-size:0.8rem;letter-spacing:0.08em;text-transform:uppercase;'
            f'color:{ink};">{gname_safe}</span>'
            f'</div>',
            unsafe_allow_html=True,
        )

        for archetype in archs_in_group:
            brands = ", ".join(archetype.example_brands)
            name_safe = html.escape(archetype.name)
            motto_safe = html.escape(archetype.motto)
            motivation_safe = html.escape(archetype.core_motivation)
            brands_safe = html.escape(brands)
            st.markdown(
                f'<div style="border-left:4px solid {ink};background:{tint};'
                f'padding:12px 16px;margin-bottom:8px;">'
                f'<strong style="font-size:1.05rem;color:{ink};">{name_safe}</strong><br>'
                f'<span style="font-size:0.85rem;color:{ink};">'
                f'Core motivation: <em>{motivation_safe}</em>'
                f'</span><br>'
                f'<span style="font-size:0.9rem;color:{ink};">'
                f'Motto: \u201c{motto_safe}\u201d'
                f'</span><br>'
                f'<span style="font-size:0.85rem;color:{ink};">'
                f'Example brands: {brands_safe}'
                f'</span><br>'
                f'<span style="font-size:0.85rem;color:{ink};display:block;margin-top:6px;">'
                f'<strong>Sounds like:</strong> '
                f'<em>[Example line in the {name_safe}\u2019s voice \u2014 to be written]</em>'
                f'</span>'
                f'<span style="font-size:0.85rem;color:{ink};">'
                f'<strong>Doesn\u2019t sound like:</strong> '
                f'<em>[Same idea, off-archetype \u2014 to be written]</em>'
                f'</span>'
                f'</div>',
                unsafe_allow_html=True,
            )

    st.divider()
    st.caption(
        "Personal-brand examples: "
        "[Typical roles] \u00b7 [A sample line, e.g. how a Hero\u2019s LinkedIn About "
        "section sounds]. Real people are never labeled with archetypes."
    )
    if st.button("\u2190 Back", key="ref_back_bottom"):
        st.session_state["screen"] = st.session_state.get("reference_from", "paste")
        st.rerun()


# ---------------------------------------------------------------------------
# Screen: error
# ---------------------------------------------------------------------------


def _screen_error() -> None:
    _tool_header("error")
    msg = st.session_state.get("error_msg") or "Something went wrong. Please try again."
    st.error(msg)

    col1, col2 = st.columns(2)
    with col1:
        if st.button("Try again", type="primary"):
            # Preserve copy so the user doesn't have to re-paste.
            st.session_state["screen"] = "paste"
            st.rerun()
    with col2:
        if st.button("Start over"):
            st.session_state.update(
                {
                    "screen": "paste",
                    "copy_text": "",
                    "whose_brand": "organization",
                    "copy_type": "",
                    "intended_archetype": None,
                }
            )
            st.rerun()


# ---------------------------------------------------------------------------
# Main — called on every Streamlit script rerun.
# ---------------------------------------------------------------------------


def _inject_theme() -> None:
    """Load app/ui/theme.css and inject it into the Streamlit page once.

    Uses load_theme_tag() (pure, tested) to build the <style> tag, then
    passes it to st.markdown with unsafe_allow_html=True so the browser
    receives a real <style> element rather than visible CSS text.
    """
    css_path = Path(__file__).parent / "app" / "ui" / "theme.css"
    tag = load_theme_tag(css_path)
    if tag is not None:
        st.markdown(tag, unsafe_allow_html=True)


def main() -> None:
    st.set_page_config(
        page_title="JungAI",
        page_icon="\U0001f52e",  # 🔮 fallback; SVG favicon injected below
        layout="wide",   # width constrained to 1184px by CSS on stMainBlockContainer
    )
    _inject_theme()
    # SVG favicon — injected via <link> in body; modern browsers (Chrome 80+,
    # Firefox 41+, Safari 14+) honour it even outside <head>.
    uri = _logo_mark_uri()
    if uri:
        st.markdown(
            f'<link rel="icon" type="image/svg+xml" href="{uri}">',
            unsafe_allow_html=True,
        )

    # Inject API key from Streamlit secrets into the env variable that
    # get_client("anthropic") reads.  Never display or log the key.
    if "ANTHROPIC_API_KEY" not in os.environ:
        try:
            os.environ["ANTHROPIC_API_KEY"] = st.secrets["ANTHROPIC_API_KEY"]
        except (KeyError, FileNotFoundError):
            pass  # get_client will raise EnvironmentError and the error screen handles it

    _init()

    screen = st.session_state["screen"]
    if screen == "paste":
        _screen_paste()
    elif screen == "analyzing":
        _screen_analyzing()
    elif screen == "result":
        _screen_result()
    elif screen == "reference":
        _screen_reference()
    elif screen == "error":
        _screen_error()
    else:
        st.session_state["screen"] = "paste"
        st.rerun()


main()
