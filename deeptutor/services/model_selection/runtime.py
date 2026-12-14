"""Runtime helpers for request-scoped model selection."""

from __future__ import annotations

from contextvars import Token
import hashlib
import json
from typing import Any
from urllib.parse import urlsplit

from deeptutor.services.config.provider_runtime import ResolvedLLMConfig, resolve_llm_runtime_config
from deeptutor.services.llm import config as llm_config_module
from deeptutor.services.llm.config import LLMConfig


def llm_config_from_resolved(resolved: ResolvedLLMConfig) -> LLMConfig:
    """Convert provider-runtime output into the LLM service config shape."""
    return LLMConfig(
        model=resolved.model,
        api_key=resolved.api_key,
        base_url=resolved.base_url,
        effective_url=resolved.effective_url,
        binding=resolved.binding,
        provider_name=resolved.provider_name,
        provider_mode=resolved.provider_mode,
        api_version=resolved.api_version,
        extra_headers=resolved.extra_headers,
        wire_api=resolved.wire_api,
        api_format=resolved.api_format,
        reasoning_effort=resolved.reasoning_effort,
        context_window=resolved.context_window,
    )


def resolve_llm_config_for_selection(selection: Any) -> LLMConfig:
    """Resolve the LLM config for a chat/session selection reference."""
    if selection is None:
        return llm_config_module.get_llm_config()
    return llm_config_from_resolved(resolve_llm_runtime_config(llm_selection=selection))


def vision_model_options(catalog: dict[str, Any]) -> tuple[dict[str, Any], LLMConfig | None]:
    """Return public choices and the private config for the one disclosed recipient.

    Resolve the active grant against this catalog snapshot, bypassing the
    process-wide default cache. Only the redacted choices go over HTTP.
    """
    from deeptutor.multi_user.model_access import allowed_llm_options
    from deeptutor.services.model_selection.llm import endpoint_flags, vision_capability
    from deeptutor.services.provider_registry import find_by_name

    choices = allowed_llm_options(catalog)
    options = choices["options"]
    active = choices.get("active")
    target = next((item for item in options if item["is_active_default"]), None)
    if not active and options:
        target = options[0]
    if not target:
        return choices, None

    selection = {"profile_id": target["profile_id"], "model_id": target["model_id"]}
    try:
        resolved = resolve_llm_runtime_config(catalog, llm_selection=selection)
        config = llm_config_from_resolved(resolved)
        address = config.effective_url or config.base_url or ""
        endpoint = urlsplit(address)
        port = endpoint.port
    except ValueError:
        # Keep the catalog editable even with an invalid endpoint or reference.
        return choices, None
    if not config.model or config.model != target["model"]:
        return choices, None
    if config.provider_mode != "oauth" and (
        endpoint.scheme not in {"https", "http"} or not endpoint.hostname
    ):
        return choices, None

    provider = config.provider_name or config.binding
    spec = find_by_name(provider)
    target.update(endpoint_flags({"base_url": address, "api_key": config.api_key}, provider))
    if config.provider_mode == "standard" and config.get_api_key() in {
        "no-key",
        "sk-no-key-required",
    }:
        target["credential_configured"] = False
    if active and "active_configured" in choices:
        choices["active_configured"] = target["credential_configured"]
    target["provider"] = provider
    target["provider_label"] = spec.label if spec else provider
    target["supports_vision"] = vision_capability(
        provider, config.model, resolved.capabilities.get("vision")
    )
    # Neither credentials, URL userinfo, query parameters nor headers are
    # consent identifiers. The normalized destination itself stays private.
    recipient = {
        **selection,
        "model": config.model,
        "model_name": target["model_name"],
        "provider": provider,
        "provider_mode": config.provider_mode,
        "is_local": target["is_local"],
        "supports_vision": target["supports_vision"],
        "credential_configured": target["credential_configured"],
        "endpoint": [endpoint.scheme, endpoint.hostname, port, endpoint.path],
        "api_format": config.api_format,
        "api_version": config.api_version,
    }
    target["vision_recipient"] = hashlib.sha256(
        json.dumps(recipient, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if not target["credential_configured"] or not target["supports_vision"]:
        return choices, None
    return choices, config


def activate_llm_selection(selection: Any) -> tuple[LLMConfig, Token[LLMConfig | None]]:
    """Resolve and install a scoped LLM config for the current async context."""
    config = resolve_llm_config_for_selection(selection)
    token = llm_config_module.set_scoped_llm_config(config)
    return config, token


def reset_llm_selection(token: Token[LLMConfig | None] | None) -> None:
    if token is not None:
        llm_config_module.reset_scoped_llm_config(token)


__all__ = [
    "activate_llm_selection",
    "llm_config_from_resolved",
    "reset_llm_selection",
    "resolve_llm_config_for_selection",
    "vision_model_options",
]
