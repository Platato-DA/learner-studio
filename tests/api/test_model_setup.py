from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from fastapi import HTTPException
import httpx
import pytest

from deeptutor.api.routers import settings
from deeptutor.services.config.model_catalog import ModelCatalogService
from deeptutor.services.llm.provider_core import openai_compat_provider
from deeptutor.services.settings import model_setup
from deeptutor.services.settings.model_setup import (
    ModelSetupError,
    connect_model,
    model_setup_state,
    resolve_saved_probe,
)


def _fake_credential(tag: str) -> str:
    return f"test-{tag}-{uuid4().hex[:8]}"


ACCOUNT_A = _fake_credential("account-a")
ACCOUNT_B = _fake_credential("account-b")
LEGACY_ACCOUNT = _fake_credential("legacy")
DEEPSEEK_ACCOUNT = _fake_credential("deepseek")
OTHER_ACCOUNT = _fake_credential("other")
DRAFT_ACCOUNT = _fake_credential("draft")


class FakeDraft:
    def __init__(self) -> None:
        self.value: dict = {}

    def load(self) -> dict:
        return self.value

    def save(self, value: dict) -> dict:
        self.value = value
        return value

    def clear(self) -> None:
        self.value = {}


@pytest.fixture
def catalog_service(tmp_path: Path):
    return ModelCatalogService(path=tmp_path / "model_catalog.json")


@pytest.fixture
def setup_env(monkeypatch, catalog_service):
    draft = FakeDraft()
    monkeypatch.setattr(
        settings, "get_current_user", lambda: SimpleNamespace(is_admin=True, id="admin")
    )
    monkeypatch.setattr(settings, "get_model_catalog_service", lambda: catalog_service)
    monkeypatch.setattr(settings, "get_settings_draft_service", lambda: draft)
    monkeypatch.setattr(model_setup, "_is_admin", lambda: True)
    monkeypatch.setattr(model_setup, "get_model_catalog_service", lambda: catalog_service)
    monkeypatch.setattr(model_setup, "admin_catalog", lambda: catalog_service.load())
    return SimpleNamespace(service=catalog_service, draft=draft)


def _custom_payload(**overrides):
    payload = {
        "binding": "custom",
        "model": "mock-model",
        "api_key": ACCOUNT_A,
        "base_url": "http://127.0.0.1:19090/ok/v1",
        "api_format": "openai_chat",
        "tested": True,
    }
    payload.update(overrides)
    return payload


def test_fresh_state_is_not_configured_and_never_contains_keys(setup_env):
    state = model_setup_state()
    assert state["enabled"] is True
    assert state["can_configure"] is True
    assert state["status"] == "not_configured"
    assert state["active"] is None
    assert state["connections"] == []
    providers = {p["binding"]: p for p in state["providers"]}
    assert {"deepseek", "custom", "lm_studio"} <= set(providers)
    assert providers["custom"]["base_url"] == ""


async def _probe(payload, monkeypatch, status="connected"):
    from unittest.mock import AsyncMock

    from deeptutor.services.settings import studio_setup

    check = AsyncMock(return_value=status)
    monkeypatch.setattr(studio_setup, "check_model_connection", check)
    result = await settings.test_studio_model(settings.StudioSetupProbe(**payload))
    assert result == {"status": status}
    check.assert_awaited_once()


def _probe_transport(monkeypatch, *responses):
    requests = []

    def respond(request):
        requests.append(request)
        return responses[len(requests) - 1]

    monkeypatch.setattr(
        openai_compat_provider,
        "AsyncClient",
        lambda **kwargs: httpx.AsyncClient(transport=httpx.MockTransport(respond), **kwargs),
    )
    return requests


