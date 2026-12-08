from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers.auth import require_learning_surface
from deeptutor.api.routers.learner_doubts import router
from deeptutor.services import learner_doubts
from deeptutor.services.course_materials.service import CourseMaterialService
from deeptutor.services.courses import CourseService


@pytest.fixture
def app(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    other_workspace = tmp_path / "other-workspace"
    courses = CourseService(workspace / "courses")
    first = courses.create(name="Probability")
    second = courses.create(name="Logic")
    foreign = CourseService(other_workspace / "courses").create(name="Other workspace")
    materials = CourseMaterialService(workspace / "course-materials")
    scope = SimpleNamespace(path=workspace)
    monkeypatch.setattr(
        learner_doubts,
        "get_path_service",
        lambda: SimpleNamespace(get_workspace_dir=lambda: scope.path),
    )
    monkeypatch.setattr(learner_doubts, "get_course_material_service", lambda: materials)
    app = FastAPI()
    app.include_router(router, prefix="/api/learner")
    app.dependency_overrides[require_learning_surface] = lambda: None
    with TestClient(app) as client:
        yield client, workspace, other_workspace, first, second, foreign, scope, materials


def test_doubt_stays_owned_by_one_workspace_and_course(app):
    client, workspace, other, course, similar, foreign, scope, _ = app
    endpoint = "/api/learner/doubts"
    assert client.get(endpoint).json() == {"items": []}
    assert not (workspace / learner_doubts.DOUBTS_PATH).exists()
    for course_id in (foreign.id, " " + course.id):
        assert (
            client.post(endpoint, json={"course_id": course_id, "text": "Why?"}).status_code == 404
        )
    assert client.post(endpoint, json={"course_id": course.id, "text": "  "}).status_code == 422

    response = client.post(
        endpoint, json={"course_id": course.id, "text": "  Why multiply here?  "}
    )
    assert response.status_code == 201
    record = response.json()
    detail = f"{endpoint}/{record['id']}"
    assert record["text"] == "Why multiply here?"
    assert record["revision"] == 1
    assert record["resolved"] is False
    assert record["matches"] == []
    assert record["related_questions"] == []
    assert client.get(detail, params={"course_id": similar.id}).status_code == 404
    assert (
        client.patch(
            detail,
            params={"course_id": similar.id},
            json={"resolved": True, "expected_revision": 1},
        ).status_code
        == 404
    )
    assert client.get(detail, params={"course_id": course.id}).json()["resolved"] is False
    assert client.get(endpoint, params={"course_id": similar.id}).json() == {"items": []}
    assert learner_doubts.course_has_doubts(course.id, workspace_dir=workspace)
    assert not learner_doubts.course_has_doubts(course.id, workspace_dir=other)

    scope.path = other
    assert client.get(detail).status_code == 404
    assert client.patch(detail, json={"resolved": True, "expected_revision": 1}).status_code == 404
    assert client.get(endpoint).json() == {"items": []}


def test_resolve_reopen_and_stale_writes(app):
    client, *_rest = app
    course = app[3]
    endpoint = "/api/learner/doubts"
    row = client.post(
        endpoint, json={"course_id": course.id, "text": "What does independent mean?"}
    ).json()
    url = f"{endpoint}/{row['id']}"
    assert client.patch(url, json={"resolved": "yes", "expected_revision": 1}).status_code == 422
    complete = {"resolved": True, "expected_revision": 1}
    resolved = client.patch(url, json=complete).json()
    assert resolved["revision"] == 2 and resolved["resolved"] is True
    assert client.patch(url, json=complete).json() == resolved
    assert client.get(endpoint, params={"status": "open"}).json() == {"items": []}
    assert client.get(endpoint, params={"status": "resolved"}).json() == {"items": [resolved]}
    assert client.patch(url, json={"resolved": False, "expected_revision": 1}).status_code == 409
    reopened = client.patch(url, json={"resolved": False, "expected_revision": 2}).json()
    assert reopened["revision"] == 3 and reopened["resolved"] is False


def test_related_points_are_local_and_disappear_when_original_changes(app):
    client, _, _, course, similar, _, _, materials = app
    data = (
        b"# Conditional probability\n\n"
        b"Conditional probability describes the probability of one event given another. "
        b"Use the event in the condition as the denominator, then divide the joint probability by it.\n"
    )
    material = materials.import_material(
        course.id, filename="probability.md", data=data, background=False
    )
    materials.import_material(similar.id, filename="other.md", data=data, background=False)
    endpoint = "/api/learner/doubts"
    row = client.post(
        endpoint,
        json={
            "course_id": course.id,
            "text": "Why is the denominator in conditional probability the condition?",
        },
    ).json()
    assert row["matches"]
    assert all(
        match["material_id"] == material.id and match["version"] == material.version
        for match in row["matches"]
    )
    assert row["matches"][0]["matched_by"] == "title"
    assert "quote" not in row["matches"][0]
    source = materials._original_path(course.id, material.id, material.filename)
    Path(source).write_bytes(data + b"Edited without importing the new version.")
    assert client.get(f"{endpoint}/{row['id']}").json()["matches"] == []


def test_older_questions_match_keywords_in_the_same_space_even_after_resolution(app):
    client, _, _, course, similar, _, _, _ = app
    endpoint = "/api/learner/doubts"
    topic = "条件概率为什么取交集？"

    def add(course_id, text):
        return client.post(endpoint, json={"course_id": course_id, "text": text}).json()

    first = add(course.id, topic)
    assert (
        client.patch(
            f"{endpoint}/{first['id']}", json={"resolved": True, "expected_revision": 1}
        ).status_code
        == 200
    )
    add(similar.id, topic)
    add(course.id, "为什么这篇文章要写两段？")
    current = add(course.id, "条件概率里的交集怎么计算？")
    assert current["related_questions"] == [{"id": first["id"], "text": first["text"]}]
    add(course.id, "条件概率里的交集怎么计算？")
    listing = client.get(endpoint, params={"status": "open"}).json()["items"]
    listed_current = next(row for row in listing if row["id"] == current["id"])
    assert listed_current["related_questions"] == current["related_questions"]
