"""Owner-bound profiles are never lent to other accounts through grants.

Codex authenticates one person's ChatGPT plan rather than a billable team key,
so granting that profile to other users would run a whole deployment on a single
subscription. Administrators still use their own sign-in: they resolve models
straight from the catalog and never pass through the grant view tested here.
"""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from deeptutor.multi_user import model_access
from deeptutor.multi_user.context import reset_current_user, set_current_user
from deeptutor.multi_user.models import CurrentUser, UserScope

CODEX_PROFILE = "llm-profile-openai-codex-managed"


def make_user(tmp_path):
    return CurrentUser(
        id="u_alice",
        username="alice",
        role="user",
        scope=UserScope(kind="user", user_id="u_alice", root=tmp_path / "u_alice"),
    )


def _catalog(*, owner_bound: bool) -> dict:
    profile: dict = {
        "id": CODEX_PROFILE,
        "name": "OpenAI Codex",
        "binding": "openai",
        "models": [
            {
                "id": "m-sol",
                "name": "GPT-5.6-Sol",
                "model": "gpt-5.6-sol",
                "reasoning_effort": "high",
            }
        ],
    }
    if owner_bound:
        profile["owner_bound"] = True
    return {
        "services": {
            "llm": {
                "active_profile_id": CODEX_PROFILE,
                "active_model_id": "m-sol",
                "profiles": [profile],
            }
        }
    }


def _grant(_user_id=None) -> dict:
    return {"models": {"llm": [{"profile_id": CODEX_PROFILE, "model_ids": ["m-sol"]}]}}


def test_owner_bound_profile_is_withheld_from_granted_users(tmp_path, monkeypatch):
    monkeypatch.setattr(model_access, "admin_catalog", lambda: _catalog(owner_bound=True))
    monkeypatch.setattr(model_access, "load_grant", _grant)
    token = set_current_user(make_user(tmp_path))
    try:
        assert model_access.redacted_model_access()["llm"] == []
        allowed = model_access.allowed_llm_options()
        assert allowed["options"] == []
        assert allowed["active"] is None
        assert model_access.has_capability_access("llm") is False
        with pytest.raises(PermissionError):
            model_access.apply_allowed_llm_selection(
                {"profile_id": CODEX_PROFILE, "model_id": "m-sol"}
            )
    finally:
        reset_current_user(token)


def test_owner_bound_profile_is_not_offered_as_assignable(tmp_path, monkeypatch):
    """Admins must not be shown a grant the server would silently discard."""
    from deeptutor.api.routers import multi_user as multi_user_router

    monkeypatch.setattr(
        multi_user_router,
        "ModelCatalogService",
        lambda path=None: SimpleNamespace(load=lambda: _catalog(owner_bound=True)),
    )
    monkeypatch.setattr(
        multi_user_router,
        "get_admin_path_service",
        lambda: SimpleNamespace(get_settings_file=lambda _name: tmp_path / "catalog.json"),
    )

    assert multi_user_router._admin_catalog_summary() == {"llm": []}


def test_granted_vision_target_is_redacted_and_tracks_the_effective_endpoint(tmp_path, monkeypatch):
    from deeptutor.services.model_selection.runtime import vision_model_options

    catalog = _catalog(owner_bound=False)
    profile = catalog["services"]["llm"]["profiles"][0]
    credential = uuid4().hex
    profile.update(api_key=credential, base_url="http://[::1]:1234/v1")
    profile["models"][0]["capabilities"] = {"vision": True}
    monkeypatch.setattr(model_access, "load_grant", _grant)
    token = set_current_user(make_user(tmp_path))
    try:
        choices, config = vision_model_options(catalog)
        option = choices["options"][0]
        assert option["is_local"] and option["credential_configured"] and option["supports_vision"]
        assert config.model == option["model"] and config.api_key == credential
        assert credential not in str(choices) and "[::1]:1234" not in str(choices)
        profile["base_url"] = "https://127.example.invalid/v1"
        changed, _ = vision_model_options(catalog)
        assert not changed["options"][0]["is_local"]
        assert changed["options"][0]["vision_recipient"] != option["vision_recipient"]
        profile["api_key"] = ""
        disconnected, config = vision_model_options(catalog)
        assert not disconnected["options"][0]["credential_configured"] and config is None
        monkeypatch.setattr(model_access, "load_grant", lambda _: {})
        denied, config = vision_model_options(catalog)
        assert denied["options"] == [] and config is None
    finally:
        reset_current_user(token)