def _completion(content="OK", *, role="assistant", finish="stop", **fields):
    message = {"role": role, "content": content, **fields}
    return {"choices": [{"message": message, "finish_reason": finish}]}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mime", "body", "expected"),
    [
        ("text/plain", "Not JSON", "failed"),
        ("text/html", "<html>Gateway unavailable</html>", "failed"),
        ("text/plain", json.dumps(_completion()), "failed"),
        ("application/json", "{", "failed"),
        ("application/json", '"Not JSON"', "failed"),
        ("application/json", '{"error":{"message":"Unavailable"}}', "failed"),
        ("application/json", '{"choices":[]}', "empty"),
        ("application/json", json.dumps(_completion(role="user")), "failed"),
        ("application/json", json.dumps(_completion(finish="error")), "failed"),
        (
            "application/json",
            json.dumps({"choices": [{**_completion()["choices"][0], "error": {"code": 503}}]}),
            "failed",
        ),
        ("application/json", json.dumps(_completion(" ")), "empty"),
        ("application/json", json.dumps(_completion("\u200b")), "empty"),
        ("application/json", json.dumps(_completion("<think>private</think>")), "empty"),
        (
            "application/json",
            json.dumps(_completion("private", reasoning_content="private")),
            "empty",
        ),
        (
            "application/json",
            json.dumps({**_completion(), "error": {"message": "Unavailable"}}),
            "failed",
        ),
    ],
)
async def test_http_200_without_an_assistant_completion_cannot_verify_a_save(
    setup_env, monkeypatch, mime, body, expected
):
    requests = _probe_transport(
        monkeypatch, httpx.Response(200, content=body, headers={"Content-Type": mime})
    )
    payload = _custom_payload(require_verified=True)
    result = await settings.test_studio_model(settings.StudioSetupProbe(**payload))
    assert result == {"status": expected}
    with pytest.raises(HTTPException) as rejected:
        await settings.connect_studio_model(settings.StudioSetupConnect(**payload))
    assert rejected.value.status_code == 400 and rejected.value.detail == "test_required"
    assert not ModelCatalogService(path=setup_env.service.path).load()["connections"]
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_retesting_a_verified_model_with_an_error_page_persists_failure(
    setup_env, monkeypatch
):
    requests = _probe_transport(
        monkeypatch,
        httpx.Response(
            200, json=_completion(), headers={"Content-Type": "application/json; charset=utf-8"}
        ),
        httpx.Response(200, text="Not JSON"),
    )
    payload = _custom_payload(require_verified=True)
    assert await settings.test_studio_model(settings.StudioSetupProbe(**payload)) == {
        "status": "connected"
    }
    saved = await settings.connect_studio_model(settings.StudioSetupConnect(**payload))
    assert saved["verification"] == "verified"
    probe = _custom_payload(api_key="", connection_id=saved["connection_id"], record_status=True)
    assert await settings.test_studio_model(settings.StudioSetupProbe(**probe)) == {
        "status": "failed"
    }
    reopened = ModelCatalogService(path=setup_env.service.path)
    monkeypatch.setattr(model_setup, "get_model_catalog_service", lambda: reopened)
    state = model_setup_state()
    assert state["status"] == "connection_failed" and state["active"]["verification"] == "failed"
    assert len(requests) == 2


@pytest.mark.asyncio
async def test_connect_creates_one_connection_and_reuses_it_idempotently(setup_env, monkeypatch):
    await _probe(_custom_payload(), monkeypatch)
    first = connect_model(setup_env.service, setup_env.draft, _custom_payload())
    assert first["saved"] is True
    assert first["reused_connection"] is False
    assert first["verification"] == "verified"
    assert "api_key" not in first
    assert ACCOUNT_A not in json.dumps(first)

    catalog = setup_env.service.load()
    assert len(catalog["connections"]) == 1
    assert len(catalog["services"]["llm"]["profiles"]) == 1
    connection = catalog["connections"][0]
    profile = catalog["services"]["llm"]["profiles"][0]
    assert connection["api_key"] == ACCOUNT_A
    assert profile["connection_id"] == connection["id"]
    assert profile["api_key"] == ACCOUNT_A
    assert catalog["services"]["llm"]["active_profile_id"] == profile["id"]
    assert catalog["services"]["llm"]["active_model_id"] == "study-model"
    assert connection["api_format"] == "openai_chat"

    second = connect_model(setup_env.service, setup_env.draft, _custom_payload())
    assert second["reused_connection"] is True
    assert second["reused_profile"] is True
    assert second["connection_id"] == first["connection_id"]
    assert second["profile_id"] == first["profile_id"]
    catalog = setup_env.service.load()
    assert len(catalog["connections"]) == 1
    assert len(catalog["services"]["llm"]["profiles"]) == 1
    assert len(catalog["services"]["llm"]["profiles"][0]["models"]) == 1

    state = model_setup_state()
    assert state["status"] == "verified"
    assert len(state["connections"]) == 1
    view = state["connections"][0]
    assert view["has_key"] is True
    assert "api_key" not in view
    assert ACCOUNT_A not in json.dumps(state)


