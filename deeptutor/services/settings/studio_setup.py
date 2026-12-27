"""Private, draft-only connectivity checks for the learner studio wizard."""

from __future__ import annotations

import asyncio
import socket
import ssl
from urllib.parse import urlsplit

import httpx

from deeptutor.services.llm.config import LLMConfig, get_token_limit_kwargs
from deeptutor.services.llm.exceptions import (
    LLMAuthenticationError,
    LLMModelNotFoundError,
    LLMProviderTransportError,
    LLMRateLimitError,
    LLMTimeoutError,
)
from deeptutor.services.llm.factory import complete_with_config as _factory_complete_with_config
from deeptutor.services.llm.provider_factory import build_isolated_provider
from deeptutor.services.llm.utils import clean_thinking_tags
from deeptutor.services.provider_registry import PROVIDERS, ProviderSpec, find_by_name
from deeptutor.services.settings.provider_probe import probe_provider, valid_probe_base_url

LOCAL_SETUP_PROVIDERS = ("ollama", "lm_studio")


def setup_endpoint(spec: ProviderSpec) -> str:
    base = spec.default_api_base_for("openai_chat")
    if spec.name in LOCAL_SETUP_PROVIDERS:
        parsed = urlsplit(base)
        return parsed._replace(netloc=f"127.0.0.1:{parsed.port}").geturl()
    return base


def setup_provider_options() -> list[dict[str, str | bool]]:
    return [
        {
            "binding": spec.name,
            "label": spec.label,
            "base_url": setup_endpoint(spec),
            "api_format": "openai_chat",
            "local": spec.is_local,
        }
        for spec in PROVIDERS
        if _is_setup_provider(spec)
    ]


def _is_setup_provider(spec: ProviderSpec) -> bool:
    return (
        spec.supports_wire_api_selection
        and not spec.is_legacy
        and (
            spec.name == "custom"
            or spec.name in LOCAL_SETUP_PROVIDERS
            or (not spec.is_local and setup_endpoint(spec).startswith("https://"))
        )
    )


async def detect_local_models() -> dict[str, list[str]]:
    async def detect(name: str) -> list[str]:
        provider = find_by_name(name)
        if provider is None:
            return []
        try:
            result = await asyncio.wait_for(
                probe_provider(name, setup_endpoint(provider), trust_env=False), timeout=2
            )
        except TimeoutError:
            return []
        return [item["id"] for item in result.get("models", []) if item.get("id")]

    models = await asyncio.gather(*(detect(name) for name in LOCAL_SETUP_PROVIDERS))
    return dict(zip(LOCAL_SETUP_PROVIDERS, models, strict=True))


async def _completion_with_error_capture(config: LLMConfig, **kwargs) -> str:
    """Run the wizard probe while retaining the original provider exception.

    The general chat path deliberately converts provider failures into an
    error-shaped response so agents can continue. That is right for a turn, but
    it discards the HTTP status/transport type this wizard needs in order to
    tell a bad key from a bad endpoint. Setup providers are constrained to the
    OpenAI chat-completions wire API, so the probe can use the same isolated
    provider while hooking its error boundary. The exception is used only for
    classification; it is never copied into the response.
    """
    provider = build_isolated_provider(config, single_request=True)
    provider_errors: list[Exception] = []
    original_error_handler = getattr(provider, "_handle_error", None)
    if callable(original_error_handler):

        def capture_provider_error(error: Exception):
            provider_errors.append(error)
            return original_error_handler(error)

        try:
            provider._handle_error = capture_provider_error  # type: ignore[attr-defined]
        except Exception:  # pragma: no cover - defensive against exotic providers
            pass

    kwargs.pop("max_retries", None)
    kwargs.pop("retry_delay", None)
    kwargs.pop("exponential_backoff", None)
    kwargs.pop("allow_image_fallback", None)
    kwargs.pop("single_request", None)
    prompt = kwargs.pop("prompt", "")
    system_prompt = kwargs.pop("system_prompt", "")
    messages = kwargs.pop("messages", None) or [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": prompt},
    ]
    try:
        response = await provider.chat_with_retry(
            messages=messages,
            model=config.model,
            reasoning_effort=config.reasoning_effort,
            retry_delays=(),
            allow_image_fallback=False,
            connection_probe=True,
            **kwargs,
        )
    finally:
        await provider.aclose()

    if response.finish_reason == "error":
        if provider_errors:
            raise provider_errors[0]
        raise RuntimeError(response.content or "LLM request failed")
    if response.content and response.reasoning_content:
        if response.content == response.reasoning_content:
            return ""
    return response.content or ""


