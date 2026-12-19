# Known-Answer Synthetic Texts v1

**Purpose:** Sanity check — not an accuracy benchmark.

These 12 short texts were written by the researcher specifically to exercise each
of the 12 Jungian brand archetypes.  Each text is 60–90 words, uses no brand
names, and is constructed around the archetype's core motivation and voice (from
`jungai/archetypes.py`).

Because the texts are **synthetic and written to be deliberately clear**, high
accuracy here does not imply high accuracy on real brand copy.  The check is
intended to verify that the pipeline can distinguish clear archetypal signals
at all — not to benchmark its performance on ambiguous or multi-archetype copy.

## Files

| File | Contents |
|---|---|
| `texts.csv` | id, intended_archetype, text (60–90 words each) |
| `README.md` | This file |

## Design rules

1. No brand names.
2. 60–90 words (above MIN_WORDS=40; long enough for the model to find evidence).
3. Each text anchors on the archetype's `core_motivation` and `motto` from
   `jungai/archetypes.py`.
4. Texts do not cross-contaminate: each is written to express exactly one
   archetype as unambiguously as possible.
5. Written on 2026-12-19 by the researcher; never shown to the model before
   the eval run.

## Limitations

- These texts are easier than real brand copy.  Real copy blends voices,
  includes functional language, and contains identity signals the model may
  recognise from brand names embedded in copy.
- A high score here (e.g. 11/12) would be a minimum bar, not a ceiling.
- A low score here (e.g. 6/12) would indicate a problem with the pipeline
  or the prompt, not just model uncertainty.
