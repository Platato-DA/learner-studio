"""Practice router: three routes, one auth dependency, honest status codes.

The service is faked here on purpose. These tests check the wiring and the
translation of a practice refusal into HTTP (unknown item -> 400, unknown point
-> 404); the generation and grading themselves are covered against a real store
in ``tests/services/test_course_practice.py``.
"""

from __future__ import annotations

import importlib

import pytest

pytest.importorskip("fastapi")
FastAPI = pytest.importorskip("fastapi").FastAPI
TestClient = pytest.importorskip("fastapi.testclient").TestClient

from deeptutor.api.routers.auth import require_learning_surface
from deeptutor.services.course_practice import PracticeError

practice_router_module = importlib.import_module("deeptutor.api.routers.course_practice")

CARD_SET = {
    "point_id": "kp_point",
    "material_id": "cm_material",
    "title": "二分的边界",
    "page": 1,
    "page_kind": "page",
    "source": {"filename": "lecture.pdf", "version": "v1", "quote": "令left=0。"},
    "items": [
        {
            "item_id": "pi_cloze",
            "kind": "cloze",
            "prompt": 'Fill in: "令____=0。"',
            "answer": "left",
            "citation": {
                "material_id": "cm_material",
                "version": "v1",
                "page": 1,
                "quote": "令left=0。",
            },
            "grading": "exact",
        }
    ],
}


@pytest.fixture
def api(monkeypatch):
    app = FastAPI()
    app.include_router(practice_router_module.router, prefix="/api")
    app.dependency_overrides[require_learning_surface] = lambda: {"username": "student"}
    with TestClient(app) as client:
        yield client


def test_get_practice_returns_the_built_set(api, monkeypatch) -> None:
    calls = []

    def fake_build(course_id, point_id, *, material_id=None):
        calls.append((course_id, point_id, material_id))
        return dict(CARD_SET)

    monkeypatch.setattr(practice_router_module, "build_practice_set", fake_build)

    response = api.get("/api/courses/course-1/practice/kp_point")

    assert response.status_code == 200
    assert response.json()["items"][0]["item_id"] == "pi_cloze"
    assert calls == [("course-1", "kp_point", None)]


def test_get_practice_passes_the_optional_material_filter(api, monkeypatch) -> None:
    seen = {}

    def fake_build(course_id, point_id, *, material_id=None):
        seen["material_id"] = material_id
        return dict(CARD_SET)

    monkeypatch.setattr(practice_router_module, "build_practice_set", fake_build)

    response = api.get(
        "/api/courses/course-1/practice/kp_point", params={"material_id": "cm_material"}
    )

    assert response.status_code == 200
    assert seen["material_id"] == "cm_material"


def test_unknown_point_is_404(api, monkeypatch) -> None:
    def fake_build(course_id, point_id, *, material_id=None):
        raise PracticeError("unknown_point")

    monkeypatch.setattr(practice_router_module, "build_practice_set", fake_build)

    response = api.get("/api/courses/course-1/practice/kp_missing")

    assert response.status_code == 404
    assert response.json()["detail"] == "unknown_point"


