# Prompt CHANGELOG

Each entry records what changed, why, and the eval result that motivated it.
A change that isn't re-measured against the stability set before shipping is not a valid entry.

---

## score_v1 — 2026-12-10

**Based on:** worked example extractor.md + scorer.md from
`assignments/04-scale-and-intelligence/pipeline/prompts/`
(commit range up to dd8297e).

**Eval baseline:** `evals/baseline/2026-12-04/` — 12 texts × 3 runs on the
worked example. Key findings that drove each change are cited below.

---

### Change 1: Merged into one prompt (extractor + scorer → one call)

**Before:** Two separate model calls — Pattern Extractor → Archetype Scorer —
with the extractor's evidence injected into the scorer's user message.

**After:** One prompt that extracts evidence and scores in a single pass.

**Why:** The new pipeline runs k = 3 independent scoring calls in parallel
(design doc §9). Each call must be self-contained: it cannot depend on a prior
agent's output. Merging also forces the model to anchor its own scores on its
own evidence, rather than scoring against evidence extracted by a separate call
that may have different phrasing or emphasis.

---

### Change 2: Evidence-required scoring (evidence first, then scores)

**Before:** The scorer received evidence from the extractor and was told to
"work from the evidence phrases first, then check the copy as a whole."
Nothing stopped it from assigning high scores to archetypes with no evidence.

**Finding:** Local run 2026-12-04 on innocent drinks copy: Magician scored 14
and Creator scored 18 with zero evidence spans — scores without evidence
(`evals/baseline/2026-12-04/`). The model was rewarding tone without quoting
it, making the score unverifiable.

**After:** Rules state evidence must come before scores. The rule
"**An archetype with no evidence must score ≤ 10**" is bolded and stated twice.

**How it helps:** Ties numbers to text. Any score above 10 now has a quoted
warrant that the pipeline can verify verbatim (scoring.verify_evidence). The
"scores without evidence" finding becomes impossible to reproduce.

---

### Change 3: Shuffled archetype order via {archetype_definitions} placeholder

**Before:** `{{ARCHETYPES}}` block was a fixed static file (`_archetypes.md`)
injected in the same order on every call.

**Finding:** The baseline stability study showed the top archetype was stable
in only 8 of 12 texts across 3 runs (top-stable 8/12, label-stable 5/12,
both 4/12). Position bias — LLMs tend to favour options listed early — is a
plausible contributor. The fixed order gave the same bias on every run, so
aggregating did not cancel it.

**After:** The archetype definitions are injected via `{archetype_definitions}`,
a placeholder filled by `pipeline.py` with a fresh random shuffle per call.

**Why:** Shuffling turns position bias into uncorrelated noise. The median of
k = 3 shuffled calls cancels that noise while a single fixed-order call
propagated it (design doc §7, "Shuffle the archetype order on every call";
§8.1, "The median ignores one wild run").

---

### Change 4: Brand-masking note added

**Before:** Neither extractor.md nor scorer.md mentioned brand names.

**After:** "Brand names appear as [brand]; do not infer an archetype from brand
identity."

**Why:** The worked example masked brand names in the request input but never
told the model why. The explicit rule prevents the model from using out-of-text
brand knowledge (e.g. knowing Nike is Hero-coded) to shortcut to a score. This
keeps the analysis about the writing (design doc §7, "Mask the brand name").

---

### Change 5: "Describe the writing, never the person"

**Before:** Not stated in either prompt.

**After:** "Describe the writing, never the person. This is a copy analysis,
not a personality test."

**Why:** PRD wording rule: results must describe the writing, never make
personality claims about the author (design doc §4). The worked example's
Voice Coach sometimes produced person-directed language in its summary;
stating it at the scoring stage prevents it from entering the evidence at all.

---

### Change 6: No label, no confidence (explicit)

**Before:** scorer.md said "Do not pick a label and do not name a winner."
This covered the voice label but not confidence.

**After:** "Do not pick a winner, a label (Single / Mixed / Confused) or a
confidence band. A separate deterministic step does that after you."

**Finding:** The label was unstable (5/12 label-stable across 3 runs). Asking
the model not to pick a label is insufficient if it still influences its score
distribution toward producing a "clear" result. Making the boundary explicit —
the model supplies evidence and numbers, code decides what they mean — removes
that incentive (design doc §7; §8.3, §8.4).

---

### Change 7: Output schema unified as ModelScoreResponse

**Before:** extractor.md used `{"evidence":[...]}` and scorer.md used
`{"scores":{...}}` — two separate schemas, two round trips.

**After:** One JSON object with both top-level keys, matching
`jungai.schema.ModelScoreResponse` exactly:
`{"evidence":[...],"scores":{...}}`

**Why:** The pipeline validates each call against `ModelScoreResponse`. A
mismatch is a retry; a match is a scored run. Having one schema for one call
makes validation unambiguous and repair instructions precise.

---

### Change 8: Versioned file with {copy} placeholder and clear delimiters

**Before:** Copy was passed as the user message in a separate `call_model`
argument. The prompt template and the input had no version identity.

**After:** A single `score_v1.md` file with a `{copy}` placeholder inside
`<<<` / `>>>` delimiters. The version is in the filename; `load_prompt` and
`render_prompt` in `jungai/prompts/__init__.py` make the substitution explicit.

**Why:** A single file is diffable, versionable, and testable. The `<<<` / `>>>`
delimiters reinforce prompt-injection protection: the model is told the
passage is data, not instructions. The version in the filename connects every
`AnalysisResult.prompt_version` to this exact file (design doc §13.5).
