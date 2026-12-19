"""
Tests for jungai/archetypes.py — motivation groups, WCAG contrast, completeness.

WCAG 2.1 contrast formula implemented here so the test has no extra dependencies.
The threshold checked is AA for normal text: ≥ 4.5 : 1.

Two text pairs are verified per group:
  ink on tint   — the group card background
  ink on white  — labels on the page background (#ffffff)
"""

import pytest

from jungai.archetypes import ARCHETYPES, GROUP_BY_NAME, MOTIVATION_GROUPS


# ---------------------------------------------------------------------------
# WCAG contrast helpers (pure Python, no deps)
# ---------------------------------------------------------------------------


def _linear(c: float) -> float:
    """sRGB channel → linear light."""
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def _luminance(hex_color: str) -> float:
    """WCAG 2.1 relative luminance for a 6-digit hex color (with or without #)."""
    h = hex_color.lstrip("#")
    r = int(h[0:2], 16) / 255
    g = int(h[2:4], 16) / 255
    b = int(h[4:6], 16) / 255
    return 0.2126 * _linear(r) + 0.7152 * _linear(g) + 0.0722 * _linear(b)


def _contrast(c1: str, c2: str) -> float:
    """WCAG contrast ratio between two hex colors."""
    l1, l2 = _luminance(c1), _luminance(c2)
    lighter, darker = max(l1, l2), min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


# ---------------------------------------------------------------------------
# Group membership
# ---------------------------------------------------------------------------


class TestGroupMembership:
    def test_every_archetype_has_a_known_group(self) -> None:
        for a in ARCHETYPES:
            assert a.group in GROUP_BY_NAME, (
                f"{a.name} has group {a.group!r} which is not in MOTIVATION_GROUPS"
            )

    def test_twelve_archetypes_cover_all_four_groups(self) -> None:
        found = {a.group for a in ARCHETYPES}
        assert found == {"Independence", "Mastery", "Belonging", "Stability"}

    def test_each_group_has_exactly_three_members(self) -> None:
        from collections import Counter
        counts = Counter(a.group for a in ARCHETYPES)
        for group_name, count in counts.items():
            assert count == 3, f"Group {group_name!r} has {count} member(s), expected 3"

    def test_group_assignments(self) -> None:
        expected = {
            "Innocent":  "Independence",
            "Everyman":  "Belonging",
            "Hero":      "Mastery",
            "Rebel":     "Mastery",
            "Explorer":  "Independence",
            "Sage":      "Independence",
            "Magician":  "Mastery",
            "Lover":     "Belonging",
            "Jester":    "Belonging",
            "Caregiver": "Stability",
            "Creator":   "Stability",
            "Ruler":     "Stability",
        }
        for a in ARCHETYPES:
            assert a.group == expected[a.name], (
                f"{a.name}: expected {expected[a.name]!r}, got {a.group!r}"
            )


# ---------------------------------------------------------------------------
# WCAG contrast — ≥ 4.5 : 1 (AA normal text)
# ---------------------------------------------------------------------------


class TestGroupContrast:
    @pytest.mark.parametrize("group", MOTIVATION_GROUPS, ids=lambda g: g.name)
    def test_ink_on_tint_at_least_4_5(self, group) -> None:
        ratio = _contrast(group.ink, group.tint)
        assert ratio >= 4.5, (
            f"{group.name}: {group.ink} on {group.tint} = {ratio:.2f}:1 (< 4.5:1)"
        )

    @pytest.mark.parametrize("group", MOTIVATION_GROUPS, ids=lambda g: g.name)
    def test_ink_on_white_at_least_4_5(self, group) -> None:
        ratio = _contrast(group.ink, "#ffffff")
        assert ratio >= 4.5, (
            f"{group.name}: {group.ink} on #ffffff = {ratio:.2f}:1 (< 4.5:1)"
        )


# ---------------------------------------------------------------------------
# Accent-red guard
# ---------------------------------------------------------------------------


class TestAccentRedNotInGroupPalette:
    """#7A0000 is the brand accent for the logo; must not appear in group colors."""

    def test_ink_is_not_accent_red(self) -> None:
        for group in MOTIVATION_GROUPS:
            assert group.ink.upper() != "#7A0000", (
                f"Group {group.name} ink is the accent red #7A0000"
            )

    def test_tint_is_not_accent_red(self) -> None:
        for group in MOTIVATION_GROUPS:
            assert group.tint.upper() != "#7A0000", (
                f"Group {group.name} tint is the accent red #7A0000"
            )


# ---------------------------------------------------------------------------
# MOTIVATION_GROUPS structure
# ---------------------------------------------------------------------------


class TestMotivationGroupsStructure:
    def test_four_groups_defined(self) -> None:
        assert len(MOTIVATION_GROUPS) == 4

    def test_group_names(self) -> None:
        names = [g.name for g in MOTIVATION_GROUPS]
        assert names == ["Independence", "Mastery", "Belonging", "Stability"]

    def test_group_by_name_lookup(self) -> None:
        for group in MOTIVATION_GROUPS:
            assert GROUP_BY_NAME[group.name] is group
