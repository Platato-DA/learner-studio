# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""
Error Mapping - Map provider-specific errors to unified exceptions.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import logging
import math
import re

# Import unified exceptions from exceptions.py
from .exceptions import (
    LLMAPIError,
    LLMAuthenticationError,
    LLMConfigError,
    LLMError,
    LLMModelNotFoundError,
    LLMProviderTransportError,
    LLMProviderUnavailableError,
    LLMRateLimitError,
    LLMTimeoutError,
    ProviderContextWindowError,
    ProviderQuotaExceededError,
)
from .request_compat import is_transient_transport_error

logger = logging.getLogger(__name__)

# Keep these explicit-status patterns aligned with the retry classifier in
# ``provider_core/base.py``: providers often collapse an SDK exception into
# its display text before the unified mapper sees it.
_HTTP_STATUS_PATTERNS = (
    re.compile(r"\bHTTP(?:/\d+(?:\.\d+)?)?\s+(?P<code>[1-5]\d{2})\b", re.IGNORECASE),
    re.compile(
        r"\b(?:error\s+code|http_status|status(?:\s+code)?|status_code)\s*[:=]\s*['\"]?"
        r"(?P<code>[1-5]\d{2})\b|"
        r"['\"](?:code|status|status_code|http_status)['\"]\s*:\s*['\"]?"
        r"(?P<json_code>[1-5]\d{2})\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?:Error(?: calling LLM)?[: ]\s*)?(?P<code>[1-5]\d{2})\s+"
        r"(?:Bad Request|Unauthorized|Forbidden|Not Found|Too Many Requests|"
        r"Internal Server Error|Bad Gateway|Service Unavailable|Gateway Timeout)\b",
        re.IGNORECASE,
    ),
)


ErrorClassifier = Callable[[Exception], bool]


@dataclass(frozen=True)
class MappingRule:
    classifier: ErrorClassifier
    factory: Callable[[Exception, str | None], LLMError]


def _instance_of(*types: type[BaseException]) -> ErrorClassifier:
    return lambda exc: isinstance(exc, types)


def _message_contains(*needles: str) -> ErrorClassifier:
    def _classifier(exc: Exception) -> bool:
        msg = str(exc).lower()
        return any(needle in msg for needle in needles)

    return _classifier


def _class_named(*names: str) -> ErrorClassifier:
    """Match optional SDK exceptions without importing the SDK at startup."""
    expected = set(names)

    def _classifier(exc: Exception) -> bool:
        return any(cls.__name__ in expected for cls in type(exc).__mro__)

    return _classifier


