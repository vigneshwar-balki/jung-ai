"""
Pipeline integration tests using FakeClient — no API key, no network.

Each test feeds pre-built JSON strings (or exceptions) to FakeClient and
asserts the pipeline's behaviour: runs count, label, dropped evidence, error
handling, repair retry, and log hygiene.

The SAMPLE_COPY has > 40 words so word-count NES doesn't fire accidentally.
Phrases used in evidence are verbatim substrings of SAMPLE_COPY.
"""

import json
import logging
import random

import pytest

from jungai.client import FakeClient, ModelError, ModelTimeout
from jungai.pipeline import (
    AnalysisFailed,
    _REPAIR_SUFFIX,
    _parse_and_validate,
    analyze,
)
from jungai.schema import (
    AnalysisRequest,
    Archetype,
    VoiceLabel,
)

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

# > 40 words; phrases used in evidence appear verbatim here.
SAMPLE_COPY = (
    "We help you rise to the challenge every single day. "
    "Our mission is to push beyond limits, overcome obstacles, and prove your worth through action. "
    "Nothing is impossible when you train hard and compete with everything you have. "
    "Join the champions who refuse to quit. Excellence is earned, never given."
)

# A phrase that does NOT appear in SAMPLE_COPY.
_PHANTOM_PHRASE = "whisper of the gentle wind"


def _make_request(
    copy_text: str = SAMPLE_COPY,
    intended: Archetype | None = None,
) -> AnalysisRequest:
    return AnalysisRequest(
        copy_text=copy_text,
        whose_brand="organization",
        copy_type="website",
        intended_archetype=intended,
    )


# ---------------------------------------------------------------------------
# JSON response builders
# ---------------------------------------------------------------------------


def _scores(**overrides: int) -> dict[str, int]:
    """Return a scores dict with all 12 archetypes set to 5, then apply overrides."""
    base = {a.value: 5 for a in Archetype}
    base.update(overrides)
    return base


def _response(
    top: str = "Hero",
    top_score: int = 75,
    second: str = "Ruler",
    second_score: int = 45,
    phrases: list[tuple[str, str]] | None = None,
    extra_scores: dict[str, int] | None = None,
) -> str:
    """
    Build a valid ModelScoreResponse JSON string.

    Args:
        top:          Top-scoring archetype name.
        top_score:    Score for top (must be ≥ S_LEAD=50 for Single/Mixed).
        second:       Second archetype name.
        second_score: Score for second.
        phrases:      List of (phrase, archetype) for evidence.
                      Phrases must be verbatim substrings of the copy in use.
        extra_scores: Additional score overrides beyond top/second.
    """
    scores = _scores(**{top: top_score, second: second_score})
    if extra_scores:
        scores.update(extra_scores)

    evidence = []
    for phrase, arch in (phrases or [("rise to the challenge every single day", top)]):
        evidence.append(
            {"phrase": phrase, "archetype": arch, "marker": "challenge framing", "strength": 2}
        )

    return json.dumps({"evidence": evidence, "scores": scores})


def _single_response() -> str:
    """Scores that produce a Single label: Hero=75, gap=30 ≥ M_SINGLE=15."""
    return _response(top="Hero", top_score=75, second="Ruler", second_score=45)


def _low_signal_response() -> str:
    """All scores below S_FLOOR=30 → Not enough signal."""
    return json.dumps({
        "evidence": [],
        "scores": _scores(Innocent=20),
    })


# ---------------------------------------------------------------------------
# 1. All 3 runs valid
# ---------------------------------------------------------------------------


