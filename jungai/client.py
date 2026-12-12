"""
Model client abstraction for the JungAI scoring pipeline.

Two implementations ship here:

  AnthropicClient  — calls the Anthropic Messages API.  The API key is
                     supplied by the caller; this module never reads files
                     or prints keys.  One retry with backoff on 429, 529
                     and timeout.  Raises typed errors so the pipeline can
                     handle each failure mode explicitly.

  FakeClient       — returns pre-queued responses in order and records the
                     prompts it received.  For tests only.

get_client(mode) wires the right implementation from env vars.

Environment variables
---------------------
JUNGAI_CLIENT        "anthropic" | "fake"  (default: "anthropic")
ANTHROPIC_API_KEY    Required when mode is "anthropic".
JUNGAI_MODEL         Anthropic model ID    (default: "claude-haiku-5-5")
JUNGAI_CALL_BUDGET   Max API calls per UTC day (default: 1500)
"""

import datetime
import os
import threading
import time
from collections import deque
from typing import Callable, Protocol, runtime_checkable

import anthropic as _sdk


# ---------------------------------------------------------------------------
# Typed errors
# ---------------------------------------------------------------------------


class ModelError(Exception):
    """Base class for all errors raised by this module."""


class AuthError(ModelError):
    """API key is missing, invalid, or the account has been revoked."""


class RateLimited(ModelError):
    """429 or 529 — the API is busy; the caller should back off."""


class ModelTimeout(ModelError):
    """The API call timed out within the allowed seconds."""


class BudgetExceeded(ModelError):
    """The daily API-call budget (JUNGAI_CALL_BUDGET) is used up for today."""


# ---------------------------------------------------------------------------
# Protocol
# ---------------------------------------------------------------------------


@runtime_checkable
class ModelClient(Protocol):
    """Minimal interface every client implementation must satisfy."""

    def complete(self, prompt: str, *, max_tokens: int, timeout: float) -> str:
        """Send prompt, return the model's reply as a plain string."""
        ...


# ---------------------------------------------------------------------------
# Daily call budget (thread-safe, resets at UTC midnight)
# ---------------------------------------------------------------------------
#
# Why daily, not per-process:
#   Streamlit Cloud runs one long-lived process that serves every visitor.
#   A per-process budget would be exhausted after a handful of analyses and
#   block the entire app until a manual restart.  A daily budget aligns with
#   the user-facing daily cap in jungai/limits.py and self-heals at UTC midnight
#   with no operator intervention.


def _utc_today() -> str:
    """Return today's UTC date as YYYY-MM-DD.  Overridden in tests."""
    return datetime.date.today().isoformat()


_budget_lock = threading.Lock()
# State dict: {"date": YYYY-MM-DD, "count": int}.
# Empty string for "date" ensures the first call resets to real today.
_budget_state: dict[str, object] = {"date": "", "count": 0}


def _check_and_increment_budget(
    limit: int,
    _today: Callable[[], str] = _utc_today,
) -> None:
    """
    Increment the daily call counter; raise BudgetExceeded if at the limit.

    Resets automatically when the UTC date changes — no restart needed.
    The budget counts API *attempts*, so a complete() that retries uses two slots.

    Args:
        limit:  Maximum calls allowed per UTC day (from JUNGAI_CALL_BUDGET).
        _today: Callable returning the current date string.  Inject a fake in
                tests to verify date-rollover behaviour without real waiting.
    """
    global _budget_state
    with _budget_lock:
        today = _today()
        if _budget_state["date"] != today:
            _budget_state = {"date": today, "count": 0}
        if _budget_state["count"] >= limit:
            raise BudgetExceeded(
                f"Daily call budget of {limit} has been used up "
                f"(JUNGAI_CALL_BUDGET={limit}). "
                "It resets automatically at UTC midnight."
            )
        _budget_state["count"] = int(_budget_state["count"]) + 1


def _reset_budget_for_tests() -> None:
    """Reset the daily call counter.  For tests only."""
    global _budget_state
    with _budget_lock:
        _budget_state = {"date": "", "count": 0}


# ---------------------------------------------------------------------------
# AnthropicClient
# ---------------------------------------------------------------------------


