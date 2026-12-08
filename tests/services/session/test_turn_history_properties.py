"""Shrinkable checks for the historical learner-visible turn failures."""

import asyncio
from contextlib import ExitStack
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from hypothesis import given, settings
from hypothesis import strategies as st
import pytest

from deeptutor.core.stream import StreamEvent, StreamEventType
from deeptutor.runtime import launcher
from deeptutor.runtime.coordination.memory import MemoryCoordinator
from deeptutor.runtime.coordination.recovery import TurnRecoveryService
from deeptutor.services.llm.error_mapping import map_error, public_turn_error
from deeptutor.services.llm.exceptions import LLMConfigError
from deeptutor.services.session.sqlite_store import SQLiteSessionStore
from deeptutor.services.session.turn_runtime import TurnRuntimeManager
from tests.services.session.test_capability_routing import _configure_runtime

chunk = st.text(alphabet="abc中文Δ123", min_size=1, max_size=10)


@settings(max_examples=35, deadline=None)
@given(st.sampled_from(["unset", 401, 403, 429, "timeout"]), chunk)
def test_provider_failure_has_safe_distinct_remedy(failure, body):
    """P0-03/P1-15. Unknown provider detail must stay out of the public event."""
    marker = "PROVIDER_DETAIL_" + body
    raw = json.dumps({"error": {"message": marker}})
    if failure == "unset":
        exc = LLMConfigError(raw)
        code, words = "llm_not_configured", "Settings"
    elif failure == "timeout":
        exc = TimeoutError(raw)
        code, words = "timeout", "timed out"
    else:
        exc = RuntimeError(raw)
        exc.status_code = failure
        code, words = (
            ("rate_limited", "rate limiting") if failure == 429 else ("auth_failed", "credentials")
        )
    mapped = map_error(exc, "fixture")
    assert mapped.error_code == code
    visible = public_turn_error(mapped)
    assert words in visible
    assert marker not in visible and "network" not in visible.lower()


@settings(max_examples=16, deadline=None)
@given(st.lists(chunk, max_size=4), st.integers(1, 3))
def test_empty_stream_fails_and_stopping_preserves_every_received_chunk(chunks, stop_clicks):
    """P1-09/P1-18. Exercise actual turn admission, replay, stop and reopened SQLite."""
    with TemporaryDirectory() as temp, pytest.MonkeyPatch.context() as patch:
        root = Path(temp)
        _configure_runtime(patch, {"global_enabled": False}, root)

        class FixtureStream:
            async def handle(self, context):
                for part in chunks:
                    yield StreamEvent(
                        type=StreamEventType.CONTENT,
                        content=part,
                        metadata={"call_kind": "llm_final_response"},
                    )
                if chunks:
                    await asyncio.Event().wait()
                yield StreamEvent(type=StreamEventType.DONE, source="chat", metadata={})

        patch.setattr("deeptutor.runtime.orchestrator.ChatOrchestrator", FixtureStream)
        asyncio.run(_exercise_turn(root / "turn.db", chunks, stop_clicks))


async def _exercise_turn(path, chunks, stop_clicks):
    runtime = TurnRuntimeManager(SQLiteSessionStore(path))
    try:
        session, turn = await runtime.start_turn(
            {"type": "start_turn", "content": "Question", "capability": "chat", "language": "en"}
        )
        received = []
        terminal = []
        async with asyncio.timeout(4):
            async for event in runtime.subscribe_turn(turn["id"], after_seq=0):
                if event["type"] == "content":
                    received.append(event["content"])
                    if len(received) == len(chunks):
                        await asyncio.gather(
                            *(runtime.cancel_turn(turn["id"]) for _ in range(stop_clicks))
                        )
                if event["type"] == "done":
                    terminal.append(event["metadata"])
        assert received == chunks
        assert len(terminal) == 1
        fresh = SQLiteSessionStore(path)
        row = await fresh.get_turn(turn["id"])
        assert terminal[0]["status"] == row["status"] == ("cancelled" if chunks else "failed")
        data = await fresh.get_session_with_messages(session["id"])
        answers = [item["content"] for item in data["messages"] if item["role"] == "assistant"]
        if chunks:
            assert answers == ["".join(chunks)]
        else:
            assert row["failure_code"] == "empty_visible_answer" and row["retryable"]
            assert all(answer.strip() for answer in answers)
    finally:
        await runtime.close()


