# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Model setup v1: one-paste connections, safe status reads, and idempotent connect.

The service never calls a model. Connectivity checks live in ``studio_setup``
and are triggered only by an explicit user action. Secrets are resolved from
the saved catalog on the server and are never returned to the client.
"""

from __future__ import annotations

from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
import secrets as secrets_module
import threading
import time
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from deeptutor.multi_user.context import get_current_user
from deeptutor.multi_user.model_access import admin_catalog, allowed_llm_options
from deeptutor.services.config import get_model_catalog_service
from deeptutor.services.config.model_catalog import ModelCatalogService
from deeptutor.services.config.settings_draft import SettingsDraftService, is_empty_draft
from deeptutor.services.model_selection.llm import endpoint_flags, list_llm_options
from deeptutor.services.provider_registry import find_by_name
from deeptutor.services.settings.provider_edit import merge_provider_edit
from deeptutor.services.settings.provider_probe import valid_probe_base_url
from deeptutor.services.settings.studio_setup import setup_provider_options

# Serializes the read-modify-write of one connect call; the catalog service has
# its own lock per load/save, but a connect spans both.
_SETUP_LOCK = threading.Lock()
_SETUP_PROVIDER_CACHE: dict[str, dict[str, Any]] = {}
_TRUTHY = {"1", "true", "yes", "on"}
_FALSY = {"0", "false", "no", "off"}


class ModelSetupError(ValueError):
    """A safe, fixed error code that never echoes submitted credentials."""


def offline_trial() -> bool:
    return os.environ.get("LEARNER_STUDIO_OFFLINE_TRIAL") == "1"


def model_setup_v1_enabled() -> bool:
    raw = os.environ.get("LEARNER_STUDIO_MODEL_SETUP_V1", "true").strip().lower()
    if raw in _FALSY:
        return False
    return True if raw in _TRUTHY or raw == "" else True


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalize_endpoint(value: str) -> str:
    raw = str(value or "").strip().rstrip("/")
    if any(char in raw for char in ("?", "#", "\\")) or any(c.isspace() for c in raw):
        return ""
    try:
        parsed = urlsplit(raw)
        if any(segment in {".", ".."} for segment in parsed.path.split("/")):
            return ""
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            return ""
        if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
            return ""
        port = parsed.port
        host = parsed.hostname.lower()
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        if (parsed.scheme.lower() == "http" and port == 80) or (
            parsed.scheme.lower() == "https" and port == 443
        ):
            port = None
        netloc = host if port is None else f"{host}:{port}"
        return urlunsplit((parsed.scheme.lower(), netloc, parsed.path.rstrip("/"), "", ""))
    except ValueError:
        return ""


def _same_secret(left: Any, right: Any) -> bool:
    left_text = str(left or "").strip()
    right_text = str(right or "").strip()
    if not left_text and not right_text:
        return True
    return secrets_module.compare_digest(left_text.encode(), right_text.encode())


def _provider_specs() -> dict[str, dict[str, Any]]:
    if not _SETUP_PROVIDER_CACHE:
        for option in setup_provider_options():
            _SETUP_PROVIDER_CACHE[str(option["binding"])] = dict(option)
    return _SETUP_PROVIDER_CACHE


def _provider_option(binding: str) -> dict[str, Any] | None:
    return _provider_specs().get(binding)


def _resolve_endpoint(binding: str, base_url: str) -> tuple[str, dict[str, Any]]:
    option = _provider_option(binding)
    if option is None:
        raise ModelSetupError("unsupported_provider")
    if binding == "custom":
        if not valid_probe_base_url(base_url):
            raise ModelSetupError("invalid_url")
        endpoint = normalize_endpoint(base_url)
        if not endpoint:
            raise ModelSetupError("invalid_url")
        return endpoint, option
    official = normalize_endpoint(str(option.get("base_url") or ""))
    if not official:
        raise ModelSetupError("unsupported_provider")
    submitted = normalize_endpoint(base_url) if str(base_url or "").strip() else ""
    if str(base_url or "").strip() and submitted != official:
        # A changed domain must never receive the saved credential.
        raise ModelSetupError("base_url_mismatch")
    return official, option


def _connection_marker(entry: dict[str, Any]) -> dict[str, Any]:
    marker = entry.get("studio_connection_state")
    return marker if isinstance(marker, dict) else {}


def _verification(entry: dict[str, Any] | None, model: str) -> tuple[str, str | None]:
    if not isinstance(entry, dict):
        return "unverified", None
    marker = _connection_marker(entry)
    if not model or marker.get("model") != model:
        return "unverified", None
    status = str(marker.get("status") or "")
    checked = marker.get("checked_at")
    checked_at = str(checked) if isinstance(checked, str) and checked else None
    if status == "verified":
        return "verified", checked_at
    if status == "failed":
        return "failed", checked_at
    return "unverified", checked_at


def _profile_by_id(catalog: dict[str, Any], profile_id: str) -> dict[str, Any] | None:
    for profile in catalog.get("services", {}).get("llm", {}).get("profiles", []) or []:
        if isinstance(profile, dict) and str(profile.get("id") or "") == profile_id:
            return profile
    return None


def _connection_by_id(catalog: dict[str, Any], connection_id: str) -> dict[str, Any] | None:
    for connection in catalog.get("connections", []) or []:
        if isinstance(connection, dict) and str(connection.get("id") or "") == connection_id:
            return connection
    return None


def _marker_entry_for_profile(catalog: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
    connection_id = str(profile.get("connection_id") or "")
    if profile.get("provider_ref") or any(m.get("provider_ref") for m in profile.get("models", [])):
        return {}
    if connection_id:
        connection = _connection_by_id(catalog, connection_id)
        if connection is not None:
            try:
                _check_link(profile, connection)
                _check_transport(connection)
            except ModelSetupError:
                return {}
            return connection
        return {}
    return profile


def _safe_models(profile: dict[str, Any]) -> list[dict[str, str]]:
    models: list[dict[str, str]] = []
    for model in profile.get("models", []) or []:
        if not isinstance(model, dict):
            continue
        model_id = str(model.get("id") or "").strip()
        model_value = str(model.get("model") or "").strip()
        if not model_id or not model_value:
            continue
        models.append(
            {
                "id": model_id,
                "model": model_value,
                "name": str(model.get("name") or model_value).strip() or model_value,
            }
        )
    return models


def _active_view(
    catalog: dict[str, Any],
    *,
    include_connection_id: bool,
) -> dict[str, Any] | None:
    options = list_llm_options(catalog) if _is_admin() else allowed_llm_options(catalog)
    active = options.get("active")
    if not isinstance(active, dict):
        return None
    active_option = next(
        (
            option
            for option in options.get("options", []) or []
            if option.get("profile_id") == active.get("profile_id")
            and option.get("model_id") == active.get("model_id")
        ),
        None,
    )
    if active_option is None:
        return None
    profile = _profile_by_id(catalog, str(active.get("profile_id") or ""))
    entry = _marker_entry_for_profile(catalog, profile) if profile is not None else None
    verification, checked_at = _verification(entry, active_option.get("model") or "")
    view: dict[str, Any] = {
        "profile_id": active_option.get("profile_id"),
        "model_id": active_option.get("model_id"),
        "profile_name": active_option.get("profile_name"),
        "model_name": active_option.get("model_name") or active_option.get("model"),
        "model": active_option.get("model"),
        "provider": active_option.get("provider"),
        "provider_label": active_option.get("provider_label")
        or active_option.get("provider")
        or "",
        "credential_configured": bool(active_option.get("credential_configured")),
        "is_local": bool(active_option.get("is_local")),
        "supports_vision": bool(active_option.get("supports_vision")),
        "verification": verification,
        "checked_at": checked_at,
    }
    connection_id = str((profile or {}).get("connection_id") or "")
    if include_connection_id and connection_id and _connection_by_id(catalog, connection_id):
        view["connection_id"] = connection_id
        view["can_test"] = True
    elif include_connection_id:
        view["can_test"] = True
    return view


def _is_admin() -> bool:
    try:
        return bool(get_current_user().is_admin)
    except Exception:
        return False


def _status_from_active(
    active: dict[str, Any] | None,
    *,
    has_configured_model: bool,
    denied: bool,
) -> str:
    if denied:
        return "permission_denied"
    if active is None or not active.get("credential_configured"):
        return "not_configured"
    verification = active.get("verification")
    if verification == "verified":
        return "verified"
    if verification == "failed":
        return "connection_failed"
    return "saved_unverified"


def _connection_views(catalog: dict[str, Any]) -> list[dict[str, Any]]:
    profiles = [
        profile
        for profile in catalog.get("services", {}).get("llm", {}).get("profiles", []) or []
        if isinstance(profile, dict)
    ]
    llm = catalog["services"]["llm"]

    def preferred(models, active):
        if active:
            models.sort(key=lambda item: item["id"] != llm.get("active_model_id"))
        return models

    rows: list[dict[str, Any]] = []
    for connection in catalog.get("connections", []) or []:
        if not isinstance(connection, dict):
            continue
        connection_id = str(connection.get("id") or "")
        if not connection_id:
            continue
        provider = str(connection.get("provider") or "")
        spec = find_by_name(provider)
        linked = [
            profile
            for profile in profiles
            if str(profile.get("connection_id") or "") == connection_id
            and (not provider or str(profile.get("binding") or "") == provider)
        ]
        linked.sort(key=lambda item: item["id"] != llm.get("active_profile_id"))
        models = [
            model
            for item in linked
            for model in preferred(_safe_models(item), item["id"] == llm.get("active_profile_id"))
        ]
        entry = _marker_entry_for_profile(catalog, linked[0]) if linked else None
        verification, checked_at = _verification(entry, models[0]["model"] if models else "")
        base_url = str(connection.get("base_url") or "")
        flags = endpoint_flags(connection, provider)
        rows.append(
            {
                "id": f"connection:{connection_id}",
                "kind": "connection",
                "connection_id": connection_id,
                "profile_id": str(linked[0].get("id") or "") if linked else None,
                "name": str(
                    connection.get("name") or (spec.label if spec else provider) or "Connection"
                ),
                "provider": provider,
                "provider_label": spec.label if spec else provider,
                "base_url": base_url,
                "api_format": str(connection.get("api_format") or "openai_chat"),
                "local": bool(flags.get("is_local")),
                "has_key": bool(str(connection.get("api_key") or "").strip()),
                "credential_configured": bool(flags.get("credential_configured")),
                "verification": verification,
                "checked_at": checked_at,
                "models": models,
            }
        )
    for profile in profiles:
        if str(profile.get("connection_id") or "").strip():
            continue
        provider = str(profile.get("binding") or "")
        spec = find_by_name(provider)
        profile_id = str(profile.get("id") or "")
        if not profile_id:
            continue
        models = preferred(_safe_models(profile), profile_id == llm.get("active_profile_id"))
        entry = _marker_entry_for_profile(catalog, profile)
        verification, checked_at = _verification(entry, models[0]["model"] if models else "")
        flags = endpoint_flags(profile, provider)
        rows.append(
            {
                "id": f"profile:{profile_id}",
                "kind": "profile",
                "connection_id": None,
                "profile_id": profile_id,
                "name": str(
                    profile.get("name") or (spec.label if spec else provider) or "Connection"
                ),
                "provider": provider,
                "provider_label": spec.label if spec else provider,
                "base_url": str(profile.get("base_url") or ""),
                "api_format": str(profile.get("api_format") or "openai_chat"),
                "local": bool(flags.get("is_local")),
                "has_key": bool(str(profile.get("api_key") or "").strip()),
                "credential_configured": bool(flags.get("credential_configured")),
                "verification": verification,
                "checked_at": checked_at,
                "models": models,
            }
        )
    return rows


def model_setup_state() -> dict[str, Any]:
    """Return the redacted connection state for the current account.

    Never includes credentials, headers or raw catalog documents. Ordinary
    learning accounts get only the safe active summary and cannot configure.
    """
    admin = _is_admin()
    enabled = model_setup_v1_enabled()
    providers = setup_provider_options()
    if admin:
        catalog = get_model_catalog_service().load()
        active = _active_view(catalog, include_connection_id=True)
        status = _status_from_active(active, has_configured_model=bool(active), denied=False)
        return {
            "enabled": enabled,
            "can_configure": not offline_trial(),
            "offline_trial": offline_trial(),
            "status": status,
            "active": active,
            "providers": providers,
            "connections": _connection_views(catalog) if enabled else [],
        }

    catalog = admin_catalog()
    options = allowed_llm_options(catalog)
    active_option = next(
        (option for option in options.get("options", []) or [] if option.get("is_active_default")),
        None,
    )
    active = None
    if active_option is not None:
        profile = _profile_by_id(catalog, str(active_option.get("profile_id") or ""))
        entry = _marker_entry_for_profile(catalog, profile) if profile is not None else None
        verification, checked_at = _verification(entry, active_option.get("model") or "")
        active = {
            "profile_id": active_option.get("profile_id"),
            "model_id": active_option.get("model_id"),
            "profile_name": active_option.get("profile_name"),
            "model_name": active_option.get("model_name") or active_option.get("model"),
            "model": active_option.get("model"),
            "provider": active_option.get("provider"),
            "provider_label": active_option.get("provider_label")
            or active_option.get("provider")
            or "",
            "credential_configured": bool(active_option.get("credential_configured")),
            "is_local": bool(active_option.get("is_local")),
            "supports_vision": bool(active_option.get("supports_vision")),
            "verification": verification,
            "checked_at": checked_at,
            "can_test": False,
        }
    # Why denied: the administrator's active model exists but this account
    # has no grant for it. If no model is configured at all, report
    # not_configured instead of blaming permissions.
    admin_options = list_llm_options(catalog)
    admin_active = admin_options.get("active")
    admin_active_option = next(
        (
            option
            for option in admin_options.get("options", []) or []
            if option.get("is_active_default")
        ),
        None,
    )
    configured_elsewhere = bool(
        admin_active and admin_active_option and admin_active_option.get("credential_configured")
    )
    denied = active is None and configured_elsewhere
    status = _status_from_active(
        active,
        has_configured_model=configured_elsewhere,
        denied=denied,
    )
    return {
        "enabled": enabled,
        "can_configure": False,
        "status": status,
        "active": active,
        "providers": providers,
        "connections": [],
    }


def _find_connection_for(
    catalog: dict[str, Any],
    *,
    binding: str,
    endpoint: str,
    api_format: str,
    secret: str,
) -> dict[str, Any] | None:
    for connection in catalog.get("connections", []) or []:
        if not isinstance(connection, dict):
            continue
        if str(connection.get("provider") or "") != binding:
            continue
        if normalize_endpoint(str(connection.get("base_url") or "")) != endpoint:
            continue
        if str(connection.get("api_format") or "openai_chat") != api_format:
            continue
        if not _same_secret(connection.get("api_key"), secret):
            continue
        return connection
    return None


def _find_legacy_profile_for(
    catalog: dict[str, Any],
    *,
    binding: str,
    endpoint: str,
    api_format: str,
    secret: str,
) -> dict[str, Any] | None:
    for profile in catalog.get("services", {}).get("llm", {}).get("profiles", []) or []:
        if not isinstance(profile, dict):
            continue
        if str(profile.get("connection_id") or "").strip():
            continue
        if str(profile.get("binding") or "") != binding:
            continue
        if normalize_endpoint(str(profile.get("base_url") or "")) != endpoint:
            continue
        if str(profile.get("api_format") or "openai_chat") != api_format:
            continue
        if not _same_secret(profile.get("api_key"), secret):
            continue
        return profile
    return None


def _find_linked_profile(
    catalog: dict[str, Any], connection_id: str, binding: str
) -> dict[str, Any] | None:
    profiles = [
        profile
        for profile in catalog.get("services", {}).get("llm", {}).get("profiles", []) or []
        if isinstance(profile, dict) and str(profile.get("connection_id") or "") == connection_id
    ]
    active = catalog["services"]["llm"].get("active_profile_id")
    profiles.sort(key=lambda item: item["id"] != active)
    for profile in profiles:
        if str(profile.get("binding") or "") == binding:
            return profile
    if profiles:
        raise ModelSetupError("connection_mismatch")
    return None


def _unique_model_id(profile: dict[str, Any], model: str) -> tuple[str, bool]:
    for item in profile.get("models", []) or []:
        if isinstance(item, dict) and str(item.get("model") or "").strip() == model:
            return str(item.get("id") or ""), True
    used = {
        str(item.get("id") or "")
        for item in profile.get("models", []) or []
        if isinstance(item, dict)
    }
    if "study-model" not in used:
        return "study-model", False
    return f"model-{uuid4().hex[:8]}", False


def _set_marker(entry: dict[str, Any], model: str, status: str, result: str | None = None) -> None:
    marker: dict[str, Any] = {
        "status": status,
        "source": "model_setup_v1",
        "model": model,
        "checked_at": _now(),
    }
    if result:
        marker["result"] = result
    entry["studio_connection_state"] = marker


def _set_linkage(profile: dict[str, Any], connection: dict[str, Any]) -> None:
    """Mirror the connection credential into the profile before save normalizes."""
    for field in ("api_key", "api_version", "extra_headers"):
        profile[field] = deepcopy(connection.get(field))
    profile["connection_id"] = connection["id"]
    profile["base_url"] = str(connection.get("base_url") or "")
    profile["api_format"] = str(connection.get("api_format") or "openai_chat")
    profile["wire_api"] = "chat_completions"


def _apply_local_tools(model: dict[str, Any], local_tools: bool | None) -> None:
    if local_tools is None:
        return
    raw = model.get("capabilities")
    caps = {
        key: bool(raw[key])
        for key in ("tools", "vision", "json_output", "reasoning")
        if isinstance(raw, dict) and isinstance(raw.get(key), bool)
    }
    caps["tools"] = bool(local_tools)
    model["capabilities"] = caps


def _apply_model_to_profile(
    profile: dict[str, Any],
    *,
    model: str,
    local_tools: bool | None,
) -> str:
    target = next(
        (
            item
            for item in profile.get("models", []) or []
            if isinstance(item, dict) and str(item.get("model") or "").strip() == model
        ),
        None,
    )
    if target is None:
        model_id, _ = _unique_model_id(profile, model)
        target = {"id": model_id, "name": model, "model": model}
        profile.setdefault("models", []).append(target)
    else:
        model_id = str(target.get("id") or "").strip()
        if not model_id:
            model_id, _ = _unique_model_id(profile, model)
            target["id"] = model_id
    _apply_local_tools(target, local_tools)
    return model_id


def connect_model(
    service: ModelCatalogService,
    draft_service: Any,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Connect one model idempotently, preserving all unrelated configuration.

    * A saved connection is reused only when provider, endpoint, API format and
      the credential match. A new key for the same provider is a separate
      account and gets its own connection.
    * Legacy profiles (no connection) are reused in place and are not migrated
      into a connection here.
    * The active LLM points at the target; task overrides and all other
      services are left untouched.
    """
    binding = str(payload.get("binding") or "").strip()
    model = str(payload.get("model") or "").strip()
    api_format = str(payload.get("api_format") or "openai_chat").strip() or "openai_chat"
    base_url = str(payload.get("base_url") or "")
    submitted_key = str(payload.get("api_key") or "").strip()
    connection_id = str(payload.get("connection_id") or "").strip() or None
    profile_id = str(payload.get("profile_id") or "").strip() or None
    local_tools = payload.get("local_tools")
    if type(local_tools) is not bool:
        local_tools = None
    if offline_trial():
        raise ModelSetupError("offline_trial")
    name = str(payload.get("name") or "").strip()

    if not model:
        raise ModelSetupError("model_required")
    if api_format != "openai_chat":
        raise ModelSetupError("unsupported_api_format")
    endpoint, option = _resolve_endpoint(binding, base_url)
    spec_local = bool(option.get("local"))
    provider_label = str(option.get("label") or binding)

    with _SETUP_LOCK, service._lock, getattr(draft_service, "_lock", nullcontext()):
        revision = _revision(service)
        current = service.load()
        catalog = deepcopy(current)
        resolved_key = submitted_key
        if connection_id or profile_id:
            resolved = resolve_saved_probe(
                service,
                binding=binding,
                base_url=endpoint,
                connection_id=connection_id,
                profile_id=profile_id,
            )
            resolved_key = resolved["api_key"]
            if submitted_key and not _same_secret(submitted_key, resolved_key):
                raise ModelSetupError("credential_mismatch")
            profile = _profile_by_id(catalog, profile_id) if profile_id else None
            link = connection_id or (profile or {}).get("connection_id")
            connection = _connection_by_id(catalog, link) if link else None
            if connection and not profile:
                profile = _find_linked_profile(catalog, connection["id"], binding)
        else:
            connection = _find_connection_for(
                catalog,
                binding=binding,
                endpoint=endpoint,
                api_format=api_format,
                secret=submitted_key,
            )
            profile = (
                _find_linked_profile(catalog, connection["id"], binding)
                if connection
                else _find_legacy_profile_for(
                    catalog,
                    binding=binding,
                    endpoint=endpoint,
                    api_format=api_format,
                    secret=submitted_key,
                )
            )
        if not spec_local and not resolved_key:
            raise ModelSetupError("auth_required")
        reused_profile = profile is not None
        reused_connection = connection is not None

        if connection is None and profile is None:
            connection = {
                "id": f"conn-{uuid4().hex[:12]}",
                "name": name or provider_label,
                "provider": binding,
                "api_key": resolved_key,
                "base_url": endpoint,
                "api_version": "",
                "extra_headers": {},
                "api_format": "openai_chat",
                "wire_api": "chat_completions",
                "source_service": "llm",
            }
            catalog.setdefault("connections", []).append(connection)
        if profile is None:
            assert connection is not None
            candidate = f"llm-{connection['id']}"
            profile = {
                "id": candidate if not _profile_by_id(catalog, candidate) else f"llm-{uuid4().hex}",
                "name": provider_label,
                "binding": binding,
                "models": [],
            }
            catalog["services"]["llm"]["profiles"].append(profile)
        if connection is not None:
            _check_transport(connection)
            if reused_profile:
                _check_link(profile, connection)
            _set_linkage(profile, connection)
        _check_transport(profile)
        model_id = _apply_model_to_profile(profile, model=model, local_tools=local_tools)

        llm_service = catalog.setdefault("services", {}).setdefault("llm", {})
        llm_service["active_profile_id"] = profile["id"]
        llm_service["active_model_id"] = model_id

        entry = connection or profile
        scope = _scope(service, binding, endpoint, resolved_key, connection_id, profile_id)
        pending = _probes.get(scope)
        valid_probe = (
            pending
            and pending[1:] == (revision, model, "connected")
            and time.monotonic() - pending[0] < 600
        )
        if valid_probe:
            _set_marker(entry, model, "verified", "connected")
        verification, checked_at = _verification(entry, model)
        previous = current["services"]["llm"]
        already_saved = (
            previous.get("active_profile_id") == profile["id"]
            and previous.get("active_model_id") == model_id
            and catalog == current
        )
        if payload.get("require_verified") and (
            verification != "verified" or (not already_saved and not valid_probe)
        ):
            raise ModelSetupError("test_required")
        if not already_saved or valid_probe:
            try:
                _commit_setup(
                    service, draft_service, current, catalog, profile, connection, model_id
                )
            except OSError:
                # A rollback may replace the file with a new inode. Only the
                # exact restored catalog can keep the proof for a save retry.
                if valid_probe and service.load() == current:
                    _probes[scope] = (pending[0], _revision(service), model, "connected")
                raise
        _probes.pop(scope, None)
        return {
            "saved": True,
            "connection_id": str(connection["id"]) if connection is not None else None,
            "profile_id": str(profile["id"]),
            "model_id": model_id,
            "model": model,
            "reused_connection": reused_connection,
            "reused_profile": reused_profile,
            "verification": verification,
            "checked_at": checked_at,
        }


