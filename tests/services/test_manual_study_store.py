"""Real SQLite persistence, request identity, and self-assessment boundaries."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from uuid import uuid4

from pydantic import ValidationError
import pytest

from deeptutor.services.manual_study.models import AttemptRequest, day_bounds
from deeptutor.services.manual_study.store import (
    ManualStudyConflict,
    ManualStudyNotFound,
    ManualStudyStore,
)


def payload(**overrides):
    return AttemptRequest(
        **{
            "request_id": uuid4(),
            "topic": "Physics",
            "question": "Explain the assumption.",
            "answer": "My independent answer.",
            "reflection": "",
            "rating": "good",
            **overrides,
        }
    )


def test_sqlite_restart_keeps_snapshots_and_original_replay(tmp_path):
    path = tmp_path / "practice.sqlite3"
    store = ManualStudyStore(path)
    original = payload()
    first = store.submit(original, now=100)
    exercise = first["exercise"]
    second = store.submit(
        payload(
            exercise_id=exercise["id"],
            expected_revision=1,
            question="Revised question",
            answer="Second answer",
            reflection="Gap identified",
            rating="hard",
        ),
        now=200,
    )
    restarted = ManualStudyStore(path)
    assert restarted.exercise(exercise["id"]) == second["exercise"]
    assert second["exercise"]["revision"] == 2
    assert second["exercise"]["attempt_count"] == 2
    attempts = restarted.attempts(exercise["id"])
    assert attempts["total"] == 2
    assert attempts["items"][1]["question"] == original.question
    assert attempts["items"][1]["answer"] == original.answer
    assert attempts["items"][0]["question"] == "Revised question"
    replay = restarted.submit(original, now=999)
    assert replay == {**first, "replayed": True}
    assert restarted.exercise(exercise["id"])["revision"] == 2
    assert attempts["items"][1]["source"] == "self_assessment"


def test_request_conflict_and_stale_revision_do_not_change_state(tmp_path):
    store = ManualStudyStore(tmp_path / "practice.sqlite3")
    request = payload()
    first = store.submit(request, now=100)
    with pytest.raises(ManualStudyConflict):
        store.submit(request.model_copy(update={"answer": "Different answer"}))
    with pytest.raises(ManualStudyConflict):
        store.submit(payload(exercise_id=first["exercise"]["id"], expected_revision=2))
    with pytest.raises(ManualStudyNotFound):
        store.submit(payload(exercise_id=uuid4(), expected_revision=1))
    assert store.attempts()["total"] == 1
    assert store.exercise(first["exercise"]["id"]) == first["exercise"]


def test_two_store_instances_concurrent_same_request_save_once(tmp_path):
    path = tmp_path / "practice.sqlite3"
    stores = [ManualStudyStore(path), ManualStudyStore(path)]
    request = payload()
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda i: stores[i % 2].submit(request), range(20)))
    assert len({row["attempt"]["id"] for row in results}) == 1
    assert sum(not row["replayed"] for row in results) == 1
    assert stores[0].attempts()["total"] == 1


def test_workspace_files_do_not_share_exercise_or_request_ids(tmp_path):
    a = ManualStudyStore(tmp_path / "A" / "manual-study.sqlite3")
    b = ManualStudyStore(tmp_path / "B" / "manual-study.sqlite3")
    request = payload()
    first = a.submit(request, now=100)
    assert b.attempts()["total"] == 0
    with pytest.raises(ManualStudyNotFound):
        b.exercise(first["exercise"]["id"])
    assert b.submit(request, now=200)["attempt"]["id"] != first["attempt"]["id"]


@pytest.mark.parametrize(
    "rating,seconds", [("again", 600), ("hard", 86400), ("good", 259200), ("easy", 604800)]
)
def test_self_rating_schedules_only_manual_exercise(tmp_path, rating, seconds):
    store = ManualStudyStore(tmp_path / "practice.sqlite3")
    result = store.submit(payload(rating=rating, reflection="What I need to revisit"), now=100)
    assert result["exercise"]["due_at"] == 100 + seconds
    assert result["attempt"]["source"] == "self_assessment"
    assert store.summary(now=100 + seconds)["stats"]["due_count"] == 1


@pytest.mark.parametrize(
    "values",
    [
        {"question": "   "},
        {"answer": ""},
        {"reflection": "", "rating": "again"},
        {"reflection": " ", "rating": "hard"},
        {"question": "x" * 12001},
        {"answer": "x" * 40001},
        {"reflection": "x" * 12001},
        {"topic": "x" * 201},
        {"answer": "a\x00b"},
        {"exercise_id": uuid4()},
        {"expected_revision": 1},
        {"exercise_id": uuid4(), "expected_revision": True},
    ],
)
def test_text_and_reflection_contract(values):
    with pytest.raises(ValidationError):
        payload(**values)


@pytest.mark.parametrize(
    "date,zone,hours",
    [
        ("2026-03-08T12:00:00+00:00", "America/New_York", 23),
        ("2026-11-01T12:00:00+00:00", "America/New_York", 25),
        ("2026-10-30T12:00:00+00:00", "Asia/Macau", 24),
    ],
)
def test_local_day_bounds_include_dst(date, zone, hours):
    start, end = day_bounds(datetime.fromisoformat(date).timestamp(), zone)
    assert end - start == hours * 3600


def test_timezone_today_window_and_invalid_zone(tmp_path):
    now = datetime.fromisoformat("2026-10-30T01:00:00+00:00").timestamp()
    store = ManualStudyStore(tmp_path / "practice.sqlite3")
    store.submit(payload(), now=now)
    # Same instant is October 29 in New York, October 30 in Macau.
    compare = datetime.fromisoformat("2026-10-30T16:00:00+00:00").timestamp()
    assert store.summary("America/New_York", now=compare)["stats"]["today_count"] == 0
    assert store.summary("UTC", now=compare)["stats"]["today_count"] == 1
    with pytest.raises(ValueError, match="IANA"):
        store.summary("not/a-timezone", now=compare)
