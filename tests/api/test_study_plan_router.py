"""The study-plan route hands the proposal straight through, and refuses to guess."""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI
from fastapi.testclient import TestClient

from deeptutor.api.routers import study_plan as study_plan_router
from deeptutor.api.routers.auth import require_learning_surface
from deeptutor.services.courses import CourseNotFoundError
from deeptutor.services.workspace.models import WorkspaceError


def _proposal(course_id: str, daily_minutes: int, tz: str | None) -> dict:
    return {
        "course_id": course_id,
        "course_name": "数据结构",
        "generated_at": "2026-11-08T09:00:00+00:00",
        "timezone": tz or "UTC",
        "exam": None,
        "basis": {"has_syllabus": False, "has_weights": False, "has_mastery": False},
        "items": [],
        "notes": ["还没有可读的课件"],
        "plan_version": "abc123",
    }


@pytest.fixture()
def api(monkeypatch):
    calls: list[tuple[str, int, str | None]] = []
    state: dict[str, object] = {"error": None, "board_calls": [], "cards": [], "workspace": "study"}

    def fake_plan(course_id, *, daily_minutes=25, tz=None):
        calls.append((course_id, daily_minutes, tz))
        if state["error"] is not None:
            raise state["error"]
        return _proposal(course_id, daily_minutes, tz) | state.get("proposal", {})

    def fake_course(course_id):
        if state["error"] is not None:
            raise state["error"]
        return SimpleNamespace(id=course_id, name="数据结构")

    def fake_plan_cards(course_id, *, workspace_id, items, tz_name=None):
        state["board_calls"].append((course_id, workspace_id, list(items), tz_name))
        return {
            "board": type(
                "Board", (), {"model_dump": lambda self, mode="json": {"cards": [], "revision": 3}}
            )(),
            "created_card_ids": ["card-1"],
            "existing_card_ids": ["card-2"],
            "updated_card_ids": ["card-2"],
        }

    class FakeStore:
        create_plan_cards = staticmethod(fake_plan_cards)
        read = staticmethod(lambda: SimpleNamespace(cards=state["cards"]))

    @contextmanager
    def fake_workspace(workspace_id):
        if workspace_id == "bogus":
            raise WorkspaceError("The workspace is no longer registered for this user.")
        yield SimpleNamespace(
            archived=workspace_id == "archived-ws", workspace_id=workspace_id or ""
        )

    monkeypatch.setattr(study_plan_router, "build_plan", fake_plan)
    monkeypatch.setattr(
        study_plan_router, "get_course_service", lambda: SimpleNamespace(get=fake_course)
    )
    monkeypatch.setattr(study_plan_router, "current_workspace_id", lambda: state["workspace"])
    monkeypatch.setattr(study_plan_router, "workspace_context", fake_workspace)
    monkeypatch.setattr(study_plan_router, "get_task_board_store", lambda: FakeStore)

    app = FastAPI()
    app.include_router(study_plan_router.router, prefix="/api/learner")
    app.dependency_overrides[require_learning_surface] = lambda: {"username": "stu"}
    return TestClient(app), calls, state