def test_connect_same_provider_new_key_creates_second_account(setup_env):
    first = connect_model(setup_env.service, setup_env.draft, _custom_payload())
    second = connect_model(
        setup_env.service,
        setup_env.draft,
        _custom_payload(api_key=ACCOUNT_B),
    )
    assert second["connection_id"] != first["connection_id"]
    assert second["profile_id"] != first["profile_id"]
    assert second["reused_connection"] is False
    catalog = setup_env.service.load()
    assert len(catalog["connections"]) == 2
    assert {c["api_key"] for c in catalog["connections"]} == {
        ACCOUNT_A,
        ACCOUNT_B,
    }
    profiles = catalog["services"]["llm"]["profiles"]
    assert len(profiles) == 2
    assert catalog["services"]["llm"]["active_profile_id"] == second["profile_id"]
    # First account remains intact and switchable.
    first_profile = next(p for p in profiles if p["id"] == first["profile_id"])
    assert first_profile["api_key"] == ACCOUNT_A


def test_saved_connection_never_follows_a_changed_domain_or_mismatched_key(setup_env):
    first = connect_model(setup_env.service, setup_env.draft, _custom_payload())
    with pytest.raises(ModelSetupError) as error:
        connect_model(
            setup_env.service,
            setup_env.draft,
            _custom_payload(
                connection_id=first["connection_id"],
                base_url="http://127.0.0.1:19090/evil/v1",
                api_key="",
                tested=False,
            ),
        )
    assert str(error.value) == "connection_mismatch"
    with pytest.raises(ModelSetupError) as error:
        connect_model(
            setup_env.service,
            setup_env.draft,
            _custom_payload(
                connection_id=first["connection_id"],
                api_key=ACCOUNT_B,
                tested=False,
            ),
        )
    assert str(error.value) == "credential_mismatch"

    with pytest.raises(ModelSetupError) as error:
        resolve_saved_probe(
            setup_env.service,
            binding="custom",
            base_url="http://127.0.0.1:19090/evil/v1",
            connection_id=first["connection_id"],
            profile_id=None,
        )
    assert str(error.value) == "connection_mismatch"
    # Domain change to a different account URL does not reuse the old key.
    second = connect_model(
        setup_env.service,
        setup_env.draft,
        _custom_payload(base_url="http://127.0.0.1:19090/ok2/v1", api_key=ACCOUNT_B),
    )
    assert second["connection_id"] != first["connection_id"]
    assert second["reused_connection"] is False


def test_builtin_provider_hides_official_endpoint_and_rejects_swaps(setup_env):
    result = connect_model(
        setup_env.service,
        setup_env.draft,
        {
            "binding": "deepseek",
            "model": "deepseek-chat",
            "api_key": DEEPSEEK_ACCOUNT,
            "base_url": "",
            "tested": True,
        },
    )
    catalog = setup_env.service.load()
    connection = catalog["connections"][0]
    assert result["reused_connection"] is False
    assert connection["base_url"] == "https://api.deepseek.com"
    assert connection["api_format"] == "openai_chat"
    with pytest.raises(ModelSetupError) as error:
        connect_model(
            setup_env.service,
            setup_env.draft,
            {
                "binding": "deepseek",
                "model": "deepseek-chat",
                "api_key": DEEPSEEK_ACCOUNT,
                "base_url": "https://evil.example/v1",
                "tested": False,
            },
        )
    assert str(error.value) == "base_url_mismatch"
    # Same official endpoint with a trailing slash is the same connection.
    reused = connect_model(
        setup_env.service,
        setup_env.draft,
        {
            "binding": "deepseek",
            "model": "deepseek-chat",
            "api_key": DEEPSEEK_ACCOUNT,
            "base_url": "https://api.deepseek.com/",
            "tested": True,
        },
    )
    assert reused["connection_id"] == result["connection_id"]
    assert reused["reused_connection"] is True


