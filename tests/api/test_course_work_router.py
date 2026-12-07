"""The coursework router: every refusal keeps its reason, conflicts stay 409.

The service is exercised by ``tests/services/test_course_work.py``; here only the
translation onto HTTP is checked, with the service functions replaced so each
failure mode can be produced on purpose.
"""

from __future__ import annotations

import importlib
import logging
import re

import pytest

pytest.importorskip("fastapi")
TestClient = pytest.importorskip("fastapi.testclient").TestClient

from fastapi import FastAPI  # noqa: E402
from pydantic import BaseModel, ValidationError  # noqa: E402

router_module = importlib.import_module("deeptutor.api.routers.course_work")

from deeptutor.api.routers.auth import (  # noqa: E402
    _learning_surface_for_path,
    require_learning_surface,
)
from deeptutor.services.course_work import CourseWorkError  # noqa: E402
from deeptutor.services.courses import CourseNotFoundError  # noqa: E402
from deeptutor.services.llm.exceptions import LLMError  # noqa: E402
from deeptutor.services.task_board import TaskBoardConflict  # noqa: E402

BASE = "/api/course-work/statistics/task-1"


def test_course_work_learning_grants_are_exact():
    template = "/api/learner/course-work/{course_id}/{task_id}"
    path = "/api/learner/course-work/stats/draft"
    assert _learning_surface_for_path(path, "GET", route_path=template) == "chat"
    assert (
        _learning_surface_for_path(path + "/feedback", "POST", route_path=template + "/feedback")
        == "chat"
    )
    assert (
        _learning_surface_for_path(path + "/feedback", "GET", route_path=template + "/feedback")
        == ""
    )
    assert _learning_surface_for_path(path + "/admin", "POST", route_path=template + "/admin") == ""


@pytest.fixture()
def client() -> TestClient:
    app = FastAPI()
    app.include_router(router_module.router, prefix="/api")
    app.dependency_overrides[require_learning_surface] = lambda: {"username": "student"}
    return TestClient(app)


def test_the_router_exposes_the_documented_paths() -> None:
    paths = {route.path for route in router_module.router.routes}

    assert paths == {
        "/course-work/{course_id}/{task_id}",
        "/course-work/{course_id}/{task_id}/draft",
        "/course-work/{course_id}/{task_id}/feedback",
        "/course-work/{course_id}/{task_id}/rebase",
        "/course-work/{course_id}/{task_id}/submit-check",
        "/course-work/{course_id}/{task_id}/submit",
        "/course-work/{course_id}/{task_id}/history",
        "/course-work/{course_id}/{task_id}/export",
    }


def test_read_returns_the_surface(client, monkeypatch) -> None:
    payload = {"task_id": "task-1", "gate": {"reason": "no_change"}}
    monkeypatch.setattr(router_module, "state", lambda course_id, task_id: payload)

    response = client.get(BASE)

    assert response.status_code == 200
    assert response.json() == payload


def test_an_unexpected_service_error_is_sanitized_and_traceable(
    client, monkeypatch, caplog
) -> None:
    def broken(course_id: str, task_id: str) -> dict:
        raise IndexError("versions[0]")

    monkeypatch.setattr(router_module, "state", broken)
    with caplog.at_level(logging.ERROR, logger=router_module.__name__):
        response = client.get(BASE)

    assert response.status_code == 500
    detail = response.json()["detail"]
    assert detail["detail"] == "internal_error"
    assert re.fullmatch(r"[0-9a-f]{32}", detail["trace_id"])
    assert "IndexError" not in response.text
    assert "versions[0]" not in response.text
    assert detail["trace_id"] in caplog.text
    # The traceback and exception type remain available to the operator.
    assert "IndexError" in caplog.text


def test_a_missing_course_is_404(client, monkeypatch) -> None:
    def missing(course_id: str, task_id: str) -> dict:
        raise CourseNotFoundError(course_id)

    monkeypatch.setattr(router_module, "state", missing)

    response = client.get(BASE)

    assert response.status_code == 404
    assert response.json()["detail"] == "course not found"


def test_a_stale_draft_pointer_is_409(client, monkeypatch) -> None:
    def stale(*args, **kwargs):
        raise TaskBoardConflict("This task changed. Read its latest version before saving.")

    monkeypatch.setattr(router_module, "save_draft", stale)

    response = client.patch(
        f"{BASE}/draft",
        json={"artifact": "text", "expected_updated_at": "2026-01-01T00:00:00+00:00"},
    )

    assert response.status_code == 409
    assert "Read its latest version" in response.json()["detail"]


