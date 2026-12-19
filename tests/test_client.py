"""
Tests for jungai/client.py.

All tests use FakeClient or mock the SDK — no API key, no network.

Coverage:
  FakeClient     success, exception queued, prompt recording, empty queue,
                 Protocol isinstance check
  Budget guard   within budget, exceeded, error message, daily reset
  AnthropicClient.complete
                 success, retry-then-success (rate limit), retry-then-success
                 (timeout), retry exhausted → RateLimited, retry exhausted
                 → ModelTimeout, auth error no retry, overloaded retried,
                 budget exceeded mid-flight
  Content-block handling
                 ThinkingBlock + TextBlock → text extracted, only ThinkingBlock
                 → ModelError, stop_reason max_tokens → ModelError("truncated")
  get_client     "fake" mode, "anthropic" with key, missing key message,
                 unknown mode, default falls through to anthropic
"""

import httpx2
import pytest
from unittest.mock import MagicMock, patch

import anthropic as _sdk

from jungai.client import (
    AnthropicClient,
    AuthError,
    BudgetExceeded,
    FakeClient,
    ModelClient,
    ModelError,
    ModelTimeout,
    RateLimited,
    _check_and_increment_budget,
    _reset_budget_for_tests,
    get_client,
)


# ---------------------------------------------------------------------------
# Helpers — construct real SDK exceptions (require httpx2 objects)
# ---------------------------------------------------------------------------


def _dummy_request() -> httpx2.Request:
    return httpx2.Request("GET", "http://test")


def _dummy_response(status: int) -> httpx2.Response:
    return httpx2.Response(status, request=_dummy_request())


def _rate_limit_error() -> _sdk.RateLimitError:
    return _sdk.RateLimitError(
        "rate limited", response=_dummy_response(429), body=None
    )


def _overloaded_error() -> _sdk.OverloadedError:
    return _sdk.OverloadedError(
        "overloaded", response=_dummy_response(529), body=None
    )


def _auth_error() -> _sdk.AuthenticationError:
    return _sdk.AuthenticationError(
        "invalid key", response=_dummy_response(401), body=None
    )


def _timeout_error() -> _sdk.APITimeoutError:
    return _sdk.APITimeoutError(request=_dummy_request())


# ---------------------------------------------------------------------------
# Helper — build an AnthropicClient without calling the real constructor
# ---------------------------------------------------------------------------


def _make_anthropic_client(budget: int = 50) -> AnthropicClient:
    """Bypass __init__ and inject a mock _sdk.Anthropic instance."""
    client = AnthropicClient.__new__(AnthropicClient)
    client._model = "claude-haiku-5-5"
    client._budget = budget
    client._client = MagicMock()
    return client


def _mock_response(text: str = "result") -> _sdk.types.Message:
    """Return a real SDK Message with a single TextBlock.

    Using real SDK objects (not MagicMock) ensures the content-block type
    filter ``block.type == "text"`` in AnthropicClient.complete is exercised
    correctly — a MagicMock would silently bypass that check.
    """
    return _sdk.types.Message(
        id="msg_test",
        type="message",
        role="assistant",
        content=[_sdk.types.TextBlock(type="text", text=text)],
        model="claude-haiku-5-5",
        stop_reason="end_turn",
        stop_sequence=None,
        usage=_sdk.types.Usage(input_tokens=10, output_tokens=5),
    )


def _sdk_message(
    content: list,
    stop_reason: str = "end_turn",
) -> _sdk.types.Message:
    """Build a real SDK Message with arbitrary content blocks and stop_reason."""
    return _sdk.types.Message(
        id="msg_test",
        type="message",
        role="assistant",
        content=content,
        model="claude-haiku-5-5",
        stop_reason=stop_reason,
        stop_sequence=None,
        usage=_sdk.types.Usage(input_tokens=10, output_tokens=20),
    )


# ---------------------------------------------------------------------------
# FakeClient
# ---------------------------------------------------------------------------