class TestAllRunsValid:
    def test_returns_analysis_result(self) -> None:
        client = FakeClient([_single_response()] * 3)
        result = analyze(_make_request(), client, k=3)
        assert result.runs == 3

    def test_label_is_single(self) -> None:
        """Hero=75, gap=30 → Single (M_SINGLE=15, S_LEAD=50)."""
        client = FakeClient([_single_response()] * 3)
        result = analyze(_make_request(), client, k=3)
        assert result.label == VoiceLabel.SINGLE

    def test_primary_is_hero(self) -> None:
        client = FakeClient([_single_response()] * 3)
        result = analyze(_make_request(), client, k=3)
        assert result.primary is not None
        assert result.primary.archetype == Archetype.HERO

    def test_scores_dict_has_all_twelve(self) -> None:
        client = FakeClient([_single_response()] * 3)
        result = analyze(_make_request(), client, k=3)
        assert set(result.scores.keys()) == set(Archetype)

    def test_intended_match_set_when_archetype_given(self) -> None:
        client = FakeClient([_single_response()] * 3)
        result = analyze(_make_request(intended=Archetype.HERO), client, k=3)
        assert result.intended_match == "match"

    def test_intended_mismatch_when_different(self) -> None:
        client = FakeClient([_single_response()] * 3)
        result = analyze(_make_request(intended=Archetype.SAGE), client, k=3)
        assert result.intended_match == "mismatch"

    def test_intended_match_none_when_not_given(self) -> None:
        client = FakeClient([_single_response()] * 3)
        result = analyze(_make_request(), client, k=3)
        assert result.intended_match is None


# ---------------------------------------------------------------------------
# 2. One malformed then repaired
# ---------------------------------------------------------------------------


class TestRepairRetry:
    def test_repaired_run_counts_in_result(self) -> None:
        """
        Queue: [malformed, valid, valid, valid_repair].
        One initial reply is malformed → repair retry fires → 3 valid total.
        """
        malformed = "this is not json at all {"
        client = FakeClient([
            malformed,
            _single_response(),
            _single_response(),
            _single_response(),  # repair response
        ])
        result = analyze(_make_request(), client, k=3)
        assert result.runs == 3

    def test_repair_suffix_appears_in_one_prompt(self) -> None:
        """The repair retry appends _REPAIR_SUFFIX to the original prompt."""
        malformed = "not json"
        client = FakeClient([
            malformed,
            _single_response(),
            _single_response(),
            _single_response(),
        ])
        analyze(_make_request(), client, k=3)
        # Exactly one of the four prompts received contains the repair marker.
        repair_calls = [
            p for p in client.prompts_received if "could not be used" in p
        ]
        assert len(repair_calls) == 1

    def test_four_total_prompts_sent(self) -> None:
        malformed = "not json"
        client = FakeClient([
            malformed,
            _single_response(),
            _single_response(),
            _single_response(),
        ])
        analyze(_make_request(), client, k=3)
        assert len(client.prompts_received) == 4

    def test_repair_prompt_contains_original_copy(self) -> None:
        """The repair prompt is built from the original prompt + suffix."""
        malformed = "not json"
        client = FakeClient([
            malformed,
            _single_response(),
            _single_response(),
            _single_response(),
        ])
        analyze(_make_request(), client, k=3)
        repair_prompts = [p for p in client.prompts_received if "could not be used" in p]
        assert len(repair_prompts) == 1
        # The repair prompt still contains the copy (inside the prompt template).
        assert SAMPLE_COPY in repair_prompts[0]


# ---------------------------------------------------------------------------
# 3. One fails (model error), two succeed → runs = 2
# ---------------------------------------------------------------------------


class TestOneModelErrorTwoSucceed:
    def test_runs_is_two(self) -> None:
        client = FakeClient([
            ModelTimeout("timed out"),
            _single_response(),
            _single_response(),
        ])
        result = analyze(_make_request(), client, k=3)
        assert result.runs == 2

    def test_result_is_valid(self) -> None:
        client = FakeClient([
            ModelError("failed"),
            _single_response(),
            _single_response(),
        ])
        result = analyze(_make_request(), client, k=3)
        assert result.label == VoiceLabel.SINGLE


# ---------------------------------------------------------------------------
# 4. Two fail → AnalysisFailed
# ---------------------------------------------------------------------------


