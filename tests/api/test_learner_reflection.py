from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import learner_reflection
from deeptutor.api.routers.auth import require_learning_surface
from deeptutor.services import (
    course_practice,
    courses,
    study_methods,
    study_pages,
    study_retrospective,
)
from deeptutor.services.llm import config, factory
from deeptutor.services.path_service import PathService
from deeptutor.services.task_board import CreateCard, TaskBoardStore, UpdateCard

WEEK = {"week": "2025-01-06", "timezone": "America/New_York"}
ROOT = "/api/learner"


def _write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _timestamp(value: str) -> float:
    return datetime.fromisoformat(value).timestamp()


def _exercise(item_id: str, stamp: str, **fields: object) -> dict:
    return {"item_id": item_id, "attempt_at": stamp, **fields}


@pytest.fixture
def reflection(tmp_path, monkeypatch):
    paths = {key: PathService(tmp_path / key) for key in ("primary", "restored")}
    state = {"scope": "restored"}
    for module in (courses, course_practice, study_pages, study_retrospective):
        monkeypatch.setattr(module, "get_path_service", lambda: paths[state["scope"]])
    monkeypatch.setattr(study_retrospective, "current_workspace_id", lambda: state["scope"])
    monkeypatch.setattr(study_methods, "get_account_path_service", lambda: paths["primary"])
    board = TaskBoardStore(tmp_path / "board.sqlite3")
    monkeypatch.setattr(study_retrospective, "get_task_board_store", lambda **_: board)
    for key, path_service in paths.items():
        workspace = path_service.get_workspace_dir()
        _write(
            workspace / "courses" / "courses.json",
            {
                "courses": [
                    {
                        "id": "same-course",
                        "name": "Probability",
                        "created_at": 1,
                        "subject_family": "stem",
                        "syllabus": [
                            {
                                "id": "unit-a",
                                "title": "Conditional probability",
                                "position": 1,
                                "covered": True,
                            },
                            {
                                "id": "unit-b",
                                "title": "Independence",
                                "position": 2,
                                "covered": False,
                            },
                        ],
                    }
                ]
            },
        )
        practice = course_practice.CoursePracticeStore(workspace / "course-practice")
        file = practice.attempts_file("same-course")
        file.parent.mkdir(parents=True)
        rows = [
            _exercise(
                "private-primary", "2025-01-10T10:00:00+00:00", independent=True, verdict="correct"
            )
        ]
        if key == "restored":
            rows = [
                _exercise(
                    "answer-a",
                    "2025-01-06T16:30:00+00:00",
                    independent=True,
                    verdict="incorrect",
                    answer="learner answer",
                    expected="source answer",
                ),
                _exercise(
                    "answer-b", "2025-01-07T02:30:00+00:00", assisted=True, verdict="needs_review"
                ),
                _exercise(
                    "answer-b",
                    "2025-01-07T08:00:00+00:00",
                    independent=True,
                    verdict="correct",
                    review=True,
                    supersedes={"item_id": "answer-b", "attempt_at": "2025-01-07T02:30:00+00:00"},
                ),
                _exercise("legacy", "2025-01-08T13:00:00+00:00", verdict="correct"),
                _exercise(
                    "before-window",
                    "2025-01-06T02:30:00+00:00",
                    independent=True,
                    verdict="correct",
                ),
            ]
        file.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    app = FastAPI()
    app.include_router(learner_reflection.router, prefix=ROOT)
    app.dependency_overrides[require_learning_surface] = lambda: {"username": "learner"}
    return TestClient(app), paths, state, board


