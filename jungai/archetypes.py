"""
Archetype definitions — the 12 Jungian brand archetypes as immutable data.

Source: docs/archetype-system.md, itself transcribed from the JungAI strategy
board on 2026-11-30 (Figma board RY89tM2pliYBTmZgUCv8rc).
Reference: Margaret Mark & Carol Pearson, *The Hero and the Outlaw* (2001).

HOW THE PROMPT USES THIS:
  pipeline.py shuffles the list before each scoring call to cancel position
  bias (design doc §7, "Shuffle the archetype order on every call").
  The shuffle is applied to a *copy*; ARCHETYPES itself never changes order.

WHY THE ORDER IS FIXED AND MUST NEVER BE RE-SORTED:
  The UI (archetype reference screen, strategy board grid), result charts,
  the confidence bar, and every eval CSV all address archetypes by their
  *index* in this list.  Re-sorting would silently mis-label results without
  raising an error — the most dangerous kind of bug.  Any component that
  needs a different visual order (e.g. grouped by motivation) must derive
  that order from ARCHETYPES at render time, never by mutating this list.
  The order below matches the Figma reference list and the strategy board.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class MotivationGroup:
    """One of the four Mark & Pearson motivation groups.

    ink  — dark colour for text and borders (passes WCAG AA on tint and white).
    tint — light background colour.
    Both colours keep #7A0000 out of the palette so the brand accent is
    not confused with any group.
    """

    name: str   # "Independence" | "Mastery" | "Belonging" | "Stability"
    ink: str    # hex, e.g. "#3F5A4C"
    tint: str   # hex, e.g. "#EBF0EC"


# ---------------------------------------------------------------------------
# Four motivation groups (Mark & Pearson).  Fixed order: Independence first,
# then Mastery, Belonging, Stability — matches the Figma "Group by motivation"
# filter order.
# ---------------------------------------------------------------------------

MOTIVATION_GROUPS: tuple[MotivationGroup, ...] = (
    MotivationGroup("Independence", "#3F5A4C", "#EBF0EC"),
    MotivationGroup("Mastery",      "#7A4516", "#F5EDE3"),
    MotivationGroup("Belonging",    "#5A3F66", "#F1ECF3"),
    MotivationGroup("Stability",    "#284763", "#EAEFF4"),
)

# Lookup by group name — O(1) access from UI/component code.
GROUP_BY_NAME: dict[str, MotivationGroup] = {g.name: g for g in MOTIVATION_GROUPS}


@dataclass(frozen=True)
class ArchetypeDefinition:
    """
    Immutable definition of one Jungian brand archetype.

    All text fields (except group) are injected verbatim into the scoring
    prompt (design doc §7, "Definitions from archetypes.py") so the model
    and the UI always read the same description.  Frozen so a prompt-builder
    cannot accidentally mutate a shared instance.
    """

    name: str
    """Display name used in the UI and in every Pydantic enum value."""

    group: str
    """Mark & Pearson motivation group: one of the four MOTIVATION_GROUPS names."""

    core_motivation: str
    """What this archetype fundamentally wants — one short phrase."""

    motto: str
    """The archetype's voice in one sentence, used as a prompt anchor."""

    example_brands: tuple[str, ...]
    """
    Well-known brands that express this archetype.
    Injected into the prompt so the model has calibration examples.
    These are interpretations, not facts about the companies.
    """


# ---------------------------------------------------------------------------
# THE 12 ARCHETYPES — fixed order, do not re-sort (see module docstring).
# ---------------------------------------------------------------------------