async def complete_with_config(config: LLMConfig, **kwargs) -> str:
    """Probe-aware local wrapper with the factory fallback for other callers.

    Keeping the module-level name preserves the existing seam used by tests and
    by callers of the setup service, while ``single_request`` chat-completions
    probes get the exception fidelity needed for accurate status mapping.
    """
    if (
        kwargs.get("single_request")
        and config.wire_api == "chat_completions"
        and config.api_format == "openai_chat"
    ):
        return await _completion_with_error_capture(config, **kwargs)
    return await _factory_complete_with_config(config, **kwargs)


def _exception_chain(exc: Exception):
    pending: list[BaseException] = [exc]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        yield current
        nested = getattr(current, "exceptions", ())
        if isinstance(nested, (list, tuple)):
            pending.extend(item for item in nested if isinstance(item, BaseException))
        for linked in (current.__cause__, current.__context__):
            if isinstance(linked, BaseException):
                pending.append(linked)


def _probe_status_codes(exc: Exception) -> set[int]:
    codes: set[int] = set()
    for current in _exception_chain(exc):
        for value in (
            getattr(current, "status_code", None),
            getattr(current, "status", None),
            getattr(getattr(current, "response", None), "status_code", None),
        ):
            try:
                if value is not None:
                    codes.add(int(value))
            except (TypeError, ValueError):
                continue
    return codes


def _diagnostic_attr(value: object, attribute: str) -> object:
    try:
        return getattr(value, attribute, None)
    except Exception:  # pragma: no cover - exotic SDK response states
        return None


def _probe_error_text(exc: Exception) -> str:
    """Bounded lowercase diagnostic text for local classification only."""
    fragments: list[str] = []
    for current in _exception_chain(exc):
        fragments.append(type(current).__name__)
        response = _diagnostic_attr(current, "response")
        for value in (
            _diagnostic_attr(current, "body"),
            _diagnostic_attr(current, "doc"),
            _diagnostic_attr(response, "text"),
            _diagnostic_attr(current, "message"),
            str(current),
        ):
            if value:
                fragments.append(str(value)[:2000])
    return "\n".join(fragments).lower()


def _class_named(exc: Exception, names: set[str]) -> bool:
    return any(
        cls.__name__ in names for current in _exception_chain(exc) for cls in type(current).__mro__
    )


def _is_timeout_probe_error(exc: Exception, codes: set[int], text: str) -> bool:
    if any(
        isinstance(current, (TimeoutError, LLMTimeoutError)) for current in _exception_chain(exc)
    ):
        return True
    if codes & {408, 504}:
        return True
    if _class_named(
        exc,
        {
            "APITimeoutError",
            "ConnectTimeout",
            "ReadTimeout",
            "WriteTimeout",
            "PoolTimeout",
            "TimeoutException",
        },
    ):
        return True
    return "timed out" in text or "timeout" in text


def _is_network_probe_error(exc: Exception, text: str) -> bool:
    if any(
        isinstance(
            current,
            (
                httpx.TransportError,
                LLMProviderTransportError,
                ConnectionError,
                socket.gaierror,
                ssl.SSLError,
            ),
        )
        for current in _exception_chain(exc)
    ):
        return True
    if _class_named(
        exc,
        {
            "APIConnectionError",
            "ConnectError",
            "ReadError",
            "WriteError",
            "RemoteProtocolError",
            "ProxyError",
            "NetworkError",
        },
    ):
        return True
    return any(
        marker in text
        for marker in (
            "connection error",
            "connect error",
            "connection refused",
            "connection reset",
            "failed to connect",
            "failed to establish a new connection",
            "name resolution",
            "temporary failure in name resolution",
            "network is unreachable",
            "certificate verify failed",
        )
    )


def _mentions_model(text: str, model: str) -> bool:
    wanted = model.strip().lower()
    return "model" in text or bool(wanted and wanted in text)


