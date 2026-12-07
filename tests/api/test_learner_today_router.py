"""The today endpoint is one read for one account."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from deeptutor.api.routers import learner_today  # noqa: E402
from deeptutor.api.routers.auth import require_learning_surface  # noqa: E402


@pytest.fixture()
def client(monkeypatch):
    captured: list[str | None] = []

    def fake_today(tz: str | None = None) -> dict:
        captured.append(tz)
        return {"today": "2026-11-08", "timezone": tz or "UTC", "courses": [], "totals": {}}

    monkeypatch.setattr(learner_today, "build_today", fake_today)
    app = FastAPI()
    app.include_router(learner_today.router, prefix="/api/learner")
    app.dependency_overrides[require_learning_surface] = lambda: {"username": "stu"}
    return TestClient(app), captured


def test_today_answers_with_the_students_zone(client):
    api, captured = client
    response = api.get("/api/learner/today", params={"tz": "Asia/Shanghai"})
    assert response.status_code == 200
    assert response.json()["timezone"] == "Asia/Shanghai"
    assert captured == ["Asia/Shanghai"]


def test_today_without_a_zone_leaves_it_to_the_server(client):
    api, captured = client
    assert api.get("/api/learner/today").json()["today"] == "2026-11-08"
    assert captured == [None]


def test_a_long_zone_name_is_rejected(client):
    api, _captured = client
    assert api.get("/api/learner/today", params={"tz": "x" * 65}).status_code == 422