def test_ordinary_shared_profiles_stay_grantable(tmp_path, monkeypatch):
    """The filter has to stay narrow: an API-key profile is still shareable."""
    monkeypatch.setattr(model_access, "admin_catalog", lambda: _catalog(owner_bound=False))
    monkeypatch.setattr(model_access, "load_grant", _grant)
    token = set_current_user(make_user(tmp_path))
    try:
        granted = model_access.redacted_model_access()["llm"]
        assert [item["model_id"] for item in granted] == ["m-sol"]
        option = model_access.allowed_llm_options()["options"][0]
        assert option["provider"] == "openai"
        assert option["reasoning_effort"] == "high"
        assert option["is_active_default"] is True
        assert model_access.allowed_llm_options()["active"] == {
            "profile_id": CODEX_PROFILE,
            "model_id": "m-sol",
        }
        assert model_access.has_capability_access("llm") is True
        assert model_access.apply_allowed_llm_selection(
            {"profile_id": CODEX_PROFILE, "model_id": "m-sol"}
        ) == {"profile_id": CODEX_PROFILE, "model_id": "m-sol"}
    finally:
        reset_current_user(token)


def test_a_codebuddy_profile_is_owner_bound_by_its_binding() -> None:
    """CodeBuddy reads the operator's own IDE-plugin login on this host.

    Codex stamps ``owner_bound`` onto the managed profile it publishes, but a
    CodeBuddy profile is created by hand in the settings editor and has nowhere
    to acquire the flag — so without this the administrator's own subscription
    would be grantable to every account on the deployment.
    """
    assert model_access.is_owner_bound({"binding": "codebuddy"}) is True
    assert model_access.is_owner_bound({"binding": "CodeBuddy"}) is True
    # An ordinary team key stays grantable.
    assert model_access.is_owner_bound({"binding": "openai"}) is False
    # The explicit flag still wins for anything else that sets it.
    assert model_access.is_owner_bound({"binding": "openai", "owner_bound": True}) is True


def test_individual_provider_references_keep_subscription_models_private(tmp_path, monkeypatch):
    catalog = _catalog(owner_bound=False)
    profile = catalog["services"]["llm"]["profiles"][0]
    profile["models"][0]["provider_ref"] = {"connection_id": "private", "binding": "codebuddy"}
    catalog["connections"] = [{"id": "private", "name": "My IDE login", "provider": "codebuddy"}]
    monkeypatch.setattr(model_access, "admin_catalog", lambda: catalog)
    monkeypatch.setattr(model_access, "load_grant", _grant)
    token = set_current_user(make_user(tmp_path))
    try:
        assert model_access.redacted_model_access()["llm"] == []
        catalog["connections"][0]["provider"] = "custom"
        profile["models"][0]["provider_ref"]["binding"] = "custom"
        rows = model_access.redacted_model_access()["llm"]
        assert rows[0]["provider"] == "custom"
        assert rows[0]["profile_name"] == "My IDE login"
        assert rows[0]["model_id"] == "m-sol"
    finally:
        reset_current_user(token)


def test_copilot_binding_blocks_existing_grants_and_assignment(tmp_path, monkeypatch):
    from deeptutor.api.routers import multi_user as router

    catalog = _catalog(owner_bound=False)
    catalog["services"]["llm"]["profiles"][0]["binding"] = "github_copilot"
    assert model_access.is_owner_bound({"binding": "GitHub_Copilot"})
    assert model_access.is_owner_bound({"binding": "github-copilot"})
    monkeypatch.setattr(model_access, "admin_catalog", lambda: catalog)
    monkeypatch.setattr(model_access, "load_grant", _grant)
    monkeypatch.setattr(
        router, "ModelCatalogService", lambda path=None: SimpleNamespace(load=lambda: catalog)
    )
    monkeypatch.setattr(
        router,
        "get_admin_path_service",
        lambda: SimpleNamespace(get_settings_file=lambda _: tmp_path / "catalog.json"),
    )
    token = set_current_user(make_user(tmp_path))
    try:
        assert model_access.redacted_model_access()["llm"] == []
        assert model_access.allowed_llm_options()["options"] == []
        assert not model_access.has_capability_access("llm")
        with pytest.raises(PermissionError):
            model_access.apply_allowed_llm_selection(
                {"profile_id": CODEX_PROFILE, "model_id": "m-sol"}
            )
        assert router._admin_catalog_summary() == {"llm": []}
    finally:
        reset_current_user(token)
