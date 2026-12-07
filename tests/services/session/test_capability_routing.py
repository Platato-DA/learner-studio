# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Regression coverage for pre-execution chat quiz routing (#807)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from deeptutor.core.stream import StreamEvent, StreamEventType
from deeptutor.services.session.sqlite_store import SQLiteSessionStore
from deeptutor.services.session.turn_runtime import TurnRuntimeManager
from deeptutor.services.skill.service import SkillService


async def _noop_async(*_args, **_kwargs):
    return None


def _fake_persona_service() -> SimpleNamespace:
    return SimpleNamespace(load_for_context=lambda _name: "")


def _configure_runtime(monkeypatch: pytest.MonkeyPatch, captured: dict, tmp_path: Path) -> None:
    class FakeContextBuilder:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        async def build(self, **_kwargs):
            return SimpleNamespace(
                conversation_history=[],
                conversation_summary="",
                context_text="",
                token_count=0,
                budget=0,
            )

    class FakeOrchestrator:
        async def handle(self, context):
            captured["active_capability"] = context.active_capability
            captured["metadata"] = context.metadata
            captured["config"] = context.config_overrides
            if captured.get("emit_then_hang"):
                yield StreamEvent(
                    type=StreamEventType.CONTENT,
                    content="partial answer",
                    metadata={"call_kind": "llm_final_response"},
                )
                while True:
                    await asyncio.sleep(0.05)
            if captured.get("hang"):
                while True:
                    await asyncio.sleep(0.05)
            if not captured.get("empty_content"):
                yield StreamEvent(
                    type=StreamEventType.CONTENT,
                    content="ok",
                    metadata={"call_kind": "llm_final_response"},
                )
            yield StreamEvent(
                type=StreamEventType.DONE,
                source=context.active_capability,
                metadata={},
            )

    monkeypatch.setattr(
        "deeptutor.services.config.runtime_settings.load_system_settings",
        lambda: {
            "capability_routing_enabled": captured["global_enabled"],
            **(
                {"turn_timeout_seconds": captured["turn_timeout_seconds"]}
                if "turn_timeout_seconds" in captured
                else {}
            ),
        },
    )
    monkeypatch.setattr("deeptutor.services.llm.config.get_llm_config", lambda: SimpleNamespace())
    monkeypatch.setattr(
        "deeptutor.services.session.context_builder.ContextBuilder", FakeContextBuilder
    )
    monkeypatch.setattr("deeptutor.runtime.orchestrator.ChatOrchestrator", FakeOrchestrator)
    monkeypatch.setattr(
        "deeptutor.services.memory.get_memory_store",
        lambda: SimpleNamespace(read_l3_concat=lambda: "", emit=_noop_async),
    )
    monkeypatch.setattr(
        "deeptutor.services.skill.get_skill_service",
        lambda: SkillService(root=tmp_path / "skills", builtin_root=None),
    )
    monkeypatch.setattr("deeptutor.services.persona.get_persona_service", _fake_persona_service)