def test_local_provider_connects_without_key_and_reuses(setup_env):
    first = connect_model(
        setup_env.service,
        setup_env.draft,
        {"binding": "lm_studio", "model": "local-model", "api_key": "", "local_tools": True},
    )
    state = model_setup_state()
    assert state["status"] == "saved_unverified"
    assert state["active"]["is_local"] is True
    assert state["active"]["credential_configured"] is True
    second = connect_model(
        setup_env.service,
        setup_env.draft,
        {"binding": "lm_studio", "model": "local-model", "api_key": "", "local_tools": True},
    )
    assert second["connection_id"] == first["connection_id"]
    assert len(setup_env.service.load()["connections"]) == 1
    profile = setup_env.service.load()["services"]["llm"]["profiles"][0]
    assert profile["models"][0]["capabilities"]["tools"] is True


def test_non_local_provider_requires_key(setup_env):
    with pytest.raises(ModelSetupError) as error:
        connect_model(
            setup_env.service,
            setup_env.draft,
            {"binding": "deepseek", "model": "deepseek-chat", "api_key": ""},
        )
    assert str(error.value) == "auth_required"


@pytest.mark.asyncio
async def test_legacy_profile_is_reused_in_place_without_migration(setup_env, monkeypatch):
    service = setup_env.service
    catalog = service.load()
    profile = {
        "id": "legacy-llm",
        "name": "Legacy",
        "binding": "custom",
        "base_url": "http://127.0.0.1:19090/ok/v1",
        "api_format": "openai_chat",
        "api_key": LEGACY_ACCOUNT,
        "models": [
            {"id": "old-model", "name": "mock-model", "model": "mock-model"},
        ],
    }
    catalog["services"]["llm"]["profiles"].append(profile)
    catalog["services"]["llm"]["active_profile_id"] = "legacy-llm"
    catalog["services"]["llm"]["active_model_id"] = "old-model"
    service.save(catalog)

    assert model_setup_state()["status"] == "saved_unverified"
    await _probe(_custom_payload(api_key="", profile_id="legacy-llm"), monkeypatch)
    legacy_view = model_setup_state()["connections"][0]
    assert legacy_view["kind"] == "profile"
    assert legacy_view["profile_id"] == "legacy-llm"

    reused = connect_model(
        service,
        setup_env.draft,
        _custom_payload(api_key="", tested=True, connection_id=None, profile_id="legacy-llm"),
    )
    assert reused["reused_profile"] is True
    assert reused["reused_connection"] is False
    assert reused["connection_id"] is None
    assert reused["model_id"] == "old-model"
    catalog = service.load()
    assert catalog["connections"] == []
    assert len(catalog["services"]["llm"]["profiles"]) == 1
    assert catalog["services"]["llm"]["active_model_id"] == "old-model"
    assert model_setup_state()["status"] == "verified"

    # Implicit same-key connect also reuses the legacy profile.
    again = connect_model(
        service,
        setup_env.draft,
        _custom_payload(api_key=LEGACY_ACCOUNT, tested=True),
    )
    assert again["profile_id"] == "legacy-llm"
    assert again["reused_profile"] is True
    assert service.load()["connections"] == []


