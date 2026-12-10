"""
Prompt loading and rendering for the JungAI scoring pipeline.

Each prompt lives in a versioned Markdown file (e.g. score_v1.md).
Versions are recorded in CHANGELOG.md alongside the eval result that
motivated each change.

Usage::

    from jungai.prompts import render_prompt

    text = render_prompt("score_v1", copy=masked_copy, definitions=defs_block)

Placeholders in the template:
  {archetype_definitions}  — the 12 archetype definitions, formatted and
                             shuffled by the caller (pipeline.py shuffles
                             the order per call to cancel position bias;
                             design doc §7).
  {copy}                   — the user's brand copy, treated as data.

Rendering uses re.sub with a callable so the replacement strings are never
rescanned.  This means '{' and '}' in the copy or definitions are safe:
they are inserted verbatim and never interpreted as format placeholders.
"""

import re
from pathlib import Path

_PROMPTS_DIR = Path(__file__).parent

# Matches exactly {archetype_definitions} or {copy} — nothing else.
# Other '{...}' patterns in the template (e.g. JSON examples) are untouched.
_PLACEHOLDER_RE = re.compile(r"\{(archetype_definitions|copy)\}")


def load_prompt(version: str) -> str:
    """Return the raw template text for a versioned prompt file.

    Args:
        version: Filename stem, e.g. ``"score_v1"``.  The file
                 ``<version>.md`` must exist in jungai/prompts/.

    Raises:
        FileNotFoundError: If no matching prompt file exists.
    """
    path = _PROMPTS_DIR / f"{version}.md"
    if not path.exists():
        raise FileNotFoundError(
            f"No prompt file for version '{version}' at {path}"
        )
    return path.read_text(encoding="utf-8")


def render_prompt(version: str, copy: str, definitions: str) -> str:
    """Fill in the two placeholders in a prompt template.

    Args:
        version:     Prompt version, e.g. ``"score_v1"``.
        copy:        Brand copy to score.  May contain ``{`` and ``}``
                     without breaking rendering.
        definitions: Pre-formatted archetype definitions string, with
                     archetypes in the caller's chosen order (pipeline.py
                     shuffles this per call).

    Returns:
        The rendered prompt, ready to send to the model.
    """
    template = load_prompt(version)
    subs = {"archetype_definitions": definitions, "copy": copy}
    # re.sub with a callable: replacements are inserted as-is, never rescanned.
    return _PLACEHOLDER_RE.sub(lambda m: subs[m.group(1)], template)
