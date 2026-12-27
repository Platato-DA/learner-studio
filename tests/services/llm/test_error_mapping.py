# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Tests for LLM error mapping helpers."""

from datetime import datetime, timezone

import httpx
import pytest

from deeptutor.services.llm.error_mapping import (
    map_error,
    parse_retry_after_seconds,
    public_turn_error,
    retry_after_seconds,
    user_error_summary,
)
from deeptutor.services.llm.exceptions import (
    LLMAPIError,
    LLMAuthenticationError,
    LLMModelNotFoundError,
    LLMProviderTransportError,
    LLMProviderUnavailableError,
    LLMRateLimitError,
    LLMTimeoutError,
    ProviderContextWindowError,
    ProviderQuotaExceededError,
)


class DummyError(Exception):
    """Custom error used for mapping tests."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


SECRET_DETAIL = "/Users/user/private/provider-key.json"


def _status_error_factory(status: int):
    return lambda: DummyError(f"provider traceback at {SECRET_DETAIL}", status_code=status)


@pytest.mark.parametrize(
    ("raw_factory", "expected_type", "expected_code", "retryable", "summary_fragment"),
    [
        (
            lambda: DummyError(f"bad key at {SECRET_DETAIL}", status_code=401),
            LLMAuthenticationError,
            "auth_failed",
            False,
            "rejected the configured credentials",
        ),
        (
            lambda: DummyError(f"forbidden key at {SECRET_DETAIL}", status_code=403),
            LLMAuthenticationError,
            "auth_failed",
            False,
            "rejected the configured credentials",
        ),
        (
            lambda: DummyError(f"too many requests at {SECRET_DETAIL}", status_code=429),
            LLMRateLimitError,
            "rate_limited",
            True,
            "rate limiting requests",
        ),
        (
            lambda: DummyError(f"insufficient_quota at {SECRET_DETAIL}"),
            ProviderQuotaExceededError,
            "quota_exceeded",
            True,
            "quota was reached",
        ),
        (
            lambda: DummyError(f"insufficient_quota at {SECRET_DETAIL}", status_code=429),
            ProviderQuotaExceededError,
            "quota_exceeded",
            True,
            "quota was reached",
        ),
        (
            lambda: DummyError(f"model does not exist at {SECRET_DETAIL}", status_code=404),
            LLMModelNotFoundError,
            "model_not_found",
            False,
            "model was not found",
        ),
        (
            lambda: TimeoutError(f"slow socket at {SECRET_DETAIL}"),
            LLMTimeoutError,
            "timeout",
            True,
            "timed out",
        ),
        *[
            (
                _status_error_factory(status),
                LLMProviderUnavailableError,
                "provider_unavailable",
                True,
                "temporarily unavailable",
            )
            for status in (500, 502, 503)
        ],
        (
            lambda: DummyError(f"Error calling LLM: Error code: 503 - {SECRET_DETAIL}"),
            LLMProviderUnavailableError,
            "provider_unavailable",
            True,
            "temporarily unavailable",
        ),
        (
            lambda: LLMAPIError(f"service down at {SECRET_DETAIL}", status_code=503),
            LLMProviderUnavailableError,
            "provider_unavailable",
            True,
            "temporarily unavailable",
        ),
        (
            lambda: LLMProviderTransportError(f"dropped connection at {SECRET_DETAIL}"),
            LLMProviderTransportError,
            "provider_transport",
            True,
            "connection to the model provider was interrupted",
        ),
        (
            lambda: ConnectionError(f"socket reset at {SECRET_DETAIL}"),
            LLMProviderTransportError,
            "provider_transport",
            True,
            "connection to the model provider was interrupted",
        ),
    ],
)
def test_map_error_table_preserves_public_semantics(
    raw_factory,
    expected_type: type[Exception],
    expected_code: str,
    retryable: bool,
    summary_fragment: str,
) -> None:
    raw = raw_factory()
    mapped = map_error(raw, provider="fixture")

    assert isinstance(mapped, expected_type)
    assert mapped.error_code == expected_code
    assert mapped.retryable is retryable
    assert summary_fragment in user_error_summary(mapped)
    assert user_error_summary(mapped) == public_turn_error(mapped)
    assert SECRET_DETAIL not in user_error_summary(mapped)
    assert SECRET_DETAIL not in public_turn_error(mapped)


@pytest.mark.parametrize("factory", [DummyError, LLMAPIError])
@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "auth_failed"),
        (404, "model_not_found"),
        (408, "timeout"),
        (429, "rate_limited"),
        (500, "provider_unavailable"),
        (503, "provider_unavailable"),
    ],
)
def test_explicit_status_beats_misleading_model_message(factory, status, code):
    raw = factory("model not found in upstream", status_code=status)
    mapped = map_error(raw, provider="fixture")
    assert mapped.error_code == code
    assert mapped.status_code == status
    assert mapped.provider == "fixture"


def test_read_timeout_and_wrapped_quota():
    assert map_error(httpx.ReadTimeout("read stalled")).error_code == "timeout"
    error = LLMAPIError("insufficient_quota", status_code=429, details={"request": "fixture"})
    mapped = map_error(error)
    assert mapped.error_code == "quota_exceeded"
    assert mapped.details["request"] == "fixture"


def test_unknown_mapping_never_echoes_provider_internals() -> None:
    mapped = map_error(
        DummyError(f"traceback with sensitive path {SECRET_DETAIL}"),
        provider="fixture",
    )

    assert isinstance(mapped, LLMAPIError)
    assert mapped.error_code == "llm_error"
    assert user_error_summary(mapped) == "The model request failed. Please try again."
    assert public_turn_error(mapped) == "The answer could not be generated. Please try again."
    assert SECRET_DETAIL not in user_error_summary(mapped)
    assert SECRET_DETAIL not in public_turn_error(mapped)


def test_map_error_status_code_auth() -> None:
    """401 errors should map to authentication failures."""
    mapped = map_error(DummyError("auth failed", status_code=401), provider="openai")
    assert isinstance(mapped, LLMAuthenticationError)


def test_map_error_status_code_rate_limit() -> None:
    """429 errors should map to rate limit failures."""
    mapped = map_error(DummyError("rate limited", status_code=429), provider="openai")
    assert isinstance(mapped, LLMRateLimitError)


def test_map_error_preserves_retry_after_header() -> None:
    error = DummyError("rate limited", status_code=429)
    error.response = type(
        "Response",
        (),
        {"headers": {"Retry-After": "12.5"}},
    )()

    mapped = map_error(error, provider="openai")

    assert isinstance(mapped, LLMRateLimitError)
    assert mapped.retry_after == 12.5


def test_retry_after_seconds_parses_http_date() -> None:
    error = DummyError("temporarily unavailable", status_code=503)
    error.response = type(
        "Response",
        (),
        {"headers": {"Retry-After": "Wed, 21 Oct 2015 07:28:10 GMT"}},
    )()

    delay = retry_after_seconds(
        error,
        now=datetime(2015, 10, 21, 7, 28, tzinfo=timezone.utc),
    )

    assert delay == 10.0


@pytest.mark.parametrize("value", ["", "tomorrow", "-1", "nan", True, None])
def test_parse_retry_after_seconds_rejects_invalid_values(value: object) -> None:
    assert parse_retry_after_seconds(value) is None


def test_map_error_message_context_window() -> None:
    """Context length errors should map to the provider context window error."""
    mapped = map_error(DummyError("maximum context length exceeded"), provider="openai")
    assert isinstance(mapped, ProviderContextWindowError)


def test_map_error_falls_back_to_api_error() -> None:
    """Unknown errors should fall back to generic API error mapping."""
    mapped = map_error(DummyError("boom"), provider="openai")
    assert isinstance(mapped, LLMAPIError)
    assert mapped.error_code == "llm_error"


def test_map_error_preserves_structured_transport_error() -> None:
    error = LLMProviderTransportError("provider connection failed")

    mapped = map_error(error, provider="openai_codex")

    assert mapped is error
    assert mapped.provider == "openai_codex"