class TestTwoFailsAnalysisFailed:
    def test_raises_analysis_failed(self) -> None:
        client = FakeClient([
            ModelTimeout("slow"),
            ModelTimeout("slow"),
            _single_response(),
        ])
        with pytest.raises(AnalysisFailed):
            analyze(_make_request(), client, k=3)

    def test_error_message_is_user_safe(self) -> None:
        """The AnalysisFailed message must not contain stack traces or model output."""
        client = FakeClient([
            ModelTimeout("internal detail"),
            ModelTimeout("internal detail"),
            _single_response(),
        ])
        with pytest.raises(AnalysisFailed) as exc_info:
            analyze(_make_request(), client, k=3)
        msg = str(exc_info.value)
        assert "internal detail" not in msg
        assert "Traceback" not in msg

    def test_all_malformed_raises_analysis_failed(self) -> None:
        """Three malformed replies exhaust all repair retries → AnalysisFailed."""
        client = FakeClient([
            "not json",   # malformed; repair:
            "also bad",   # repair for run 0
            "not json",   # malformed; repair:
            "also bad",   # repair for run 1
            "not json",   # malformed; repair:
            "also bad",   # repair for run 2
        ])
        with pytest.raises(AnalysisFailed):
            analyze(_make_request(), client, k=3)


# ---------------------------------------------------------------------------
# 5. Code-fenced JSON accepted
# ---------------------------------------------------------------------------


class TestCodeFenceStripping:
    def test_json_code_fence_accepted(self) -> None:
        fenced = f"```json\n{_single_response()}\n```"
        client = FakeClient([fenced, _single_response(), _single_response()])
        result = analyze(_make_request(), client, k=3)
        assert result.runs == 3

    def test_bare_code_fence_accepted(self) -> None:
        fenced = f"```\n{_single_response()}\n```"
        client = FakeClient([fenced, _single_response(), _single_response()])
        result = analyze(_make_request(), client, k=3)
        assert result.runs == 3

    def test_parse_and_validate_strips_fence_directly(self) -> None:
        fenced = f"```json\n{_single_response()}\n```"
        parsed = _parse_and_validate(fenced)
        assert parsed.scores[Archetype.HERO] == 75


# ---------------------------------------------------------------------------
# 6. Quoted phrase not in copy is dropped and counted
# ---------------------------------------------------------------------------


class TestEvidenceVerification:
    def test_phantom_phrase_is_dropped(self) -> None:
        """A phrase not found verbatim in copy_text must appear in dropped_evidence."""
        resp = _response(
            phrases=[
                ("rise to the challenge every single day", "Hero"),  # GOOD
                (_PHANTOM_PHRASE, "Sage"),  # BAD — not in SAMPLE_COPY
            ]
        )
        client = FakeClient([resp, _single_response(), _single_response()])
        result = analyze(_make_request(), client, k=3)
        assert result.dropped_evidence >= 1

    def test_good_phrase_not_dropped(self) -> None:
        resp = _response(
            phrases=[("rise to the challenge every single day", "Hero")]
        )
        client = FakeClient([resp, _single_response(), _single_response()])
        result = analyze(_make_request(), client, k=3)
        # The good phrase should appear in primary evidence.
        assert result.primary is not None
        phrases = [s.phrase for s in result.primary.evidence]
        assert "rise to the challenge every single day" in phrases

    def test_all_phantom_phrases_zero_evidence_on_primary(self) -> None:
        """All phantom phrases → primary has 0 verified spans → Low confidence."""
        resp = _response(
            top="Hero", top_score=75, second="Ruler", second_score=45,
            phrases=[(_PHANTOM_PHRASE, "Hero")],
        )
        client = FakeClient([resp, resp, resp])
        result = analyze(_make_request(), client, k=3)
        # Confidence must be Low when primary has no verified spans.
        from jungai.schema import ConfidenceBand
        assert result.confidence == ConfidenceBand.LOW


# ---------------------------------------------------------------------------
# 7. Not-enough-signal path
# ---------------------------------------------------------------------------


