    # Accuracy Evaluation — 2026-12-19 *(dry run — FakeClient, not real results)*

    **Model:** fake
    **Pipeline k:** 3 (parallel scoring calls per item)
    **Date:** 2026-12-19
    **Mode: DRY RUN (FakeClient) — these numbers are from synthetic fake responses, not from the model.**

    ---

    ## Evaluation A — Gold set vs board labels (weak supervision)

    ### What this measures

    The pipeline ran on all 40 items in `evals/datasets/gold_v1/sheet.csv`.
    The "correct" label is `reference_archetype` from `key.csv`, which is the
    **strategy board's hypothesis about the brand's intended archetype** — not a
    ground-truth label for the specific excerpt.  This is weak supervision.

    Key limitations (documented in `evals/datasets/gold_v1/README.md`):

    - The reference archetype describes a brand's *intended* archetype, not what
      the specific excerpt expresses.  Several items are functional copy (shipping
      notices, app-store meta, podcast show notes) that express little brand voice.
    - Labelers who recognise the brand from content clues may assign its well-known
      archetype rather than reading the text.  Brand name masking (`[brand]`) is
      partial — product portfolios and campaign names may still identify the brand.
    - **3 of the 36 archetype-labelled items**
      have fewer than 40 words and will receive "Not enough signal" from the
      pipeline regardless of content (word count below `MIN_WORDS`).  These are
      included in the "all" row and excluded from the "long items only" row.

    ### Results

    **Archetype items (n=36, reference_archetype from board)**

    | Metric | n | % |
    |---|---|---|
    | Top-1 match (all 36 items) | 33 | 91.7% |
    | Top-2 match (all 36 items) | 33 | 91.7% |
    | Top-1 match (long items only, ≥40w, n=33) | 33 | 100.0% |
    | Top-2 match (long items only) | 33 | 100.0% |

    **NES candidates (n=4)**

    | Metric | n |
    |---|---|
    | Got "Not enough signal" label | 3 / 4 |
    | Below MIN_WORDS (40) | 3 |

    Note: 1 of the 4 NES candidates (G035, TOMS, 114 words) contains a mix of T&C
    boilerplate and Caregiver brand copy.  Whether it gets NES or Caregiver depends
    on how much functional text dilutes the archetype signal.  See the gold set README.

    **Label distribution (all 40 gold items)**

    - Not enough signal: 6
- Single: 34

    **Errors:** 0 items failed with AnalysisFailed (fewer than 2 valid runs).

    ---

    ## Evaluation B — Known-answer synthetic texts (sanity check)

    ### What this measures

    12 short texts (60–90 words each) written by the researcher to be **deliberately
    and unambiguously in one archetype** each.  No brand names.  One text per
    archetype, anchored to the core_motivation and motto from `jungai/archetypes.py`.

    **This is a sanity check, not an accuracy benchmark.**  These texts are easier
    than real brand copy: they are single-archetype, have no brand identity signals
    to confuse the model, and were written specifically to be as unambiguous as
    possible.  High accuracy here is a minimum bar; it does not predict accuracy on
    real-world copy.

    ### Results

    | Metric | n | % |
    |---|---|---|
    | Intended archetype as top-1 | 12 / 12 | 100.0% |
    | Intended archetype as top-1 or top-2 | 12 / 12 | 100.0% |

    **Errors:** 0 items failed with AnalysisFailed.

    ---

    ## Interpretation notes

    1. **Weak supervision ceiling:** The board's reference archetypes are brand-level
       hypotheses, not excerpt-level ground truth.  Human expert agreement on these
       excerpts would likely be below 100% — the model is compared against a noisy
       label, not a perfect one.  Top-1 accuracy of 50–70% against board labels may
       reflect label noise as much as model error.

    2. **Short items:** 3 archetype-labelled
       items and 3 NES candidates are below
       MIN_WORDS=40.  The pipeline correctly returns "Not enough signal" for
       these; they are not model errors, but data selection issues.  The "long items
       only" row gives a cleaner accuracy signal.

    3. **Functional copy:** Several items in the gold set are promotional, navigational,
       or functional (app-store listings, shipping notices, podcast show-notes).  These
       texts may not express the brand's archetype even if the brand is well-known for
       one.  This is documented as a known limitation of the gold set.

    4. **Sanity check passing rate:** The known-answer eval should achieve ≥ 9/12 on
       top-1 to confirm the pipeline is functioning.  Below 8/12 would suggest a
       prompt or scoring problem worth investigating.

    ---

    *Numbers in this file come only from actual pipeline runs; no estimates or
    projections are included.*
