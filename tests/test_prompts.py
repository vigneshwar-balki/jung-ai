"""
Tests for jungai/prompts/__init__.py.

Verifies that:
  - load_prompt finds versioned files and raises on unknown versions.
  - render_prompt fills both placeholders and leaves everything else intact.
  - copy containing '{' or '}' renders safely (no crash, no corruption).
  - The ModelScoreResponse schema keys appear in the rendered output spec.

No API key is needed; no model is called.
"""

import pytest

from jungai.prompts import load_prompt, render_prompt

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

SAMPLE_DEFINITIONS = (
    "- **Hero** — To prove worth through courageous action. "
    '"Rise to the challenge". Examples: Nike, FedEx, Adidas.\n'
    "- **Sage** — To understand the world and share wisdom. "
    '"Seek the truth". Examples: Google, BBC, Harvard.'
)

SAMPLE_COPY = "We help you rise to the challenge every single day."


# ---------------------------------------------------------------------------
# load_prompt
# ---------------------------------------------------------------------------


class TestLoadPrompt:
    def test_loads_score_v1(self) -> None:
        """score_v1.md must exist and contain non-trivial content."""
        text = load_prompt("score_v1")
        assert len(text) > 200

    def test_unknown_version_raises_file_not_found(self) -> None:
        """A version that has no matching file must raise FileNotFoundError."""
        with pytest.raises(FileNotFoundError):
            load_prompt("score_v99_does_not_exist")

    def test_template_contains_archetype_definitions_placeholder(self) -> None:
        """{archetype_definitions} must be present in the raw template."""
        text = load_prompt("score_v1")
        assert "{archetype_definitions}" in text

    def test_template_contains_copy_placeholder(self) -> None:
        """{copy} must be present in the raw template."""
        text = load_prompt("score_v1")
        assert "{copy}" in text

    def test_template_has_both_placeholders(self) -> None:
        """Both placeholders must coexist in the same template."""
        text = load_prompt("score_v1")
        assert "{archetype_definitions}" in text
        assert "{copy}" in text


# ---------------------------------------------------------------------------
# render_prompt — placeholder substitution
# ---------------------------------------------------------------------------


class TestRenderPromptPlaceholders:
    def test_copy_is_present_in_output(self) -> None:
        result = render_prompt("score_v1", SAMPLE_COPY, SAMPLE_DEFINITIONS)
        assert SAMPLE_COPY in result

    def test_definitions_are_present_in_output(self) -> None:
        result = render_prompt("score_v1", SAMPLE_COPY, SAMPLE_DEFINITIONS)
        assert SAMPLE_DEFINITIONS in result

    def test_copy_placeholder_is_gone(self) -> None:
        result = render_prompt("score_v1", SAMPLE_COPY, SAMPLE_DEFINITIONS)
        assert "{copy}" not in result

    def test_archetype_definitions_placeholder_is_gone(self) -> None:
        result = render_prompt("score_v1", SAMPLE_COPY, SAMPLE_DEFINITIONS)
        assert "{archetype_definitions}" not in result

    def test_definitions_appear_before_copy_in_output(self) -> None:
        """Archetype definitions (§7: role before passage) must precede the copy."""
        result = render_prompt("score_v1", SAMPLE_COPY, SAMPLE_DEFINITIONS)
        defs_pos = result.find(SAMPLE_DEFINITIONS)
        copy_pos = result.find(SAMPLE_COPY)
        assert defs_pos >= 0
        assert copy_pos >= 0
        assert defs_pos < copy_pos


# ---------------------------------------------------------------------------
# render_prompt — schema keys in output spec
# ---------------------------------------------------------------------------


class TestRenderPromptSchemaKeys:
    """The rendered prompt must describe the ModelScoreResponse keys."""

    def test_evidence_key_in_output_spec(self) -> None:
        result = render_prompt("score_v1", SAMPLE_COPY, SAMPLE_DEFINITIONS)
        assert '"evidence"' in result

    def test_scores_key_in_output_spec(self) -> None:
        result = render_prompt("score_v1", SAMPLE_COPY, SAMPLE_DEFINITIONS)
        assert '"scores"' in result

    def test_phrase_field_in_output_spec(self) -> None:
        """EvidenceSpan.phrase must be named in the schema description."""
        result = render_prompt("score_v1", SAMPLE_COPY, SAMPLE_DEFINITIONS)
        assert '"phrase"' in result

    def test_archetype_field_in_output_spec(self) -> None:
        result = render_prompt("score_v1", SAMPLE_COPY, SAMPLE_DEFINITIONS)
        assert '"archetype"' in result

    def test_marker_field_in_output_spec(self) -> None:
        result = render_prompt("score_v1", SAMPLE_COPY, SAMPLE_DEFINITIONS)
        assert '"marker"' in result

    def test_strength_field_in_output_spec(self) -> None:
        result = render_prompt("score_v1", SAMPLE_COPY, SAMPLE_DEFINITIONS)
        assert '"strength"' in result


# ---------------------------------------------------------------------------
# render_prompt — safe rendering with braces in copy
# ---------------------------------------------------------------------------


class TestRenderPromptBraceSafety:
    def test_copy_with_opening_brace_does_not_raise(self) -> None:
        """A '{' in the copy must not cause any exception."""
        copy = "Score {Hero} as {100} because of {reasons}."
        result = render_prompt("score_v1", copy, SAMPLE_DEFINITIONS)
        assert copy in result

    def test_copy_with_closing_brace_does_not_raise(self) -> None:
        copy = "Options} are great and {unclosed too."
        result = render_prompt("score_v1", copy, SAMPLE_DEFINITIONS)
        assert copy in result

    def test_copy_with_archetype_definitions_literal_does_not_double_substitute(
        self,
    ) -> None:
        """
        If copy contains the literal text '{archetype_definitions}', it must
        appear verbatim in the result — not be substituted a second time.
        """
        copy = "This mentions {archetype_definitions} literally."
        result = render_prompt("score_v1", copy, SAMPLE_DEFINITIONS)
        # The tricky copy must appear as-is in the result.
        assert copy in result

    def test_copy_with_copy_placeholder_literal_does_not_recurse(self) -> None:
        """
        If copy contains the literal text '{copy}', rendering must not recurse
        or corrupt the output.
        """
        copy = "Paste {copy} here and score it."
        result = render_prompt("score_v1", copy, SAMPLE_DEFINITIONS)
        assert copy in result

    def test_definitions_with_copy_placeholder_does_not_affect_copy_slot(
        self,
    ) -> None:
        """
        If definitions contain '{copy}', rendering must not replace it with
        the copy text — only the template's own {copy} slot is replaced.
        """
        tricky_defs = "- **Hero** — see {copy} for reference."
        copy = "Only this should fill the passage slot."
        result = render_prompt("score_v1", copy, tricky_defs)
        # Definitions were inserted (including the tricky text).
        assert tricky_defs in result
        # The copy slot was filled with our copy, not with definitions.
        assert copy in result
