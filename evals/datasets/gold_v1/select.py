"""
select.py — reproducible selection of 40 excerpts for the gold calibration set.

Run from the repo root:
    python evals/datasets/gold_v1/select.py

Writes two files in the same directory:
    sheet.csv  — given to labelers: item_id, masked excerpt, empty label columns
    key.csv    — kept by the researcher: brand, source, reference archetype, seed

Selection method
----------------
4 "Not enough signal" candidates are HAND-PICKED before random sampling.
They are records whose text is functional, generic, or non-brand rather than
brand voice.  Picking them by inspection means the random seed cannot affect
which functional texts appear, and the archetype-stratified sampling cannot
accidentally include them.

NES ITEM HISTORY (see README.md "Limitations"):
  The original selection included two scraping artifacts:
    budweiser--home_page--1  : bot-block / loading page ("Pardon Our Interruption")
    canva--home_page--1      : browser-error page ("Unsupported client")
  These were NOT brand copy.  They were replaced in this version with real
  functional copy from the corpus:
    the-home-depot--home_page--1  : product-category navigation listing
    toms--home_page--1            : account T&C + rewards-program boilerplate
  The two kept items (under-armour promo notice, harvard podcast meta) are
  genuine brand-website text that simply has no archetype signal.

The 36 archetype slots are filled by a seeded RNG:
  - 12 archetypes × 3 records each
  - Per archetype: aim for one record per source type (home_page, app_store,
    rss_feed), preferring short / medium / long word-count buckets (<60 / 60–90
    / >90) to spread signal density
  - Within each source × bucket, the RNG picks one record
  - If a source or bucket is unavailable, fill from remaining records

All records are sorted by record_id before random selection so the output is
identical on every machine regardless of filesystem order.

Brand name masking
------------------
mask_brand() replaces five forms of the brand name with neutral tokens so
labelers judge the writing, not the company's reputation:

  1. Whole brand name (case-insensitive)   → [brand]
  2. Stem without trailing "'s"            → [brand]  (e.g. "Ben & Jerry")
  3. Domain derived from source URL        → [brand].com
     (home_page records: brand's own domain; other sources: podcast/app-store
      URLs that won't appear in the text — effectively a no-op)
  4. @handle slug                          → @[brand]
     (slug = brand name lowercased, non-alphanumeric stripped, unicode normalised)

Possessives (e.g. "Nike's") are covered by form 1: the brand name is a
substring of its possessive, so the brand-name pattern replaces them.

After masking, _assert_brand_masked() verifies all five forms are absent,
failing loudly on any breach.  Known content-clue limitations (things that
survive masking) are documented in README.md.
"""

import csv
import random
import re
import unicodedata
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlparse

# ---------------------------------------------------------------------------
# Configuration — change SEED here and re-run to reproduce exactly
# ---------------------------------------------------------------------------

SEED = 42

CORPUS_PATH = Path("assignments/03-data-pipeline/data/brand_copy.csv")
OUT_DIR = Path("evals/datasets/gold_v1")

# Hand-picked IDs for the 4 "Not enough signal" slots.
# Chosen by inspection: these texts are clearly functional / non-brand-voice,
# so the model should return NOT_ENOUGH_SIGNAL regardless of which brand
# posted them.  Selected before random sampling so they don't consume
# archetype slots and can't bias the stratified draw.
#
# Two of the four original artifacts (bot-block, browser-error) were replaced
# with real functional brand copy; see module docstring for history.
NES_IDS: frozenset[str] = frozenset({
    "the-home-depot--home_page--1",  # product-category nav listing — no brand voice
    "toms--home_page--1",             # T&C + account boilerplate mixed with product copy
    "under-armour--home_page--1",     # shipping / promo notice ("FREE Standard Shipping…")
    "harvard--rss_feed--1",           # podcast show-notes meta ("A podcast where the life…")
})

ARCHETYPE_ORDER: list[str] = [
    "Innocent", "Everyman", "Hero", "Rebel", "Explorer",
    "Sage", "Magician", "Lover", "Jester", "Caregiver", "Creator", "Ruler",
]

SOURCE_PREF: list[str] = ["home_page", "app_store", "rss_feed"]

# Word-count bucket boundaries used to spread length diversity within an archetype.
# Short: < WC_MED words    Medium: WC_MED–WC_LONG    Long: > WC_LONG
WC_MED = 60
WC_LONG = 90


# ---------------------------------------------------------------------------
# Masking helpers
# ---------------------------------------------------------------------------


