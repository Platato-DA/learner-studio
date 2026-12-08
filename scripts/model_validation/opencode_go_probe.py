"""OpenCode Go endpoint validation probe.

Sends up to three synthetic requests to an OpenAI-compatible endpoint:

1. ``chat_connectivity`` — plain chat/completions round trip.
2. ``tool_calling`` — same request plus the project ``course_lookup`` tool
   schema (built live from the ToolRegistry when available, otherwise a
   frozen equivalent embedded below).
3. ``session_continuation`` — a second user turn in the same synthetic
   conversation. When the configured URL is the confirmed OpenCode Go
   endpoint, all three requests carry the same opaque ``x-opencode-session``
   header, as OpenCode Go requires.

Dry-run is the default: no network traffic happens unless ``--execute`` is
passed. Requests are counted one at a time, capped by ``--max-requests``
(default 3), with no automatic retries. ``--acceptance`` narrows the sequence
to tool calling followed by same-session continuation, validates each response
shape, and stops after the first failure. Response bodies are never stored or
printed, and credentials never appear in output.

Usage::

    python scripts/model_validation/opencode_go_probe.py            # plan only
    python scripts/model_validation/opencode_go_probe.py --execute  # real probe
    python scripts/model_validation/opencode_go_probe.py --execute --max-requests 1
    python scripts/model_validation/opencode_go_probe.py --execute --acceptance --max-requests 2
"""

from __future__ import annotations

import argparse
from datetime import timezone
from email.utils import format_datetime, parsedate_to_datetime
import json
from pathlib import Path
import sys
from typing import Any
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))

from credential_store import CredentialStoreError, load_credentials, require_keys

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from deeptutor.services.llm.opencode_go import (  # noqa: E402
    OPENCODE_SESSION_HEADER,
    is_opencode_go_openai_endpoint,
    stable_opencode_session_id,
)

USER_AGENT = "DeepTutor-learner-studio-probe/1.0"
REQUEST_TIMEOUT_SECONDS = 30
DEFAULT_MAX_REQUESTS = 3

# Frozen copy of the course_lookup OpenAI tool schema, identical to what
# ToolRegistry.build_openai_schemas(["course_lookup"]) produces. Used only
# when the live registry cannot be imported.
FROZEN_COURSE_LOOKUP_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "course_lookup",
        "description": (
            "Search the courseware imported into this course and return the exact "
            "passages that bear on a question. Use it before making any claim that "
            "comes from the course, and reuse the ids it returns as citations. A "
            "claim taken from the course must end with [[kp:ID]] using one of the "
            "returned ids; anything that comes from your own knowledge instead must "
            "be marked as supplementary. When it returns no passage, say which topic "
            "or page the course does not cover yet and offer to work from what the "
            "learner can add — do not answer from general knowledge and present it as "
            "course content. For a chapter, section, or exact page use action=contents first "
            "to obtain source ids, then action=read with its file version and locator. "
            "Follow next.page and next.offset when the focused read has more original text. "
            "Use this course's passages only; external literature is unverified."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "question": {
                    "type": ["string", "null"],
                    "description": (
                        "Required for search (the default action). Pass the learner's "
                        "question or topic in their own words. Omit for contents and read."
                    ),
                },
                "action": {
                    "type": ["string", "null"],
                    "description": "Search by topic, list the contents, or read a focused range.",
                    "enum": ["search", "contents", "read"],
                },
                "material_id": {
                    "type": ["string", "null"],
                    "description": "Source id returned by contents; required to read.",
                },
                "version": {
                    "type": ["string", "null"],
                    "description": "Original version returned by contents; required to read.",
                },
                "chapter_id": {
                    "type": ["string", "null"],
                    "description": "Exact chapter or section id from the contents.",
                },
                "page": {
                    "type": ["integer", "null"],
                    "description": "Read this page, or start here inside the selected chapter.",
                    "minimum": 1,
                },
                "offset": {
                    "type": ["integer", "null"],
                    "description": "Advance within the page using the previous response's next offset.",
                    "minimum": 0,
                },
            },
            "required": [],
        },
    },
}


def build_course_lookup_schema() -> tuple[dict[str, Any], str]:
    """Return the course_lookup tool schema and where it came from.

    Prefers the live ToolRegistry; falls back to the frozen equivalent.
    """
    try:
        repo_root = Path(__file__).resolve().parents[2]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        from deeptutor.runtime.registry.tool_registry import ToolRegistry

        registry = ToolRegistry()
        registry.load_builtins()
        schemas = registry.build_openai_schemas(["course_lookup"])
        if schemas:
            return schemas[0], "registry"
    except Exception:
        pass
    return FROZEN_COURSE_LOOKUP_SCHEMA, "frozen"