def test_post_attempt_grades_the_submission(api, monkeypatch) -> None:
    submissions = []

    def fake_record(course_id, point_id, payload):
        submissions.append((course_id, point_id, payload))
        return {
            "point_id": point_id,
            "item_id": payload["item_id"],
            "verdict": "correct",
            "matched_answer": "left",
            "expected": "left",
            "attempt_at": "2026-01-01T00:00:00+00:00",
            "mastery_evidence": True,
        }

    monkeypatch.setattr(practice_router_module, "record_attempt", fake_record)

    response = api.post(
        "/api/courses/course-1/practice/kp_point/attempts",
        json={"item_id": "pi_cloze", "answer": "LEFT"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["verdict"] == "correct"
    assert body["mastery_evidence"] is True
    assert submissions == [("course-1", "kp_point", {"item_id": "pi_cloze", "answer": "LEFT"})]


def test_post_attempt_forwards_the_card_version(api, monkeypatch) -> None:
    submissions = []

    def fake_record(course_id, point_id, payload):
        submissions.append(payload)
        return {"point_id": point_id, "item_id": payload["item_id"], "verdict": "correct"}

    monkeypatch.setattr(practice_router_module, "record_attempt", fake_record)

    response = api.post(
        "/api/courses/course-1/practice/kp_point/attempts",
        json={
            "item_id": "pi_cloze",
            "answer": "LEFT",
            "material_id": "cm_material",
            "version": "v1",
            "attempt_id": "attempt-1",
        },
    )

    assert response.status_code == 200
    assert submissions == [
        {
            "item_id": "pi_cloze",
            "answer": "LEFT",
            "material_id": "cm_material",
            "version": "v1",
            "attempt_id": "attempt-1",
        }
    ]


def test_post_attempt_after_a_replacement_is_409(api, monkeypatch) -> None:
    def fake_record(course_id, point_id, payload):
        raise PracticeError("stale_item")

    monkeypatch.setattr(practice_router_module, "record_attempt", fake_record)

    response = api.post(
        "/api/courses/course-1/practice/kp_point/attempts",
        json={
            "item_id": "pi_cloze",
            "answer": "LEFT",
            "material_id": "cm_material",
            "version": "v1",
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "stale_item"


def test_post_reveal_records_the_mode_before_returning(api, monkeypatch) -> None:
    calls = []

    def fake_reveal(course_id, point_id, payload):
        calls.append((course_id, point_id, payload))
        return {
            "point_id": point_id,
            "item_id": payload["item_id"],
            "mode": payload["mode"],
            "answer": "left",
        }

    monkeypatch.setattr(practice_router_module, "reveal_item", fake_reveal)

    response = api.post(
        "/api/courses/course-1/practice/kp_point/reveal",
        json={"item_id": "pi_cloze", "material_id": "cm_material", "version": "v1", "mode": "hint"},
    )

    assert response.status_code == 200
    assert response.json()["answer"] == "left"
    assert calls == [
        (
            "course-1",
            "kp_point",
            {"item_id": "pi_cloze", "material_id": "cm_material", "version": "v1", "mode": "hint"},
        )
    ]


def test_unknown_item_is_400(api, monkeypatch) -> None:
    def fake_record(course_id, point_id, payload):
        raise PracticeError("unknown_item")

    monkeypatch.setattr(practice_router_module, "record_attempt", fake_record)

    response = api.post(
        "/api/courses/course-1/practice/kp_point/attempts",
        json={"item_id": "pi_gone", "answer": "x"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "unknown_item"


def test_a_body_without_an_item_id_is_rejected(api) -> None:
    response = api.post("/api/courses/course-1/practice/kp_point/attempts", json={"answer": "x"})

    assert response.status_code == 422


def test_post_review_resolves_a_needs_review_card(api, monkeypatch) -> None:
    submissions = []

    def fake_review(course_id, point_id, payload):
        submissions.append((course_id, point_id, payload))
        return {
            "point_id": point_id,
            "item_id": payload["item_id"],
            "verdict": payload["verdict"],
            "review": True,
            "review_id": payload.get("review_id"),
            "supersedes": {
                "item_id": payload["item_id"],
                "attempt_at": "2026-01-01T00:00:00+00:00",
            },
            "replayed": False,
        }

    monkeypatch.setattr(practice_router_module, "record_review", fake_review)

    response = api.post(
        "/api/courses/course-1/practice/kp_point/attempts/pi_recall/review",
        json={"verdict": "correct", "review_id": "rev-1"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["verdict"] == "correct"
    assert body["review"] is True
    assert submissions == [
        (
            "course-1",
            "kp_point",
            {"verdict": "correct", "review_id": "rev-1", "item_id": "pi_recall"},
        )
    ]


def test_a_review_of_a_missing_attempt_is_404(api, monkeypatch) -> None:
    def fake_review(course_id, point_id, payload):
        raise PracticeError("unknown_attempt")

    monkeypatch.setattr(practice_router_module, "record_review", fake_review)

    response = api.post(
        "/api/courses/course-1/practice/kp_point/attempts/pi_gone/review",
        json={"verdict": "correct"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "unknown_attempt"


def test_a_review_of_an_already_graded_attempt_is_400(api, monkeypatch) -> None:
    def fake_review(course_id, point_id, payload):
        raise PracticeError("invalid_review")

    monkeypatch.setattr(practice_router_module, "record_review", fake_review)

    response = api.post(
        "/api/courses/course-1/practice/kp_point/attempts/pi_recall/review",
        json={"verdict": "needs_review"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "invalid_review"


def test_get_attempts_wraps_the_list(api, monkeypatch) -> None:
    monkeypatch.setattr(
        practice_router_module,
        "list_attempts",
        lambda course_id, point_id=None: [
            {"point_id": point_id, "item_id": "pi_cloze", "verdict": "correct"}
        ],
    )

    response = api.get("/api/courses/course-1/practice/kp_point/attempts")

    assert response.status_code == 200
    assert response.json()["attempts"][0]["item_id"] == "pi_cloze"
