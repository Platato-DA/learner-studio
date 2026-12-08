"""Applying the catalog keeps a saved legacy guardian draft until explicit discard."""

from contextlib import nullcontext

from fastapi import FastAPI
from fastapi.testclient import TestClient

from deeptutor.api.routers import settings
from deeptutor.services.config.model_catalog import ModelCatalogService
from deeptutor.services.config.settings_draft import SettingsDraftService


def test_apply_preserves_earlier_guardian_extensions_at_rest_and_discard_only_removes_the_draft(
    tmp_path, monkeypatch
):
    store = ModelCatalogService(tmp_path / "model_catalog.json")
    drafts = SettingsDraftService(tmp_path / "settings_draft.json")
    monkeypatch.setattr(settings, "get_model_catalog_service", lambda: store)
    monkeypatch.setattr(settings, "get_settings_draft_service", lambda: drafts)
    monkeypatch.setattr(settings, "_runtime_catalog_write", nullcontext)
    app = FastAPI()
    app.include_router(settings.router, prefix="/api/settings")
    legacy = {
        "video-learning": {"provider": "old-video"},
        "subagent:opencode": {"model": "archived-model"},
        "guardian:materials:old-learner": ["synthetic-book"],
        "guardian:restrictions:old-learner": {"reading": True, "chat": False},
    }
    catalog = store.load()
    catalog["connections"] = [{"id": "practice", "provider": "custom", "name": "Updated provider"}]
    drafts.save({"catalog": catalog, "extensions": {**legacy, "ui": {"theme": "dark"}}})
    with TestClient(app) as client:
        result = client.post("/api/settings/apply")
        assert result.status_code == 200
        assert store.load()["connections"][0]["name"] == "Updated provider"
        remaining = SettingsDraftService(drafts.path).load()
        assert remaining["extensions"] == legacy
        assert remaining["catalog"] is None
        assert client.get("/api/settings/draft").json()["draft"]["extensions"] == legacy
        assert client.delete("/api/settings/draft").json() == {"draft": None}
        assert client.get("/api/settings/draft").json() == {"draft": None}
        assert store.load()["connections"][0]["name"] == "Updated provider"