class TestNotEnoughSignal:
    def test_label_is_not_enough_signal(self) -> None:
        """All scores below S_FLOOR=30 → NOT_ENOUGH_SIGNAL."""
        client = FakeClient([_low_signal_response()] * 3)
        result = analyze(_make_request(), client, k=3)
        assert result.label == VoiceLabel.NOT_ENOUGH_SIGNAL

    def test_primary_and_secondary_are_none(self) -> None:
        client = FakeClient([_low_signal_response()] * 3)
        result = analyze(_make_request(), client, k=3)
        assert result.primary is None
        assert result.secondary is None

    def test_scores_still_populated(self) -> None:
        """Even for NES, the full scores dict is returned."""
        client = FakeClient([_low_signal_response()] * 3)
        result = analyze(_make_request(), client, k=3)
        assert len(result.scores) == 12


# ---------------------------------------------------------------------------
# 8. Same rng → same prompt order
# ---------------------------------------------------------------------------


class TestDeterministicPromptOrder:
    def test_same_seed_same_prompts(self) -> None:
        """Two analyze() calls with the same RNG seed produce identical prompts."""
        rng_a = random.Random(99)
        rng_b = random.Random(99)

        client_a = FakeClient([_single_response()] * 3)
        client_b = FakeClient([_single_response()] * 3)

        analyze(_make_request(), client_a, k=3, rng=rng_a)
        analyze(_make_request(), client_b, k=3, rng=rng_b)

        # Prompts are generated before parallel execution, so the sets match
        # (order in prompts_received may vary due to thread scheduling).
        assert sorted(client_a.prompts_received) == sorted(client_b.prompts_received)

    def test_different_seeds_different_prompts(self) -> None:
        """Different seeds should produce different archetype orderings."""
        rng_a = random.Random(1)
        rng_b = random.Random(2)

        client_a = FakeClient([_single_response()] * 3)
        client_b = FakeClient([_single_response()] * 3)

        analyze(_make_request(), client_a, k=3, rng=rng_a)
        analyze(_make_request(), client_b, k=3, rng=rng_b)

        # With different seeds the archetype order inside the prompt differs,
        # so the sets of prompts should not be equal.
        assert sorted(client_a.prompts_received) != sorted(client_b.prompts_received)


# ---------------------------------------------------------------------------
# 9. Pasted copy never appears in log output
# ---------------------------------------------------------------------------


class TestLogHygiene:
    def test_copy_not_in_log_records(self, caplog: pytest.LogCaptureFixture) -> None:
        """The user's pasted copy must never appear in any log message."""
        secret = "ULTRA_SECRET_BRAND_COPY_MUST_NOT_LEAK_xq7z"
        copy = f"We help you {secret} rise to the challenge every single day. " * 5

        client = FakeClient([_single_response()] * 3)

        with caplog.at_level(logging.DEBUG, logger="jungai.pipeline"):
            analyze(_make_request(copy_text=copy), client, k=3)

        for record in caplog.records:
            msg = record.getMessage()
            assert secret not in msg, (
                f"Secret copy leaked into log message: {msg!r}"
            )

    def test_model_response_not_in_log_records(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Raw model output must not be logged at any level."""
        # Inject a distinctive string inside a valid JSON response.
        marker = "INTERNAL_MODEL_OUTPUT_xq7z"
        resp = _response(phrases=[(
            # phrase must be in SAMPLE_COPY; marker goes in marker field
            "rise to the challenge every single day", "Hero"
        )])
        # Embed the marker into the raw response string but NOT as a phrase.
        raw_with_marker = resp.replace(
            '"challenge framing"', f'"challenge framing {marker}"'
        )
        client = FakeClient([raw_with_marker, _single_response(), _single_response()])

        with caplog.at_level(logging.DEBUG, logger="jungai.pipeline"):
            analyze(_make_request(), client, k=3)

        for record in caplog.records:
            assert marker not in record.getMessage(), (
                f"Model output leaked into log: {record.getMessage()!r}"
            )
