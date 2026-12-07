"""P10: snapshot purity, interleaved operations and SSE revision visibility."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest.mock import patch

from hypothesis import given, settings
from hypothesis import strategies as st
import pytest

from deeptutor.services.task_board import CreateCard, TaskBoardStore, UpdateCard


@settings(max_examples=35, deadline=None)
@given(st.lists(st.sampled_from(("create", "read", "poll")), min_size=1, max_size=16))
def test_interleaved_clients_never_write_from_reads(operations):
    with TemporaryDirectory() as directory:
        path = Path(directory) / "board.sqlite"
        reader = TaskBoardStore(path)
        reader.create(CreateCard(title="seed"))
        with reader.revision_poll() as poll_revision:

            def perform(item):
                index, op = item
                store = TaskBoardStore(path)
                if op == "create":
                    return store.create(CreateCard(title=f"task {index}")).revision
                if op == "read":
                    board = store.read()
                    assert len(board.cards) == board.revision
                    return board.revision
                return poll_revision()

            with ThreadPoolExecutor(max_workers=5) as workers:
                results = list(workers.map(perform, enumerate(operations)))
            expected = 1 + operations.count("create")
            assert all(1 <= revision <= expected for revision in results)
            assert poll_revision() == reader.revision() == expected

        sql = []
        connect = sqlite3.connect

        def capture(*args, **kwargs):
            conn = connect(*args, **kwargs)
            conn.set_trace_callback(sql.append)
            return conn

        with closing(connect(path)) as observer:
            assert observer.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
            before = observer.execute("PRAGMA data_version").fetchone()
            with patch("deeptutor.services.task_board.sqlite3.connect", capture):
                assert reader.read().revision == reader.revision() == expected
                with reader.revision_poll() as poll:
                    assert poll() == expected
            assert before == observer.execute("PRAGMA data_version").fetchone()
            assert sql and all(
                statement.split()[0].upper() in {"BEGIN", "SELECT"} for statement in sql
            )


@settings(max_examples=20, deadline=None)
@given(st.lists(st.text(alphabet="aAZ2标记讨论", min_size=1, max_size=16), min_size=1, max_size=8))
def test_live_api_cache_observes_another_connection_and_releases_last_handle(titles):
    with TemporaryDirectory() as directory:
        path = Path(directory) / "board.sqlite"
        store = TaskBoardStore(path)
        other = TaskBoardStore(path)
        task = other.create(CreateCard(title="initial")).created_card_id
        with store.revision_poll(), store.revision_poll() as poll:
            for title in titles:
                other.update(task, UpdateCard(title=title))
                payload = json.loads(store.read_json())
                assert payload["revision"] == poll()
                assert payload["cards"][0]["title"] == title
                mutable = store.read()
                mutable.cards[0].title = "client-side edit"
                assert json.loads(store.read_json())["cards"][0]["title"] == title
            reader = store._reader
        assert reader is not None
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            reader.execute("SELECT 1")
        assert store._snapshot_json == ""
        assert store.revision() == other.revision()


def test_read_session_tracks_replacement_at_the_same_revision(tmp_path):
    path = tmp_path / "board.sqlite"
    store = TaskBoardStore(path)
    store.create(CreateCard(title="before"))
    successor = TaskBoardStore(tmp_path / "next.sqlite")
    successor.create(CreateCard(title="after"))
    with store.revision_poll():
        assert json.loads(store.read_json())["cards"][0]["title"] == "before"
        if os.name == "nt":
            with pytest.raises(PermissionError):
                successor.path.replace(path)
        else:
            successor.path.replace(path)
            assert json.loads(store.read_json())["cards"][0]["title"] == "after"
    if os.name == "nt":
        successor.path.replace(path)
        assert json.loads(store.read_json())["cards"][0]["title"] == "after"
