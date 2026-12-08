"""Local in-process HTTP contracts; no listening service or model calls."""

from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import study_backup
from deeptutor.services.auth import TokenPayload
from deeptutor.services.manual_study.models import AttemptRequest
from deeptutor.services.manual_study.store import get_manual_study_store
from deeptutor.services.study_backup.service import get_study_backup_service
from deeptutor.services.workspace import ContentWorkspaceService
from deeptutor.services.workspace.context import workspace_context
from tests.multi_user import conftest as multi_user_fixtures

as_user = multi_user_fixtures.as_user
make_user = multi_user_fixtures.make_user
mu_isolated_root = multi_user_fixtures.mu_isolated_root


@pytest.fixture
def api(as_user, monkeypatch):
    with as_user("http-study-backup-owner", role="admin"):
        row = ContentWorkspaceService().create_workspace("Local HTTP source")
        with workspace_context(row["workspace_id"]):
            get_manual_study_store().submit(
                AttemptRequest(
                    request_id=uuid4(), question="Question?", answer="My answer", rating="good"
                )
            )
            service = get_study_backup_service()
            monkeypatch.setattr(study_backup, "get_study_backup_service", lambda: service)
            app = FastAPI()

            async def local_auth():
                return None

            app.dependency_overrides[study_backup.require_auth] = local_auth
            app.include_router(study_backup.router, prefix="/api/study-backup")
            with TestClient(app, client=("127.0.0.1", 50000)) as client:
                yield client, service, app


def test_http_export_preview_confirm_restore_and_replay(api):
    client, _, _ = api
    exported = client.post("/api/study-backup/export")
    assert exported.status_code == 200
    assert exported.headers["content-type"] == "application/zip"
    assert (
        exported.headers["content-disposition"]
        == 'attachment; filename="deeptutor-study-backup.zip"'
    )
    preview = client.post(
        "/api/study-backup/preview",
        files={"file": ("study.zip", exported.content, "application/zip")},
    )
    assert preview.status_code == 200, preview.text
    public = preview.json()
    assert public["counts"]["attempts"] == 1
    assert public["coverage"]["source_originals"] == "reference_only"
    assert public["coverage"]["browser_drafts"] == "separate_export"
    assert set(public["source"]) == {"workspace_id", "display_name", "exported_at"}
    assert "scope" not in public
    payload = {
        "preview_token": public["preview_token"],
        "workspace_name": "Restored over local HTTP",
        "confirmed": True,
    }
    restored = client.post("/api/study-backup/restore", json=payload)
    assert restored.status_code == 200, restored.text
    assert restored.json()["workspace_id"] != public["source"]["workspace_id"]
    assert restored.json()["source_unchanged"] and not restored.json()["replayed"]
    replay = client.post("/api/study-backup/restore", json=payload)
    assert replay.status_code == 200 and replay.json()["replayed"]
    assert replay.json()["workspace_id"] == restored.json()["workspace_id"]


def test_remote_peer_cannot_spoof_loopback_with_headers(api):
    _, _, app = api
    with TestClient(app, client=("203.0.113.9", 5050)) as remote:
        response = remote.post(
            "/api/study-backup/export",
            headers={"X-Forwarded-For": "127.0.0.1", "Host": "localhost"},
        )
        assert response.status_code == 403


def test_hosted_own_export_does_not_expose_package_import_even_behind_proxy(api, monkeypatch):
    _, service, app = api
    monkeypatch.setattr(
        study_backup, "get_current_user", lambda: type("User", (), {"id": service.scope.owner_id})()
    )

    async def authenticated():
        return TokenPayload(username="owner", role="user", user_id=service.scope.owner_id)

    app.dependency_overrides[study_backup.require_auth] = authenticated
    with TestClient(app, client=("203.0.113.9", 5050)) as remote:
        exported = remote.post("/api/study-backup/export")
        assert exported.status_code == 200
        assert exported.headers["cache-control"] == "no-store"
    with TestClient(app, client=("127.0.0.1", 5050)) as proxy:
        assert proxy.post("/api/study-backup/preview", content=b"not multipart").status_code == 403
        assert (
            proxy.post(
                "/api/study-backup/restore", json={"preview_token": "a" * 48, "confirmed": True}
            ).status_code
            == 403
        )

    async def mismatched():
        return TokenPayload(username="wrong", role="user", user_id="another-user")

    app.dependency_overrides[study_backup.require_auth] = mismatched
    with TestClient(app, client=("203.0.113.9", 5050)) as remote:
        assert remote.post("/api/study-backup/export").status_code == 403


def test_http_invalid_package_size_and_confirmation(api, monkeypatch):
    client, _, _ = api
    assert (
        client.post("/api/study-backup/preview", files={"file": ("bad.zip", b"bad")}).status_code
        == 422
    )
    exported = client.post("/api/study-backup/export").content
    preview = client.post(
        "/api/study-backup/preview", files={"file": ("valid.zip", exported)}
    ).json()
    payload = {"preview_token": preview["preview_token"], "confirmed": False}
    assert client.post("/api/study-backup/restore", json=payload).status_code == 422
    payload["confirmed"] = "true"
    assert client.post("/api/study-backup/restore", json=payload).status_code == 422
    monkeypatch.setattr(study_backup, "MAX_PACKAGE_BYTES", 10)
    assert (
        client.post(
            "/api/study-backup/preview", files={"file": ("large.zip", exported)}
        ).status_code
        == 413
    )