def test_report_counts_scoped_source_rows_and_preserves_original_assistance(reflection):
    client, paths, state, board = reflection
    workspace = paths["restored"].get_workspace_dir()
    page_id = "sp_" + "a" * 32
    _write(
        workspace / "study-pages" / f"{page_id}.json",
        {
            "format": 1,
            "id": page_id,
            "course_id": "same-course",
            "blocks": {
                "self_test": {
                    "attempts": {
                        "verified": {
                            "submitted_at": _timestamp("2025-01-09T18:00:00Z"),
                            "correct": True,
                            "revealed": False,
                        },
                        "revealed": {
                            "submitted_at": _timestamp("2025-01-09T18:05:00Z"),
                            "correct": True,
                            "revealed": True,
                        },
                        "unverified": {
                            "submitted_at": _timestamp("2025-01-09T18:10:00Z"),
                            "correct": None,
                            "revealed": False,
                        },
                    }
                }
            },
        },
    )
    manual = workspace / "manual-study" / "manual-study.sqlite3"
    manual.parent.mkdir()
    with closing(sqlite3.connect(manual)) as db, db:
        db.execute("CREATE TABLE attempts (created_at REAL)")
        db.execute("INSERT INTO attempts VALUES (?)", (_timestamp("2025-01-11T16:30:00Z"),))
    with closing(sqlite3.connect(paths["restored"].get_chat_history_db())) as db, db:
        db.executescript("""
            CREATE TABLE sessions (id TEXT, deleted_at REAL);
            INSERT INTO sessions VALUES ('live', NULL), ('deleted', 1);
            CREATE TABLE notebook_entries (id TEXT, session_id TEXT);
            INSERT INTO notebook_entries VALUES ('reviewed', 'live'), ('removed', 'deleted');
            CREATE TABLE practice_review_events (entry_id TEXT, reviewed_at REAL);
        """)
        db.executemany(
            "INSERT INTO practice_review_events VALUES (?, ?)",
            [
                ("reviewed", _timestamp("2025-01-12T17:30:00Z")),
                ("removed", _timestamp("2025-01-10T17:30:00Z")),
            ],
        )
    result = board.create_plan_cards(
        "same-course",
        workspace_id="restored",
        tz_name="America/New_York",
        items=[{"point_id": "point", "title": "Review", "due": "2025-01-07"}],
    )
    board.update(result["created_card_ids"][0], UpdateCard(status="done"))
    for scope, kind in (("primary", "exam"), ("restored", "coursework")):
        board.create(
            CreateCard(
                title="Unrelated", workspace_id=scope, kind=kind, due_at="2025-01-08T13:00:00Z"
            )
        )

    response = client.get(f"{ROOT}/retrospective", params=WEEK)
    assert response.status_code == 200
    data = response.json()
    assert (
        data["independent_cleared"],
        data["independent_attempts"],
        data["assisted_attempts"],
    ) == (1, 2, 2)
    assert (data["unknown_conditions"], data["review_count"]) == (3, 2)
    assert (data["due_plan_items"], data["completed_plan_items"]) == (1, 1)
    assert data["coverage"] == [
        {"course_id": "same-course", "course_name": "Probability", "covered": 1, "total": 2}
    ]
    assert data["days"][0] == {"date": "2025-01-06", "answers": 2, "reviews": 0}
    assert data["days"][1] == {"date": "2025-01-07", "answers": 0, "reviews": 1}
    assert data["days"][3] == {"date": "2025-01-09", "answers": 3, "reviews": 0}
    assert data["days"][4] == {"date": "2025-01-10", "answers": 0, "reviews": 0}
    got_dates = client.get(
        f"{ROOT}/study-activity",
        params={
            "start": "2025-01-06",
            "end": "2025-01-12",
            "timezone": WEEK["timezone"],
        },
    )
    assert got_dates.json()["activity_dates"] == data["activity_dates"]
    assert len(data["activity_dates"]) == 6

    state["scope"] = "primary"
    private = client.get(f"{ROOT}/retrospective", params=WEEK).json()
    assert private["activity_dates"] == ["2025-01-10"]
    assert private["independent_cleared"] == 1
    assert private["review_count"] == 0


def test_tagged_evidence_preview_requires_confirmation_to_save_and_exports_meaning(reflection):
    client, _, _, _ = reflection
    review = f"{ROOT}/retrospective"
    methods = f"{ROOT}/study-methods"
    report = client.get(review, params=WEEK).json()
    assert report["untagged_mistakes"] == 1
    assert report["suggestions"] == []
    body = {**WEEK, "reason": "condition"}
    assert client.put(f"{review}/reasons/missing", json=body).status_code == 404
    key = report["mistakes"][0]["attempt_key"]
    assert client.put(f"{review}/reasons/{key}", json=body).status_code == 204
    (suggestion,) = client.get(review, params=WEEK).json()["suggestions"]
    assert suggestion["count"] == 1
    assert suggestion["subject_family"] == "stem"
    action = f"{review}/suggestions/{suggestion['id']}/adopt"
    assert client.get(methods).json()["cards"] == []
    assert client.post(action, json={**WEEK, "confirmed": False}).status_code == 422
    assert client.get(methods).json()["cards"] == []
    body = {**WEEK, "confirmed": True, "text": "Write down the conditions first."}
    saved = client.post(action, json=body)
    assert saved.status_code == 201
    card = saved.json()
    assert card["evidence"]["count"] == 1
    assert client.post(action, json=body).json()["id"] == card["id"]
    assert (
        client.put(f"{review}/reasons/{key}", json={**WEEK, "reason": "concept"}).status_code == 204
    )
    assert client.post(action, json=body).status_code == 409

    assert client.put(methods, json={"teaching_style": "hint"}).json()["teaching_style"] == "hint"
    own = client.post(
        f"{methods}/cards", json={"subject_family": "general", "text": "Try one example."}
    ).json()
    edit = {"subject_family": "stem", "text": "Start with assumptions.", "revision": 1}
    path = f"{methods}/cards/{card['id']}"
    assert client.put(path, json=edit).json()["revision"] == 2
    assert client.put(path, json=edit).status_code == 409
    assert study_methods.method_preferences_for_subject("stem") == [edit["text"], own["text"]]
    assert study_methods.method_preferences_for_subject("humanities") == [own["text"]]
    exported = client.get(f"{methods}/export?format=skill")
    assert exported.headers["content-disposition"] == 'attachment; filename="SKILL.md"'
    assert exported.text.startswith("---\nname: my-study-methods\n")
    assert "`hint`" in exported.text and edit["text"] in exported.text
    assert "learner answer" not in exported.text
    assert client.delete(f"{path}?revision=1").status_code == 409
    assert client.delete(f"{path}?revision=2").status_code == 204
    assert len(client.get(methods).json()["cards"]) == 1


