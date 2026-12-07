"""Synthetic chat with a self-study goal and no original sources."""

from __future__ import annotations

from pathlib import Path

import pytest

from deeptutor.agents.chat.agentic_pipeline import AgenticChatPipeline
from deeptutor.core.context import UnifiedContext
from deeptutor.core.stream import StreamEventType
from deeptutor.services.course_materials.service import CourseMaterialService
from deeptutor.services.courses import CourseService
from tests.agents.chat.test_agent_loop import _isolated_runtime as _isolated_runtime
from tests.agents.chat.test_agent_loop import _llm_chunk, _Registry, _run, _ScriptedChatClient


@pytest.fixture
def stores(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    courses = CourseService(root=tmp_path / "courses")
    materials = CourseMaterialService(root=tmp_path / "course-materials")
    monkeypatch.setattr("deeptutor.services.courses.get_course_service", lambda: courses)
    monkeypatch.setattr(
        "deeptutor.services.course_materials.service.get_course_material_service",
        lambda: materials,
    )
    # Admission needs to account for pending originals, independent of results
    # from the parser. Keep imports queued without background work in this test.
    monkeypatch.setattr(materials, "_spawn", lambda *_args: None)
    return courses, materials


def _goal(courses: CourseService):
    return courses.create(
        name="Learn binary search",
        kind="goal",
        goal={"description": "Trace the loop invariant", "weekly_minutes": 90},
    )


async def _chat(monkeypatch, course, reply, *, language="en", on_call=lambda: None):
    client = _ScriptedChatClient([[_llm_chunk(content=reply, finish_reason="stop")]])
    create = client.chat.completions.create

    async def respond(**kwargs):
        on_call()
        return await create(**kwargs)

    client.chat.completions.create = respond
    pipeline = AgenticChatPipeline(language=language)
    pipeline.registry = _Registry()
    monkeypatch.setattr(pipeline, "_compose_enabled_tools", lambda _: ["course_lookup"])
    monkeypatch.setattr(pipeline, "_build_openai_client", lambda: client)
    events = await _run(
        pipeline,
        UnifiedContext(
            session_id="s",
            user_message="Walk through the search.",
            active_capability="chat",
            language=language,
            metadata={"course_id": course.id, "_course_is_goal": True},
        ),
    )
    result = next(event for event in events if event.type == StreamEventType.RESULT)
    content = "".join(event.content for event in events if event.type == StreamEventType.CONTENT)
    return client.calls[0]["messages"][0]["content"], content, result


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("language", "prefix", "label"),
    [
        ("en", "Supplementary: ", "General knowledge · No original source"),
        ("zh", "课外补充：", "通用知识 · 无原文依据"),
    ],
)
async def test_empty_goal_answers_and_labels_general_knowledge(
    stores, monkeypatch, language, prefix, label
):
    courses, _ = stores
    goal = _goal(courses)
    body = "Binary search repeatedly narrows a sorted range."
    system, content, result = await _chat(monkeypatch, goal, prefix + body, language=language)
    assert "Trace the loop invariant" in system
    assert '"weekly_minutes": 90' in system
    assert content == f"**{label}**\n\n{body}"
    assert result.metadata["response"] == content
    report = result.metadata["metadata"]["course_citations"]
    assert report["course_id"] == goal.id
    assert report["knowledge_basis"] == "general"
    assert report["gap"] == ""
    assert report["ok"] is False
    assert report["citations"] == []
    assert report["supplements"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["course", "queued", "corrupt", "imported_during_turn"])
async def test_general_knowledge_requires_current_empty_goal(stores, monkeypatch, state):
    courses, materials = stores
    course = courses.create(name="Binary search") if state == "course" else _goal(courses)

    def upload():
        materials.import_material(course.id, filename="lesson.md", data=b"Binary search notes")

    if state == "queued":
        upload()
    if state == "corrupt":
        path = materials._index_file(course.id)
        path.parent.mkdir(parents=True)
        path.write_text("invalid JSON", encoding="utf-8")

    reply = "Supplementary: Binary search repeatedly narrows a sorted range."
    system, content, result = await _chat(
        monkeypatch,
        course,
        reply,
        on_call=upload if state == "imported_during_turn" else lambda: None,
    )
    assert ("Trace the loop invariant" in system) is (state == "imported_during_turn")
    assert "General knowledge" not in content
    assert "Binary search repeatedly narrows" not in content
    report = result.metadata["metadata"]["course_citations"]
    assert "knowledge_basis" not in report
    assert report["gap"] == "no_evidence"
    assert report["citations"] == []
    if state == "imported_during_turn":
        assert report["supplements"] == []


@pytest.mark.asyncio
async def test_empty_goal_never_renders_model_invented_course_citations(stores, monkeypatch):
    courses, _ = stores
    _, content, result = await _chat(
        monkeypatch,
        _goal(courses),
        "Supplementary: This claim comes from a made-up page. [[kp:invented]]",
    )
    assert "made-up page" not in content
    report = result.metadata["metadata"]["course_citations"]
    assert report["unknown"] == ["invented"]
    assert report["citations"] == []
    assert report["supplements"] == []
    assert "knowledge_basis" not in report