@pytest.mark.asyncio
async def test_saved_probe_resolves_server_side_key_and_records_failure(setup_env, monkeypatch):
    result = connect_model(setup_env.service, setup_env.draft, _custom_payload(tested=False))
    resolved = resolve_saved_probe(
        setup_env.service,
        binding="custom",
        base_url="",
        connection_id=result["connection_id"],
        profile_id=None,
    )
    assert resolved["api_key"] == ACCOUNT_A
    assert resolved["base_url"] == "http://127.0.0.1:19090/ok/v1"
    assert model_setup_state()["status"] == "saved_unverified"

    probe = _custom_payload(api_key="", connection_id=result["connection_id"], record_status=True)
    await _probe(probe, monkeypatch, "auth_error")
    catalog = setup_env.service.load()
    # Failure only records state; it must not change the default or key.
    assert catalog["services"]["llm"]["active_profile_id"] == result["profile_id"]
    assert catalog["connections"][0]["api_key"] == ACCOUNT_A
    assert model_setup_state()["status"] == "connection_failed"
    assert ACCOUNT_A not in json.dumps(model_setup_state())

    await _probe(probe, monkeypatch)
    assert model_setup_state()["status"] == "verified"


def test_connect_preserves_task_overrides_and_unrelated_draft(setup_env):
    service = setup_env.service
    catalog = service.load()
    catalog["services"]["llm"]["profiles"].append(
        {
            "id": "other-llm",
            "binding": "openai",
            "api_key": OTHER_ACCOUNT,
            "models": [{"id": "other-model", "model": "gpt-other"}],
        }
    )
    catalog["services"]["task"] = {
        "mode": "profiles",
        "active_profile_id": "task-1",
        "active_model_id": "task-model-1",
        "profiles": [
            {"id": "task-1", "binding": "openai", "models": [{"id": "task-model-1", "model": "t"}]}
        ],
        "task_overrides": {
            "session_title": {
                "mode": "profiles",
                "profile_id": "task-1",
                "model_id": "task-model-1",
            },
            "chat_starters": {"mode": "inherit"},
        },
    }
    service.save(catalog)
    draft_catalog = service.load()
    draft_catalog["services"]["llm"]["profiles"].append(
        {"id": "draft-only", "binding": "openai", "api_key": DRAFT_ACCOUNT, "models": []}
    )
    draft_catalog["services"]["embedding"]["profiles"].append(
        {"id": "draft-embed", "binding": "openai", "models": []}
    )
    setup_env.draft.save({"catalog": draft_catalog, "extensions": {"other": True}})

    connect_model(setup_env.service, setup_env.draft, _custom_payload())
    after = service.load()
    assert after["services"]["task"]["mode"] == "profiles"
    assert after["services"]["task"]["active_profile_id"] == "task-1"
    assert after["services"]["task"]["task_overrides"] == {
        "session_title": {"mode": "profiles", "profile_id": "task-1", "model_id": "task-model-1"},
        "chat_starters": {"mode": "inherit"},
    }
    assert any(p["id"] == "other-llm" for p in after["services"]["llm"]["profiles"])
    draft = setup_env.draft.load()
    assert draft["extensions"] == {"other": True}
    draft_llm = draft["catalog"]["services"]["llm"]
    assert any(p["id"] == "draft-only" for p in draft_llm["profiles"])
    assert any(
        p["id"] == "draft-embed" for p in draft["catalog"]["services"]["embedding"]["profiles"]
    )
    assert draft_llm["active_profile_id"] == after["services"]["llm"]["active_profile_id"]


def test_concurrent_connect_creates_only_one_connection(setup_env):
    def run(_):
        return connect_model(setup_env.service, setup_env.draft, _custom_payload(tested=False))

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run, range(4)))
    assert len({r["connection_id"] for r in results}) == 1
    assert len(setup_env.service.load()["connections"]) == 1
    assert len(setup_env.service.load()["services"]["llm"]["profiles"]) == 1


