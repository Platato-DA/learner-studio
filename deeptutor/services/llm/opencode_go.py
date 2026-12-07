"""OpenCode Go session-header helpers."""

from __future__ import annotations

import hashlib
from urllib.parse import urlsplit

OPENCODE_SESSION_HEADER = "x-opencode-session"
_OPENCODE_GO_OPENAI_PATHS = frozenset({"/zen/go/v1", "/inference/go/openai/v1"})


def is_opencode_go_openai_endpoint(base_url: str | None) -> bool:
    """Whether *base_url* is the confirmed HTTPS OpenCode Go OpenAI endpoint."""
    if not base_url:
        return False
    try:
        parsed = urlsplit(base_url.strip())
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and (parsed.hostname or "").lower() == "opencode.ai"
        and port in {None, 443}
        and "@" not in parsed.netloc
        and not parsed.query
        and not parsed.fragment
        and parsed.path.rstrip("/") in _OPENCODE_GO_OPENAI_PATHS
    )


def stable_opencode_session_id(context: str | None) -> str:
    """Derive a stable opaque session id without exposing the runtime context."""
    key = str(context or "").strip() or "deeptutor:unscoped"
    digest = hashlib.sha256(f"deeptutor-opencode-session\0{key}".encode()).hexdigest()
    return f"ses_dt_{digest[:32]}"


def opencode_session_headers(
    base_url: str | None,
    session_context: str | None,
    existing_headers: dict[str, str] | None = None,
) -> dict[str, str] | None:
    """Return request headers for OpenCode Go, or ``None`` for unrelated endpoints."""
    if not is_opencode_go_openai_endpoint(base_url):
        return None
    headers = dict(existing_headers or {})
    session_items = [
        (key, value) for key, value in headers.items() if key.lower() == OPENCODE_SESSION_HEADER
    ]
    existing = next(
        ((key, value) for key, value in session_items if str(value or "").strip()),
        None,
    )
    for key, _value in session_items:
        headers.pop(key)
    if existing is not None:
        key, value = existing
        headers[key] = str(value)
    else:
        headers[OPENCODE_SESSION_HEADER] = stable_opencode_session_id(session_context)
    return headers


def opencode_session_kwargs(config: object, session_context: str) -> dict[str, str]:
    """Internal session carrier for exact OpenCode Go configs only."""
    endpoint = getattr(config, "effective_url", None) or getattr(config, "base_url", None)
    if not is_opencode_go_openai_endpoint(endpoint):
        return {}
    return {"deeptutor_session_id": session_context}


__all__ = [
    "OPENCODE_SESSION_HEADER",
    "is_opencode_go_openai_endpoint",
    "opencode_session_headers",
    "opencode_session_kwargs",
    "stable_opencode_session_id",
]