def _classify_probe_error(exc: Exception, *, model: str) -> str:
    """Map one provider failure to a stable wizard status without exposing it."""
    codes = _probe_status_codes(exc)
    text = _probe_error_text(exc)
    chain = list(_exception_chain(exc))

    if any(isinstance(current, LLMModelNotFoundError) for current in chain):
        return "model_not_found"
    if any(isinstance(current, LLMAuthenticationError) for current in chain):
        return "auth_error"
    if any(isinstance(current, LLMRateLimitError) for current in chain):
        return "rate_limited"
    if any(isinstance(current, LLMTimeoutError) for current in chain):
        return "timeout"
    if any(isinstance(current, LLMProviderTransportError) for current in chain):
        return "network_error"

    if 429 in codes or "rate limit" in text or "too many requests" in text or "quota" in text:
        return "rate_limited"

    model_context = _mentions_model(text, model)
    model_missing = model_context and any(
        marker in text
        for marker in (
            "model_not_found",
            "not found",
            "does not exist",
            "not exist",
            "no such model",
            "unknown model",
            "invalid model",
        )
    )
    model_denied = model_context and any(
        marker in text
        for marker in (
            "do not have access",
            "does not have access",
            "no access",
            "access denied",
            "not authorized for",
            "not authorised for",
            "permission denied",
        )
    )
    if model_missing or model_denied or (404 in codes and model_context):
        return "model_not_found"

    if (
        401 in codes
        or 403 in codes
        or "authentication" in text
        or "unauthorized" in text
        or "unauthorised" in text
        or "invalid api key" in text
        or "incorrect api key" in text
        or "bad api key" in text
        or (
            "api key" in text
            and any(marker in text for marker in ("invalid", "incorrect", "expired", "revoked"))
        )
        or "bearer" in text
        and "invalid" in text
    ):
        return "auth_error"

    if _is_timeout_probe_error(exc, codes, text):
        return "timeout"
    if _is_network_probe_error(exc, text):
        return "network_error"

    if (
        204 in codes
        or "empty response" in text
        or "response body is empty" in text
        or "empty completion" in text
        or "empty choices" in text
        or "returned empty" in text
    ):
        return "empty"

    if (
        isinstance(exc, NotImplementedError)
        or codes & {405, 501}
        or "unsupported" in text
        or "not supported" in text
        or "not implemented" in text
        or "unknown parameter" in text
        or "unrecognized request argument" in text
        or "unknown endpoint" in text
    ):
        return "unsupported"

    # A redirect or a generic 404 almost always means the base URL points at
    # the wrong place. Following it with an Authorization header would be
    # worse than calling the URL invalid.
    if codes & {301, 302, 303, 307, 308} or 404 in codes:
        return "invalid_url"
    return "failed"


async def check_model_connection(binding: str, model: str, api_key: str, base_url: str = "") -> str:
    """Send one short fixed prompt without writing the submitted credentials."""
    spec = find_by_name(binding)
    if spec is None or spec.name != binding or not _is_setup_provider(spec) or not model.strip():
        return "unsupported"
    if not spec.is_local and not api_key.strip():
        return "auth_error"
    if spec.name == "custom":
        endpoint = valid_probe_base_url(base_url)
        if not endpoint:
            return "invalid_url"
    else:
        endpoint = setup_endpoint(spec)
        if base_url.strip() and valid_probe_base_url(base_url) != endpoint.rstrip("/"):
            return "invalid_url"
    config = LLMConfig(
        model=model.strip(),
        api_key=api_key.strip(),
        base_url=endpoint,
        effective_url=endpoint,
        binding=spec.name,
        provider_name=spec.name,
        provider_mode=spec.mode,
        wire_api="chat_completions",
        api_format="openai_chat",
    )
    try:
        async with asyncio.timeout(20):
            response = await complete_with_config(
                config,
                prompt="Reply with OK.",
                system_prompt="This is a connection test. Respond briefly.",
                max_retries=0,
                single_request=True,
                deeptutor_session_id="studio-setup-test",
                **get_token_limit_kwargs(config.model, 256),
            )
        visible = clean_thinking_tags(response)
        return "connected" if any(c.isprintable() and not c.isspace() for c in visible) else "empty"
    except Exception as exc:
        # The classifier reads types/statuses internally but the API receives
        # only the fixed token. Provider payloads may contain request URLs or
        # credentials, so they are never copied into the returned value.
        return _classify_probe_error(exc, model=config.model)
