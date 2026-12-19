# Noise Study Summary

**Brands:** 12  **Readings:** 108  **Triples (k=3):** 1008

## Lead-gap deviation (|measured − reference|)

| Metric | k=1 (single) | k=3 (median-of-3) |
| --- | --- | --- |
| P50 | 6.0 | 5.0 |
| P90 | 16.0 | 13.0 |
| Max | 23 | 21 |

## Top-archetype stability

| | k=1 | k=3 |
| --- | --- | --- |
| Same top as reference (%) | 77.8 | 88.4 |

## Recommendation

**`M_SINGLE = 13`** (ceil(P90 of k=3 lead-gap deviation across all brands and triples))

_Replace the `M_SINGLE = 15` placeholder in `jungai/scoring.py` after_
_verifying this value against the gold set (ADR-001)._

## Per-brand detail

| Brand | Ref top | Ref gap | k1 P90 dev | k1 stability | k3 triples | k3 P90 dev | k3 stability |
| --- | --- | --- | --- | --- | --- | --- | --- |
| innocent drinks | Caregiver | 33 | 23.0 | 100.0% | 84 | 11.0 | 100.0% |
| IKEA | Magician | 23 | 19.0 | 88.9% | 84 | 10.0 | 100.0% |
| Adidas | Hero | 49 | 20.0 | 100.0% | 84 | 14.0 | 100.0% |
| Harley-Davidson | Everyman | 5 | 10.0 | 44.4% | 84 | 5.0 | 77.4% |
| Lonely Planet | Explorer | 33 | 16.0 | 100.0% | 84 | 13.0 | 100.0% |
| The Economist | Sage | 63 | 23.0 | 100.0% | 84 | 16.0 | 100.0% |
| OpenAI | Creator | 23 | 20.0 | 77.8% | 84 | 13.0 | 100.0% |
| Chanel | Lover | 0 | 20.0 | 44.4% | 84 | 16.0 | 54.8% |
| Ben & Jerry's | Caregiver | 10 | 7.0 | 66.7% | 84 | 7.0 | 72.6% |
| TOMS | Caregiver | 56 | 14.0 | 100.0% | 84 | 7.0 | 100.0% |
| Pinterest | Magician | 18 | 16.0 | 66.7% | 84 | 16.0 | 82.1% |
| Four Seasons | Caregiver | 16 | 14.0 | 44.4% | 84 | 16.0 | 73.8% |
