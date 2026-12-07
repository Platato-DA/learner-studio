"""The rows a student's conversations and review schedule live in.

These tests build the real schema (the session store's own ``_initialize``) so
the deletion runs against the tables production writes, not a stand-in: the
point is that a delete removes what a turn wrote, including the events.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from deeptutor.services import learning_records as records
from deeptutor.services.session.sqlite_store import SQLiteSessionStore


@pytest.fixture()
def db_path(tmp_path) -> Path:
    path = tmp_path / "chat_history.db"
    SQLiteSessionStore(path)
    return path


def _write_conversation(
    db_path: Path, *, session_id: str = "s1", status: str = "completed"
) -> None:
    import sqlite3

    connection = sqlite3.connect(str(db_path))
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            "INSERT INTO sessions (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (session_id, "Why the sky is blue", 1.0, 2.0),
        )
        connection.execute(
            "INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (session_id, "user", "why?", 1.5),
        )
        connection.execute(
            "INSERT INTO turns (id, session_id, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            ("t1", session_id, status, 1.5, 2.0),
        )
        connection.execute(
            "INSERT INTO turn_events (turn_id, seq, type, content, timestamp, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            ("t1", 1, "content", "because of Rayleigh scattering", 1.6, 1.6),
        )
        connection.commit()
    finally:
        connection.close()


def _write_review(db_path: Path) -> None:
    import sqlite3

    connection = sqlite3.connect(str(db_path))
    try:
        connection.execute(
            "INSERT INTO notebook_entries"
            " (origin_ref, question_id, question, created_at, updated_at)"
            " VALUES ('p1', 'qid-1', 'q?', 1.0, 1.0)"
        )
        # The schema's own trigger schedules the review; writing it by hand
        # would test a row this code never sees in production.
        connection.commit()
        assert connection.execute("SELECT COUNT(*) FROM practice_review_state").fetchone()[0] == 1
    finally:
        connection.close()


def test_counts_report_what_a_turn_left_behind(db_path):
    _write_conversation(db_path)
    _write_review(db_path)

    counts = records.record_counts(db_path)

    assert counts == {"conversations": 1, "practice_review": 1}
    assert records.conversation_rows(db_path) == {
        "turn_events": 1,
        "turns": 1,
        "turn_submissions": 0,
        "messages": 1,
        "sessions": 1,
    }


def test_a_missing_database_counts_as_nothing_rather_than_an_error(tmp_path):
    missing = tmp_path / "never-created.db"

    assert records.record_counts(missing) == {"conversations": 0, "practice_review": 0}
    assert records.delete_conversations(missing) == {"sessions": 0}
    assert records.running_turn_ids(missing) == []


def test_deleting_conversations_removes_the_turn_events_too(db_path):
    _write_conversation(db_path)

    removed = records.delete_conversations(db_path)

    assert removed["sessions"] == 1
    assert removed["messages"] == 1
    assert removed["turns"] == 1
    assert removed["turn_events"] == 1
    assert records.conversation_rows(db_path) == {
        "turn_events": 0,
        "turns": 0,
        "turn_submissions": 0,
        "messages": 0,
        "sessions": 0,
    }


def test_deleting_the_review_schedule_keeps_the_notebook_entry(db_path):
    _write_review(db_path)

    removed = records.delete_practice_review(db_path)

    assert removed == {"practice_review_state": 1, "practice_review_events": 0}
    import sqlite3

    connection = sqlite3.connect(str(db_path))
    try:
        assert connection.execute("SELECT COUNT(*) FROM notebook_entries").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM practice_review_state").fetchone()[0] == 0
    finally:
        connection.close()


def test_a_running_turn_is_named_before_anything_is_removed(db_path):
    _write_conversation(db_path, status="running")

    assert records.running_turn_ids(db_path) == ["t1"]


def test_the_receipt_is_json_serialisable(db_path):
    _write_conversation(db_path)
    _write_review(db_path)

    payload = {
        "conversations": records.delete_conversations(db_path),
        "practice_review": records.delete_practice_review(db_path),
    }

    assert json.loads(json.dumps(payload))["conversations"]["sessions"] == 1