def test_a_refused_submit_keeps_its_reason_and_gate(client, monkeypatch) -> None:
    gate = {
        "reason": "no_change",
        "requires_confirmation": False,
        "changed_sections": [],
        "unchanged_sections": ["s1"],
        "changed_characters": 0,
    }

    def refused(*args, **kwargs):
        raise CourseWorkError(gate["reason"], gate=gate)

    monkeypatch.setattr(router_module, "submit", refused)

    response = client.post(
        f"{BASE}/submit",
        json={"expected_updated_at": "2026-11-08T00:00:00+00:00", "confirmed": True},
    )

    assert response.status_code == 400
    assert response.json()["detail"]["reason"] == "no_change"
    assert response.json()["detail"]["gate"] == gate


def test_submit_passes_the_confirmation_through_unless_it_is_there(client, monkeypatch) -> None:
    seen: dict[str, object] = {}

    def capture(course_id: str, task_id: str, **kwargs):
        seen.update(kwargs)
        raise CourseWorkError("confirmation_required")

    monkeypatch.setattr(router_module, "submit", capture)

    response = client.post(
        f"{BASE}/submit", json={"expected_updated_at": "2026-11-08T00:00:00+00:00"}
    )

    assert response.status_code == 400
    assert seen["confirmed"] is False
    assert seen["expected_updated_at"] == "2026-11-08T00:00:00+00:00"


def test_submit_without_a_draft_pointer_is_rejected_before_the_service(client, monkeypatch) -> None:
    monkeypatch.setattr(
        router_module,
        "submit",
        lambda *args, **kwargs: pytest.fail("service must not run"),
    )

    response = client.post(f"{BASE}/submit", json={"confirmed": True})

    assert response.status_code == 422


def test_export_is_markdown_with_both_filename_spellings(client, monkeypatch) -> None:
    monkeypatch.setattr(
        router_module,
        "export_markdown",
        lambda course_id, task_id: ("报告.md", "---\ncourse: x\n---\n"),
    )

    response = client.get(f"{BASE}/export")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    disposition = response.headers["content-disposition"]
    assert disposition.startswith('attachment; filename="coursework-draft.md"')
    assert "filename*=UTF-8''%E6%8A%A5%E5%91%8A.md" in disposition
    assert response.text.startswith("---")


def test_history_and_the_check_route_go_through_the_service(client, monkeypatch) -> None:
    monkeypatch.setattr(
        router_module,
        "history",
        lambda course_id, task_id: {"items": [{"version": 1}]},
    )
    monkeypatch.setattr(
        router_module,
        "submit_ready",
        lambda course_id, task_id: {"reason": "changed", "requires_confirmation": True},
    )

    assert client.get(f"{BASE}/history").json() == {"items": [{"version": 1}]}
    assert client.post(f"{BASE}/submit-check").json()["requires_confirmation"] is True


def _schema_validation_error() -> ValidationError:
    class Probe(BaseModel):
        count: int

    try:
        Probe.model_validate({"count": "not-an-int"})
    except ValidationError as exc:
        return exc
    raise AssertionError("probe should fail validation")


def test_feedback_schema_failure_is_a_student_readable_422(client, monkeypatch) -> None:
    validation_error = _schema_validation_error()

    async def broken(*args, **kwargs):
        raise validation_error

    monkeypatch.setattr(router_module, "request_draft_feedback", broken)

    response = client.post(
        f"{BASE}/feedback",
        json={"revision": "revision-1", "rubric": ["Explains the result"]},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "The model response did not match the required feedback format. Try again."
    )
    assert "ValidationError" not in response.text
    assert "not-an-int" not in response.text


def test_feedback_llm_failure_stays_502_without_internal_details(client, monkeypatch) -> None:
    async def broken(*args, **kwargs):
        raise LLMError("provider exploded", details={"api_key": "secret-value"})

    monkeypatch.setattr(router_module, "request_draft_feedback", broken)

    response = client.post(
        f"{BASE}/feedback",
        json={"revision": "revision-1", "rubric": ["Explains the result"]},
    )

    assert response.status_code == 502
    assert (
        response.json()["detail"] == "The study model could not complete the feedback. Try again."
    )
    assert "provider exploded" not in response.text
    assert "secret-value" not in response.text


def test_the_draft_body_refuses_fields_it_does_not_know(client, monkeypatch) -> None:
    monkeypatch.setattr(
        router_module,
        "start_draft",
        lambda *args, **kwargs: pytest.fail("service must not run"),
    )

    response = client.post(f"{BASE}/draft", json={"sections": [], "artifact": "x"})

    assert response.status_code == 422
