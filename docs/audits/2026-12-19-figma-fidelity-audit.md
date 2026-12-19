# Figma Fidelity and Scenario Audit

**Date:** 2026-12-19  
**Commit audited:** 729d5b7 (`feat(evals): noise study runner and analysis`) — HEAD at time of audit  
**Compared:** Figma tool frames 9:157 (Paste), 8:197 (Analyzing), 7:105 (Single), 8:129 (Mixed), 9:206 (Archetype reference), 13:398 (Results on phone) plus the scenario list below — against `streamlit_app.py`, `app/ui/components.py`, `.streamlit/config.toml`, and the design doc §11 tokens.

---

## Phase 0 — Before

### Git state

```
Branch: v2/engine-core  (2 commits ahead of fork, no staged changes)
Untracked: evals/noise/2026-12-12/   ← not committed, not blocking

Recent fidelity work already committed:
  2c9b3c0  fix(app): ordered phrase tags, de-duplicated overlaps, proper plurals
  2ae75da  feat(app): Streamlit app with paste, analyzing, result and error screens
  77b2688  feat(app): UI components — result label, confidence bar, phrase excerpt
  b4e1a04  chore(app): streamlit config with Figma theme tokens and requirements pin
```

No Figma MCP server. No `docs/figma/` PNG exports. All token values taken from design doc §11.

---

### Screen-by-screen audit

#### Screen 1 — Paste (9:157)

| Element | Status | Notes |
|---|---|---|
| Whose brand radio | ✅ exists | horizontal, personal/organization |
| Copy type input | ✅ exists | placeholder wording matches |
| Intended archetype dropdown | ✅ exists | "(none — skip)" first option |
| Copy textarea | ✅ exists | 200px height |
| Word / char counter | ✅ exists | text below textarea |
| Counter turns accent when over limit | ❌ missing | counter stays default color when `char_count > MAX_CHARS` |
| Too-short inline help (Analyze disabled) | ⚠️ partial | `st.warning` amber box — not inline below the field as Figma shows |
| Too-long inline help (Analyze disabled) | ⚠️ partial | same `st.warning` box; Analyze is disabled ✅ |
| Session / daily cap warning | ✅ exists | priority order: cap first, copy length second |
| Privacy caption | ✅ exists | exact copy from design doc |
| Analyze button disabled logic | ✅ exists | all three guards combined |
| `app/ui/theme.css` injection | ❌ missing | file doesn't exist; no CSS is loaded at all |
| Inter font | ❌ missing | config.toml has no font setting; Streamlit uses Source Sans |
| Square corners override | ❌ missing | Streamlit defaults to rounded; no CSS |
| `color-bg-subtle` panels (tips cards) | ❌ missing | no tips/panel component |
| `color-border-default` on inputs | ❌ missing | Streamlit's default border |

#### Screen 2 — Analyzing (8:197)

| Element | Status | Notes |
|---|---|---|
| Spinner with copy | ✅ exists | "Scoring your copy against 12 archetypes…" |
| Screen-reader ARIA live region | ❌ missing | Streamlit's `st.spinner` has no ARIA live announcement |
| Cancel → paste with copy preserved | ❌ missing | no cancel path; analyzing runs synchronously |
| Figma-styled progress (not blue) | ❌ missing | Streamlit blue spinner, not themed |

#### Screen 3a — Single result (7:105)