def test_the_plan_route_returns_the_proposal(api):
    client, calls, _state = api
    response = client.get(
        "/api/learner/study-plan/course-1",
        params={"daily_minutes": 40, "tz": "Asia/Shanghai"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["course_id"] == "course-1"
    assert body["timezone"] == "Asia/Shanghai"
    assert body["items"] == []
    assert body["notes"] == ["还没有可读的课件"]
    assert body["basis"] == {"has_syllabus": False, "has_weights": False, "has_mastery": False}
    assert calls == [("course-1", 40, "Asia/Shanghai")]


def test_the_default_budget_is_one_short_session(api):
    client, calls, _state = api
    assert client.get("/api/learner/study-plan/course-1").status_code == 200
    assert calls == [("course-1", 25, None)]


@pytest.mark.parametrize("minutes", [0, 4, 241])
def test_the_daily_budget_is_bounded(api, minutes):
    client, calls, _state = api
    response = client.get("/api/learner/study-plan/course-1", params={"daily_minutes": minutes})
    assert response.status_code == 422
    assert calls == []


def test_a_timezone_name_is_not_a_paragraph(api):
    client, calls, _state = api
    response = client.get("/api/learner/study-plan/course-1", params={"tz": "A" * 65})
    assert response.status_code == 422
    assert calls == []


def test_an_unknown_course_is_a_404(api):
    client, _calls, state = api
    state["error"] = CourseNotFoundError("course-404")
    response = client.get("/api/learner/study-plan/course-404")
    assert response.status_code == 404


def test_confirming_the_seen_plan_creates_its_top_cards(api):
    client, calls, state = api
    response = client.post(
        "/api/learner/study-plan/course-1/confirm",
        json={"expected_plan_version": "abc123", "limit": 3, "workspace_id": "study", "tz": "UTC"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["plan_version"] == "abc123"
    assert body["created_card_ids"] == ["card-1"]
    assert body["existing_card_ids"] == ["card-2"]
    assert body["updated_card_ids"] == ["card-2"]
    assert state["board_calls"] == [("course-1", "study", [], "UTC")]
    assert calls == [("course-1", 25, "UTC")]


def test_confirming_a_stale_plan_is_a_409(api):
    client, _calls, state = api
    response = client.post(
        "/api/learner/study-plan/course-1/confirm",
        json={"expected_plan_version": "not-the-version"},
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "plan_changed"
    # Nothing was written: the client has to look at the new plan first.
    assert state["board_calls"] == []


def test_confirming_an_unknown_course_is_a_404(api):
    client, _calls, state = api
    state["error"] = CourseNotFoundError("course-404")
    response = client.post(
        "/api/learner/study-plan/course-404/confirm",
        json={"expected_plan_version": "abc123"},
    )
    assert response.status_code == 404


def _board_card(**changes):
    return {
        "id": "card-1",
        "title": "已确认的二分查找复习",
        "note": "",
        "status": "todo",
        "archived": False,
        "skipped": False,
        "workspace_id": "study",
        "kind": "exam",
        "course_id": "course-1",
        "due_at": "2026-11-21T15:59:59+00:00",
        "created_at": "2026-11-18T10:00:00+00:00",
        "updated_at": "2026-11-18T10:00:00+00:00",
        **changes,
    }


def test_calendar_exports_confirmed_board_cards_instead_of_the_unconfirmed_proposal(api):
    client, calls, state = api
    state["proposal"] = {
        "items": [
            {
                "point_id": "unconfirmed",
                "title": "未确认提案",
                "due": "2026-11-09",
                "reason": "考纲没有权重，掌握度未知，先做诊断",
            }
        ]
    }
    state["cards"] = [
        _board_card(),
        _board_card(id="done", title="已完成", status="done"),
        _board_card(id="other-workspace", title="别的空间", workspace_id="other"),
    ]
    response = client.get(
        "/api/learner/study-plan/course-1/calendar.ics",
        params={"tz": "Asia/Shanghai", "dt_workspace": "study"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/calendar")
    ics = response.text
    assert ics.count("BEGIN:VEVENT") == 1
    assert "SUMMARY:已确认的二分查找复习" in ics
    assert "DTSTART;VALUE=DATE:20261121" in ics
    assert "课程：数据结构" in ics
    assert "未确认提案" not in ics
    assert "考纲没有权重" not in ics
    assert "掌握度未知" not in ics
    assert "先做诊断" not in ics
    # The proposal builder is not consulted at all: the board is the source.
    assert calls == []


def test_calendar_without_confirmed_open_tasks_is_a_valid_empty_export(api):
    client, _calls, state = api
    state["cards"] = []
    response = client.get("/api/learner/study-plan/course-1/calendar.ics")
    assert response.status_code == 200
    assert response.text.startswith("BEGIN:VCALENDAR\r\n")
    assert response.text.endswith("END:VCALENDAR\r\n")
    assert "BEGIN:VEVENT" not in response.text


@pytest.mark.parametrize("workspace_id", ["bogus", "archived-ws"])
def test_confirming_into_a_workspace_the_account_cannot_use_is_a_404(api, workspace_id):
    client, _calls, state = api
    response = client.post(
        "/api/learner/study-plan/course-1/confirm",
        json={"expected_plan_version": "abc123", "workspace_id": workspace_id},
    )
    assert response.status_code == 404
    # Nothing was written: the cards cannot land in a workspace we do not own.
    assert state["board_calls"] == []


def _calendar_plan(state):
    state["proposal"] = {
        "generated_at": "2026-11-08T23:30:00-05:00",
        "exam": {"date": "2026-11-13"},
        "items": [
            {"material_id": "handout", "point_id": "first", "due": "2026-11-09"},
            {"material_id": "handout", "point_id": "second", "due": "2026-11-10"},
        ],
    }


def test_calendar_date_is_saved_only_for_the_reviewed_item(api):
    client, calls, state = api
    _calendar_plan(state)
    response = client.post(
        "/api/learner/study-plan/course-1/confirm",
        json={
            "expected_plan_version": "abc123",
            "tz": "America/New_York",
            "workspace_id": "study",
            "daily_minutes": 45,
            # The local date is Nov 8 even though it is already Nov 9 in UTC.
            "due_overrides": [{"material_id": "handout", "point_id": "first", "due": "2026-11-08"}],
        },
    )
    assert response.status_code == 200
    assert calls == [("course-1", 45, "America/New_York")]
    assert state["board_calls"] == [
        (
            "course-1",
            "study",
            [
                {
                    "material_id": "handout",
                    "point_id": "first",
                    "due": "2026-11-08",
                    "plan_due": "2026-11-09",
                },
                {"material_id": "handout", "point_id": "second", "due": "2026-11-10"},
            ],
            "America/New_York",
        ),
    ]


@pytest.mark.parametrize(
    ("material_id", "point_id", "due", "code"),
    [
        ("wrong", "first", "2026-11-09", "invalid_plan_selection"),
        ("handout", "second", "2026-11-09", "invalid_plan_selection"),
        ("handout", "first", "2026-11-07", "invalid_plan_date"),
        ("handout", "first", "2026-11-13", "invalid_plan_date"),
        ("handout", "first", "2026-11-31", "invalid_plan_date"),
    ],
)
def test_unreviewed_items_and_unavailable_dates_never_write(api, material_id, point_id, due, code):
    client, _, state = api
    _calendar_plan(state)
    response = client.post(
        "/api/learner/study-plan/course-1/confirm",
        json={
            "expected_plan_version": "abc123",
            "limit": 1,
            "due_overrides": [{"material_id": material_id, "point_id": point_id, "due": due}],
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"] == code
    assert state["board_calls"] == []


def test_the_same_item_cannot_have_two_dates(api):
    client, _, state = api
    _calendar_plan(state)
    response = client.post(
        "/api/learner/study-plan/course-1/confirm",
        json={
            "expected_plan_version": "abc123",
            "due_overrides": [
                {"material_id": "handout", "point_id": "first", "due": day}
                for day in ("2026-11-09", "2026-11-10")
            ],
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "invalid_plan_selection"
    assert state["board_calls"] == []
