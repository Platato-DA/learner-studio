import json
from types import SimpleNamespace
from typing import Any

import pytest

from deeptutor.services.llm.opencode_go import (
    OPENCODE_SESSION_HEADER,
    is_opencode_go_openai_endpoint,
    opencode_session_headers,
    stable_opencode_session_id,
)
from deeptutor.services.llm.provider_core import openai_compat_provider as provider_module
from deeptutor.services.llm.provider_core.openai_compat_provider import OpenAICompatProvider


def test_recognizes_only_confirmed_https_opencode_go_openai_endpoints():
    assert is_opencode_go_openai_endpoint("https://opencode.ai/zen/go/v1")
    assert is_opencode_go_openai_endpoint("https://opencode.ai/zen/go/v1/")
    assert is_opencode_go_openai_endpoint("https://opencode.ai/inference/go/openai/v1")

    for url in (
        "http://opencode.ai/zen/go/v1",
        "https://opencode.ai.evil.test/zen/go/v1",
        "https://opencode.ai/zen/go/v1?token=synthetic",
        "https://user:secret@opencode.ai/zen/go/v1",  # pragma: allowlist secret
        "https://@opencode.ai/zen/go/v1",
        "https://:secret@opencode.ai/zen/go/v1",
        "https://opencode.ai:444/zen/go/v1",
        "https://opencode.ai/inference/go/anthropic/v1",
        "https://api.openai.com/v1",
    ):
        assert not is_opencode_go_openai_endpoint(url)


def test_session_ids_are_stable_opaque_and_isolated():
    first = stable_opencode_session_id("conversation-a")
    assert first == stable_opencode_session_id("conversation-a")
    assert first != stable_opencode_session_id("conversation-b")
    assert first.startswith("ses_dt_")
    assert "conversation-a" not in first
    assert stable_opencode_session_id(None)


def test_headers_only_for_opencode_go_and_merge_safely():
    headers = opencode_session_headers(
        "https://opencode.ai/zen/go/v1",
        "conversation-a",
        {"X-Test": "kept"},
    )
    assert headers is not None
    assert headers["X-Test"] == "kept"
    assert headers[OPENCODE_SESSION_HEADER] == stable_opencode_session_id("conversation-a")
    existing = opencode_session_headers(
        "https://opencode.ai/zen/go/v1",
        "conversation-a",
        {"X-OpenCode-Session": "request-scoped-value"},
    )
    assert existing is not None
    assert existing["X-OpenCode-Session"] == "request-scoped-value"
    assert sum(key.lower() == OPENCODE_SESSION_HEADER for key in existing) == 1

    empty_existing = opencode_session_headers(
        "https://opencode.ai/zen/go/v1",
        "conversation-a",
        {"X-OpenCode-Session": ""},
    )
    assert empty_existing is not None
    assert empty_existing[OPENCODE_SESSION_HEADER] == stable_opencode_session_id("conversation-a")
    assert "X-OpenCode-Session" not in empty_existing
    assert sum(key.lower() == OPENCODE_SESSION_HEADER for key in empty_existing) == 1

    mixed_existing = opencode_session_headers(
        "https://opencode.ai/zen/go/v1",
        "conversation-a",
        {"x-opencode-session": "", "X-Opencode-Session": "request-scoped-value"},
    )
    assert mixed_existing is not None
    assert mixed_existing == {"X-Opencode-Session": "request-scoped-value"}
    assert opencode_session_headers("https://api.deepseek.com/v1", "conversation-a") is None
    assert opencode_session_headers("https://api.openai.com/v1", "conversation-a") is None


class _CaptureOpenAI:
    instances: list["_CaptureOpenAI"] = []

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.completion_calls: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create_completion))
        self.responses = SimpleNamespace(create=self._create_response)
        type(self).instances.append(self)

    async def _create_completion(self, **kwargs: Any) -> Any:
        self.completion_calls.append(kwargs)
        if kwargs.get("stream"):
            return _stream_chunks(
                [
                    SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(
                                    content="OK", reasoning_content=None, tool_calls=None
                                ),
                                finish_reason="stop",
                            )
                        ],
                        usage=None,
                    )
                ]
            )
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="OK", tool_calls=None),
                    finish_reason="stop",
                )
            ],
            usage=None,
        )

    async def _create_response(self, **kwargs: Any) -> Any:
        raise AssertionError("Responses API is not used by the Go chat-completions endpoint")

    async def close(self) -> None:
        return None


async def _stream_chunks(chunks):
    for chunk in chunks:
        yield chunk


@pytest.fixture()
def capture_openai(monkeypatch):
    _CaptureOpenAI.instances = []
    monkeypatch.setattr(provider_module, "AsyncOpenAI", _CaptureOpenAI)
    return _CaptureOpenAI


def _provider(base_url: str) -> OpenAICompatProvider:
    return OpenAICompatProvider(
        api_key="synthetic-key",  # pragma: allowlist secret
        api_base=base_url,
        default_model="deepseek-v4.1-flash",
        wire_api="chat_completions",
        configure_env=False,
    )