@settings(max_examples=16, deadline=None)
@given(st.lists(st.booleans(), min_size=1, max_size=5), st.integers(2, 5))
def test_restart_recovers_only_unowned_turns_and_admits_one_writer(owned, contenders):
    """P1-16. Reopen the store, sweep twice and race independent database connections."""

    async def run(path):
        store = SQLiteSessionStore(path)
        coordinator = MemoryCoordinator()
        turns = []
        for keep in owned:
            session = await store.ensure_session()
            turn = await store.begin_turn(session["id"], capability="chat")
            if keep:
                assert await coordinator.acquire_turn(turn["id"], session["id"], "live-worker")
            turns.append((session, turn, keep))
        recovered = SQLiteSessionStore(path)
        sweep = TurnRecoveryService(coordinator, recovered)
        assert await sweep.recover_unowned_once() == owned.count(False)
        assert await sweep.recover_unowned_once() == 0
        for session, turn, keep in turns:
            row = await recovered.get_turn(turn["id"])
            events = await recovered.get_turn_events(turn["id"])
            assert bool(await recovered.get_active_turn(session["id"])) == keep
            assert sum(event["type"] == "done" for event in events) == int(not keep)
            if not keep:
                assert row["status"] == "failed" and row["retryable"]
            writers = [SQLiteSessionStore(path) for _ in range(contenders)]
            admissions = await asyncio.gather(
                *(writer.begin_turn(session["id"], capability="chat") for writer in writers),
                return_exceptions=True,
            )
            assert sum(isinstance(item, dict) for item in admissions) == int(not keep)
            assert all(isinstance(item, (dict, RuntimeError)) for item in admissions)

    with TemporaryDirectory() as temp:
        asyncio.run(run(Path(temp) / "turn.db"))


@settings(max_examples=12, deadline=None)
@given(st.integers(30, 140), chunk)
def test_hung_turn_obeys_total_deadline_after_reloading_the_session(milliseconds, prompt):
    """P1-16. A hanging injected model hits the configured clock and leaves a retryable receipt."""
    seconds = milliseconds / 1000

    async def run(database):
        runtime = TurnRuntimeManager(SQLiteSessionStore(database))
        try:
            started = time.monotonic()
            session, turn = await runtime.start_turn(
                {"type": "start_turn", "content": prompt, "capability": "chat", "language": "en"}
            )
            async with asyncio.timeout(4):
                journal = [event async for event in runtime.subscribe_turn(turn["id"], after_seq=0)]
            assert time.monotonic() - started >= seconds * 0.9
            assert [
                event["metadata"]["status"] for event in journal if event["type"] == "done"
            ] == ["failed"]
            terminal = [
                event
                for event in journal
                if event["type"] == "error" and event["metadata"].get("turn_terminal")
            ]
            assert len(terminal) == 1 and terminal[0]["metadata"]["error_code"] == "turn_timeout"
            reopened = SQLiteSessionStore(database)
            receipt = await reopened.get_turn(turn["id"])
            assert receipt["failure_code"] == "turn_timeout" and receipt["retryable"]
            assert await reopened.get_active_turn(session["id"]) is None
        finally:
            await runtime.close()

    with TemporaryDirectory() as temp, pytest.MonkeyPatch.context() as patch:
        root = Path(temp)
        _configure_runtime(
            patch, {"global_enabled": False, "hang": True, "turn_timeout_seconds": seconds}, root
        )
        asyncio.run(run(root / "timer.db"))


_PID_WORKER = """
from pathlib import Path
import os
import sys
from deeptutor.runtime.launcher import launcher_pid_path, write_launcher_pid, cleanup_launcher_pid
path = launcher_pid_path(Path(sys.argv[1]))
for line in sys.stdin:
    if line.strip() == "publish":
        write_launcher_pid(path, os.getpid())
    elif line.strip() == "cleanup":
        cleanup_launcher_pid(path, os.getpid())
    else:
        raise ValueError("unknown test command")
    print(os.getpid(), flush=True)
"""


@settings(max_examples=10, deadline=None)
@given(st.lists(st.tuples(st.integers(0, 1), st.sampled_from(["publish", "cleanup"])), max_size=12))
def test_launcher_pid_file_keeps_the_current_owner_through_handoffs(steps):
    """P1-16. Two actual child OS processes publish and clean up only their own tmp runtime PID."""
    with TemporaryDirectory() as temp, ExitStack() as stack:
        path = launcher.launcher_pid_path(Path(temp))
        assert path == Path(temp) / "data" / "user" / "launcher.pid"
        processes = [
            stack.enter_context(
                subprocess.Popen(
                    [sys.executable, "-c", _PID_WORKER, temp],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                    cwd=Path(__file__).resolve().parents[3],
                )
            )
            for _ in range(2)
        ]
        owner = None
        for index, action in [(0, "publish"), (1, "publish"), (0, "cleanup"), *steps]:
            process = processes[index]
            process.stdin.write(action + "\n")
            process.stdin.flush()
            assert int(process.stdout.readline()) == process.pid
            if action == "publish":
                owner = process.pid
            elif owner == process.pid:
                owner = None
            assert launcher.read_launcher_pid(path) == owner
            assert path.exists() == bool(owner)
        for process in processes:
            process.stdin.close()
            assert process.wait(timeout=3) == 0
