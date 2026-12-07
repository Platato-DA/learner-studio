"""A course conversation keeps its scope even when its source is deleted."""

from __future__ import annotations

from pydantic import ValidationError
import pytest

from deeptutor.services.courses import CourseService
from deeptutor.services.session.sqlite_store import SQLiteSessionStore
from deeptutor.services.session.turn_runtime import TurnRuntimeManager


async def _run_turn(runtime: TurnRuntimeManager, payload: dict) -> tuple[dict, dict]:
    session, turn = await runtime.start_turn(payload)
    await runtime._executions[turn["id"]].task
    return session, turn


@pytest.mark.asyncio
async def test_a_deleted_course_does_not_change_conversation_scope(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    store = SQLiteSessionStore(tmp_path / "stale-course.db")
    runtime = TurnRuntimeManager(store)
    course_ids: list[str] = []

    async def capture_turn(execution) -> None:
        course_ids.append(str(execution.payload.get("course_id") or ""))
        await store.transition_turn(execution.turn_id, "completed")

    monkeypatch.setattr(runtime, "_run_turn", capture_turn)
    courses = CourseService(root=tmp_path / "courses")
    course = courses.create(name="Statistics")
    monkeypatch.setattr("deeptutor.services.courses.get_course_service", lambda: courses)

    session, _turn = await _run_turn(
        runtime,
        {
            "content": "二分查找为什么要求数组有序？",
            "language": "zh",
            "course_id": course.id,
            "capability": "chat",
        },
    )
    assert course_ids == [course.id]

    courses.delete(course.id)
    followup = {
        "content": "继续",
        "language": "zh",
        "session_id": session["id"],
        "capability": "chat",
    }
    with pytest.raises(RuntimeError, match="This course is unavailable in the current workspace"):
        await runtime.start_turn(followup)
    with pytest.raises(
        RuntimeError, match="Open a separate conversation to change the study scope"
    ):
        await runtime.start_turn({**followup, "course_id": ""})
    stored = await store.get_session(session["id"])
    assert stored is not None and stored["preferences"]["course_id"] == course.id
    assert course_ids == [course.id]

    free_session, _turn = await _run_turn(runtime, {"content": "继续", "language": "zh"})
    assert free_session["id"] != session["id"]
    assert course_ids == [course.id, ""]


@pytest.mark.asyncio
async def test_goal_basis_is_derived_from_the_current_bound_course(monkeypatch, tmp_path):
    store = SQLiteSessionStore(tmp_path / "goal-course.db")
    runtime = TurnRuntimeManager(store)
    courses = CourseService(root=tmp_path / "courses")
    course = courses.create(name="Algorithms")
    goal = courses.create(
        name="Learn recursion", kind="goal", goal={"description": "Trace recursive calls"}
    )
    monkeypatch.setattr("deeptutor.services.courses.get_course_service", lambda: courses)
    derived = []

    async def capture_turn(execution) -> None:
        derived.append(execution.payload["_course_is_goal"])
        await store.transition_turn(execution.turn_id, "completed")

    monkeypatch.setattr(runtime, "_run_turn", capture_turn)

    with pytest.raises(ValidationError, match="_course_is_goal"):
        await runtime.start_turn(
            {"content": "Explain", "course_id": course.id, "_course_is_goal": True}
        )

    for learning_space in (course, goal):
        session, _ = await _run_turn(
            runtime,
            {
                "content": "Explain the next lesson",
                "course_id": learning_space.id,
                "capability": "chat",
            },
        )
        stored = await store.get_session(session["id"])
        assert "_course_is_goal" not in (stored or {}).get("preferences", {})

    assert derived == [False, True]
