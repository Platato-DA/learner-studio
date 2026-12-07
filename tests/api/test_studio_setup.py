from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import stat
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import HTTPException
import httpx
import pytest

from deeptutor.api.routers import settings
from deeptutor.services.llm.exceptions import (
    LLMAPIError,
    LLMAuthenticationError,
    LLMModelNotFoundError,
    LLMProviderTransportError,
    LLMRateLimitError,
    LLMTimeoutError,
)
from deeptutor.services.llm.provider_core import openai_compat_provider
from deeptutor.services.session.usage_statistics import aggregate_usage
from deeptutor.services.settings import studio_setup


@pytest.fixture
def setup_settings(monkeypatch, tmp_path):
    settings_file = tmp_path / "interface.json"
    monkeypatch.setattr(settings, "_settings_file", lambda: settings_file)
    monkeypatch.setattr(settings, "get_current_user", lambda: SimpleNamespace(is_admin=True))
    monkeypatch.setattr(
        settings,
        "get_model_catalog_service",
        lambda: SimpleNamespace(
            load=lambda: {
                "services": {"llm": {"active_model_id": None}},
                "private_marker": "fixture",
            }
        ),
    )
    return settings_file


@pytest.mark.asyncio
async def test_setup_completion_on_disk_preserves_existing_settings(setup_settings):
    setup_settings.write_text('{"theme":"dark","language":"en","response_language":"fr"}')
    state = await settings.get_studio_setup()
    assert state["completed"] is False and state["configured"] is False
    assert "private_marker" not in state
    providers = {provider["binding"]: provider for provider in state["providers"]}
    assert set(providers) >= {"deepseek", "dashscope", "moonshot", "zhipu", "siliconflow"}
    assert providers["lm_studio"]["base_url"] == "http://127.0.0.1:1234/v1"
    assert providers["lm_studio"]["local"] is True
    assert providers["custom"]["base_url"] == ""
    assert providers["custom"]["api_format"] == "openai_chat"

    await settings.complete_studio_setup(settings.StudioSetupUpdate())
    payload = json.loads(setup_settings.read_text())
    assert payload["studio_setup_completed"] is True
    assert payload["response_language"] == "fr"
    assert payload["theme"] == "dark"

    await settings.complete_studio_setup(settings.StudioSetupUpdate(language="zh", intent="exam"))
    payload = json.loads(setup_settings.read_text())
    assert payload["language"] == payload["response_language"] == "zh"
    assert payload["studio_setup_intent"] == "exam"
    if os.name == "posix":
        assert stat.S_IMODE(setup_settings.stat().st_mode) & 0o077 == 0


@pytest.mark.asyncio
async def test_non_admin_setup_cannot_check_credentials_or_save(monkeypatch):
    monkeypatch.setattr(settings, "get_current_user", lambda: SimpleNamespace(is_admin=False))
    for result in (
        settings.get_studio_setup(),
        settings.get_studio_local_models(),
        settings.complete_studio_setup(settings.StudioSetupUpdate(language="zh")),
        settings.test_studio_model(settings.StudioSetupProbe(binding="deepseek", model="example")),
    ):
        with pytest.raises(HTTPException) as error:
            await result
        assert error.value.status_code == 403


@pytest.mark.asyncio
async def test_local_discovery_only_uses_registry_loopback_endpoints(monkeypatch):
    probe = AsyncMock(return_value={"status": "connected", "models": [{"id": "example-local"}]})
    monkeypatch.setattr(studio_setup, "probe_provider", probe)
    assert await studio_setup.detect_local_models() == {
        "ollama": ["example-local"],
        "lm_studio": ["example-local"],
    }
    assert {call.args for call in probe.await_args_list} == {
        ("ollama", "http://127.0.0.1:11434/v1"),
        ("lm_studio", "http://127.0.0.1:1234/v1"),
    }
    assert all(call.kwargs == {"trust_env": False} for call in probe.await_args_list)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [200, 307, 429])
async def test_connection_check_sends_one_credential_scoped_short_request(
    monkeypatch, setup_settings, status
):
    requests = []

    async def respond(request):
        requests.append(request)
        if status == 200:
            return httpx.Response(
                200,
                json={
                    "id": "fixture",
                    "object": "chat.completion",
                    "created": 1,
                    "model": "fixture-model",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "OK"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4},
                },
            )
        return httpx.Response(
            status,
            json={"error": {"message": "Synthetic provider error"}},
            headers={"location": "https://redirect.invalid/"},
        )

    real_client = httpx.AsyncClient

    def isolated_client(**kwargs):
        assert kwargs["follow_redirects"] is False
        assert kwargs["trust_env"] is False
        return real_client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(openai_compat_provider, "AsyncClient", isolated_client)
    response = await settings.test_studio_model(
        settings.StudioSetupProbe(
            binding="lm_studio",
            model="fixture-model",
            api_key="credential-fixture",  # pragma: allowlist secret
        )
    )
    assert (response["status"] == "connected") is (status == 200)
    assert not setup_settings.exists()
    assert len(requests) == 1
    assert str(requests[0].url) == "http://127.0.0.1:1234/v1/chat/completions"
    assert requests[0].headers["authorization"] == "Bearer credential-fixture"
    body = json.loads(requests[0].content)
    assert body["messages"][-1]["content"] == "Reply with OK."
    assert body["max_tokens"] == 256


