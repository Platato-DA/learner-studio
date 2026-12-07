from fastapi import FastAPI
from fastapi.testclient import TestClient

from deeptutor.api.routers import auth, settings


def test_local_data_directory_only_opens_after_a_local_post(monkeypatch, tmp_path):
    app = FastAPI()
    app.include_router(settings.router, prefix="/api/settings")
    monkeypatch.setattr(auth, "AUTH_ENABLED", False)
    monkeypatch.setattr(settings, "get_runtime_data_root", lambda: tmp_path)
    opened = []
    monkeypatch.setattr(settings, "_open_data_directory", opened.append)
    path = "/api/settings/local-data-directory"
    with TestClient(app, client=("127.0.0.1", 4123)) as local:
        assert local.get(path).json() == {"path": str(tmp_path)}
        assert opened == []
        assert local.post(path + "/open", json={"path": "ignored"}).json() == {"opened": True}
        assert opened == [str(tmp_path)]

        monkeypatch.setattr(auth, "AUTH_ENABLED", True)
        assert local.get(path).status_code == 403
        assert local.post(path + "/open").status_code == 403

    monkeypatch.setattr(auth, "AUTH_ENABLED", False)
    with TestClient(app, client=("192.0.2.10", 4123)) as other:
        assert other.get(path).status_code == 403
        assert other.post(path + "/open").status_code == 403
    assert opened == [str(tmp_path)]
