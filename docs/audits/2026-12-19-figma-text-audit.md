# Figma Text Audit — 2026-12-19

**Source of truth:** `docs/figma/figma-text-2026-12-19.txt`
**Compared against:** `streamlit_app.py`, `app/ui/components.py`
**Branch:** feat/product

---

## Header (all tool screens)

| Element | Figma | Current | Gap |
|---|---|---|---|
| Logo | Logo + "JungAI" | `st.title("Jung AI")` | Missing logo; spacing wrong |
| Step indicator | "Step 1 of 3: Paste" / "Step 2 of 3: Analyzing" / "Step 3 of 3: Result" / "Archetype reference" | None | Missing |
| "Back to site" link | Present on every tool screen | None | Missing |

---

## Paste screen

| Element | Figma | Current | Gap |
|---|---|---|---|
| Title | "What archetype does your copy express?" | `st.title("Jung AI")` | Wrong |
| Intro | "Paste copy and JungAI will score it against all 12 archetypes. It works for personal and organizational brands." | `st.caption("Understand the archetypal voice in your brand copy.")` | Wrong |
| Archetypes link | "What are the 12 archetypes?" — inline link above fields | Secondary button "The 12 archetypes" at bottom | Wrong placement/format |
| "Whose brand?" option labels | "Me (personal brand)" / "My organization" | `format_func=str.capitalize` → "Personal" / "Organization" | Wrong labels |
| "Whose brand?" helper | "The questions are worded for your choice. The scoring is the same for both." | Hidden in `help=` tooltip | Wrong display |
| "What are you testing?" section | Copy + Images · Planned + Visual identity · Planned + Video and sound · Planned + note | No dedicated section; just the copy-type dropdown | Missing section |
| Note under section | "Copy is available now. Images, visual identity, and video and sound are planned." | None | Missing |
| Name field | Label "Name", placeholder "Your name, or your company or product" | None | Missing |
| Copy-type label | "What kind of copy is it?" | "Copy type" | Wrong label |
| Copy-type helper | "Me: LinkedIn headline or About section, résumé summary, portfolio bio, cover letter. My organization: website, ad, social post, mission statement, email." | "Gives the model context about the channel." | Wrong |
| Textarea label | "Paste your copy" | "Paste your brand copy" | Minor diff |
| Textarea placeholder | "Paste text here" | "Paste at least {MIN_WORDS} words of brand copy here." | Wrong |
| Counter | "0 / 5,000" | "N word(s) · N / 5,000 characters" | Wrong format |
| Intended archetype label | "Which archetype do you intend? (optional)" | "Intended archetype (optional)" | Wrong |
| Intended first option | "Not sure / skip" | "(none — skip)" | Wrong |
| Quiz link | "Not sure? Take the quiz" (disabled, coming soon) | None | Missing |
| Analyze button | "Analyze my copy" | "Analyze" | Wrong |
| Privacy note | "Personal copy isn't saved." | Long sentence about model provider | Wrong |
| Sample button | "Try a sample (Maya's copy)" | "Maya's copy" | Wrong label |
| "My LinkedIn About" sample | Present in Figma | None | Missing sample |
| "What to paste" panel | Visible side panel with guidance text | None | Missing |

---

## Analyzing screen

| Element | Figma | Current | Gap |
|---|---|---|---|
| Line 1 | "Reading your copy against all 12 archetypes" | "Scoring your copy against 12 archetypes…" | Wrong |
| Line 2 | "Comparing phrases to the reference data" | None | Missing |
| Wait time | "Expected wait: about 10 seconds" | ARIA hidden text says 15 s; not visible | Wrong/hidden |
| Cancel link | "Cancel and edit my copy" | None | Missing |

---

## Single result screen

| Element | Figma | Current | Gap |
|---|---|---|---|
| Title | "Result for [Brand name]" | "Jung AI — Result" | Wrong |
| Label wording | "Single · one archetype clearly leads" (middle dot) | Label pill exists; body text from `result.label_reason` | Check dot |
| "Top archetype" header | Explicit section header "Top archetype" | `st.subheader("Primary: {arch}")` | Wrong label |
| Label description | "One archetype clearly leads your copy. Readers are likely to get a consistent impression of the brand." | `result.label_reason` from engine | Should match |
| Confidence display | "Confidence [value]" (band name prominent) | HTML score bar 0–100 with band below | Wrong format |
| Secondary label | "Second: Sage" | "Secondary: Sage" | Wrong word |
| One-line meaning | "A secondary signal of wisdom and expertise." | `secondary.rationale` | Should match |
| Evidence header | "The phrases behind each archetype" | "Evidence in your copy" (expander) | Wrong label |
| Legend | "A = Explorer, solid underline. B = Sage, dotted underline. Each phrase carries a letter tag, so meaning never depends on color (WCAG 1.4.1)." | None | Missing |
| Intent section header | "Compared with what you intended" | "Compared with intended archetype" | Wrong label |
| Intent rows | "You intended: X" / "Your copy reads as: Y" / status badge | Full sentence in st.success/info/warning | Wrong format |
| "See a Mixed result" button | Present | None | Missing |
| "What the labels mean" panel | Visible side panel | None | Missing |

---

## Mixed result screen

| Element | Figma | Current | Gap |
|---|---|---|---|
| Intro line | "Your copy is pulling in two directions, so readers may get two different impressions of the brand." | `result.label_reason` | Should match |
| Column sub-header | "Phrases pointing here" under each arch | None | Missing |
| Intent note (B not intended) | "The phrases under B are pulling your copy away from the archetype you chose." | None | Missing |
| "See a Single result" button | Present | None | Missing |

---

## Archetype reference screen

| Element | Figma | Current | Gap |
|---|---|---|---|
| Sounds like / Doesn't sound like | One example line each | None | Missing |
| Personal-brand examples note | "Real people are never labeled with archetypes." | None | Missing |

---

## Phone layout

| Element | Figma | Current | Gap |
|---|---|---|---|
| Collapsible "Why" | Yes | None | Missing |
| Collapsible "Compared with your intent" | Yes | `st.expander` added in step 4 | Partial |
| Collapsible "What Single, Mixed and Confused mean" | Yes | None | Missing |