class TestFakeClient:
    def test_returns_queued_strings_in_order(self) -> None:
        c = FakeClient(["hello", "world"])
        assert c.complete("p", max_tokens=10, timeout=5.0) == "hello"
        assert c.complete("p", max_tokens=10, timeout=5.0) == "world"

    def test_raises_queued_exception(self) -> None:
        err = RateLimited("too fast")
        c = FakeClient([err])
        with pytest.raises(RateLimited, match="too fast"):
            c.complete("p", max_tokens=10, timeout=5.0)

    def test_records_prompts_received(self) -> None:
        c = FakeClient(["r1", "r2"])
        c.complete("first", max_tokens=10, timeout=5.0)
        c.complete("second", max_tokens=10, timeout=5.0)
        assert c.prompts_received == ["first", "second"]

    def test_empty_queue_raises_model_error(self) -> None:
        c = FakeClient([])
        with pytest.raises(ModelError):
            c.complete("p", max_tokens=10, timeout=5.0)

    def test_implements_model_client_protocol(self) -> None:
        assert isinstance(FakeClient([]), ModelClient)

    def test_mixed_string_and_exception_queue(self) -> None:
        c = FakeClient(["ok", ModelTimeout("slow"), "ok2"])
        assert c.complete("p", max_tokens=10, timeout=5.0) == "ok"
        with pytest.raises(ModelTimeout):
            c.complete("p", max_tokens=10, timeout=5.0)
        assert c.complete("p", max_tokens=10, timeout=5.0) == "ok2"


# ---------------------------------------------------------------------------
# Budget guard
# ---------------------------------------------------------------------------


class TestBudgetGuard:
    def setup_method(self) -> None:
        _reset_budget_for_tests()

    def test_allows_calls_within_budget(self) -> None:
        for _ in range(3):
            _check_and_increment_budget(5)  # no exception

    def test_raises_on_first_call_over_budget(self) -> None:
        for _ in range(3):
            _check_and_increment_budget(3)
        with pytest.raises(BudgetExceeded):
            _check_and_increment_budget(3)

    def test_budget_one_allows_exactly_one_call(self) -> None:
        _check_and_increment_budget(1)
        with pytest.raises(BudgetExceeded):
            _check_and_increment_budget(1)

    def test_error_message_contains_limit(self) -> None:
        with pytest.raises(BudgetExceeded, match="10"):
            for _ in range(11):
                _check_and_increment_budget(10)

    def test_reset_restores_budget(self) -> None:
        for _ in range(5):
            _check_and_increment_budget(5)
        _reset_budget_for_tests()
        _check_and_increment_budget(5)  # should not raise


# ---------------------------------------------------------------------------
# Budget guard — daily reset behaviour (clock injected, no real waiting)
# ---------------------------------------------------------------------------


class TestBudgetGuardDaily:
    def setup_method(self) -> None:
        _reset_budget_for_tests()

    def test_budget_resets_when_date_changes(self) -> None:
        """Exhausting the budget on day 1 does not block calls on day 2."""
        day1 = lambda: "2026-01-01"
        day2 = lambda: "2026-01-02"
        for _ in range(3):
            _check_and_increment_budget(3, day1)
        with pytest.raises(BudgetExceeded):
            _check_and_increment_budget(3, day1)   # day1 is exhausted
        # Switching to day2 must not raise — counter resets.
        _check_and_increment_budget(3, day2)

    def test_budget_does_not_reset_same_day(self) -> None:
        """Counter persists within the same UTC day."""
        same_day = lambda: "2026-06-15"
        for _ in range(3):
            _check_and_increment_budget(3, same_day)
        with pytest.raises(BudgetExceeded):
            _check_and_increment_budget(3, same_day)

    def test_new_day_starts_fresh_count(self) -> None:
        """After rollover, the full budget is available again."""
        day1 = lambda: "2026-03-01"
        day2 = lambda: "2026-03-02"
        for _ in range(5):
            _check_and_increment_budget(5, day1)
        # day1 exhausted; day2 should allow exactly 5 more calls
        for _ in range(5):
            _check_and_increment_budget(5, day2)
        with pytest.raises(BudgetExceeded):
            _check_and_increment_budget(5, day2)

    def test_error_message_mentions_midnight(self) -> None:
        """BudgetExceeded message tells the user when it resets."""
        clock = lambda: "2026-01-01"
        with pytest.raises(BudgetExceeded, match="midnight"):
            for _ in range(4):
                _check_and_increment_budget(3, clock)

    def test_multiple_date_rollovers(self) -> None:
        """Budget resets correctly across more than two date changes."""
        for day in ["2026-01-01", "2026-01-02", "2026-01-03"]:
            clock = lambda d=day: d
            _check_and_increment_budget(1, clock)   # first call: ok
            with pytest.raises(BudgetExceeded):
                _check_and_increment_budget(1, clock)  # second call: blocked


