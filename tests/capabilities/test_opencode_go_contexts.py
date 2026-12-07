from types import SimpleNamespace

import pytest

from deeptutor.capabilities import study_agenda, study_library
from deeptutor.core.context import UnifiedContext
from deeptutor.runtime.stream_bus import StreamBus


@pytest.mark.asyncio
async def test_study_agenda_model_interpretation_carries_conversation_context(monkeypatch):
    captured = {}

    async def fake_complete(*_args, **kwargs):
        captured.update(kwargs)
        return '{"view":"today","task_id":"","minutes":null,"date":null}'

    monkeypatch.setattr(study_agenda, "complete_with_config", fake_complete)
    intent = await study_agenda._interpret(
        "what first",
        [],
        {"tasks": [], "today": "2026-11-27", "timezone": "UTC"},
        SimpleNamespace(
            base_url="https://opencode.ai/zen/go/v1",
            effective_url="https://opencode.ai/zen/go/v1",
        ),
        "conversation-a",
    )

    assert intent.view == "today"
    assert captured["deeptutor_session_id"] == "conversation-a"


@pytest.mark.asyncio
async def test_study_library_completion_carries_conversation_context(monkeypatch):
    captured = {}

    async def fake_retrieve(*_args, **_kwargs):
        return {
            "passages": [
                {
                    "source_kind": "course_material",
                    "source_key": "source-1",
                    "locator": {"label": "chapter"},
                    "title": "Material",
                    "quote": "Sorted input is required.",
                    "version": "v1",
                    "point_id": "point-1",
                    "material_id": "material-1",
                }
            ],
            "web": {"status": "off"},
            "searched": [],
            "skipped": [],
            "gaps": [],
        }

    async def fake_locate(*_args, **_kwargs):
        return {"status": "ok"}

    async def fake_complete(*_args, **kwargs):
        captured.update(kwargs)
        return "Sorted input is required [[ev:1]]。"

    monkeypatch.setattr("deeptutor.services.study_retrieval.retrieve", fake_retrieve)
    monkeypatch.setattr("deeptutor.services.study_retrieval.locate_source", fake_locate)
    monkeypatch.setattr(
        study_library,
        "get_llm_config",
        lambda: SimpleNamespace(
            model="stub",
            base_url="https://opencode.ai/zen/go/v1",
            effective_url="https://opencode.ai/zen/go/v1",
        ),
    )
    monkeypatch.setattr(study_library, "complete_with_config", fake_complete)

    bus = StreamBus()
    try:
        await study_library.StudyLibraryCapability().run(
            UnifiedContext(
                session_id="conversation-a",
                user_message="What is required?",
                metadata={"study_library_id": "course:course-1"},
            ),
            bus,
        )
    finally:
        await bus.close()

    assert captured["deeptutor_session_id"] == "conversation-a"


@pytest.mark.asyncio
async def test_study_agenda_unrelated_endpoint_carries_no_internal_session_key(monkeypatch):
    captured = {}

    async def fake_complete(*_args, **kwargs):
        captured.update(kwargs)
        return '{"view":"today","task_id":"","minutes":null,"date":null}'

    monkeypatch.setattr(study_agenda, "complete_with_config", fake_complete)
    await study_agenda._interpret(
        "what first",
        [],
        {"tasks": [], "today": "2026-11-27", "timezone": "UTC"},
        SimpleNamespace(
            base_url="https://api.deepseek.com/v1",
            effective_url="https://api.deepseek.com/v1",
        ),
        "conversation-a",
    )

    assert "deeptutor_session_id" not in captured