async def _run_quiz_turn(tmp_path, captured: dict, config: dict | None = None):
    runtime = TurnRuntimeManager(SQLiteSessionStore(tmp_path / "routing.db"))
    session, turn = await runtime.start_turn(
        {
            "type": "start_turn",
            "content": "Please generate 3 quiz questions",
            "session_id": None,
            "capability": "chat",
            "tools": ["web_search", "brainstorm"],
            "knowledge_bases": [],
            "attachments": [],
            "language": "en",
            "config": config or {},
        }
    )
    events = []
    async for _event in runtime.subscribe_turn(turn["id"], after_seq=0):
        events.append(_event)
    done = next(event for event in events if event["type"] == "done")
    captured["done_metadata"] = done["metadata"]
    detail = await runtime.store.get_session(session["id"])
    assert detail is not None
    return turn, detail


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit_mode", [None, "feynman", "explain"])
async def test_tutor_resolves_saved_teaching_and_methods_in_bound_subject(
    tmp_path, monkeypatch: pytest.MonkeyPatch, explicit_mode
) -> None:
    from deeptutor.services import study_methods
    from deeptutor.services.courses import CourseService

    captured: dict = {"global_enabled": False}
    _configure_runtime(monkeypatch, captured, tmp_path)
    courses = CourseService(root=tmp_path / "courses")
    course = courses.create(name="Algebra", subject_family="stem")
    monkeypatch.setattr("deeptutor.services.courses.get_course_service", lambda: courses)
    monkeypatch.setattr(study_methods, "_methods_file", lambda: tmp_path / "methods.json")
    study_methods.change_teaching_style("socratic")
    study_methods.create_method_card("Show prerequisite assumptions.", "general")
    study_methods.create_method_card("Track signs in algebra.", "stem")
    study_methods.create_method_card("Compare historical sources.", "humanities")
    runtime = TurnRuntimeManager(SQLiteSessionStore(tmp_path / "methods.db"))
    session, turn = await runtime.start_turn(
        {
            "content": "Help me solve this",
            "course_id": course.id,
            "capability": "chat",
            "config": {"teaching_mode": explicit_mode} if explicit_mode else {},
        }
    )
    events = [event async for event in runtime.subscribe_turn(turn["id"], after_seq=0)]
    assert any(event["type"] == "done" for event in events)
    assert not any(event["type"] == "error" for event in events)
    assert captured["config"]["teaching_mode"] == (explicit_mode or "socratic")
    assert captured["metadata"]["study_method_preferences"] == [
        "Track signs in algebra.",
        "Show prerequisite assumptions.",
    ]
    detail = await runtime.store.get_session_with_messages(session["id"])
    assert "study_method_preferences" not in detail["preferences"]
    snapshot = detail["messages"][0]["metadata"]["request_snapshot"]
    assert snapshot["config"]["teaching_mode"] == (explicit_mode or "socratic")