@pytest.mark.asyncio
async def test_test_endpoint_uses_saved_key_and_records_status(setup_env, monkeypatch):
    from deeptutor.services.settings import studio_setup

    result = connect_model(setup_env.service, setup_env.draft, _custom_payload(tested=False))
    calls = []

    async def fake_check(binding, model, api_key, base_url=""):
        calls.append((binding, model, api_key, base_url))
        return "connected"

    monkeypatch.setattr(studio_setup, "check_model_connection", fake_check)
    response = await settings.test_studio_model(
        settings.StudioSetupProbe(
            binding="custom",
            model="mock-model",
            connection_id=result["connection_id"],
            record_status=True,
        )
    )
    assert response == {"status": "connected"}
    assert calls == [("custom", "mock-model", ACCOUNT_A, "http://127.0.0.1:19090/ok/v1")]
    assert model_setup_state()["status"] == "verified"

    # Changed endpoint: rejected before any probe call, status unchanged.
    with pytest.raises(HTTPException) as error:
        await settings.test_studio_model(
            settings.StudioSetupProbe(
                binding="custom",
                model="mock-model",
                base_url="http://127.0.0.1:19090/evil/v1",
                connection_id=result["connection_id"],
                record_status=True,
            )
        )
    assert error.value.status_code == 400
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_non_admin_state_is_permission_limited_and_redacted(setup_env, monkeypatch):
    connect_model(setup_env.service, setup_env.draft, _custom_payload())
    monkeypatch.setattr(model_setup, "_is_admin", lambda: False)
    monkeypatch.setattr(
        model_setup, "get_current_user", lambda: SimpleNamespace(is_admin=False, id="learner")
    )
    monkeypatch.setattr(model_setup, "admin_catalog", lambda: setup_env.service.load())
    monkeypatch.setattr(
        model_setup, "allowed_llm_options", lambda catalog: {"active": None, "options": []}
    )
    state = model_setup_state()
    assert state["can_configure"] is False
    assert state["status"] == "permission_denied"
    assert state["active"] is None
    assert state["connections"] == []
    payload = json.dumps(state)
    assert ACCOUNT_A not in payload
    assert "127.0.0.1:19090" not in payload
    assert "api_key" not in payload

    # Granted active option: safe summary only, no connection id/base_url/key.
    monkeypatch.setattr(
        model_setup,
        "allowed_llm_options",
        lambda catalog: {
            "active": {"profile_id": "llm-profile", "model_id": "study-model"},
            "options": [
                {
                    "profile_id": "llm-profile",
                    "model_id": "study-model",
                    "profile_name": "Custom",
                    "model_name": "mock-model",
                    "model": "mock-model",
                    "provider": "custom",
                    "provider_label": "Custom",
                    "credential_configured": True,
                    "is_local": False,
                    "supports_vision": False,
                    "is_active_default": True,
                }
            ],
        },
    )
    granted = model_setup_state()
    assert granted["can_configure"] is False
    assert granted["connections"] == []
    assert granted["active"]["provider"] == "custom"
    assert "connection_id" not in granted["active"]
    assert "base_url" not in granted["active"]
    assert ACCOUNT_A not in json.dumps(granted)


@pytest.mark.asyncio
async def test_non_admin_connect_is_forbidden_and_flag_off_disables_connect(setup_env, monkeypatch):
    monkeypatch.setattr(
        settings, "get_current_user", lambda: SimpleNamespace(is_admin=False, id="learner")
    )
    with pytest.raises(HTTPException) as error:
        await settings.connect_studio_model(settings.StudioSetupConnect(**_custom_payload()))
    assert error.value.status_code == 403

    monkeypatch.setattr(
        settings, "get_current_user", lambda: SimpleNamespace(is_admin=True, id="admin")
    )
    monkeypatch.setenv("LEARNER_STUDIO_MODEL_SETUP_V1", "0")
    assert model_setup.model_setup_v1_enabled() is False
    with pytest.raises(HTTPException) as error:
        await settings.connect_studio_model(settings.StudioSetupConnect(**_custom_payload()))
    assert error.value.status_code == 404
    with pytest.raises(ModelSetupError) as error:
        resolve_saved_probe(
            setup_env.service,
            binding="custom",
            base_url="",
            connection_id="conn-x",
            profile_id=None,
        )
    assert str(error.value) == "model_setup_disabled"


