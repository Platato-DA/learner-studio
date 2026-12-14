# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""
LLM Service Exceptions
======================

Custom exception classes for the LLM service.
Provides a consistent exception hierarchy for better error handling.
Maintains parity with upstream dev branch.
"""


class LLMError(Exception):
    """Base exception for all LLM-related errors."""

    error_code = "llm_error"

    def __init__(
        self,
        message: str,
        details: dict[str, object] | None = None,
        provider: str | None = None,
    ):
        super().__init__(message)
        self.message = message
        self.details = details or {}
        self.provider = provider

    def __str__(self) -> str:
        provider_prefix = f"[{self.provider}] " if self.provider else ""
        if self.details:
            return f"{provider_prefix}{self.message} (details: {self.details})"
        return f"{provider_prefix}{self.message}"


class LLMConfigError(LLMError):
    """Raised when there's an error in LLM configuration."""

    error_code = "llm_not_configured"
    retryable = False


class LLMProviderError(LLMError):
    """Raised when there's an error with the LLM provider."""

    pass


class LLMReasoningBudgetExhausted(LLMProviderError):
    """The model exhausted its output budget while producing only reasoning."""

    error_code = "reasoning_budget_exhausted"
    retryable = True

    def __init__(self, message: str, *, diagnostics: dict[str, object] | None = None):
        super().__init__(message)
        self.diagnostics = diagnostics or {}


class LLMProviderTransportError(LLMProviderError):
    """A retryable provider connection or response-stream failure."""

    error_code = "provider_transport"
    retryable = True

    def __init__(
        self,
        message: str,
        *,
        partial_response: bool = False,
        provider: str | None = None,
    ):
        super().__init__(message, provider=provider)
        self.partial_response = partial_response


class LLMCircuitBreakerError(LLMError):
    """Raised when circuit breaker blocks LLM execution."""

    pass


class LLMAPIError(LLMError):
    """
    Raised when an API call to an LLM provider fails.
    Standardizes status_code and provider name.
    """

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        provider: str | None = None,
        details: dict[str, object] | None = None,
    ):
        super().__init__(message, details, provider)
        self.status_code = status_code

    def __str__(self) -> str:
        parts = []
        if self.provider:
            parts.append(f"[{self.provider}]")
        if self.status_code:
            parts.append(f"HTTP {self.status_code}")
        parts.append(self.message)
        return " ".join(parts)


class LLMTimeoutError(LLMAPIError):
    """Raised when an API call times out."""

    error_code = "timeout"
    retryable = True

    def __init__(
        self,
        message: str = "Request timed out",
        timeout: float | None = None,
        provider: str | None = None,
    ):
        super().__init__(message, status_code=408, provider=provider)
        self.timeout = timeout
        self.partial_response = False


class LLMRateLimitError(LLMAPIError):
    """Raised when rate limited by the API."""

    error_code = "rate_limited"
    retryable = True

    def __init__(
        self,
        message: str = "Rate limit exceeded",
        retry_after: float | None = None,
        provider: str | None = None,
    ):
        super().__init__(message, status_code=429, provider=provider)
        self.retry_after = retry_after


class LLMAuthenticationError(LLMAPIError):
    """Raised when authentication fails (invalid API key, etc.)."""

    error_code = "auth_failed"
    retryable = False

    def __init__(
        self,
        message: str = "Authentication failed",
        provider: str | None = None,
    ):
        super().__init__(message, status_code=401, provider=provider)


class LLMModelNotFoundError(LLMAPIError):
    """Raised when the requested model is not found."""

    error_code = "model_not_found"
    retryable = False

    def __init__(
        self,
        message: str = "Model not found",
        model: str | None = None,
        provider: str | None = None,
    ):
        super().__init__(message, status_code=404, provider=provider)
        self.model = model


class LLMProviderUnavailableError(LLMAPIError):
    """Raised when the provider itself reports a retryable 5xx failure."""

    error_code = "provider_unavailable"
    retryable = True

    def __init__(
        self,
        message: str = "The model provider is temporarily unavailable",
        status_code: int = 503,
        provider: str | None = None,
    ):
        super().__init__(message, status_code=status_code, provider=provider)


class LLMParseError(LLMError):
    """Raised when parsing LLM output fails."""

    def __init__(
        self,
        message: str = "Failed to parse LLM output",
        provider: str | None = None,
        details: dict[str, object] | None = None,
    ):
        super().__init__(message, details=details, provider=provider)


# Multi-provider specific aliases for mapping rules
class ProviderQuotaExceededError(LLMRateLimitError):
    """Quota exhaustion stays rate-limit compatible but is not mere throttling."""

    error_code = "quota_exceeded"

    def __init__(
        self,
        message: str = "Provider quota exceeded",
        retry_after: float | None = None,
        provider: str | None = None,
    ):
        super().__init__(message, retry_after=retry_after, provider=provider)


class ProviderContextWindowError(LLMAPIError):
    pass


__all__ = [
    "LLMError",
    "LLMConfigError",
    "LLMProviderError",
    "LLMProviderTransportError",
    "LLMReasoningBudgetExhausted",
    "LLMCircuitBreakerError",
    "LLMAPIError",
    "LLMTimeoutError",
    "LLMRateLimitError",
    "LLMAuthenticationError",
    "LLMModelNotFoundError",
    "LLMProviderUnavailableError",
    "LLMParseError",
    "ProviderQuotaExceededError",
    "ProviderContextWindowError",
]