class AnthropicClient:
    """
    Calls the Anthropic Messages API with retry and budget guard.

    One retry (with a short sleep) on 429, 529, or timeout; no retry on
    auth errors (they won't self-heal).  Raises typed errors throughout so
    the pipeline can surface a user-safe message for each failure mode.
    """

    _RETRY_DELAY: float = 2.0  # seconds before the single retry

    def __init__(self, api_key: str) -> None:
        self._model = os.environ.get("JUNGAI_MODEL", "claude-haiku-5-5")
        self._budget = int(os.environ.get("JUNGAI_CALL_BUDGET", "1500"))
        self._client = _sdk.Anthropic(api_key=api_key)

    def complete(self, prompt: str, *, max_tokens: int, timeout: float) -> str:
        """
        Call the API, returning the assistant's reply text.

        On a retriable failure (429, 529, timeout) the call is retried once
        after _RETRY_DELAY seconds.  If the retry also fails the wrapped
        error is raised.  Auth errors are raised immediately (no retry).

        Extended-thinking models (e.g. claude-3-7-sonnet) prepend a
        ThinkingBlock before the TextBlock.  We collect only the blocks
        whose type is "text" so ThinkingBlocks, RedactedThinkingBlocks,
        and any future non-text block types are silently skipped.
        """
        last_exc: Exception | None = None

        for attempt in range(2):
            if attempt == 1:
                time.sleep(self._RETRY_DELAY)

            # Budget is checked per attempt, not per complete() call.
            _check_and_increment_budget(self._budget)

            try:
                response = self._client.messages.create(
                    model=self._model,
                    max_tokens=max_tokens,
                    messages=[{"role": "user", "content": prompt}],
                    timeout=timeout,
                )

                # A truncated response means max_tokens was too low.  Raising
                # immediately lets the pipeline's failure handling apply rather
                # than trying to parse cut-off JSON.
                if response.stop_reason == "max_tokens":
                    raise ModelError(
                        "Response truncated (stop_reason=max_tokens). "
                        "Raise JUNGAI_CALL_BUDGET or shorten the prompt."
                    )

                # Collect text from TextBlocks only; skip ThinkingBlocks and
                # other non-text content types that may appear in the response.
                text = "".join(
                    block.text
                    for block in response.content
                    if block.type == "text"
                )
                if not text:
                    raise ModelError("No text in model response.")
                return text

            except _sdk.AuthenticationError as e:
                # Auth errors won't fix themselves — raise immediately.
                raise AuthError(str(e)) from e

            except (_sdk.RateLimitError, _sdk.OverloadedError) as e:
                wrapped = RateLimited(str(e))
                wrapped.__cause__ = e
                last_exc = wrapped

            except _sdk.APITimeoutError as e:
                wrapped = ModelTimeout(
                    f"Request timed out after {timeout}s."
                )
                wrapped.__cause__ = e
                last_exc = wrapped

            except _sdk.APIError as e:
                # Other API errors (5xx, etc.) — no retry.
                raise ModelError(str(e)) from e

        # Both attempts exhausted; last_exc is set by the except blocks above.
        assert last_exc is not None
        raise last_exc


# ---------------------------------------------------------------------------
# FakeClient
# ---------------------------------------------------------------------------


class FakeClient:
    """
    Returns pre-queued responses in order and records prompts received.

    Responses may be plain strings or exception instances.  When an
    exception is dequeued it is raised directly — this lets tests simulate
    any failure mode without touching the network.

    For tests only.  Never used in the deployed app.
    """

    def __init__(self, responses: list) -> None:
        self._queue: deque = deque(responses)
        self.prompts_received: list[str] = []

    def complete(self, prompt: str, *, max_tokens: int, timeout: float) -> str:
        self.prompts_received.append(prompt)
        if not self._queue:
            raise ModelError("FakeClient queue is empty — add more responses.")
        item = self._queue.popleft()
        if isinstance(item, BaseException):
            raise item
        return item


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


def get_client(mode: str | None = None) -> ModelClient:
    """
    Return the right ModelClient for the given mode.

    Args:
        mode: "anthropic" or "fake".  When None, reads JUNGAI_CLIENT from
              the environment (default "anthropic").

    For "anthropic", ANTHROPIC_API_KEY must be set in the environment.
    The key is read once here and passed to AnthropicClient — it is never
    written to logs or stored anywhere else.
    """
    if mode is None:
        mode = os.environ.get("JUNGAI_CLIENT", "anthropic")

    if mode == "anthropic":
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise EnvironmentError(
                "ANTHROPIC_API_KEY is not set. "
                "Export it in your shell or add it to .streamlit/secrets.toml. "
                "Never hard-code or commit a key."
            )
        return AnthropicClient(api_key=api_key)

    if mode == "fake":
        return FakeClient(responses=[])

    raise ValueError(
        f"Unknown JUNGAI_CLIENT mode: {mode!r}. "
        "Valid values: 'anthropic', 'fake'."
    )
