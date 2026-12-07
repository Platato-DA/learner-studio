"""A course-bound chat answers in the language the question is written in."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from deeptutor.services.prompt.language import detect_question_language
from deeptutor.services.session.sqlite_store import SQLiteSessionStore
from deeptutor.services.session.turn_runtime import TurnRuntimeManager


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("二分查找为什么要求数组有序？", "zh"),
        ("Why does binary search need a sorted array?", "en"),
        ("O(log n) 是什么复杂度", "zh"),
        ("4 * (3 + 2) = ?", None),
        ("…", None),
        ("", None),
        (None, None),
    ],
)
def test_detect_question_language(content: object, expected: str | None) -> None:
    assert detect_question_language(content) == expected


async def _capture_language(monkeypatch: pytest.MonkeyPatch, tmp_path, payload: dict) -> str:
    store = SQLiteSessionStore(tmp_path / "course-language.db")
    runtime = TurnRuntimeManager(store)
    languages: list[str] = []

    async def capture_turn(execution) -> None:
        languages.append(str(execution.payload["language"]))
        await store.transition_turn(execution.turn_id, "completed")

    monkeypatch.setattr(runtime, "_run_turn", capture_turn)
    _session, turn = await runtime.start_turn(payload)
    await runtime._executions[turn["id"]].task
    assert languages, "the turn never ran"
    return languages[0]


@pytest.mark.asyncio
async def test_course_answer_follows_the_question_not_the_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.setattr(
        "deeptutor.services.courses.get_course_service",
        lambda: SimpleNamespace(
            get=lambda _course_id: SimpleNamespace(
                id="course-1", name="Statistics", instructions="", resources=[]
            )
        ),
    )

    language = await _capture_language(
        monkeypatch,
        tmp_path,
        {
            "content": "二分查找为什么要求数组有序？",
            "language": "en",
            "course_id": "course-1",
            "capability": "chat",
        },
    )

    assert language == "zh"


@pytest.mark.asyncio
async def test_the_override_still_wins_over_question_detection(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.setattr(
        "deeptutor.services.courses.get_course_service",
        lambda: SimpleNamespace(
            get=lambda _course_id: SimpleNamespace(
                id="course-1", name="Statistics", instructions="", resources=[]
            )
        ),
    )

    language = await _capture_language(
        monkeypatch,
        tmp_path,
        {
            "content": "二分查找为什么要求数组有序？",
            "language": "en",
            "course_id": "course-1",
            "capability": "chat",
            "reply_language_override": "fr",
        },
    )

    assert language == "fr"


@pytest.mark.asyncio
async def test_a_turn_without_a_course_keeps_the_configured_language(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    language = await _capture_language(
        monkeypatch,
        tmp_path,
        {"content": "二分查找为什么要求数组有序？", "language": "en", "capability": "chat"},
    )

    assert language == "en"