def _commit_setup(service, draft_service, current, catalog, profile, connection, model_id):
    """Finish the fallible draft edit before publishing the runtime default."""
    original = draft_service.load() if draft_service else {}
    stored = deepcopy(original)
    draft = stored.get("catalog")
    if isinstance(draft, dict):
        # Rebase only fields touched by setup, keeping pending editor changes.
        target = deepcopy(profile)
        old = _profile_by_id(current, profile["id"]) or {}
        pending = _profile_by_id(draft, profile["id"]) or {}
        for key, value in pending.items():
            if value != old.get(key):
                if key == "models":
                    if not any(m.get("id") == model_id for m in value):
                        value = value + [next(m for m in profile["models"] if m["id"] == model_id)]
                target[key] = value
        saved = connection
        if connection:
            saved = _connection_by_id(draft, connection["id"]) or connection
        updated = merge_provider_edit(
            draft, "llm", target, connection=saved, activate=True, active_model_id=model_id
        )
        stored["catalog"] = None if updated == catalog else updated

    def write_draft(data):
        if is_empty_draft(data):
            draft_service.clear()
        else:
            draft_service.save(data)

    try:
        if draft_service:
            write_draft(stored)
        if catalog != current:
            service.apply(catalog, studio_probe=True)
            live = service.load()["services"]["llm"]
            if (live["active_profile_id"], live["active_model_id"]) != (profile["id"], model_id):
                raise OSError("Model settings readback mismatch")
            _reset_clients()
    except Exception:
        try:
            if service.load() != current:
                service.save(current, studio_probe=True)
                _reset_clients()
        finally:
            if draft_service and draft_service.load() != original:
                if isinstance(draft_service, SettingsDraftService) and not is_empty_draft(original):
                    draft_service.save(original, preserve_timestamp=True)
                else:
                    write_draft(original)
        raise