@pytest.mark.asyncio
async def test_complete_and_stream_inject_stable_conversation_session(capture_openai):
    provider = _provider("https://opencode.ai/zen/go/v1")
    messages = [{"role": "user", "content": "hi"}]

    await provider.chat(messages=messages, deeptutor_session_id="conversation-a")
    await provider.chat_stream(messages=messages, deeptutor_session_id="conversation-a")
    await provider.chat(messages=messages, deeptutor_session_id="conversation-b")

    calls = capture_openai.instances[0].completion_calls
    first = calls[0]["extra_headers"][OPENCODE_SESSION_HEADER]
    streamed = calls[1]["extra_headers"][OPENCODE_SESSION_HEADER]
    other = calls[2]["extra_headers"][OPENCODE_SESSION_HEADER]
    assert first == streamed == stable_opencode_session_id("conversation-a")
    assert other == stable_opencode_session_id("conversation-b")
    assert first != other
    assert all("deeptutor_session_id" not in call for call in calls)


@pytest.mark.asyncio
async def test_tool_payload_and_existing_headers_survive_session_injection(capture_openai):
    provider = _provider("https://opencode.ai/zen/go/v1")
    tools = [
        {
            "type": "function",
            "function": {"name": "course_lookup", "parameters": {"type": "object"}},
        }
    ]

    await provider.chat(
        messages=[{"role": "user", "content": "hi"}],
        tools=tools,
        deeptutor_session_id="conversation-a",
        extra_headers={"X-Test": "kept"},
    )

    call = capture_openai.instances[0].completion_calls[0]
    assert call["tools"] == tools
    assert call["extra_headers"]["X-Test"] == "kept"
    assert call["extra_headers"][OPENCODE_SESSION_HEADER]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "base_url",
    [
        "https://api.openai.com/v1",
        "https://api.deepseek.com/v1",
        "https://opencode.ai/zen/go/v2",
        "http://opencode.ai/zen/go/v1",
    ],
)
async def test_unrelated_or_unconfirmed_endpoints_receive_no_session_header(
    capture_openai, base_url
):
    provider = _provider(base_url)

    await provider.chat(
        messages=[{"role": "user", "content": "hi"}],
        deeptutor_session_id="conversation-a",
    )

    call = capture_openai.instances[0].completion_calls[0]
    assert OPENCODE_SESSION_HEADER not in call.get("extra_headers", {})
    assert "deeptutor_session_id" not in call


@pytest.mark.asyncio
async def test_upstream_request_session_header_is_not_overwritten(capture_openai):
    provider = _provider("https://opencode.ai/zen/go/v1")

    await provider.chat(
        messages=[{"role": "user", "content": "hi"}],
        extra_headers={OPENCODE_SESSION_HEADER: stable_opencode_session_id("conversation-a")},
    )

    call = capture_openai.instances[0].completion_calls[0]
    assert call["extra_headers"][OPENCODE_SESSION_HEADER] == stable_opencode_session_id(
        "conversation-a"
    )


@pytest.mark.asyncio
async def test_no_session_call_uses_stable_nonempty_fallback(capture_openai):
    provider = _provider("https://opencode.ai/zen/go/v1")

    await provider.chat(messages=[{"role": "user", "content": "hi"}])
    await provider.chat(messages=[{"role": "user", "content": "hi again"}])

    calls = capture_openai.instances[0].completion_calls
    first = calls[0]["extra_headers"][OPENCODE_SESSION_HEADER]
    assert first
    assert first == calls[1]["extra_headers"][OPENCODE_SESSION_HEADER]


@pytest.mark.asyncio
async def test_complete_and_stream_wire_requests_use_loopback_transport(monkeypatch):
    import httpx

    requests: list[httpx.Request] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        body = json.loads(request.content)
        if body.get("stream"):
            chunk = {
                "id": "chatcmpl-fixture",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": body["model"],
                "choices": [{"index": 0, "delta": {"content": "OK"}, "finish_reason": "stop"}],
            }
            payload = f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n"
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=payload)
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-fixture",
                "object": "chat.completion",
                "created": 1,
                "model": body["model"],
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "OK"},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    real_client = httpx.AsyncClient

    def isolated_client(**kwargs):
        return real_client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(provider_module, "AsyncClient", isolated_client)

    def loopback_provider() -> OpenAICompatProvider:
        return OpenAICompatProvider(
            api_key="synthetic-key",  # pragma: allowlist secret
            api_base="https://opencode.ai/zen/go/v1",
            default_model="deepseek-v4.1-flash",
            wire_api="chat_completions",
            configure_env=False,
            single_request=True,
        )

    # single_request providers allow one request per instance, so the
    # complete and stream calls each get their own provider instance.
    complete_provider = loopback_provider()
    stream_provider = loopback_provider()
    try:
        complete = await complete_provider.chat(
            messages=[{"role": "user", "content": "hi"}],
            deeptutor_session_id="conversation-a",
        )
        streamed = await stream_provider.chat_stream(
            messages=[{"role": "user", "content": "hi"}],
            deeptutor_session_id="conversation-a",
        )
    finally:
        await complete_provider.aclose()
        await stream_provider.aclose()

    assert complete.content == "OK"
    assert streamed.content == "OK"
    assert len(requests) == 2
    assert all(
        request.headers[OPENCODE_SESSION_HEADER] == stable_opencode_session_id("conversation-a")
        for request in requests
    )
    assert all(
        str(request.url) == "https://opencode.ai/zen/go/v1/chat/completions" for request in requests
    )
