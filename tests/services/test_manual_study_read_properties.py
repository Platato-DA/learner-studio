"""Read-only workspace snapshots, including the schema saved by older releases."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
from unittest.mock import patch
from uuid import UUID

from hypothesis import given, settings
from hypothesis import strategies as st
import pytest

from deeptutor.services.manual_study.models import AttemptRequest
from deeptutor.services.manual_study.store import ManualStudyNotFound, ManualStudyStore


def _read(store, operation):
    if operation == "exercises":
        return store.exercises()["total"]
    if operation == "attempts":
        return store.attempts()["total"]
    if operation == "summary":
        return store.summary()["stats"]["attempt_count"]
    with pytest.raises(ManualStudyNotFound):
        getattr(store, operation)(str(UUID(int=0)))
    return 0


_reads = st.lists(
    st.sampled_from(["exercises", "exercise", "attempts", "attempt", "summary"]),
    min_size=1,
    max_size=12,
)


@given(_reads)
@settings(max_examples=24, deadline=None)
def test_p10_empty_practice_library_never_creates_a_directory_or_database(operations):
    with tempfile.TemporaryDirectory() as temporary:
        library = Path(temporary) / "not-created"
        store = ManualStudyStore(library / "practice.sqlite3")
        with patch.object(sqlite3, "connect") as connect:
            assert [_read(store, operation) for operation in operations] == [0] * len(operations)
            connect.assert_not_called()
        assert not library.exists()


@given(_reads, st.integers(min_value=1, max_value=8))
@settings(max_examples=20, deadline=None)
def test_p10_practice_read_connections_are_readonly_and_always_close(operations, count):
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / "library" / "practice.sqlite3"
        store = ManualStudyStore(path)

        # Multiple normal first submissions share the workspace lock and publish one schema.
        def submit(index):
            store.submit(
                AttemptRequest(
                    request_id=UUID(int=index + 1),
                    topic="Lesson",
                    question=f"Problem {index}",
                    answer="Practice",
                    reflection="Revisit",
                    rating="good",
                )
            )

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(submit, range(count)))
        seen, closed, statements = [], [], []
        original = sqlite3.connect

        class ObservedConnection(sqlite3.Connection):
            def close(self):
                closed.append(id(self))
                super().close()

        def connect(target, *args, **options):
            assert options.get("uri") and str(target).endswith("?mode=ro")
            db = original(target, *args, **options, factory=ObservedConnection)
            seen.append(id(db))
            db.set_trace_callback(statements.append)
            return db

        with closing(original(path)) as observer:
            version = observer.execute("PRAGMA data_version").fetchone()
            with patch.object(sqlite3, "connect", side_effect=connect):
                for operation in operations:
                    assert _read(store, operation) == (
                        0 if operation in {"attempt", "exercise"} else count
                    )
            assert observer.execute("PRAGMA data_version").fetchone() == version
        assert len(seen) == len(operations) and seen == closed
        assert all(
            sql.lstrip().upper().startswith(("SELECT", "BEGIN", "PRAGMA TABLE_INFO"))
            for sql in statements
        )


def test_legacy_practice_snapshot_reads_before_any_schema_migration(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    with closing(sqlite3.connect(path)) as writer, writer:
        writer.executescript("""
            CREATE TABLE exercises(id TEXT PRIMARY KEY,topic,question,revision,due_at,last_attempt_id,attempt_count,updated_at);
            CREATE TABLE attempts(id TEXT PRIMARY KEY,request_id TEXT UNIQUE,payload_sha256,exercise_id,revision,topic,question,answer,reflection,rating,created_at,due_at,source,exercise_snapshot);
            INSERT INTO exercises VALUES('one','Lesson','Old problem',1,100,'first',1,0);
            INSERT INTO attempts VALUES('first','legacy','hash','one',1,'Lesson','Old problem','answer','','good',0,100,'self_assessment','{}');
        """)
    store = ManualStudyStore(path)
    original = path.read_bytes()
    assert store.exercise("one")["status"] == "active"
    assert store.attempt("first")["tags"] == []
    assert store.exercises(status="due", now=200)["total"] == 1
    summary = store.summary("UTC", now=200)
    assert summary["stats"]["due_count"] == 1
    assert summary["due"][0]["id"] == "one" and summary["recent_attempts"][0]["id"] == "first"
    assert path.read_bytes() == original
    with closing(sqlite3.connect(path)) as observer:
        assert "metadata" not in [row[1] for row in observer.execute("PRAGMA table_info(attempts)")]
