"""
Analysis pipeline for JungAI v2.

analyze(request, client, k, rng) is the single public entry point.
It runs k parallel scoring calls, repairs malformed replies once, aggregates
the valid runs, and returns a fully-validated AnalysisResult.

Design doc §5.2 (request flow), §8 (scoring method), §9 (reliability).
"""

import json
import logging
import os
import random
import re
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from pydantic import ValidationError

from jungai.archetypes import ARCHETYPES, ArchetypeDefinition
from jungai.client import AuthError, BudgetExceeded, ModelClient
from jungai.prompts import render_prompt
from jungai.schema import (
    AnalysisRequest,
    AnalysisResult,
    ArchetypeResult,
    Archetype,
    EvidenceSpan,
    ModelScoreResponse,
    VoiceLabel,
)
from jungai.scoring import (
    aggregate_median,
    confidence_band,
    intended_match,
    verify_evidence,
    voice_label,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Public constants
# ---------------------------------------------------------------------------

PROMPT_VERSION = "score_v1"

# ---------------------------------------------------------------------------
# Module-level tuning constants
# ---------------------------------------------------------------------------

_MAX_TOKENS = 4000  # Thinking tokens count toward max_tokens, so the JSON needs headroom.
_TIMEOUT = 30.0
_MIN_VALID_RUNS = 2  # pipeline stops and raises AnalysisFailed below this

# Appended to the original prompt when the first reply can't be parsed.
# Tells the model exactly what went wrong without echoing any model output.
_REPAIR_SUFFIX = (
    "\n\nYour last reply could not be used: the JSON was missing, malformed, "
    "or did not match the required schema. "
    "Return only the JSON object in the required structure, "
    "with no prose before it and no code fence around it."
)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class AnalysisFailed(Exception):
    """
    Fewer than 2 valid scoring runs completed.

    The message is user-safe — no stack traces, no raw model output.
    Design doc §9: "Fewer than 2 of k runs succeed → Stop → error screen."
    """


class _ParseFailure(Exception):
    """
    Internal: a model reply couldn't be stripped, parsed, or validated.
    Triggers one repair retry; any other exception drops the run immediately.
    """


# ---------------------------------------------------------------------------
# Prompt rendering helpers
# ---------------------------------------------------------------------------


def _format_definitions(archetypes: list[ArchetypeDefinition]) -> str:
    """
    Render a list of ArchetypeDefinitions as a Markdown bullet block.

    The caller passes a *shuffled copy* of ARCHETYPES so each scoring call
    sees a different archetype order — this cancels position bias in the
    median aggregation (design doc §7).
    """
    lines = []
    for a in archetypes:
        brands = ", ".join(a.example_brands[:4])
        lines.append(
            f'- **{a.name}** — {a.core_motivation}. "{a.motto}". Examples: {brands}.'
        )
    return "\n".join(lines)


def _render_scoring_prompt(request: AnalysisRequest, rng: random.Random) -> str:
    """Render one scoring prompt with a fresh archetype shuffle from rng."""
    shuffled = list(ARCHETYPES)
    rng.shuffle(shuffled)
    definitions = _format_definitions(shuffled)
    return render_prompt(PROMPT_VERSION, copy=request.copy_text, definitions=definitions)


# ---------------------------------------------------------------------------
# Response parsing
# ---------------------------------------------------------------------------


def _strip_code_fence(text: str) -> str:
    """Remove an optional ```json ... ``` code fence, then strip whitespace."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*\n?", "", t)
    t = re.sub(r"\n?```\s*$", "", t)
    return t.strip()


def _parse_and_validate(raw: str) -> ModelScoreResponse:
    """
    Strip fences, extract the outermost JSON object, and validate the schema.

    Raises:
        _ParseFailure: on any parse or validation failure.
    """
    text = _strip_code_fence(raw)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise _ParseFailure("no JSON object found in reply")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise _ParseFailure(f"JSON decode error: {exc}") from exc
    try:
        return ModelScoreResponse.model_validate(data)
    except ValidationError as exc:
        raise _ParseFailure(f"schema validation failed: {exc}") from exc


# ---------------------------------------------------------------------------
# Single scoring call with repair retry
# ---------------------------------------------------------------------------


def _score_one(
    client: ModelClient,
    prompt: str,
    run_idx: int,
) -> ModelScoreResponse | None:
    """
    Make one scoring call (with one repair retry on parse failure).

    Returns a validated ModelScoreResponse, or None if both attempts fail.
    BudgetExceeded and AuthError are re-raised so the pipeline can surface
    them rather than silently dropping runs.

    Logs only: stage, run index, attempt, error type, latency.
    Never logs the prompt text, raw model output, or any user copy.
    """
    t0 = time.monotonic()

    # First attempt
    try:
        raw = client.complete(prompt, max_tokens=_MAX_TOKENS, timeout=_TIMEOUT)
        result = _parse_and_validate(raw)
        logger.debug(
            "stage=score run=%d attempt=1 status=ok latency=%.1fs",
            run_idx,
            time.monotonic() - t0,
        )
        return result

    except _ParseFailure as exc:
        logger.warning(
            "stage=score run=%d attempt=1 status=parse_failure error_type=%s — retrying",
            run_idx,
            type(exc).__name__,
        )

    except (BudgetExceeded, AuthError):
        raise  # propagate immediately; don't silently drop

    except Exception as exc:
        if os.environ.get("JUNGAI_DEBUG") == "1":
            print(
                f"[JUNGAI_DEBUG] run={run_idx} attempt=1 {type(exc).__name__}\n"
                + traceback.format_exc(),
                file=sys.stderr,
            )
        logger.warning(
            "stage=score run=%d attempt=1 status=error error_type=%s latency=%.1fs",
            run_idx,
            type(exc).__name__,
            time.monotonic() - t0,
        )
        return None

    # Repair retry (only reached on _ParseFailure above)
    try:
        raw = client.complete(
            prompt + _REPAIR_SUFFIX, max_tokens=_MAX_TOKENS, timeout=_TIMEOUT
        )
        result = _parse_and_validate(raw)
        logger.info(
            "stage=score run=%d attempt=2 status=repaired latency=%.1fs",
            run_idx,
            time.monotonic() - t0,
        )
        return result

    except (BudgetExceeded, AuthError):
        raise

    except Exception as exc:
        if os.environ.get("JUNGAI_DEBUG") == "1":
            print(
                f"[JUNGAI_DEBUG] run={run_idx} attempt=2 {type(exc).__name__}\n"
                + traceback.format_exc(),
                file=sys.stderr,
            )
        logger.warning(
            "stage=score run=%d attempt=2 status=error error_type=%s latency=%.1fs",
            run_idx,
            type(exc).__name__,
            time.monotonic() - t0,
        )
        return None


# ---------------------------------------------------------------------------
# Evidence deduplication
# ---------------------------------------------------------------------------


def _dedup_subsumed_spans(spans: list[EvidenceSpan]) -> list[EvidenceSpan]:
    """
    Remove spans whose phrase is a verbatim substring of a longer span's phrase.

    When a model returns both "tasty little drinks" and "natural, tasty little
    drinks" for the same archetype, only the longer phrase carries new
    information — the shorter one is entirely contained in it.  Keeping both
    would inflate the evidence count and cause the UI to show a redundant tag.

    Args:
        spans: Verified spans for a single archetype (phrases are unique).

    Returns:
        A new list with contained-phrase spans removed; order is preserved.
    """
    result: list[EvidenceSpan] = []
    for span in spans:
        subsumed = any(
            other.phrase != span.phrase and span.phrase in other.phrase
            for other in spans
        )
        if not subsumed:
            result.append(span)
    return result


# ---------------------------------------------------------------------------
# Rationale builder
# ---------------------------------------------------------------------------


def _build_rationale(
    archetype: Archetype, spans: list[EvidenceSpan], score: int
) -> str:
    """
    Build a one-sentence rationale from verified evidence spans.

    Rationale v1: a deterministic sentence constructed in code from the
    verified evidence — no extra model call.  A model-written explanation
    step (using only verified evidence, design doc §7) can replace this later.
    """
    if not spans:
        return (
            f"The writing scored {score} for {archetype.value} "
            "with no verified phrase evidence."
        )
    quoted = ", ".join(f'"{s.phrase}"' for s in spans[:3])
    n = len(spans)
    plural = "phrase" if n == 1 else "phrases"
    return (
        f"The writing scored {score} for {archetype.value}, "
        f"supported by {n} verified {plural}: {quoted}."
    )


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def analyze(
    request: AnalysisRequest,
    client: ModelClient,
    k: int = 3,
    rng: random.Random | None = None,
) -> AnalysisResult:
    """
    Score brand copy against 12 archetypes and return a validated AnalysisResult.

    Args:
        request: The user's submission, already validated by AnalysisRequest.
        client:  A ModelClient implementation.  FakeClient for tests;
                 AnthropicClient in production.
        k:       Number of independent scoring calls to run in parallel.
                 Each uses a fresh archetype shuffle to cancel position bias.
        rng:     Seeded Random instance.  Inject in tests for deterministic
                 prompt order.  Defaults to a fresh unseeded instance.

    Raises:
        AnalysisFailed: Fewer than 2 valid runs completed.  Message is
                        user-safe (no stack traces, no model output).
        BudgetExceeded: The process-level call budget was exhausted.
        AuthError:      The API key was rejected.
    """
    if rng is None:
        rng = random.Random()

    # Render k prompts before launching threads (sequential + rng-dependent).
    prompts = [_render_scoring_prompt(request, rng) for _ in range(k)]

    # Run all k calls in parallel.
    t_wall = time.monotonic()
    futures = []
    with ThreadPoolExecutor(max_workers=k) as executor:
        for i, prompt in enumerate(prompts):
            futures.append(executor.submit(_score_one, client, prompt, i))
    # All futures are complete when the with-block exits.
    responses: list[ModelScoreResponse | None] = [f.result() for f in futures]

    logger.info(
        "stage=score runs_submitted=%d wall=%.1fs",
        k,
        time.monotonic() - t_wall,
    )

    valid: list[ModelScoreResponse] = [r for r in responses if r is not None]

    if len(valid) < _MIN_VALID_RUNS:
        raise AnalysisFailed(
            "We couldn't get a reliable reading. Please try again."
        )

    # --- Evidence --------------------------------------------------------

    # Collect spans from all valid runs; deduplicate by phrase text.
    all_spans: list[EvidenceSpan] = []
    seen_phrases: set[str] = set()
    for run in valid:
        for span in run.evidence:
            if span.phrase not in seen_phrases:
                seen_phrases.add(span.phrase)
                all_spans.append(span)

    # Verify every span against the actual copy (verbatim substring check).
    # Never log the copy or the spans — only the dropped count.
    verified_spans, dropped = verify_evidence(request.copy_text, all_spans)
    logger.debug("stage=verify dropped=%d kept=%d", dropped, len(verified_spans))

    # Index verified spans by archetype for quick lookup.
    spans_by_arch: dict[Archetype, list[EvidenceSpan]] = {}
    for span in verified_spans:
        spans_by_arch.setdefault(span.archetype, []).append(span)

    # Within each archetype, drop spans whose phrase is contained in a longer
    # sibling span — the longer phrase already covers the shorter evidence.
    spans_by_arch = {
        arch: _dedup_subsumed_spans(arch_spans)
        for arch, arch_spans in spans_by_arch.items()
    }

    # --- Scoring ---------------------------------------------------------

    median_scores = aggregate_median([r.scores for r in valid])

    word_count = len(request.copy_text.split())
    label, label_reason = voice_label(median_scores, word_count)

    # Top two archetypes by median score (used for primary/secondary results
    # and the intended-match comparison).
    sorted_archs = sorted(Archetype, key=lambda a: median_scores[a], reverse=True)
    primary_arch = sorted_archs[0]
    secondary_arch = sorted_archs[1]

    # Per-run top archetype — feeds the confidence agreement measure.
    run_tops: list[Archetype] = [
        max(r.scores, key=lambda a: r.scores[a]) for r in valid
    ]

    primary_verified = spans_by_arch.get(primary_arch, [])
    conf_band, conf_reason = confidence_band(
        primary_arch,
        median_scores,
        run_tops,
        len(primary_verified),
    )

    # --- Intended match --------------------------------------------------

    match: Literal["match", "secondary", "mismatch"] | None = None
    if request.intended_archetype is not None:
        match = intended_match(
            request.intended_archetype, primary_arch, secondary_arch
        )

    # --- Build result ----------------------------------------------------

    if label == VoiceLabel.NOT_ENOUGH_SIGNAL:
        # Schema validator requires primary/secondary to be None here —
        # naming an archetype when there is no signal would overclaim.
        primary_result: ArchetypeResult | None = None
        secondary_result: ArchetypeResult | None = None
    else:
        secondary_verified = spans_by_arch.get(secondary_arch, [])
        primary_result = ArchetypeResult(
            archetype=primary_arch,
            score=median_scores[primary_arch],
            evidence=primary_verified,
            rationale=_build_rationale(
                primary_arch, primary_verified, median_scores[primary_arch]
            ),
        )
        secondary_result = ArchetypeResult(
            archetype=secondary_arch,
            score=median_scores[secondary_arch],
            evidence=secondary_verified,
            rationale=_build_rationale(
                secondary_arch, secondary_verified, median_scores[secondary_arch]
            ),
        )

    # model_id: read from the client if it exposes _model (AnthropicClient),
    # otherwise fall back to "fake" (FakeClient in tests).
    model_id: str = getattr(client, "_model", "fake")

    logger.info(
        "stage=result runs=%d label=%s confidence=%s dropped_evidence=%d",
        len(valid),
        label.value,
        conf_band.value,
        dropped,
    )

    return AnalysisResult(
        prompt_version=PROMPT_VERSION,
        model_id=model_id,
        runs=len(valid),
        scores=median_scores,
        primary=primary_result,
        secondary=secondary_result,
        label=label,
        label_reason=label_reason,
        confidence=conf_band,
        confidence_reason=conf_reason,
        intended_match=match,
        dropped_evidence=dropped,
    )