def test_review_matches_the_latest_submission_when_a_card_is_retried_in_one_second(reflection):
    client, paths, _, _ = reflection
    store = course_practice.CoursePracticeStore(
        paths["restored"].get_workspace_dir() / "course-practice"
    )
    stamp = "2025-01-06T16:30:00+00:00"
    rows = [
        _exercise(
            "same-item",
            stamp,
            attempt_id="first",
            independent=True,
            verdict="incorrect",
            answer="first",
        ),
        _exercise(
            "same-item",
            stamp,
            attempt_id="second",
            independent=True,
            verdict="incorrect",
            answer="second",
        ),
        _exercise("same-item", stamp, attempt_id="third", verdict="needs_review"),
        _exercise(
            "same-item",
            "2025-01-06T17:00:00+00:00",
            review=True,
            verdict="correct",
            supersedes={"item_id": "same-item", "attempt_at": stamp},
        ),
    ]
    store.attempts_file("same-course").write_text(
        "".join(json.dumps(row) + "\n" for row in rows),
        encoding="utf-8",
    )
    report = client.get(f"{ROOT}/retrospective", params=WEEK).json()
    assert report["independent_attempts"] == 2
    assert report["independent_cleared"] == 0
    assert report["unknown_conditions"] == 1
    assert report["review_count"] == 1
    assert {row["answer"] for row in report["mistakes"]} == {"first", "second"}
    assert len({row["attempt_key"] for row in report["mistakes"]}) == 2


def test_optional_ai_wording_is_single_request_with_no_material_or_writes(reflection, monkeypatch):
    client, _, _, _ = reflection
    review = f"{ROOT}/retrospective"
    key = client.get(review, params=WEEK).json()["mistakes"][0]["attempt_key"]
    client.put(f"{review}/reasons/{key}", json={**WEEK, "reason": "condition"})
    (suggestion,) = client.get(review, params=WEEK).json()["suggestions"]
    path = f"{review}/suggestions/{suggestion['id']}/phrase"
    monkeypatch.setattr(
        config,
        "get_llm_config",
        lambda: config.LLMConfig(
            binding="openai",
            provider_name="openai",
            model="gpt-4.1-mini",
            api_key="synthetic",  # pragma: allowlist secret
            base_url="http://test.invalid",
        ),
    )
    requests = []

    async def fake_complete(_config, **kwargs):
        requests.append(SimpleNamespace(**kwargs))
        return json.dumps(
            {
                "suggestion_id": suggestion["id"],
                "text": "Write the given conditions before you choose a method.",
            }
        )

    monkeypatch.setattr(factory, "complete_with_config", fake_complete)
    assert requests == []
    response = client.post(path, json={**WEEK, "language": "en"})
    assert response.json() == {
        "text": "Write the given conditions before you choose a method.",
        "source": "ai",
    }
    assert len(requests) == 1
    assert requests[0].single_request is True and requests[0].max_retries == 0
    assert "Recorded errors tagged condition: 1" in requests[0].prompt
    assert "learner answer" not in requests[0].prompt and "source answer" not in requests[0].prompt
    assert client.get(f"{ROOT}/study-methods").json()["cards"] == []

    async def invalid_reply(_config, **_kwargs):
        return json.dumps({"suggestion_id": "wrong", "text": "Try an example."})

    monkeypatch.setattr(factory, "complete_with_config", invalid_reply)
    assert client.post(path, json={**WEEK, "language": "en"}).json()["source"] == "local"


@pytest.mark.parametrize(
    "start,end,timezone",
    [
        ("2025-01-07", "2025-01-06", "UTC"),
        ("2025-01-01", "2026-01-03", "UTC"),
        ("2025-01-01", "2025-01-03", "invalid/zone"),
    ],
)
def test_invalid_activity_ranges_are_rejected(reflection, start, end, timezone):
    client, _, _, _ = reflection
    result = client.get(
        f"{ROOT}/study-activity", params={"start": start, "end": end, "timezone": timezone}
    )
    assert result.status_code == 400
