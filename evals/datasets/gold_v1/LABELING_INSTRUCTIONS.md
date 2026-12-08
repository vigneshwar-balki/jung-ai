# Labeling Instructions — JungAI Gold Set v1

You are helping calibrate a tool that identifies the Jungian brand archetype expressed by a piece of brand copy. Your labels are the ground truth the tool is measured against. There are 40 excerpts; expect 90–150 minutes total.

---

## What you are labeling

For each excerpt in `sheet.csv`, read the text and fill in five columns. The brand name has been replaced with `[brand]` — **judge the writing, not the company.**

---

## The five columns

| Column | What to enter |
|---|---|
| `top_archetype` | The archetype the writing most strongly expresses. Use the exact name from the list below, or leave blank if none. |
| `second_archetype` | The second-strongest archetype, if one is clearly present. Leave blank for a Single voice or if there is no signal. |
| `label` | One of the four labels defined below. |
| `certainty` | `1` = uncertain, `2` = fairly sure, `3` = very sure. |
| `notes` | A phrase that drove your decision, or anything that made this hard to label. Brief is fine. |

---

## Label definitions

| Label | When to use |
|---|---|
| **Single** | One archetype stands out clearly; the second is noticeably weaker. |
| **Mixed** | Two archetypes compete roughly equally; both feel intentional. Enter both in `top_archetype` and `second_archetype`. |
| **Confused** | Three or more archetypes pull in different directions, or no one archetype leads — the voice feels incoherent. |
| **Not enough signal** | The text is too short, too generic, or too functional (navigation, shipping notice, error page, podcast description) to make a judgment about brand personality. |

> **"Not enough signal" is not the same as "Confused."** Generic copy has no personality at all. Confused copy has too much pulling in different directions.

---

## The 12 archetypes

| # | Name | Core motivation |
|---|---|---|
| 1 | **Innocent** | To experience paradise |
| 2 | **Everyman** | To connect and belong |
| 3 | **Hero** | To prove worth through courageous action |
| 4 | **Rebel** | To overturn what isn't working |
| 5 | **Explorer** | To experience freedom and find yourself |
| 6 | **Sage** | To understand the world and share wisdom |
| 7 | **Magician** | To make dreams come true |
| 8 | **Lover** | To find and give love |
| 9 | **Jester** | To live in the moment with full enjoyment |
| 10 | **Caregiver** | To protect and care for others |
| 11 | **Creator** | To create something of enduring value |
| 12 | **Ruler** | To create prosperity and success |

---

## Tips

- Read the full excerpt before deciding. First impressions can be wrong.
- Ask: *what does this writing want from the reader — to inspire action, to invite belonging, to share knowledge?* The answer usually points to an archetype.
- If you are torn between two archetypes, use **Mixed** and enter both names.
- Short texts (under about 40 words) often lack enough material for a confident reading. Use **Not enough signal** if you genuinely can't find a signal — but don't use it just because the text is brief.
- Use `certainty = 1` freely when you are genuinely unsure. That information is valuable.
- The `notes` column is optional but helpful for borderline cases.
- You may recognise a brand from context clues even though the name is hidden. Try to base your label on the writing, not on what you know about the company.

---

## Time estimate

2–4 minutes per excerpt × 40 excerpts = **90–150 minutes total.** You can stop and resume; the sheet is a plain CSV.
