"""The two endpoints the settings panel calls, exercised against a real store."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI
from fastapi.testclient import TestClient

from deeptutor.api.routers import learning_data as learning_data_router
from deeptutor.services import learning_data as learning_data_service
from deeptutor.services import study_methods
from deeptutor.services.course_materials.service import (
    CourseMaterialService,
    reset_course_material_service,
)
from deeptutor.services.courses import CourseService
from deeptutor.services.learner_doubts import DoubtStore
from deeptutor.services.learning_data import DELETABLE_SURFACES, LearningDataService

MATERIALS = Path(__file__).resolve().parents[2] / "evaluation" / "materials"
ALL_SURFACES = list(DELETABLE_SURFACES)
FILE_SURFACES = [
    "courses",
    "course_materials",
    "knowledge_points",
    "practice_attempts",
    "mastery_progress",
    "memory",
    "parse_cache",
    "learner_doubts",
    "study_pages",
]


@pytest.fixture()
def client(tmp_path, monkeypatch, local_admin_token):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    courses = CourseService(root=workspace / "courses")
    materials = CourseMaterialService(root=workspace / "course-materials")
    course = courses.create(name="Linear structures")
    material = materials.import_material(
        course.id,
        filename="stem-a.pdf",
        data=(MATERIALS / "stem-a.pdf").read_bytes(),
        background=False,
    )
    log = workspace / "course-practice" / course.id / "attempts.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text('{"attempt_id": "a1"}\n', encoding="utf-8")

    service = LearningDataService(
        workspace_root=workspace, courses_service=courses, materials_service=materials
    )
    # Point the module singleton at the temp store; the router's own imported
    # functions go through ``get_learning_data_service``, so the real glue runs.
    monkeypatch.setattr(learning_data_service, "_SERVICE", service)
    settings = tmp_path / "settings"
    settings.mkdir()
    account_file = settings / "studio-study-methods.json"
    monkeypatch.setattr(
        learning_data_router,
        "get_account_path_service",
        lambda: SimpleNamespace(get_settings_file=lambda _name: account_file),
    )
    monkeypatch.setattr(study_methods, "_methods_file", lambda: account_file)
    monkeypatch.setattr(learning_data_router, "_history_db", lambda: tmp_path / "empty-chat.db")

    app = FastAPI()
    app.include_router(learning_data_router.router, prefix="/api/learner")
    yield SimpleClient(
        TestClient(app, cookies={"dt_token": local_admin_token}),
        course=course,
        material=material,
        workspace=workspace,
    )
    reset_course_material_service()


class SimpleClient:
    def __init__(self, api, *, course, material, workspace):
        self.api = api
        self.course = course
        self.material = material
        self.workspace = workspace


def test_the_inventory_lists_surfaces_and_what_is_excluded(client):
    response = client.api.get("/api/learner/learning-data")

    assert response.status_code == 200
    body = response.json()
    assert [surface["key"] for surface in body["surfaces"]] == ALL_SURFACES
    assert body["surfaces"][0]["key"] == "courses"
    assert body["surfaces"][1]["count"] == 1
    assert body["surfaces"][2]["count"] > 0
    assert body["surfaces"][3]["count"] == 1
    new_file_surfaces = {row["key"]: row for row in body["surfaces"][7 : len(FILE_SURFACES)]}
    assert set(new_file_surfaces) == {"learner_doubts", "study_pages"}
    for row in new_file_surfaces.values():
        assert row["count"] == row["bytes"] == 0
        assert row["present"] is False
        assert row["label"] and row["note"]
    # The records this deployment has no store for report zero, and say so
    # rather than disappearing from the list the student is asked to confirm.
    records = {surface["key"]: surface for surface in body["surfaces"][len(FILE_SURFACES) :]}
    assert set(records) == {"conversations", "practice_review", "learner_profile", "study_methods"}
    for surface in records.values():
        assert surface["count"] == 0
        assert surface["present"] is False
        assert surface["note"]
    excluded = {row["key"] for row in body["excluded"]}
    assert {
        "notebook",
        "other_workspaces",
        "task_board_cards",
        "task_board_artifact_versions",
        "task_board_course_work_submissions",
        "study_backups",
    } <= excluded
    assert "memory" not in excluded
    assert "mastery_progress" not in excluded
    assert "task_board" not in excluded
    assert "chat_sessions" not in excluded
    assert body["deletable_scope"] == FILE_SURFACES + [
        "conversations",
        "practice_review",
        "learner_profile",
        "study_methods",
    ]


def test_a_missing_confirmation_is_a_400_and_deletes_nothing(client):
    response = client.api.post(
        "/api/learner/learning-data/delete",
        json={"confirm": "yes", "scope": ALL_SURFACES},
    )

    assert response.status_code == 400
    assert "delete" in response.json()["detail"]
    assert (client.workspace / "course-materials").is_dir()


def test_an_empty_body_is_refused_as_a_confirmation_problem(client):
    response = client.api.post("/api/learner/learning-data/delete", json={})

    assert response.status_code == 400
    assert "delete" in response.json()["detail"]


def test_an_unknown_surface_is_named_in_the_error(client):
    response = client.api.post(
        "/api/learner/learning-data/delete",
        json={"confirm": "delete", "scope": ["chat_sessions"]},
    )

    assert response.status_code == 400
    assert "unknown scope" in response.json()["detail"]
    assert "chat_sessions" in response.json()["detail"]


def test_the_delete_reports_counts_and_the_tombstone(client):
    response = client.api.post(
        "/api/learner/learning-data/delete",
        json={"confirm": "delete", "scope": ALL_SURFACES},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["changed"] is True
    assert body["deleted"]["course_materials"]["count"] == 1
    assert body["deleted"]["practice_attempts"]["count"] == 1
    # Nothing was stored on the record surfaces, so they stay out of the
    # receipt instead of reporting a removal that never happened. Empty file
    # surfaces (mastery/memory/parse_cache) report nothing removed either.
    assert set(body["deleted"]) == {
        "courses",
        "course_materials",
        "knowledge_points",
        "practice_attempts",
    }
    assert Path(body["tombstone"]).is_file()
    assert body["before"]["totals"]["bytes"] > 0

    after = client.api.get("/api/learner/learning-data").json()
    assert after["totals"] == {"bytes": 0, "surfaces_present": 0}

    again = client.api.post(
        "/api/learner/learning-data/delete",
        json={"confirm": "delete", "scope": ALL_SURFACES},
    )
    assert again.status_code == 200
    assert again.json()["changed"] is False


def test_the_routes_do_not_use_a_retired_prefix():
    paths = [route.path for route in learning_data_router.router.routes]
    assert paths and all(path.startswith("/learning-data") for path in paths)
    assert "/learning-data/delete" in paths


def test_phase3_scope_counts_and_deletes_owned_records_only(client, tmp_path, monkeypatch):
    other = tmp_path / "other-workspace"
    other_store = DoubtStore(other)
    other_course = other_store.courses.create(name="Other workspace course")
    other_store.create(course_id=other_course.id, text="Keep this question.")
    store = DoubtStore(client.workspace)
    doubt = store.create(course_id=client.course.id, text="How does the algorithm stop?")
    pages = client.workspace / "study-pages"
    pages.mkdir()
    page = pages / f"sp_{'a' * 32}.json"
    page.write_text(
        json.dumps({"course_id": client.course.id, "topic": doubt.text}), encoding="utf-8"
    )
    study_methods.change_teaching_style("exam")
    study_methods.create_method_card("Compare definitions.", "humanities")

    inventory = client.api.get("/api/learner/learning-data").json()
    scopes = {row["key"]: row for row in inventory["surfaces"]}
    assert [scopes[key]["count"] for key in ("learner_doubts", "study_pages", "study_methods")] == [
        1,
        1,
        2,
    ]
    report = client.api.get(
        "/api/learner/learning-data", params={"course_ids": "different-course"}
    ).json()
    scoped = {row["key"]: row for row in report["surfaces"]}
    assert scoped["learner_doubts"]["count"] == scoped["study_pages"]["count"] == 0
    assert scoped["study_methods"]["count"] == 2
    selected = ["learner_doubts", "study_pages", "study_methods"]
    invalid = client.api.post(
        "/api/learner/learning-data/delete",
        json={
            "confirm": "wrong",
            "scope": selected,
        },
    )
    assert invalid.status_code == 400
    assert store.get(doubt.id) and page.is_file()

    monkeypatch.setattr(learning_data_router, "current_workspace_id", lambda: "named-workspace")
    named = client.api.get("/api/learner/learning-data").json()
    assert "study_methods" not in named["deletable_scope"]
    unsafe = client.api.post(
        "/api/learner/learning-data/delete",
        json={
            "confirm": "delete",
            "scope": selected,
        },
    )
    assert unsafe.status_code == 400 and store.get(doubt.id) and page.is_file()
    assert study_methods.get_study_methods().teaching_style == "exam"

    monkeypatch.setattr(learning_data_router, "current_workspace_id", lambda: "")
    deletion = client.api.post(
        "/api/learner/learning-data/delete",
        json={
            "confirm": "delete",
            "scope": selected,
        },
    )
    assert deletion.status_code == 200
    assert set(deletion.json()["deleted"]) == set(selected)
    assert not store.path.exists() and not pages.exists()
    assert study_methods.get_study_methods() == study_methods.StudyMethods()
    assert other_store.path.is_file()
    assert store.courses.get(client.course.id)
    assert (
        client.api.post(
            "/api/learner/learning-data/delete",
            json={
                "confirm": "delete",
                "scope": selected,
            },
        ).json()["changed"]
        is False
    )
