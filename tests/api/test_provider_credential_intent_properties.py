"""The settings form sends separate keep, replace and explicit erase intents."""

from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI
from fastapi.testclient import TestClient
from hypothesis import example, given, settings
from hypothesis import strategies as st
import pytest

from deeptutor.api.routers import settings as settings_routes
from deeptutor.services.config.model_catalog import (
    CATALOG_SECRET_MASK,
    CLEAR_SECRET_VALUE,
    ModelCatalogService,
)
from deeptutor.services.config.settings_draft import SettingsDraftService


@settings(max_examples=24, deadline=None)
@example(actions=["blank", "clear", "mask", "change", "spaces"], draft=True)
@example(actions=["spaces", "change", "clear"], draft=False)
@given(
    actions=st.lists(
        st.sampled_from(["omit", "mask", "blank", "spaces", "change", "clear"]),
        min_size=1,
        max_size=7,
    ),
    draft=st.booleans(),
)
def test_p2_03_provider_form_apply_preserves_blanks_and_honors_explicit_clear(actions, draft):
    with TemporaryDirectory() as temporary, pytest.MonkeyPatch.context() as patch:
        root = Path(temporary)
        store = ModelCatalogService(root / "model-catalog.json")
        drafts = SettingsDraftService(root / "settings-draft.json")
        catalog = store.load()
        live = "sample-credential-initial"
        peer = "sample-credential-independent"
        for identity, value in (("active", live), ("peer", peer)):
            catalog["connections"].append(
                {"id": identity, "name": identity, "provider": "custom", "api_key": value}
            )
        store.save(catalog)
        if draft:
            parked = deepcopy(catalog)
            parked["connections"][1]["name"] = "Pending name"
            drafts.save({"catalog": parked})
        patch.setattr(settings_routes, "get_model_catalog_service", lambda: store)
        patch.setattr(settings_routes, "get_settings_draft_service", lambda: drafts)
        # The synthetic catalog has no network clients to reset.
        patch.setattr(settings_routes, "_runtime_catalog_write", nullcontext)
        app = FastAPI()
        app.include_router(settings_routes.router, prefix="/api/settings")
        with TestClient(app) as client:
            for sequence, action in enumerate(actions):
                submitted = {
                    "mask": CATALOG_SECRET_MASK,
                    "blank": "",
                    "spaces": " \t ",
                    "change": f"sample-credential-replacement-{sequence}",
                    "clear": CLEAR_SECRET_VALUE,
                }
                fields = {"name": "active"}
                if action != "omit":
                    fields["api_key"] = submitted[action]
                response = client.post(
                    "/api/settings/apply/registry",
                    json={"kind": "provider", "ref": {"connection_id": "active"}, "fields": fields},
                )
                assert response.status_code == 200, response.text
                if action == "clear":
                    live = ""
                elif action == "change":
                    live = submitted[action]
                by_id = {
                    item["id"]: item
                    for item in ModelCatalogService(store.path).load()["connections"]
                }
                assert by_id["active"]["api_key"] == live
                assert by_id["peer"]["api_key"] == peer
                public = {item["id"]: item for item in response.json()["catalog"]["connections"]}
                assert public["active"]["api_key"] == (CATALOG_SECRET_MASK if live else "")
                assert "sample-credential-" not in response.text
                assert "sample-credential-" not in store.path.read_text(encoding="utf-8")
                if draft:
                    assert drafts.load()["catalog"]["connections"][1]["name"] == "Pending name"