@pytest.mark.asyncio
async def test_unknown_or_incomplete_provider_cannot_send_a_probe(monkeypatch):
    completion = AsyncMock()
    monkeypatch.setattr(studio_setup, "complete_with_config", completion)
    assert await studio_setup.check_model_connection("unknown", "example", "key") == "unsupported"
    assert await studio_setup.check_model_connection("custom", "example", "key") == "invalid_url"
    assert await studio_setup.check_model_connection("deepseek", "example", "") == "auth_error"
    completion.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (LLMAuthenticationError("bad credential"), "auth_error"),
        (LLMModelNotFoundError("missing model"), "model_not_found"),
        (LLMRateLimitError("too many requests"), "rate_limited"),
        (LLMTimeoutError("request timed out"), "timeout"),
        (LLMProviderTransportError("connection failed"), "network_error"),
        (LLMAPIError("unsupported parameter: max_tokens", status_code=400), "unsupported"),
        (RuntimeError("provider returned an unusual failure"), "failed"),
    ],
)
async def test_connection_check_classifies_mocked_provider_failures(monkeypatch, error, expected):
    monkeypatch.setattr(studio_setup, "complete_with_config", AsyncMock(side_effect=error))
    assert await studio_setup.check_model_connection("deepseek", "example-model", "key") == expected


@pytest.mark.asyncio
async def test_connection_check_classifies_an_empty_completion(monkeypatch):
    monkeypatch.setattr(studio_setup, "complete_with_config", AsyncMock(return_value="  \n"))
    assert await studio_setup.check_model_connection("deepseek", "example-model", "key") == "empty"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "payload", "expected"),
    [
        (401, {"error": {"message": "Invalid API key"}}, "auth_error"),
        (
            404,
            {"error": {"message": "The model fixture-model does not exist"}},
            "model_not_found",
        ),
        (
            403,
            {"error": {"message": "You do not have access to model fixture-model"}},
            "model_not_found",
        ),
        (429, {"error": {"message": "rate limit reached"}}, "rate_limited"),
        (400, {"error": {"message": "unsupported parameter: max_tokens"}}, "unsupported"),
        (404, {"detail": "Not Found"}, "invalid_url"),
        (307, {"detail": "Temporary redirect"}, "invalid_url"),
    ],
)
async def test_connection_check_classifies_loopback_http_failures(
    monkeypatch, status, payload, expected
):
    async def respond(request):
        return httpx.Response(status, json=payload, request=request)

    real_client = httpx.AsyncClient

    def isolated_client(**kwargs):
        return real_client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(openai_compat_provider, "AsyncClient", isolated_client)
    assert (
        await studio_setup.check_model_connection(
            "lm_studio",
            "fixture-model",
            "credential-fixture",  # pragma: allowlist secret
        )
        == expected
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("transport_error", "expected"),
    [
        (httpx.ConnectError, "network_error"),
        (httpx.ReadTimeout, "timeout"),
    ],
)
async def test_connection_check_classifies_loopback_transport_failures(
    monkeypatch, transport_error, expected
):
    async def respond(request):
        raise transport_error("synthetic transport failure", request=request)

    real_client = httpx.AsyncClient

    def isolated_client(**kwargs):
        return real_client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(openai_compat_provider, "AsyncClient", isolated_client)
    assert (
        await studio_setup.check_model_connection(
            "lm_studio",
            "fixture-model",
            "credential-fixture",  # pragma: allowlist secret
        )
        == expected
    )


@pytest.mark.asyncio
async def test_connection_check_treats_empty_choices_as_an_empty_upstream(monkeypatch):
    async def respond(request):
        return httpx.Response(
            200,
            json={
                "id": "fixture",
                "object": "chat.completion",
                "created": 1,
                "model": "fixture-model",
                "choices": [],
            },
            request=request,
        )

    real_client = httpx.AsyncClient

    def isolated_client(**kwargs):
        return real_client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(openai_compat_provider, "AsyncClient", isolated_client)
    assert (
        await studio_setup.check_model_connection(
            "lm_studio",
            "fixture-model",
            "credential-fixture",  # pragma: allowlist secret
        )
        == "empty"
    )


@pytest.mark.asyncio
async def test_connection_failure_status_never_echoes_credentials_or_provider_text(monkeypatch):
    secret = "credential-fixture"  # pragma: allowlist secret
    monkeypatch.setattr(
        studio_setup,
        "complete_with_config",
        AsyncMock(
            side_effect=LLMAPIError(
                f"upstream echoed Authorization: Bearer {secret}", status_code=401
            )
        ),
    )

    result = await studio_setup.check_model_connection("deepseek", "example-model", secret)

    assert result == "auth_error"
    assert secret not in result
    assert "Authorization" not in result