def _derive_domain(source_url: str) -> str:
    """
    Extract the bare domain from a URL, stripping only the www. prefix.

    "https://www.thenorthface.com/en-us" → "thenorthface.com"
    "https://apps.apple.com/us/app/..."  → "apps.apple.com"
    "https://feeds.acast.com/public/..."  → "feeds.acast.com"

    We strip www. only (not other subdomains) so the returned string is what
    actually appears in a typical in-text URL citation, e.g. "thenorthface.com"
    rather than the full "www.thenorthface.com".
    """
    netloc = urlparse(source_url).netloc
    if netloc.startswith("www."):
        netloc = netloc[4:]
    return netloc


def _derive_handle_slug(brand: str) -> str:
    """
    Derive the alphanumeric slug used in social-media handles from a brand name.

    Steps:
      1. NFKD-normalise to decompose accented characters (ä → a + combining mark).
      2. Drop non-ASCII bytes so the combining marks are stripped cleanly.
      3. Lowercase and remove every character that isn't a-z or 0-9.

    "IKEA"           → "ikea"
    "The North Face" → "thenorthface"
    "Ben & Jerry's"  → "benjerrys"
    "Häagen-Dazs"    → "haagendazs"

    Why: a text that says "tag @thenorthface" reveals the brand even after the
    full name "The North Face" has been replaced with "[brand]".
    """
    nfkd = unicodedata.normalize("NFKD", brand)
    ascii_only = nfkd.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]", "", ascii_only.lower())


# ---------------------------------------------------------------------------
# Masking
# ---------------------------------------------------------------------------


def mask_brand(text: str, brand: str, source_url: str) -> str:
    """
    Replace every identity-revealing form of the brand name with neutral tokens.

    Applied in order so later steps don't re-match what earlier steps replaced:

    1. Whole brand name (case-insensitive) → [brand]
       Covers single-word brands, multi-word phrases, and possessives:
       "Nike's" becomes "[brand]'s" because "Nike" is a substring of "Nike's".
       Also catches URL-embedded names: "fedex.com" → "[brand].com".

    2. Stem without trailing "'s" → [brand]
       For brands like "Ben & Jerry's", step 1 masks the full name but "Ben &
       Jerry" (without the 's) may still appear in the text.  This step removes
       the stem.  No-op when brand doesn't end in "'s".

    3. Domain derived from source_url → [brand].com
       For home_page records this is the brand's own domain (e.g.
       "thenorthface.com").  For app_store / rss_feed records the extracted
       domain is a third-party URL (apps.apple.com, feeds.acast.com) that
       doesn't appear in the text, making this step a no-op for those records.

    4. @handle slug → @[brand]
       Slug = brand lowercased, unicode-normalised, non-alphanumeric stripped.
       Catches "@thenorthface" in a text where "The North Face" is already
       masked because the slug contains no spaces or punctuation.

    Args:
        text:       Original corpus text.
        brand:      Brand name string from the corpus brand column.
        source_url: source_url from the same corpus row; used to derive domain.

    Returns:
        Masked text ready to be verified by _assert_brand_masked().
    """
    # Step 1: whole brand name (covers possessives and URL-embedded names).
    text = re.sub(re.escape(brand), "[brand]", text, flags=re.IGNORECASE)

    # Step 2: stem without trailing "'s" (e.g. "Ben & Jerry" for "Ben & Jerry's").
    if brand.endswith("'s"):
        stem = brand[:-2]
        text = re.sub(re.escape(stem), "[brand]", text, flags=re.IGNORECASE)

    # Step 3: domain derived from source URL.
    domain = _derive_domain(source_url)
    if domain:
        text = re.sub(re.escape(domain), "[brand].com", text, flags=re.IGNORECASE)

    # Step 4: @handle slug.
    slug = _derive_handle_slug(brand)
    if slug:
        text = re.sub(r"@" + re.escape(slug), "@[brand]", text, flags=re.IGNORECASE)

    return text


