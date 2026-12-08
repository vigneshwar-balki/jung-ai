# Gold Set v1 — Researcher Notes

**NOT sent to labelers.** This file documents selection decisions, known data
quality issues, and masking limitations for the researcher's record.

---

## Files

| File | Sent to labelers? | Contents |
|---|---|---|
| `sheet.csv` | Yes | item_id, masked excerpt, word count, empty label columns |
| `LABELING_INSTRUCTIONS.md` | Yes | Instructions, archetype definitions, label rules |
| `key.csv` | **No** | brand, source URL, corpus record_id, board reference archetype, seed |
| `select.py` | Reference | The script that produced this selection |
| `README.md` | **No** | This file |

---

## Selection method

**Script:** `evals/datasets/gold_v1/select.py`  
**Corpus:** `assignments/03-data-pipeline/data/brand_copy.csv` — 179 clean records, collected 2026-11-30.  
**Random seed:** `42`  
**Reproduce:** `python evals/datasets/gold_v1/select.py` from the repo root (overwrites sheet.csv and key.csv with identical output).

### 36 archetype-stratified items

12 archetypes × 3 records each. Per archetype the script aims for one record from each source type (home\_page, app\_store, rss\_feed) and one from each word-count bucket (short < 60 / medium 60–90 / long > 90). The final draw achieved exactly **1 home-page + 1 App Store + 1 RSS record per archetype**.

The board's reference archetype is in `key.csv` only. It is the board's hypothesis about the brand's intended archetype — not a ground-truth label for the excerpt. The corpus includes functional texts even for strong archetype brands.

### 4 "Not enough signal" items

Selected by inspection before the random draw so they cannot occupy an archetype slot or bias the stratified sampling.

| item_id | record_id | Why chosen |
|---|---|---|
| G015 | `harvard--rss_feed--1` | Podcast show-notes meta: describes the show format, not Harvard's brand voice |
| G028 | `under-armour--home_page--1` | Shipping / promotional notice: "FREE Standard Shipping… Presents for them, perks for you" |
| G029 | `the-home-depot--home_page--1` | Product-category navigation listing: no personality, just appliance categories |
| G035 | `toms--home_page--1` | Account T&C + rewards-program boilerplate mixed with product copy |

#### NES item history — two scraping artifacts replaced

The original selection included two bot-scraped non-copy pages:

| Old record_id | Type | Text |
|---|---|---|
| `budweiser--home_page--1` | Bot-block / loading page | "Pardon Our Interruption. We're getting everything ready…" |
| `canva--home_page--1` | Browser-error page | "Unsupported client – Canva. It seems you are using an old or unsupported browser…" |

These were replaced with real functional brand text (`the-home-depot`, `toms`). See the Limitations section for the data-quality implication.

---

## Source coverage

Every archetype achieved 1 record per source type:

| Archetype | home\_page | app\_store | rss\_feed |
|---|---|---|---|
| Innocent | 1 | 1 | 1 |
| Everyman | 1 | 1 | 1 |
| Hero | 1 | 1 | 1 |
| Rebel | 1 | 1 | 1 |
| Explorer | 1 | 1 | 1 |
| Sage | 1 | 1 | 1 |
| Magician | 1 | 1 | 1 |
| Lover | 1 | 1 | 1 |
| Jester | 1 | 1 | 1 |
| Caregiver | 1 | 1 | 1 |
| Creator | 1 | 1 | 1 |
| Ruler | 1 | 1 | 1 |

---

## Masking method

`mask_brand(text, brand, source_url)` replaces four forms of the brand name, then `_assert_brand_masked()` verifies that all five forms are absent.

**Forms masked and checked:**

| # | Form | Example (brand = "The North Face") | Token |
|---|---|---|---|
| 1 | Whole brand name, case-insensitive | "The North Face" / "the north face" | `[brand]` |
| 2 | Possessive `{brand}'s` with word-boundary anchor | "The North Face's" | covered by 1; checked explicitly |
| 3 | Stem without trailing `'s` | "Ben & Jerry" (brand = "Ben & Jerry's") | `[brand]` |
| 4 | Domain derived from `source_url` | "thenorthface.com" | `[brand].com` |
| 5 | `@handle` slug | "@thenorthface" | `@[brand]` |

**Slug derivation:** brand lowercased → NFKD-normalised (strips accents) → non-alphanumeric removed. "The North Face" → "thenorthface"; "Häagen-Dazs" → "haagendazs".

**Domain derivation:** `urlparse(source_url).netloc` with `www.` stripped. For `home_page` records this is the brand's own domain. For `app_store` records it is `apps.apple.com`; for `rss_feed` records it is the podcast-hosting subdomain — neither appears in the texts, making step 4 a no-op for those source types.

---

## Limitations

### Masking cannot hide content clues

Replacing the brand name with `[brand]` removes the most obvious identity signal but not content clues embedded in the text. Examples from this set:

- **Disney (G005):** "The official website for all things [brand]: theme parks, resorts, movies, tv programs, characters…" — the product portfolio identifies Disney even without the name.
- **TOMS (G035):** "[brand].com. By creating an account, you will be automatically enrolled in our [brand] Rewards Program… 408,000 lives were positively impacted just by you shopping with [brand]." — the reward-program name and impact-number are TOMS-specific.

Labelers who recognise the content may assign the brand's well-known archetype rather than reading the text. The `certainty` and `notes` columns help surface this; the researcher should cross-tabulate certainty with agreement against `reference_archetype`.

### The A3 "clean" corpus contains non-copy pages

The original two NES candidates (`budweiser--home_page--1`, `canva--home_page--1`) were scraping artifacts — a Budweiser bot-block page and a Canva browser-error page. Both passed A3's quality checks (≥ 20 words, English, unique text, all fields present), which means the "clean" corpus includes pages that are not brand copy at all. The collection script scraped the top-level URL and accepted whatever the server returned; a site that served a bot-block or error page instead of the homepage was recorded as a valid record.

Implication for eval design: NES items drawn from the corpus may include artifacts rather than genuine functional copy. We identified and replaced the two known artifacts; there may be more. Any NES item whose text is a scraping artifact tells us nothing useful about the model's ability to identify low-signal copy — it only tests that the model doesn't hallucinate an archetype from effectively random text.

### toms--home\_page--1 is a mixed functional/brand item

The TOMS NES item contains both T&C boilerplate ("By creating an account, you will be automatically enrolled… and you agree to our:") and genuine Caregiver brand copy ("Your [brand] purchase helps support children's education… 408,000 lives were positively impacted"). A labeler who reads the full text may assign Caregiver rather than Not enough signal. This is intentionally left in as a hard case: the question is whether the functional language dilutes the archetype signal enough to push the label to NES.

### Multi-word brand first-word clues

For brands like "The North Face" or "The Home Depot", masking removes the full phrase but leaves the component words as common English nouns ("north", "home", "depot"). The check in `_assert_brand_masked()` does not flag these because the common noun could appear in any text. A determined labeler could still recognise the brand from context ("home improvement needs: appliances, bathroom decorating ideas").