| Element | Status | Notes |
|---|---|---|
| Voice label rendered | ⚠️ partial | plain `<h2>` text, not a styled badge/pill |
| Label reason sentence | ✅ exists | `st.write(result.label_reason)` |
| Primary archetype heading | ✅ exists | `st.subheader(f"Primary: …")` |
| Primary confidence bar | ⚠️ partial | Streamlit `st.progress` in Streamlit's accent blue, not `color-data-fill` (#1a1a1a) |
| Primary rationale | ✅ exists | `st.write(primary.rationale)` |
| Secondary archetype heading | ✅ exists | |
| Secondary bar | ⚠️ partial | plain `st.progress` — no `color-data-fill-secondary` (#8a8780), no confidence caption |
| Intended archetype comparison | ⚠️ partial | `st.success/info/warning` boxes — not a "Match" pill per Figma |
| Phrase evidence with letter tags | ✅ exists | underline + A/B/C tags, aria-labels |
| Dropped evidence footnote | ✅ exists | |
| "Analyze more copy" button | ✅ exists | |
| Low-confidence variant | ✅ exists (logic) | confidence label changes but no visual variant |
| `color-data-fill` / `color-data-fill-secondary` on bars | ❌ missing | CSS token file doesn't exist |

#### Screen 3b — Mixed result (8:129)

| Element | Status | Notes |
|---|---|---|
| Mixed label shown | ✅ exists | same code path as Single |
| **Side-by-side A/B columns** | ❌ missing | currently renders Primary then Secondary linearly; Figma shows two columns |
| A/B intended match variants | ✅ partial | logic correct; styling not Figma-matched |

#### Screen 3c — Confused result (not designed in Figma)

| Element | Status | Notes |
|---|---|---|
| Label shown | ✅ exists | falls through to same screen |
| Top-three shown, fractured voice explanation | ❌ missing | shows only Primary + Secondary, no "three archetypes compete" message |
| "Revise and re-test" CTA | ❌ missing | only "Analyze more copy" |

#### Screen 3d — Not enough signal (not designed in Figma)

| Element | Status | Notes |
|---|---|---|
| Label rendered | ⚠️ redundant | `result_label()` renders "Not enough signal" as `<h2>` then `st.write(label_reason)` then `st.info(...)` — label shown twice in different forms |
| Guidance text | ✅ exists | `st.info(f"Try a longer passage…")` |
| "Analyze more copy" button | ✅ exists | |

#### Error screen (not designed in Figma)

| Element | Status | Notes |
|---|---|---|
| Error message | ✅ exists | `st.error(msg)` |
| Copy preserved on "Try again" | ✅ exists | session state keeps `copy_text` |
| Start over clears copy | ✅ exists | |
| Icon + explicit heading (not accent color alone) | ❌ missing | uses Streamlit's red box; no explicit icon |
| Styled per Figma | N/A | not designed |

#### Archetype reference (9:206)

| Element | Status | Notes |
|---|---|---|
| Entire screen | ❌ completely missing | no `_screen_reference()`, no route, no link to it |

#### Results on phone (13:398)

| Element | Status | Notes |
|---|---|---|
| Streamlit centered layout stacks at narrow width | ✅ partial | default Streamlit responsive behavior |
| Result card first ordering | ❌ unverified | desktop order assumed; not tested at 390px |
| Collapsed sections (Why, Intent, Label meanings) | ❌ missing | no `st.expander` / collapsible sections in result screen |
| Touch targets ≥ 44px | ✅ probably | Streamlit's default button height is ~36-40px — borderline |

---

### Scenario audit (Before)

| Scenario | Works? | Gap |
|---|---|---|
| **Single** | ✅ functional | layout/style deviations only |
| **Mixed** | ⚠️ partial | renders correctly but no side-by-side layout |
| **Confused** | ⚠️ partial | no special UI; falls through to Single-style screen |
| **Not enough signal** | ⚠️ partial | label rendered twice; `st.info` box exists |
| **Too short** | ✅ works | warning + disabled button |
| **Too long** | ✅ works | warning + disabled button; counter color not accent |
| **API error (JUNGAI_CLIENT=fake + failing response)** | ❌ broken | `get_client("anthropic")` is **hardcoded** in `_screen_analyzing()`; env var is ignored |
| **Session cap reached** | ✅ works | warning + disabled button |
| **Daily cap reached** | ✅ works | warning + disabled button |
| **Intended archetype = match** | ✅ functional | `st.success` box; not Figma-styled |
| **Intended archetype = secondary** | ✅ functional | `st.info` box; not Figma-styled |
| **Intended archetype = mismatch** | ✅ functional | `st.warning` box; not Figma-styled |
| **Intended archetype = not chosen** | ✅ works | comparison block hidden |
| **Personal track** | ✅ works | field captured; passed to request |
| **Organization track** | ✅ works | same |
| **Phone width 390px** | ⚠️ unverified | Streamlit's layout should stack; collapsible sections missing |
| **Keyboard-only** | ⚠️ partial | Streamlit widgets are keyboard-accessible; Analyzing screen has no ARIA live region; no focus management on screen transitions |

---

### Prioritized build list (from audit)

#### P0 — Must-fix
1. Fix `get_client("anthropic")` → `get_client()` so `JUNGAI_CLIENT=fake` works — 5 min
2. Add archetype reference screen skeleton — 25 min
3. Fix Not-enough-signal double-label — 5 min
4. Add Mixed side-by-side layout (`st.columns`) — 15 min

#### P1 — High fidelity
5. Create and inject `app/ui/theme.css` with Figma tokens as CSS variables — 20 min
6. Styled `result_label` badge (four variants) — 15 min
7. Styled confidence bars using `color-data-fill` / `color-data-fill-secondary` — 15 min
8. Counter turns accent color when over limit — 5 min
9. Add ARIA live region to Analyzing screen — 5 min

#### P2 — Polish
10. Confused result: top-three + "several voices compete" + "Revise and re-test" — 15 min
11. Sample buttons on Paste screen — 10 min

---

## Phase 1 — After

*Appended after all build steps complete.*