def _assert_brand_masked(
    item_id: str,
    masked: str,
    brand: str,
    source_url: str,
) -> None:
    """
    Raise ValueError if any identity-revealing form of the brand survives masking.

    Five forms are checked, mirroring the four masking steps in mask_brand()
    plus an explicit possessive check:

    1. Whole brand name (case-insensitive) — primary check; covers possessives
       ("Nike's") and URL-embedded names ("fedex.com") via substring match.

    2. Possessive form "{brand}'s" with left word-boundary anchor — explicitly
       catches the possessive even for multi-word brands that already end in
       punctuation (e.g. "Victoria's Secret's"), where the substring logic in
       check 1 might not apply cleanly.

    3. Stem without trailing "'s" (e.g. "Ben & Jerry") — a text may cite the
       brand informally without the possessive suffix; the full-name match in
       check 1 would miss it.

    4. Domain derived from source_url — multi-word brands have compound domains
       ("thenorthface.com") that contain no spaces and therefore escape the
       brand-name pattern.  For app_store / rss_feed records the extracted
       domain is a third-party URL that never appears in the text.

    5. @handle slug — slugified handle (e.g. "@thenorthface") contains no
       spaces or punctuation and therefore escapes the brand-name pattern.

    Known content-clue limitations NOT caught here are documented in README.md.
    """

    def _fail(form: str, detail: str = "") -> None:
        raise ValueError(
            f"[{item_id}] Masking breach — {form} still present after mask_brand()."
            + (f"\n  Detail: {detail}" if detail else "")
            + f"\n  Excerpt: {masked[:200]!r}"
        )

    lower = masked.lower()

    # Check 1: whole brand name.
    if brand.lower() in lower:
        _fail(f"brand name {brand!r}")

    # Check 2: possessive form with word-boundary anchor.
    if re.search(r"\b" + re.escape(brand) + r"'s\b", masked, re.IGNORECASE):
        _fail(f"possessive {brand!r}+'s")

    # Check 3: stem without trailing "'s".
    if brand.endswith("'s"):
        stem = brand[:-2]
        if stem.lower() in lower:
            _fail(f"stem {stem!r} (brand without trailing \\'s)")

    # Check 4: domain derived from source URL.
    domain = _derive_domain(source_url)
    if domain and domain.lower() in lower:
        _fail(f"domain {domain!r}", f"derived from source_url {source_url!r}")

    # Check 5: @handle slug.
    slug = _derive_handle_slug(brand)
    if slug and f"@{slug}" in lower:
        _fail(f"handle @{slug!r}")


# ---------------------------------------------------------------------------
# Selection helpers
# ---------------------------------------------------------------------------


def word_count_bucket(wc: int) -> int:
    """Return 0 (short), 1 (medium), or 2 (long) for a word count."""
    if wc < WC_MED:
        return 0
    if wc <= WC_LONG:
        return 1
    return 2