# ---------------------------------------------------------------------------
# AnthropicClient.complete
# ---------------------------------------------------------------------------


class TestAnthropicClientComplete:
    def setup_method(self) -> None:
        _reset_budget_for_tests()

    def test_success_returns_text(self) -> None:
        c = _make_anthropic_client()
        c._client.messages.create.return_value = _mock_response("hello")
        with patch("jungai.client.time.sleep"):
            result = c.complete("prompt", max_tokens=100, timeout=30.0)
        assert result == "hello"

    def test_no_sleep_on_first_success(self) -> None:
        c = _make_anthropic_client()
        c._client.messages.create.return_value = _mock_response("ok")
        with patch("jungai.client.time.sleep") as mock_sleep:
            c.complete("p", max_tokens=100, timeout=30.0)
        mock_sleep.assert_not_called()

    def test_retry_then_success_on_rate_limit(self) -> None:
        c = _make_anthropic_client()
        c._client.messages.create.side_effect = [
            _rate_limit_error(),
            _mock_response("retried ok"),
        ]
        with patch("jungai.client.time.sleep") as mock_sleep:
            result = c.complete("p", max_tokens=100, timeout=30.0)
        assert result == "retried ok"
        mock_sleep.assert_called_once_with(AnthropicClient._RETRY_DELAY)

    def test_retry_then_success_on_overloaded(self) -> None:
        c = _make_anthropic_client()
        c._client.messages.create.side_effect = [
            _overloaded_error(),
            _mock_response("ok after overload"),
        ]
        with patch("jungai.client.time.sleep"):
            result = c.complete("p", max_tokens=100, timeout=30.0)
        assert result == "ok after overload"

    def test_retry_then_success_on_timeout(self) -> None:
        c = _make_anthropic_client()
        c._client.messages.create.side_effect = [
            _timeout_error(),
            _mock_response("ok after timeout"),
        ]
        with patch("jungai.client.time.sleep"):
            result = c.complete("p", max_tokens=100, timeout=30.0)
        assert result == "ok after timeout"

    def test_retry_exhausted_raises_rate_limited(self) -> None:
        c = _make_anthropic_client()
        c._client.messages.create.side_effect = [
            _rate_limit_error(),
            _rate_limit_error(),
        ]
        with patch("jungai.client.time.sleep"):
            with pytest.raises(RateLimited):
                c.complete("p", max_tokens=100, timeout=30.0)

    def test_retry_exhausted_raises_model_timeout(self) -> None:
        c = _make_anthropic_client()
        c._client.messages.create.side_effect = [
            _timeout_error(),
            _timeout_error(),
        ]
        with patch("jungai.client.time.sleep"):
            with pytest.raises(ModelTimeout):
                c.complete("p", max_tokens=100, timeout=30.0)

    def test_auth_error_raises_immediately_no_sleep(self) -> None:
        c = _make_anthropic_client()
        c._client.messages.create.side_effect = [
            _auth_error(),
            _mock_response("should not reach"),
        ]
        with patch("jungai.client.time.sleep") as mock_sleep:
            with pytest.raises(AuthError):
                c.complete("p", max_tokens=100, timeout=30.0)
        mock_sleep.assert_not_called()

    def test_auth_error_only_one_api_call(self) -> None:
        c = _make_anthropic_client()
        c._client.messages.create.side_effect = _auth_error()
        with patch("jungai.client.time.sleep"):
            with pytest.raises(AuthError):
                c.complete("p", max_tokens=100, timeout=30.0)
        assert c._client.messages.create.call_count == 1

    def test_budget_exceeded_before_second_attempt(self) -> None:
        """Budget of 1: first call succeeds, second raises BudgetExceeded."""
        c = _make_anthropic_client(budget=1)
        c._client.messages.create.return_value = _mock_response("ok")
        c.complete("p", max_tokens=100, timeout=30.0)
        with pytest.raises(BudgetExceeded):
            c.complete("p", max_tokens=100, timeout=30.0)

    def test_retry_consumes_two_budget_slots(self) -> None:
        """A complete() that retries uses two budget slots."""
        c = _make_anthropic_client(budget=2)
        c._client.messages.create.side_effect = [
            _rate_limit_error(),
            _mock_response("ok"),
        ]
        with patch("jungai.client.time.sleep"):
            c.complete("p", max_tokens=100, timeout=30.0)
        # Budget is now exhausted; next call should fail.
        c._client.messages.create.return_value = _mock_response("ok")
        with pytest.raises(BudgetExceeded):
            c.complete("p", max_tokens=100, timeout=30.0)

    def test_timeout_message_includes_seconds(self) -> None:
        c = _make_anthropic_client()
        c._client.messages.create.side_effect = [_timeout_error(), _timeout_error()]
        with patch("jungai.client.time.sleep"):
            with pytest.raises(ModelTimeout, match="30.0"):
                c.complete("p", max_tokens=100, timeout=30.0)