def stable_session_id() -> str:
    """A deterministic synthetic probe session id — stable across runs, no secrets."""
    return stable_opencode_session_id("opencode-go-probe")


def normalize_base_url(raw: str) -> str:
    """Trim whitespace and trailing slashes; never rewrite the host."""
    return raw.strip().rstrip("/")


def _valid_retry_after(value: str | None) -> str | None:
    """Return a syntactically valid Retry-After value, never invalid raw text."""
    text = str(value or "").strip()
    if not text:
        return None
    if text.isdigit():
        return text
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return format_datetime(parsed.astimezone(timezone.utc), usegmt=True)


def _rate_limit_signal(status: int | None, headers: dict[str, str]) -> dict[str, Any]:
    return {
        "http_429": status == 429,
        "retry_after": _valid_retry_after(headers.get("retry-after")),
    }


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirectHandler)


def _post_chat_completion(
    *,
    base_url: str,
    api_key: str,
    payload: dict[str, Any],
    extra_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Send one chat/completions request.

    Returns a result dict with ``http_status``, structural booleans and
    ``rate_limit`` on any HTTP response. Raises nothing for HTTP errors;
    transport errors propagate as urllib/timeout exceptions. The response
    body is parsed only for those booleans and never retained.
    """
    url = f"{base_url}/chat/completions"
    request_headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    }
    if extra_headers:
        request_headers.update(extra_headers)
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=request_headers,
        method="POST",
    )

    status: int | None = None
    response_headers: dict[str, str] = {}
    body_bytes: bytes = b""
    try:
        with _OPENER.open(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
            status = resp.status
            response_headers = {k.lower(): v for k, v in resp.headers.items()}
            body_bytes = resp.read()
    except urllib.error.HTTPError as exc:
        # An HTTP error status is still an endpoint response: record it.
        status = exc.code
        response_headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
        try:
            body_bytes = exc.read() if exc.fp is not None else b""
        except Exception:
            body_bytes = b""

    has_tool_calls: bool | None = None
    valid_course_lookup: bool | None = None
    has_content: bool | None = None
    if 200 <= status < 300 and body_bytes:
        try:
            body = json.loads(body_bytes)
            choices = body.get("choices") or []
            messages = [
                choice.get("message") or {} for choice in choices if isinstance(choice, dict)
            ]
            has_tool_calls = any(message.get("tool_calls") for message in messages)
            valid_course_lookup = any(
                _is_valid_course_lookup_call(tool_call)
                for message in messages
                for tool_call in (message.get("tool_calls") or [])
                if isinstance(tool_call, dict)
            )
            has_content = any(
                isinstance(message.get("content"), str) and bool(message["content"].strip())
                for message in messages
            )
        except (ValueError, AttributeError):
            has_tool_calls = None
    return {
        "http_status": status,
        "has_tool_calls": has_tool_calls,
        "valid_course_lookup": valid_course_lookup,
        "has_content": has_content,
        "rate_limit": _rate_limit_signal(status, response_headers),
    }


def _is_valid_course_lookup_call(tool_call: dict[str, Any]) -> bool:
    function = tool_call.get("function")
    if not isinstance(function, dict) or function.get("name") != "course_lookup":
        return False
    arguments = function.get("arguments")
    if not isinstance(arguments, str):
        return False
    try:
        parsed = json.loads(arguments)
    except ValueError:
        return False
    return isinstance(parsed, dict)


def _probe_payloads(model: str, tool_schema: dict[str, Any]) -> list[dict[str, Any]]:
    chat_payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply with OK"}],
    }
    return [
        {
            "name": "chat_connectivity",
            "payload": chat_payload,
            "extra_headers": {},
        },
        {
            "name": "tool_calling",
            "expect": "course_lookup_tool_call",
            "payload": {
                "model": model,
                "messages": [
                    {
                        "role": "user",
                        "content": "What does the course say about the first chapter? Use the lookup tool.",
                    }
                ],
                "tools": [tool_schema],
                "tool_choice": "auto",
            },
            "extra_headers": {},
        },
        {
            "name": "session_continuation",
            "expect": "usable_model_reply",
            "payload": {
                "model": model,
                "messages": [
                    {"role": "user", "content": "Reply with OK"},
                    {"role": "assistant", "content": "OK"},
                    {"role": "user", "content": "Reply with OK again"},
                ],
            },
            "extra_headers": {},  # session header injected in run_probes
        },
    ]


def run_probes(
    *,
    base_url: str,
    model: str,
    api_key: str,
    execute: bool = False,
    max_requests: int = DEFAULT_MAX_REQUESTS,
    acceptance: bool = False,
) -> dict[str, Any]:
    """Run (or plan) the probe sequence and return a structured receipt."""
    base_url = normalize_base_url(base_url)
    tool_schema, schema_source = build_course_lookup_schema()
    session_id = stable_session_id()
    opencode_endpoint = is_opencode_go_openai_endpoint(base_url)
    probes = _probe_payloads(model, tool_schema)
    if acceptance:
        probes = [
            probe for probe in probes if probe["name"] in {"tool_calling", "session_continuation"}
        ]
    for probe in probes:
        probe["extra_headers"] = {OPENCODE_SESSION_HEADER: session_id} if opencode_endpoint else {}

    receipt: dict[str, Any] = {
        "mode": "execute" if execute else "dry-run",
        "base_url": base_url,
        "model": model,
        "user_agent": USER_AGENT,
        "max_requests": max_requests,
        "requests_sent": 0,
        "schema_source": schema_source,
        "opencode_endpoint": opencode_endpoint,
        "session_id": session_id,
        "profile": "acceptance" if acceptance else "standard",
        "probes": [],
    }
    if acceptance:
        receipt["acceptance_passed"] = None

    acceptance_stop = False
    for probe in probes:
        entry: dict[str, Any] = {
            "name": probe["name"],
            "status": "skipped",
            "session_header_sent": bool(probe["extra_headers"]),
        }
        receipt["probes"].append(entry)

        if not execute:
            entry["reason"] = "dry-run (pass --execute to send requests)"
            continue
        if acceptance_stop:
            entry["reason"] = "acceptance_stopped"
            continue
        if receipt["requests_sent"] >= max_requests:
            entry["reason"] = "budget_exhausted"
            continue

        receipt["requests_sent"] += 1
        try:
            result = _post_chat_completion(
                base_url=base_url,
                api_key=api_key,
                payload=probe["payload"],
                extra_headers=probe["extra_headers"],
            )
        except Exception as exc:
            # Safe message: exception type only, never the body or credentials.
            entry["status"] = "failed"
            entry["error"] = f"{type(exc).__name__}: request did not complete"
            if acceptance:
                entry["acceptance_passed"] = False
                entry["failure_reason"] = "transport_error"
                acceptance_stop = True
            continue

        entry["status"] = "executed"
        entry["http_status"] = result["http_status"]
        entry["ok"] = result["http_status"] is not None and 200 <= result["http_status"] < 300
        entry["has_tool_calls"] = result["has_tool_calls"]
        entry["rate_limit"] = result["rate_limit"]
        if acceptance:
            failure_reason = ""
            if not entry["ok"]:
                failure_reason = "http_error"
            elif probe.get("expect") == "course_lookup_tool_call":
                entry["valid_course_lookup"] = result["valid_course_lookup"]
                if result["valid_course_lookup"] is not True:
                    failure_reason = "invalid_course_lookup_tool_call"
            elif probe.get("expect") == "usable_model_reply":
                entry["has_content"] = result["has_content"]
                if result["has_content"] is not True:
                    failure_reason = "empty_model_reply"
            entry["acceptance_passed"] = not failure_reason
            if failure_reason:
                entry["failure_reason"] = failure_reason
                acceptance_stop = True

    if acceptance and execute:
        receipt["acceptance_passed"] = all(
            probe.get("acceptance_passed") is True for probe in receipt["probes"]
        )
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate an OpenCode Go endpoint with synthetic probes. Dry-run unless --execute."
    )
    parser.add_argument(
        "--execute", action="store_true", help="actually send requests (default: plan only)"
    )
    parser.add_argument("--max-requests", type=int, default=DEFAULT_MAX_REQUESTS)
    parser.add_argument(
        "--acceptance",
        action="store_true",
        help="run only course_lookup then same-session continuation, stopping on failure",
    )
    parser.add_argument("--credentials", default=None, help="path to the dotenv credential file")
    args = parser.parse_args(argv)

    if args.max_requests < 0:
        print("error: --max-requests must be >= 0", file=sys.stderr)
        return 2

    try:
        creds = load_credentials(args.credentials)
        keys = require_keys(
            creds, "OPENCODE_GO_BASE_URL", "OPENCODE_GO_MODEL", "OPENCODE_GO_API_KEY"
        )
    except CredentialStoreError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    try:
        receipt = run_probes(
            base_url=keys["OPENCODE_GO_BASE_URL"],
            model=keys["OPENCODE_GO_MODEL"],
            api_key=keys["OPENCODE_GO_API_KEY"],
            execute=args.execute,
            max_requests=args.max_requests,
            acceptance=args.acceptance,
        )
    except Exception as exc:
        print(f"error: probe failed ({type(exc).__name__})", file=sys.stderr)
        return 1

    print(json.dumps(receipt, indent=2, ensure_ascii=False))
    failed = any(p["status"] == "failed" for p in receipt["probes"])
    acceptance_failed = receipt.get("acceptance_passed") is False
    return 1 if failed or acceptance_failed else 0


if __name__ == "__main__":
    sys.exit(main())