@pytest.mark.asyncio
async def test_custom_openai_endpoint_probe_uses_the_submitted_url_without_writing_it(
    monkeypatch, setup_settings
):
    requests = []

    async def respond(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "id": "fixture",
                "object": "chat.completion",
                "created": 1,
                "model": "deepseek-v4.1-flash",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "OK"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4},
            },
        )

    real_client = httpx.AsyncClient

    def isolated_client(**kwargs):
        assert kwargs["follow_redirects"] is False
        return real_client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(openai_compat_provider, "AsyncClient", isolated_client)
    response = await settings.test_studio_model(
        settings.StudioSetupProbe(
            binding="custom",
            model="deepseek-v4.1-flash",
            api_key="credential-fixture",  # pragma: allowlist secret
            base_url="https://opencode.ai/zen/go/v1/",
        )
    )

    assert response == {"status": "connected"}
    assert len(requests) == 1
    assert str(requests[0].url) == "https://opencode.ai/zen/go/v1/chat/completions"
    assert requests[0].headers["authorization"] == "Bearer credential-fixture"
    from deeptutor.services.llm.opencode_go import stable_opencode_session_id

    assert requests[0].headers["x-opencode-session"] == stable_opencode_session_id(
        "studio-setup-test"
    )
    body = json.loads(requests[0].content)
    assert body["model"] == "deepseek-v4.1-flash"
    assert not setup_settings.exists()


@pytest.mark.asyncio
async def test_custom_probe_rejects_credential_bearing_and_non_http_urls(monkeypatch):
    completion = AsyncMock()
    monkeypatch.setattr(studio_setup, "complete_with_config", completion)
    for url in (
        "",
        "file:///tmp/model",
        "https://user:secret@opencode.ai/zen/go/v1",  # pragma: allowlist secret
        "https://:secret@opencode.ai/zen/go/v1",
        "https://opencode.ai:bad/zen/go/v1",
    ):
        assert (
            await studio_setup.check_model_connection("custom", "example", "key", url)
            == "invalid_url"
        )
    completion.assert_not_awaited()


def test_custom_endpoint_profile_save_and_reload_preserves_user_values(tmp_path):
    from deeptutor.services.config.model_catalog import ModelCatalogService
    from deeptutor.services.settings.provider_edit import merge_provider_edit

    service = ModelCatalogService(path=tmp_path / "model_catalog.json")
    profile = {
        "id": "custom-opencode",
        "name": "OpenCode Go",
        "binding": "custom",
        "base_url": "https://opencode.ai/zen/go/v1",
        "api_key": "credential-fixture",  # pragma: allowlist secret
        "api_format": "openai_chat",
        "wire_api": "chat_completions",
        "models": [
            {
                "id": "opencode-model",
                "name": "DeepSeek v4.1 Flash",
                "model": "deepseek-v4.1-flash",
            }
        ],
    }

    proposed = merge_provider_edit(
        service.load(),
        "llm",
        profile,
        active_model_id="opencode-model",
        activate=True,
    )
    service.apply(proposed)

    loaded = service.load()
    saved = next(
        item for item in loaded["services"]["llm"]["profiles"] if item["id"] == "custom-opencode"
    )
    assert saved["binding"] == "custom"
    assert saved["base_url"] == "https://opencode.ai/zen/go/v1"
    assert saved["api_key"] == "credential-fixture"  # pragma: allowlist secret
    assert saved["api_format"] == "openai_chat"
    assert saved["wire_api"] == "chat_completions"
    assert saved["models"][0]["model"] == "deepseek-v4.1-flash"
    assert loaded["services"]["llm"]["active_profile_id"] == "custom-opencode"
    assert loaded["services"]["llm"]["active_model_id"] == "opencode-model"


@pytest.mark.asyncio
async def test_monthly_model_rates_use_local_ui_storage_and_daily_rollups(setup_settings):
    await settings.update_ui_settings(
        settings.UISettingsUpdate(
            model_usage_rates=settings.ModelUsageRates(currency="USD", input_rate=1, output_rate=4)
        )
    )
    assert settings.load_ui_settings()["model_usage_rates"] == {
        "currency": "USD",
        "input_rate": 1,
        "output_rate": 4,
    }
    report = aggregate_usage(
        [
            {
                "created_at": datetime(2026, 11, 16, 3, tzinfo=timezone.utc).timestamp(),
                "summaries": [{"total_tokens": 250, "prompt_tokens": 200, "completion_tokens": 50}],
            }
        ],
        year=2026,
        timezone="America/New_York",
    )
    day = next(row for row in report.days if row.date == "2026-11-15")
    assert (day.prompt_tokens, day.completion_tokens, day.total_tokens) == (200, 50, 250)