# ---------------------------------------------------------------------------
# Content-block handling (ThinkingBlock, truncation)
# ---------------------------------------------------------------------------


class TestContentBlocks:
    def setup_method(self) -> None:
        _reset_budget_for_tests()

    def test_thinking_then_text_returns_text(self) -> None:
        """ThinkingBlock + TextBlock: only the TextBlock text is returned."""
        c = _make_anthropic_client()
        c._client.messages.create.return_value = _sdk_message([
            _sdk.types.ThinkingBlock(
                type="thinking", thinking="my reasoning", signature="sig"
            ),
            _sdk.types.TextBlock(type="text", text='{"result": "ok"}'),
        ])
        with patch("jungai.client.time.sleep"):
            result = c.complete("p", max_tokens=4000, timeout=30.0)
        assert result == '{"result": "ok"}'

    def test_only_thinking_block_raises_model_error(self) -> None:
        """A response with no TextBlock raises ModelError."""
        c = _make_anthropic_client()
        c._client.messages.create.return_value = _sdk_message([
            _sdk.types.ThinkingBlock(
                type="thinking", thinking="my reasoning", signature="sig"
            ),
        ])
        with patch("jungai.client.time.sleep"):
            with pytest.raises(ModelError, match="No text"):
                c.complete("p", max_tokens=4000, timeout=30.0)

    def test_max_tokens_stop_reason_raises_model_error(self) -> None:
        """stop_reason=max_tokens raises ModelError before text is extracted."""
        c = _make_anthropic_client()
        c._client.messages.create.return_value = _sdk_message(
            [_sdk.types.TextBlock(type="text", text='{"partial":')],
            stop_reason="max_tokens",
        )
        with patch("jungai.client.time.sleep"):
            with pytest.raises(ModelError, match="[Tt]runcated"):
                c.complete("p", max_tokens=100, timeout=30.0)


# ---------------------------------------------------------------------------
# get_client
# ---------------------------------------------------------------------------


class TestGetClient:
    def test_fake_mode_via_argument(self) -> None:
        c = get_client("fake")
        assert isinstance(c, FakeClient)

    def test_fake_mode_via_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("JUNGAI_CLIENT", "fake")
        c = get_client()
        assert isinstance(c, FakeClient)

    def test_anthropic_mode_missing_key_raises_environment_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        with pytest.raises(EnvironmentError):
            get_client("anthropic")

    def test_missing_key_message_names_the_env_var(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        with pytest.raises(EnvironmentError, match="ANTHROPIC_API_KEY"):
            get_client("anthropic")

    def test_missing_key_message_does_not_suggest_hardcoding(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        with pytest.raises(EnvironmentError) as exc_info:
            get_client("anthropic")
        # Must guide toward secrets management, not hardcoding.
        msg = str(exc_info.value).lower()
        assert "hard-code" in msg or "commit" in msg

    def test_anthropic_mode_with_key_returns_anthropic_client(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
        with patch("jungai.client._sdk.Anthropic"):
            c = get_client("anthropic")
        assert isinstance(c, AnthropicClient)

    def test_unknown_mode_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match="unknown_mode"):
            get_client("unknown_mode")

    def test_default_mode_requires_key(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Default mode is 'anthropic'; missing key → EnvironmentError."""
        monkeypatch.delenv("JUNGAI_CLIENT", raising=False)
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        with pytest.raises(EnvironmentError):
            get_client()

    def test_jungai_client_unset_defaults_to_anthropic_client(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """With JUNGAI_CLIENT unset and an API key present, get_client() returns AnthropicClient."""
        monkeypatch.delenv("JUNGAI_CLIENT", raising=False)
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
        with patch("jungai.client._sdk.Anthropic"):
            c = get_client()
        assert isinstance(c, AnthropicClient)