def _reset_clients():
    from deeptutor.services.embedding.client import reset_embedding_client
    from deeptutor.services.llm.client import reset_llm_client
    from deeptutor.services.llm.config import clear_llm_config_cache

    clear_llm_config_cache()
    reset_llm_client()
    reset_embedding_client()


def _check_transport(entry):
    overrides = entry.get("service_overrides") or {}
    if (
        (entry.get("api_format") or "openai_chat") != "openai_chat"
        or (entry.get("wire_api") or "chat_completions") != "chat_completions"
        or entry.get("extra_headers")
        or entry.get("api_version")
        or entry.get("proxy")
        or entry.get("provider_ref")
        or any(m.get("provider_ref") for m in entry.get("models") or [])
        or not isinstance(entry.get("api_key") or "", str)
        or (overrides.get("llm") or {}).get("enabled")
    ):
        raise ModelSetupError("connection_mismatch")


def _check_link(profile, connection):
    _check_transport(profile)
    if (
        profile.get("connection_id") != connection["id"]
        or profile.get("binding") != connection.get("provider")
        or normalize_endpoint(profile.get("base_url"))
        != normalize_endpoint(connection.get("base_url"))
        or not _same_secret(profile.get("api_key"), connection.get("api_key"))
    ):
        raise ModelSetupError("connection_mismatch")