ARCHETYPES: tuple[ArchetypeDefinition, ...] = (
    ArchetypeDefinition(
        name="Innocent",
        group="Independence",
        core_motivation="To experience paradise",
        motto="Keep it simple, keep it good",
        example_brands=(
            "Coca-Cola", "Dove", "The Honest Company", "Method",
            "innocent drinks", "Aveeno", "Ivory", "Seventh Generation",
        ),
    ),
    ArchetypeDefinition(
        name="Everyman",
        group="Belonging",
        core_motivation="To connect and belong",
        motto="Made for everyone",
        example_brands=(
            "IKEA", "Target", "eBay", "WhatsApp",
            "The Home Depot", "Budweiser", "Old Navy", "Walmart",
        ),
    ),
    ArchetypeDefinition(
        name="Hero",
        group="Mastery",
        core_motivation="To prove worth through courageous action",
        motto="Rise to the challenge",
        example_brands=(
            "Nike", "FedEx", "Under Armour", "BMW",
            "Adidas", "Gatorade", "Duracell", "U.S. Army",
        ),
    ),
    ArchetypeDefinition(
        name="Rebel",
        group="Mastery",
        core_motivation="To overturn what isn't working",
        motto="Break the rules that don't work",
        example_brands=(
            "Harley-Davidson", "Virgin", "Diesel", "Liquid Death",
            "Dr. Martens", "BrewDog", "Converse", "MTV",
        ),
    ),
    ArchetypeDefinition(
        name="Explorer",
        group="Independence",
        core_motivation="To experience freedom and find yourself",
        motto="Go further",
        example_brands=(
            "Patagonia", "The North Face", "Jeep", "REI",
            "Land Rover", "National Geographic", "Airbnb", "Lonely Planet",
        ),
    ),
    ArchetypeDefinition(
        name="Sage",
        group="Independence",
        core_motivation="To understand the world and share wisdom",
        motto="Seek the truth",
        example_brands=(
            "Google", "Harvard", "MIT", "BBC",
            "The Economist", "Mayo Clinic", "TED", "Khan Academy",
        ),
    ),
    ArchetypeDefinition(
        name="Magician",
        group="Mastery",
        core_motivation="To make dreams come true",
        motto="Make the impossible real",
        example_brands=(
            "Disney", "Apple", "Tesla", "Pixar",
            "Dyson", "Mastercard", "OpenAI", "Polaroid",
        ),
    ),
    ArchetypeDefinition(
        name="Lover",
        group="Belonging",
        core_motivation="To find and give love",
        motto="Indulge the senses",
        example_brands=(
            "Chanel", "Dior", "Godiva", "Lindt",
            "Tiffany & Co.", "Victoria's Secret", "Häagen-Dazs", "Alfa Romeo",
        ),
    ),
    ArchetypeDefinition(
        name="Jester",
        group="Belonging",
        core_motivation="To live in the moment with full enjoyment",
        motto="Life's too short to be serious",
        example_brands=(
            "Ben & Jerry's", "Old Spice", "M&M's", "Skittles",
            "Mailchimp", "Duolingo", "Cards Against Humanity", "Oatly",
        ),
    ),
    ArchetypeDefinition(
        name="Caregiver",
        group="Stability",
        core_motivation="To protect and care for others",
        motto="Protect and nurture",
        example_brands=(
            "Johnson & Johnson", "Salvation Army", "UNICEF", "GoFundMe",
            "TOMS", "Pampers", "Volvo", "Hallmark",
        ),
    ),
    ArchetypeDefinition(
        name="Creator",
        group="Stability",
        core_motivation="To create something of enduring value",
        motto="If you can imagine it, make it",
        example_brands=(
            "LEGO", "Adobe", "Figma", "Canva",
            "Pinterest", "Etsy", "GitHub", "Crayola",
        ),
    ),
    ArchetypeDefinition(
        name="Ruler",
        group="Stability",
        core_motivation="To create prosperity and success",
        motto="Lead with authority",
        example_brands=(
            "Mercedes-Benz", "Rolls-Royce", "Rolex", "Louis Vuitton",
            "American Express", "Four Seasons", "IBM", "Microsoft",
        ),
    ),
)

# Convenience set of all valid archetype name strings, used in schema validators.
ARCHETYPE_NAMES: frozenset[str] = frozenset(a.name for a in ARCHETYPES)