def parse_retry_after_seconds(
    value: object,
    *,
    now: datetime | None = None,
) -> float | None:
    """Parse a numeric or HTTP-date ``Retry-After`` value into seconds."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        seconds = float(value)
    elif isinstance(value, str):
        normalized = value.strip()
        if not normalized:
            return None
        try:
            seconds = float(normalized)
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(normalized)
            except (TypeError, ValueError, OverflowError):
                return None
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            current_time = now or datetime.now(timezone.utc)
            if current_time.tzinfo is None:
                current_time = current_time.replace(tzinfo=timezone.utc)
            return max(0.0, (retry_at - current_time).total_seconds())
    else:
        return None

    if not math.isfinite(seconds) or seconds < 0:
        return None
    return seconds


def retry_after_seconds(
    exc: Exception,
    *,
    now: datetime | None = None,
) -> float | None:
    """Extract a numeric or HTTP-date Retry-After value from an exception."""
    value = getattr(exc, "retry_after", None)
    if value is None:
        response = getattr(exc, "response", None)
        headers = getattr(response, "headers", None)
        get_header = getattr(headers, "get", None)
        if callable(get_header):
            value = get_header("Retry-After")
            if value is None:
                value = get_header("retry-after")

    return parse_retry_after_seconds(value, now=now)


def _rate_limit_error(exc: Exception, provider: str | None) -> LLMRateLimitError:
    """Map rate-limit errors without discarding their server retry hint."""
    return LLMRateLimitError(
        str(exc),
        retry_after=retry_after_seconds(exc),
        provider=provider,
    )


def _quota_exceeded(exc: Exception) -> bool:
    """Quota exhaustion is billing/capacity state, not ordinary throttling."""
    return "quota" in str(exc).lower()


def _quota_exceeded_error(exc: Exception, provider: str | None) -> ProviderQuotaExceededError:
    return ProviderQuotaExceededError(
        str(exc),
        retry_after=retry_after_seconds(exc),
        provider=provider,
    )


def _provider_unavailable_error(
    exc: Exception, provider: str | None
) -> LLMProviderUnavailableError:
    return LLMProviderUnavailableError(
        str(exc),
        status_code=_status_code(exc) or 503,
        provider=provider,
    )


def _provider_transport_error(exc: Exception, provider: str | None) -> LLMProviderTransportError:
    return LLMProviderTransportError(str(exc), provider=provider)


def _status_code(exc: Exception) -> int | None:
    response = getattr(exc, "response", None)
    for value in (getattr(exc, "status_code", None), getattr(response, "status_code", None)):
        if isinstance(value, bool):
            continue
        if isinstance(value, int):
            status_code = value
        elif isinstance(value, str) and value.strip().isdigit():
            status_code = int(value.strip())
        else:
            continue
        if 100 <= status_code <= 599:
            return status_code

    # Provider retry wrappers can collapse the SDK exception into display
    # text (``Error calling LLM: Error code: 503 - ...``). Parse only explicit
    # status fields or conventional status lines; a random number in prose is
    # not an HTTP status.
    text = str(exc)
    matches: list[tuple[int, int]] = []
    for pattern in _HTTP_STATUS_PATTERNS:
        match = pattern.search(text)
        if match is None:
            continue
        raw_code = match.groupdict().get("code") or match.groupdict().get("json_code")
        if raw_code is not None:
            matches.append((match.start(), int(raw_code)))
    return min(matches)[1] if matches else None


def _model_not_found(exc: Exception) -> bool:
    if _status_code(exc) == 404:
        return True
    message = str(exc).lower()
    return "model" in message and (
        "not found" in message
        or "does not exist" in message
        or "no such" in message
        or "unknown" in message
    )


def _model_not_found_error(exc: Exception, provider: str | None) -> LLMModelNotFoundError:
    model = getattr(exc, "model", None)
    return LLMModelNotFoundError(
        str(exc), model=model if isinstance(model, str) else None, provider=provider
    )


_GLOBAL_RULES: list[MappingRule] = [
    MappingRule(
        classifier=_instance_of(asyncio.TimeoutError, TimeoutError),
        factory=lambda exc, provider: LLMTimeoutError(
            str(exc) or "Request timed out", provider=provider
        ),
    ),
    MappingRule(
        classifier=_class_named("AuthenticationError", "AuthenticationStatusError"),
        factory=lambda exc, provider: LLMAuthenticationError(str(exc), provider=provider),
    ),
    MappingRule(
        classifier=_quota_exceeded,
        factory=_quota_exceeded_error,
    ),
    MappingRule(
        classifier=_class_named("RateLimitError"),
        factory=_rate_limit_error,
    ),
    MappingRule(
        classifier=_message_contains("rate limit", "429"),
        factory=_rate_limit_error,
    ),
    MappingRule(
        classifier=_message_contains("context length", "maximum context"),
        factory=lambda exc, provider: ProviderContextWindowError(str(exc), provider=provider),
    ),
    MappingRule(
        classifier=_model_not_found,
        factory=_model_not_found_error,
    ),
    MappingRule(
        classifier=is_transient_transport_error,
        factory=_provider_transport_error,
    ),
]


def user_error_summary(exc: Exception) -> str:
    """Short, credential-free operator-facing summary for one mapped failure."""
    if isinstance(exc, LLMConfigError):
        return "No usable chat model is configured. Open Settings → Model to connect one."
    if isinstance(exc, ProviderQuotaExceededError):
        return "The model provider quota was reached. Check the model settings or provider plan."
    if isinstance(exc, LLMRateLimitError):
        return "The model provider is rate limiting requests. Wait a moment, then retry."
    if isinstance(exc, LLMAuthenticationError):
        return (
            "The model provider rejected the configured credentials. Check the API key in Settings."
        )
    if isinstance(exc, LLMModelNotFoundError):
        return (
            "The configured model was not found by the provider. Check the model name in Settings."
        )
    if isinstance(exc, LLMTimeoutError):
        return "The model provider timed out. Retry, or check the provider endpoint."
    if isinstance(exc, LLMProviderUnavailableError):
        return "The model provider is temporarily unavailable. Please try again in a moment."
    if isinstance(exc, LLMProviderTransportError):
        return "The connection to the model provider was interrupted. Please try again."
    return "The model request failed. Please try again."


def public_turn_error(exc: LLMError) -> str:
    """Only stable learner-facing explanations may leave the running turn."""
    if isinstance(
        exc,
        (
            LLMConfigError,
            LLMRateLimitError,
            LLMAuthenticationError,
            LLMModelNotFoundError,
            LLMTimeoutError,
            LLMProviderUnavailableError,
            LLMProviderTransportError,
        ),
    ):
        return user_error_summary(exc)
    return "The answer could not be generated. Please try again."


def map_error(exc: Exception, provider: str | None = None) -> LLMError:
    """Map provider-specific errors to unified internal exceptions.

    A precise ``LLMError`` subclass is returned *itself*, not a replacement:
    re-running the rules would re-classify it into a vaguer one (an
    ``LLMTimeoutError`` fell out as a bare ``LLMAPIError``), and callers such
    as the LightRAG adapter re-raise the terminal error and compare identity.
    A bare ``LLMAPIError`` is only the generic carrier, though, so an explicit
    5xx status can still upgrade it to the precise provider-unavailable type.
    Filling in ``provider`` when the raiser did not know it is therefore an
    in-place write on the caller's exception — deliberate, and the only field
    this function mutates on precise errors.
    """
    if isinstance(exc, LLMError):
        if exc.provider is None:
            exc.provider = provider
        if type(exc) is LLMAPIError:
            status_code = _status_code(exc)
            if status_code is not None and status_code >= 500:
                mapped = _provider_unavailable_error(exc, exc.provider)
                mapped.details = {
                    **exc.details,
                    "technical_detail": str(exc),
                }
                mapped.message = user_error_summary(mapped)
                return mapped
        if type(exc) is not LLMError and "technical_detail" not in exc.details:
            detail = str(exc)
            if detail and detail != exc.message:
                exc.details = {**exc.details, "technical_detail": detail}
            exc.message = user_error_summary(exc)
        return exc

    # Heuristic check for status codes before rules
    status_code = _status_code(exc)
    if status_code in {401, 403}:
        mapped = LLMAuthenticationError(str(exc), provider=provider)
    elif status_code == 429:
        mapped = (
            _quota_exceeded_error(exc, provider)
            if _quota_exceeded(exc)
            else _rate_limit_error(exc, provider)
        )
    elif _model_not_found(exc):
        mapped = _model_not_found_error(exc, provider)
    elif status_code is not None and status_code >= 500:
        mapped = _provider_unavailable_error(exc, provider)
    else:
        mapped = None
    if mapped is not None:
        mapped.details = {**getattr(mapped, "details", {}), "technical_detail": str(exc)}
        if type(mapped) is not LLMError:
            mapped.message = user_error_summary(mapped)
        return mapped

    for rule in _GLOBAL_RULES:
        if rule.classifier(exc):
            mapped = rule.factory(exc, provider)
            mapped.details = {**getattr(mapped, "details", {}), "technical_detail": str(exc)}
            if type(mapped) is not LLMError:
                mapped.message = user_error_summary(mapped)
            return mapped

    mapped = LLMAPIError(str(exc), status_code=status_code, provider=provider)
    mapped.details = {**mapped.details, "technical_detail": str(exc)}
    return mapped