@pytest.mark.asyncio
async def test_non_admin_cannot_read_model_setup_credentials_through_test_endpoint(monkeypatch):
    monkeypatch.setattr(
        settings, "get_current_user", lambda: SimpleNamespace(is_admin=False, id="learner")
    )
    with pytest.raises(HTTPException) as error:
        await settings.test_studio_model(
            settings.StudioSetupProbe(
                binding="custom", model="m", connection_id="conn-1", record_status=True
            )
        )
    assert error.value.status_code == 403


@pytest.mark.asyncio
async def test_only_a_matching_server_probe_can_verify_a_save(setup_env, monkeypatch):
    service, draft = setup_env.service, setup_env.draft
    request = _custom_payload(require_verified=True)
    with pytest.raises(ModelSetupError, match="test_required"):
        connect_model(service, draft, request)
    await _probe(request, monkeypatch)
    for change in (
        {"model": "other"},
        {"base_url": "http://localhost:12345/v1"},
        {"api_key": ACCOUNT_B},
        {"api_format": "openai_responses"},
    ):
        with pytest.raises(ModelSetupError):
            connect_model(service, draft, {**request, **change})
    assert not service.load()["connections"]
    saved = connect_model(service, draft, request)
    assert saved["verification"] == "verified"
    assert connect_model(service, draft, request)["connection_id"] == saved["connection_id"]
    assert len(service.load()["connections"]) == 1

    # Editor writes must not import or carry a marker across key versions.
    catalog = service.load()
    catalog["connections"][0]["api_key"] = ACCOUNT_B
    catalog["services"]["llm"]["profiles"][0]["api_key"] = ACCOUNT_B
    service.apply(catalog)
    assert model_setup_state()["status"] == "saved_unverified"
    service.apply(catalog)
    assert model_setup_state()["status"] == "saved_unverified"


@pytest.mark.asyncio
async def test_rotation_while_saved_probe_runs_drops_the_result(setup_env, monkeypatch):
    from deeptutor.services.settings import studio_setup

    service = setup_env.service
    saved = connect_model(service, setup_env.draft, _custom_payload())
    assert saved["verification"] == "unverified"

    async def rotate(*args):
        catalog = service.load()
        catalog["connections"][0]["api_key"] = ACCOUNT_B
        catalog["services"]["llm"]["profiles"][0]["api_key"] = ACCOUNT_B
        service.apply(catalog)
        return "connected"

    monkeypatch.setattr(studio_setup, "check_model_connection", rotate)
    probe = _custom_payload(api_key="", connection_id=saved["connection_id"], record_status=True)
    assert await settings.test_studio_model(settings.StudioSetupProbe(**probe)) == {
        "status": "failed"
    }
    assert model_setup_state()["status"] == "saved_unverified"


@pytest.mark.asyncio
async def test_failed_catalog_publish_rolls_back_draft_and_allows_save_only_retry(
    setup_env, monkeypatch
):
    from copy import deepcopy

    service, draft = setup_env.service, setup_env.draft
    connect_model(service, draft, _custom_payload())
    before = service.load()
    draft.value = {"catalog": deepcopy(before), "extensions": {"keep": True}}
    original = deepcopy(draft.value)
    request = _custom_payload(api_key=ACCOUNT_B, require_verified=True)
    await _probe(request, monkeypatch)
    publish = service.apply

    def fail_after_replace(*args, **kwargs):
        publish(*args, **kwargs)
        raise PermissionError("simulated failure")

    with monkeypatch.context() as m:
        m.setattr(service, "apply", fail_after_replace)
        with pytest.raises(PermissionError):
            connect_model(service, draft, request)
    assert service.load() == before
    assert draft.load() == original
    assert connect_model(service, draft, request)["verification"] == "verified"
    assert len(service.load()["connections"]) == 2
