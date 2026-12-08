"""P10: an attached SSE client also observes a restored file at the same revision."""

import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from hypothesis import given, settings
from hypothesis import strategies as st
import pytest

from deeptutor.api.routers import task_board as router
from deeptutor.services.task_board import CreateCard, TaskBoardStore


class TwoPolls:
    def __init__(self):
        self.polls = 0

    async def is_disconnected(self):
        self.polls += 1
        return self.polls > 2


@settings(max_examples=15, deadline=None)
@given(
    st.lists(st.text(alphabet="abc教数xyz", min_size=1, max_size=15), min_size=1, max_size=5),
    st.integers(min_value=0, max_value=3),
)
def test_open_event_stream_emits_the_restored_contents_at_an_equal_or_lower_revision(titles, extra):
    async def scenario(directory):
        live = TaskBoardStore(directory / "tasks.sqlite")
        other = TaskBoardStore(directory / "previous.sqlite")
        for title in titles:
            live.create(CreateCard(title="current " + title))
            other.create(CreateCard(title="restored " + title))
        for index in range(extra):
            live.create(CreateCard(title=f"newer {index}"))
        snapshot = directory / "restored.sqlite"
        with (
            closing(sqlite3.connect(other.path)) as source,
            closing(sqlite3.connect(snapshot)) as target,
        ):
            source.backup(target)
        with (
            patch.object(router, "get_task_board_store", return_value=live),
            patch.object(
                router, "revalidate_request_session", new=AsyncMock(return_value=True)
            ) as auth,
            patch.object(router.asyncio, "sleep", new=AsyncMock()),
        ):
            stream = (await router.board_events(TwoPolls(), None)).body_iterator
            try:
                old = json.loads((await anext(stream)).split("data: ", 1)[1])
                assert old["revision"] == len(titles) + extra
                if os.name == "nt":
                    with pytest.raises(PermissionError):
                        snapshot.replace(live.path)
                    await stream.aclose()
                    snapshot.replace(live.path)
                    stream = (await router.board_events(TwoPolls(), None)).body_iterator
                else:
                    snapshot.replace(live.path)
                event = await anext(stream, None)
                assert event is not None, "the open stream never emitted the replaced board"
                actual = json.loads(event.split("data: ", 1)[1])
                assert actual["revision"] == len(titles)
                event_id = str(len(titles)) if os.name == "nt" else f"restored-{len(titles)}"
                assert event.startswith(f"id: {event_id}\n")
                assert sorted(row["title"] for row in actual["cards"]) == sorted(
                    "restored " + t for t in titles
                )
                assert auth.await_count == 2
            finally:
                await stream.aclose()
        assert live._reader is None

    with TemporaryDirectory() as directory:
        asyncio.run(scenario(Path(directory)))