def resolve_saved_probe(
    service: ModelCatalogService,
    *,
    binding: str,
    base_url: str,
    connection_id: str | None,
    profile_id: str | None,
) -> dict[str, str]:
    """Resolve a saved connection/profile for a connectivity test.

    The submitted key is never used here: the server resolves the stored one.
    A changed endpoint is rejected rather than sending the old key elsewhere.
    """
    if not model_setup_v1_enabled():
        raise ModelSetupError("model_setup_disabled")
    catalog = service.load()
    profile = _profile_by_id(catalog, profile_id) if profile_id else None
    if profile_id and not profile:
        raise ModelSetupError("profile_not_found")
    link = connection_id or (profile or {}).get("connection_id")
    entry = _connection_by_id(catalog, link) if link else profile
    if not entry:
        raise ModelSetupError("connection_not_found")
    if link:
        profile = profile or _find_linked_profile(catalog, link, binding)
        if profile:
            _check_link(profile, entry)
    _check_transport(entry)
    stored_binding = entry.get("provider" if link else "binding")
    stored_base = str(entry.get("base_url") or "")
    endpoint = normalize_endpoint(stored_base)
    if (
        not endpoint
        or binding != stored_binding
        or (base_url.strip() and normalize_endpoint(base_url) != endpoint)
    ):
        raise ModelSetupError("connection_mismatch")
    # Built-in probes can only guarantee the official destination. A proxy
    # saved by an older editor must not silently become an official probe.
    _, option = _resolve_endpoint(binding, stored_base)
    key = str(entry.get("api_key") or "").strip()
    return {
        "binding": binding,
        "base_url": endpoint,
        "api_key": key,
        "status": "resolved" if key or option.get("local") else "auth_error",
    }