@pytest.mark.asyncio
async def test_quiz_requests_stay_in_chat_by_default(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict = {"global_enabled": False}
    _configure_runtime(monkeypatch, captured, tmp_path)

    turn, session = await _run_quiz_turn(tmp_path, captured)

    assert turn["capability"] == "chat"
    assert captured["active_capability"] == "chat"
    assert captured["metadata"]["capability_route"] is None
    assert "capability_route" not in captured["done_metadata"]
    assert session["preferences"]["capability"] == "chat"


@pytest.mark.asyncio
async def test_enabled_explicit_quiz_routes_for_one_turn(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict = {"global_enabled": True}
    _configure_runtime(monkeypatch, captured, tmp_path)

    turn, session = await _run_quiz_turn(tmp_path, captured)

    assert turn["capability"] == "deep_question"
    assert captured["active_capability"] == "deep_question"
    assert captured["metadata"]["capability_route"]["auto_routed"] is True
    assert captured["metadata"]["capability_route"]["strategy"] == "rule"
    assert captured["done_metadata"]["capability_route"]["capability"] == "deep_question"
    assert session["preferences"]["capability"] == "chat"


@pytest.mark.asyncio
async def test_auto_route_false_overrides_global_setting(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict = {"global_enabled": True}
    _configure_runtime(monkeypatch, captured, tmp_path)

    turn, session = await _run_quiz_turn(tmp_path, captured, {"auto_route": False})

    assert turn["capability"] == "chat"
    assert captured["active_capability"] == "chat"
    assert session["preferences"]["capability"] == "chat"


@pytest.mark.asyncio
async def test_per_turn_flag_opts_in_when_global_default_is_off(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict = {"global_enabled": False}
    _configure_runtime(monkeypatch, captured, tmp_path)

    turn, session = await _run_quiz_turn(tmp_path, captured, {"auto_route": True})

    assert turn["capability"] == "deep_question"
    assert captured["active_capability"] == "deep_question"
    assert session["preferences"]["capability"] == "chat"


async def _run_turn(runtime: TurnRuntimeManager, payload: dict) -> tuple[dict, dict]:
    session, turn = await runtime.start_turn(
        {
            "type": "start_turn",
            "tools": [],
            "knowledge_bases": [],
            "attachments": [],
            "language": "en",
            **payload,
        }
    )
    async for _event in runtime.subscribe_turn(turn["id"], after_seq=0):
        pass
    return session, turn


@pytest.mark.asyncio
async def test_a_one_turn_quiz_leaves_the_conversation_in_chat(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reading "Quiz me" runs one turn in the quiz engine. The next message
    is still chat, so the quiz settings card must not open under it."""
    captured: dict = {"global_enabled": False}
    _configure_runtime(monkeypatch, captured, tmp_path)
    runtime = TurnRuntimeManager(SQLiteSessionStore(tmp_path / "once.db"))

    session, _ = await _run_turn(
        runtime, {"content": "hello", "session_id": None, "capability": "chat", "config": {}}
    )
    _, turn = await _run_turn(
        runtime,
        {
            "content": "Quiz me on this page",
            "session_id": session["id"],
            "capability": "deep_question",
            "capability_once": True,
            "config": {"mode": "custom", "num_questions": 3},
        },
    )

    assert turn["capability"] == "deep_question"
    assert captured["active_capability"] == "deep_question"
    detail = await runtime.store.get_session(session["id"])
    assert detail is not None
    assert detail["preferences"]["capability"] == "chat"
    messages = await runtime.store.get_messages(session["id"])
    quiz_request = [row for row in messages if row["role"] == "user"][-1]
    # Recorded, so a regenerate runs as a quiz once again — and only once.
    assert quiz_request["metadata"]["request_snapshot"]["capabilityOnce"] is True

    _, again = await runtime.regenerate_last_turn(session["id"])
    async for _event in runtime.subscribe_turn(again["id"], after_seq=0):
        pass
    assert again["capability"] == "deep_question"
    detail = await runtime.store.get_session(session["id"])
    assert detail is not None
    assert detail["preferences"]["capability"] == "chat"


@pytest.mark.asyncio
async def test_choosing_quiz_mode_still_makes_it_the_conversations_mode(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict = {"global_enabled": False}
    _configure_runtime(monkeypatch, captured, tmp_path)
    runtime = TurnRuntimeManager(SQLiteSessionStore(tmp_path / "mode.db"))

    session, _ = await _run_turn(
        runtime,
        {
            "content": "Quiz me",
            "session_id": None,
            "capability": "deep_question",
            "config": {"mode": "custom", "num_questions": 3},
        },
    )

    detail = await runtime.store.get_session(session["id"])
    assert detail is not None
    assert detail["preferences"]["capability"] == "deep_question"


@pytest.mark.asyncio
async def test_empty_visible_answer_finishes_failed_not_completed(tmp_path, monkeypatch) -> None:
    captured: dict = {"global_enabled": False, "empty_content": True}
    _configure_runtime(monkeypatch, captured, tmp_path)
    runtime = TurnRuntimeManager(SQLiteSessionStore(tmp_path / "empty-visible.db"))
    session, turn = await runtime.start_turn(
        {
            "type": "start_turn",
            "content": "Say something useful",
            "session_id": None,
            "capability": "chat",
            "tools": [],
            "knowledge_bases": [],
            "attachments": [],
            "language": "en",
            "config": {},
        }
    )

    events = []
    async for event in runtime.subscribe_turn(turn["id"], after_seq=0):
        events.append(event)

    done = next(event for event in events if event["type"] == "done")
    assert done["metadata"]["status"] == "failed"
    terminal_errors = [
        event
        for event in events
        if event["type"] == "error" and (event.get("metadata") or {}).get("turn_terminal")
    ]
    assert terminal_errors
    assert "without a visible answer" in terminal_errors[-1]["content"]

    stored_turn = await runtime.store.get_turn(turn["id"])
    assert stored_turn is not None
    assert stored_turn["status"] == "failed"
    assert stored_turn["failure_code"] == "empty_visible_answer"
    assert stored_turn["retryable"] is True
    detail = await runtime.store.get_session(session["id"])
    assert detail is not None
    messages = detail.get("messages") or []
    assert not any(
        row.get("role") == "assistant" and not str(row.get("content") or "").strip()
        for row in messages
    )


@pytest.mark.asyncio
async def test_turn_total_timeout_cancels_cleanly_and_marks_retryable_failure(
    tmp_path, monkeypatch
) -> None:
    captured: dict = {"global_enabled": False, "hang": True, "turn_timeout_seconds": 0.05}
    _configure_runtime(monkeypatch, captured, tmp_path)
    runtime = TurnRuntimeManager(SQLiteSessionStore(tmp_path / "turn-timeout.db"))
    _session, turn = await runtime.start_turn(
        {
            "type": "start_turn",
            "content": "Work on this indefinitely",
            "session_id": None,
            "capability": "chat",
            "tools": [],
            "knowledge_bases": [],
            "attachments": [],
            "language": "en",
            "config": {},
        }
    )

    events = []
    async for event in runtime.subscribe_turn(turn["id"], after_seq=0):
        events.append(event)

    done = next(event for event in events if event["type"] == "done")
    assert done["metadata"]["status"] == "failed"
    terminal_errors = [
        event
        for event in events
        if event["type"] == "error" and (event.get("metadata") or {}).get("turn_terminal")
    ]
    assert terminal_errors
    assert terminal_errors[-1]["metadata"]["error_code"] == "turn_timeout"
    assert "time limit" in terminal_errors[-1]["content"]
    stored_turn = await runtime.store.get_turn(turn["id"])
    assert stored_turn is not None
    assert stored_turn["status"] == "failed"
    assert stored_turn["failure_code"] == "turn_timeout"
    assert stored_turn["retryable"] is True


@pytest.mark.asyncio
async def test_manual_stop_preserves_partial_answer_after_reload(tmp_path, monkeypatch) -> None:
    captured: dict = {"global_enabled": False, "emit_then_hang": True}
    _configure_runtime(monkeypatch, captured, tmp_path)
    runtime = TurnRuntimeManager(SQLiteSessionStore(tmp_path / "manual-stop.db"))
    session, turn = await runtime.start_turn(
        {
            "type": "start_turn",
            "content": "Write a long answer",
            "session_id": None,
            "capability": "chat",
            "tools": [],
            "knowledge_bases": [],
            "attachments": [],
            "language": "en",
            "config": {},
        }
    )

    async def collect():
        collected = []
        async for event in runtime.subscribe_turn(turn["id"], after_seq=0):
            collected.append(event)
        return collected

    subscriber = asyncio.create_task(collect())
    for _ in range(100):
        stored_events = await runtime.store.get_turn_events(turn["id"])
        if any(event.get("type") == "content" for event in stored_events):
            break
        await asyncio.sleep(0.01)
    else:
        raise AssertionError("partial content never reached the durable turn")

    assert await runtime.cancel_turn(turn["id"]) is True
    events = await asyncio.wait_for(subscriber, timeout=2)
    done = next(event for event in events if event["type"] == "done")
    assert done["metadata"]["status"] == "cancelled"

    stored_turn = await runtime.store.get_turn(turn["id"])
    assert stored_turn is not None
    assert stored_turn["status"] == "cancelled"
    detail = await runtime.store.get_session_with_messages(session["id"])
    assert detail is not None
    assistant_rows = [row for row in detail.get("messages", []) if row.get("role") == "assistant"]
    assert assistant_rows
    assert assistant_rows[-1]["content"] == "partial answer"