def select_three(
    records: list[dict],
    rng: random.Random,
) -> list[dict]:
    """
    Select 3 records from a list, mixing sources and word-count buckets.

    Strategy:
    1. For each of the three source types in SOURCE_PREF order, pick one
       record from that source, preferring the target length bucket.
    2. If a source has no records, skip it and fill the slot from whatever
       records remain (any source, any bucket).
    3. Within a candidate pool, the RNG picks.

    Args:
        records: All corpus records for one archetype (NES IDs already removed).
                 Must be sorted by record_id before calling so the draw is
                 machine-independent.
        rng: Seeded RNG; caller owns the state so draws across archetypes
             advance the same sequence.

    Returns:
        Exactly 3 records (or fewer if the archetype has < 3 records total,
        which doesn't happen in this corpus).
    """
    # Assign a target bucket to each source slot so length diversity is spread
    # across all three picks.  Shuffle the assignment so it isn't always
    # short=home_page, medium=app_store, long=rss.
    target_buckets = [0, 1, 2]
    rng.shuffle(target_buckets)
    source_target = dict(zip(SOURCE_PREF, target_buckets))

    by_source: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        by_source[r["source"]].append(r)

    selected: list[dict] = []
    used_ids: set[str] = set()

    for src in SOURCE_PREF:
        candidates = [r for r in by_source[src] if r["record_id"] not in used_ids]
        if not candidates:
            continue

        tb = source_target[src]
        same_bucket = [r for r in candidates if word_count_bucket(int(r["word_count"])) == tb]
        pool = same_bucket if same_bucket else candidates

        # Shuffle so we don't always pick the alphabetically-first record.
        pool = list(pool)  # copy before in-place shuffle
        rng.shuffle(pool)
        chosen = pool[0]
        selected.append(chosen)
        used_ids.add(chosen["record_id"])

    # Fill any remaining slots (happens when an archetype lacks all 3 sources).
    if len(selected) < 3:
        remaining = [r for r in records if r["record_id"] not in used_ids]
        remaining = list(remaining)
        rng.shuffle(remaining)
        for r in remaining:
            if len(selected) >= 3:
                break
            selected.append(r)
            used_ids.add(r["record_id"])

    return selected[:3]


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    """Run the selection and write sheet.csv and key.csv."""
    rng = random.Random(SEED)

    with open(CORPUS_PATH) as f:
        all_rows = list(csv.DictReader(f))

    # Verify every NES_ID is actually in the corpus before proceeding.
    corpus_ids = {r["record_id"] for r in all_rows}
    missing = NES_IDS - corpus_ids
    if missing:
        raise ValueError(f"NES_IDS not found in corpus: {missing}")

    # Separate NES records from the pool used for archetype sampling.
    nes_rows = [r for r in all_rows if r["record_id"] in NES_IDS]
    pool = [r for r in all_rows if r["record_id"] not in NES_IDS]

    # Sort pool by record_id so the draw is filesystem-order-independent.
    pool.sort(key=lambda r: r["record_id"])

    # Group by archetype and select 3 per archetype.
    by_arch: dict[str, list[dict]] = defaultdict(list)
    for r in pool:
        by_arch[r["archetype_reference"]].append(r)

    archetype_rows: list[dict] = []
    for arch in ARCHETYPE_ORDER:
        three = select_three(by_arch[arch], rng)
        if len(three) < 3:
            raise ValueError(
                f"Could not select 3 records for archetype {arch!r} (got {len(three)})"
            )
        archetype_rows.extend(three)

    # Combine all 40 and shuffle so labelers don't see archetypes grouped.
    all_selected = archetype_rows + nes_rows
    rng.shuffle(all_selected)

    # Build item records: mask brand names, verify masking, assign IDs.
    items: list[dict] = []
    for i, r in enumerate(all_selected, 1):
        item_id = f"G{i:03d}"
        masked = mask_brand(r["text"], r["brand"], r["source_url"])

        # Fail loudly if masking left any brand-name trace.
        # See _assert_brand_masked for what is and isn't checked.
        _assert_brand_masked(item_id, masked, r["brand"], r["source_url"])

        # Recount words on the masked text: [brand] is one token, same as most
        # single-word brand names.  Multi-word brands (e.g. "Ben & Jerry's")
        # will count as 1 instead of 3, so the count may be slightly lower.
        wc = len(masked.split())

        items.append({
            "item_id": item_id,
            "record_id": r["record_id"],
            "brand": r["brand"],
            "source": r["source"],
            "source_url": r["source_url"],
            "reference_archetype": r["archetype_reference"],
            "is_nes_candidate": r["record_id"] in NES_IDS,
            "excerpt": masked,
            "word_count": wc,
        })

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # --- sheet.csv (given to labelers) ---
    sheet_fields = [
        "item_id", "excerpt", "word_count",
        "top_archetype", "second_archetype", "label", "certainty", "notes",
    ]
    with open(OUT_DIR / "sheet.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=sheet_fields)
        writer.writeheader()
        for item in items:
            writer.writerow({
                "item_id": item["item_id"],
                "excerpt": item["excerpt"],
                "word_count": item["word_count"],
                "top_archetype": "",
                "second_archetype": "",
                "label": "",
                "certainty": "",
                "notes": "",
            })

    # --- key.csv (researcher only — do not send to labelers) ---
    key_fields = [
        "item_id", "brand", "source", "source_url",
        "record_id", "reference_archetype", "is_nes_candidate", "seed",
    ]
    with open(OUT_DIR / "key.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=key_fields)
        writer.writeheader()
        for item in items:
            writer.writerow({
                "item_id": item["item_id"],
                "brand": item["brand"],
                "source": item["source"],
                "source_url": item["source_url"],
                "record_id": item["record_id"],
                "reference_archetype": item["reference_archetype"],
                "is_nes_candidate": item["is_nes_candidate"],
                "seed": SEED,
            })

    # --- Summary to stdout ---
    arch_counts: dict[str, int] = defaultdict(int)
    src_counts: dict[str, int] = defaultdict(int)
    nes_count = 0
    for item in items:
        if item["is_nes_candidate"]:
            nes_count += 1
        else:
            arch_counts[item["reference_archetype"]] += 1
        src_counts[item["source"]] += 1

    print(f"Wrote {len(items)} items to {OUT_DIR}/")
    print(f"  Seed: {SEED}")
    print(f"  Archetype items: {len(items) - nes_count}  (3 per archetype × 12)")
    print(f"  NES items: {nes_count}")
    print(f"  Sources: { {k: src_counts[k] for k in sorted(src_counts)} }")
    print()
    print("Per-archetype counts:")
    for arch in ARCHETYPE_ORDER:
        print(f"  {arch}: {arch_counts[arch]}")


if __name__ == "__main__":
    main()