# Short-lived proof for the test -> save interval. No raw keys, no client
# attestations. A restart discards pending probes, not committed results.
_probes: dict[bytes, tuple[float, object, str, str]] = {}


def _revision(service):
    try:
        stat = service.path.stat()
        return stat.st_ino, stat.st_mtime_ns
    except (AttributeError, FileNotFoundError):
        return None


def _scope(service, binding, endpoint, key, connection_id, profile_id):
    actor = getattr(get_current_user(), "id", "")
    data = [
        str(getattr(service, "path", "")),
        actor,
        binding,
        endpoint,
        key,
        connection_id,
        profile_id,
    ]
    return hashlib.sha256(json.dumps(data).encode()).digest()


def begin_probe(service, payload):
    with _SETUP_LOCK, getattr(service, "_lock", nullcontext()):
        if not payload.model.strip() or payload.api_format != "openai_chat":
            raise ModelSetupError("invalid_probe")
        saved = payload.connection_id or payload.profile_id
        if saved:
            resolved = resolve_saved_probe(
                service,
                binding=payload.binding,
                base_url=payload.base_url,
                connection_id=payload.connection_id,
                profile_id=payload.profile_id,
            )
            if payload.api_key and not _same_secret(payload.api_key, resolved["api_key"]):
                raise ModelSetupError("credential_mismatch")
            endpoint, key = resolved["base_url"], resolved["api_key"]
        else:
            endpoint, _ = _resolve_endpoint(payload.binding, payload.base_url)
            key = payload.api_key.strip()
        scope = _scope(
            service, payload.binding, endpoint, key, payload.connection_id, payload.profile_id
        )
        now = time.monotonic()
        for old in list(_probes):
            if now - _probes[old][0] >= 600:
                del _probes[old]
        ticket = (now, _revision(service), payload.model.strip(), "pending")
        _probes[scope] = ticket
        return endpoint, key, scope, ticket


