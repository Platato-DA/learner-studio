"""One call turns an empty workspace into a worked example."""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from deeptutor.api.routers import sample_course as sample_router  # noqa: E402
from deeptutor.api.routers.auth import (  # noqa: E402
    _learning_surface_for_path,
    require_learning_surface,
)
from deeptutor.services.course_materials.service import CourseMaterialService  # noqa: E402
from deeptutor.services.courses import CourseService  # noqa: E402
from deeptutor.services.sample_course import SampleSpaceService  # noqa: E402


@pytest.fixture()
def api(monkeypatch):
    monkeypatch.setattr(
        sample_router,
        "create_sample_course",
        lambda: {
            "course": {"id": "course_x", "name": "示例课程", "description": "sample"},
            "material": {"id": "cm_x", "status": "ready", "page_count": 2},
            "syllabus": [{"id": "u1", "title": "散射", "weight": 60.0}],
        },
    )
    app = FastAPI()
    app.include_router(sample_router.router, prefix="/api/learner")
    app.dependency_overrides[require_learning_surface] = lambda: {"username": "stu"}
    return TestClient(app)


def test_the_sample_course_is_created_with_its_courseware(api):
    response = api.post("/api/learner/sample-course")
    assert response.status_code == 200
    body = response.json()
    assert body["course"]["id"] == "course_x"
    assert body["material"]["status"] == "ready"
    assert body["syllabus"][0]["weight"] == 60.0


def test_the_sample_route_is_post_only(api):
    assert api.get("/api/learner/sample-course").status_code == 405


@pytest.fixture
def sample_api(api, monkeypatch, tmp_path):
    service = SampleSpaceService(
        CourseService(tmp_path / "courses"), CourseMaterialService(tmp_path / "course-materials")
    )
    monkeypatch.setattr(sample_router, "get_sample_space_service", lambda: service)
    monkeypatch.setattr(sample_router, "data_activity", lambda *, exclusive: nullcontext())
    monkeypatch.setattr(sample_router, "assert_no_pending_recovery", lambda **_kwargs: None)
    monkeypatch.setattr(sample_router, "current_workspace_id", lambda: "study")
    monkeypatch.setattr(sample_router, "get_session_store", lambda: None)
    monkeypatch.setattr(
        sample_router,
        "get_task_board_store",
        lambda **kwargs: SimpleNamespace(
            read=lambda: SimpleNamespace(cards=[]),
        ),
    )

    async def no_sessions(_store):
        return []

    monkeypatch.setattr(sample_router, "list_all_sessions_snapshot", no_sessions)
    return api, service


def test_catalog_open_and_clear(sample_api):
    api, service = sample_api
    root = "/api/learner/sample-spaces"
    assert api.get(root).status_code == 200
    samples = api.get(root).json()["samples"]
    assert [row["key"] for row in samples] == ["probability", "contract-law"]
    assert all(row["course_id"] is None for row in samples)
    assert api.post(f"{root}/unknown").status_code == 422
    first = api.post(f"{root}/probability").json()
    assert api.post(f"{root}/probability").json() == first

    course_id = first["course"]["id"]
    assert api.get(root).json()["samples"][0]["course_id"] == course_id
    assert api.post(f"{root}/clear", json={"confirmed": False}).status_code == 400
    assert api.post(f"{root}/clear", json={"confirmed": "true"}).status_code == 422
    assert service.courses.get(course_id).id == course_id
    assert api.post(f"{root}/clear", json={"confirmed": True}).json() == {
        "removed": [course_id],
        "retained": [],
    }
    assert service.courses.list_courses() == []


def test_clear_keeps_sample_sessions_and_cards_in_the_active_workspace(sample_api, monkeypatch):
    api, service = sample_api
    root = "/api/learner/sample-spaces"
    probability = api.post(f"{root}/probability").json()["course"]["id"]
    law = api.post(f"{root}/contract-law").json()["course"]["id"]

    async def saved_session(_store):
        return [{"preferences": {"course_id": probability}}]

    monkeypatch.setattr(sample_router, "list_all_sessions_snapshot", saved_session)
    monkeypatch.setattr(
        sample_router,
        "get_task_board_store",
        lambda **kwargs: SimpleNamespace(
            read=lambda: SimpleNamespace(
                cards=[SimpleNamespace(course_id=law, workspace_id="study")]
            ),
        ),
    )
    assert api.post(f"{root}/clear", json={"confirmed": True}).json() == {
        "removed": [],
        "retained": [probability, law],
    }
    assert len(service.courses.list_courses()) == 2


def test_optional_learner_guard_covers_only_the_known_sample_routes():
    root = "/api/learner/sample-spaces"
    assert _learning_surface_for_path(root, "GET", route_path=root) == "reading"
    assert (
        _learning_surface_for_path(
            f"{root}/probability",
            "POST",
            route_path=f"{root}/{{key}}",
        )
        == "reading"
    )
    assert (
        _learning_surface_for_path(f"{root}/clear", "POST", route_path=f"{root}/clear") == "reading"
    )
    assert _learning_surface_for_path(f"{root}/clear", "GET", route_path=f"{root}/clear") == ""
    assert (
        _learning_surface_for_path(
            "/api/learner/future-admin", "POST", route_path="/api/learner/future-admin"
        )
        == ""
    )