def record_connection_test(
    service, *, connection_id, profile_id, status, scope, ticket, record_status
):
    with _SETUP_LOCK, getattr(service, "_lock", nullcontext()):
        if _probes.get(scope) is not ticket or _revision(service) != ticket[1]:
            return {"recorded": False}
        model = ticket[2]
        if record_status and (connection_id or profile_id):
            catalog = service.load()
            profile = (
                _profile_by_id(catalog, profile_id)
                if profile_id
                else next(
                    (
                        p
                        for p in catalog["services"]["llm"]["profiles"]
                        if p.get("connection_id") == connection_id
                        and p["id"] == catalog["services"]["llm"]["active_profile_id"]
                    ),
                    None,
                )
            )
            llm = catalog["services"]["llm"]
            if (
                profile
                and profile["id"] == llm["active_profile_id"]
                and any(
                    m.get("id") == llm["active_model_id"] and m.get("model") == model
                    for m in profile["models"]
                )
            ):
                entry = _marker_entry_for_profile(catalog, profile)
                _set_marker(entry, model, "verified" if status == "connected" else "failed", status)
                service.apply(catalog, studio_probe=True)
        _probes[scope] = (ticket[0], _revision(service), model, status)
        return {"recorded": True}


def public_provider_options() -> list[dict[str, Any]]:
    return setup_provider_options()
