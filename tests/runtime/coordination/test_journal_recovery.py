# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
from __future__ import annotations

import asyncio

import pytest

from deeptutor.runtime.coordination import MemoryCoordinator
from deeptutor.runtime.coordination.journal import TurnEventJournal
from deeptutor.runtime.coordination.recovery import TurnRecoveryService
from deeptutor.services.session.sqlite_store import SQLiteSessionStore


@pytest.mark.asyncio
async def test_journal_publishes_first_then_flushes_terminal_batch(tmp_path) -> None:
    repository = SQLiteSessionStore(tmp_path / "turns.db")
    session = await repository.ensure_session(None)
    coordinator = MemoryCoordinator()
    lease = await coordinator.acquire_turn("turn-a", session["id"], "worker-a")
    assert lease is not None
    await repository.begin_turn(
        session["id"],
        "chat",
        turn_id=lease.turn_id,
        owner_id=lease.owner_id,
        fencing_token=lease.fencing_token,
    )
    journal = TurnEventJournal(
        coordinator,
        repository,
        lease,
        batch_size=10,
        flush_interval_seconds=60,
    )

    published = await journal.publish({"type": "content", "content": "hello"})
    assert (await coordinator.read_events(lease.turn_id))[0] == published
    assert await repository.get_events(lease.turn_id) == []

    await journal.flush_terminal()
    assert (await repository.get_events(lease.turn_id))[0]["content"] == "hello"


@pytest.mark.asyncio
async def test_recovery_preserves_unflushed_events_and_marks_retryable_failure(tmp_path) -> None:
    repository = SQLiteSessionStore(tmp_path / "turns.db")
    session = await repository.ensure_session(None)
    coordinator = MemoryCoordinator(lease_ttl_seconds=0.01)
    lease = await coordinator.acquire_turn("turn-a", session["id"], "worker-a")
    assert lease is not None
    await repository.begin_turn(
        session["id"],
        "chat",
        turn_id=lease.turn_id,
        owner_id=lease.owner_id,
        fencing_token=lease.fencing_token,
    )
    await coordinator.publish_event(lease.turn_id, {"type": "content", "content": "survives"})
    await asyncio.sleep(0.02)

    recovery = TurnRecoveryService(coordinator, repository)
    assert await recovery.recover_once() == 1

    turn = await repository.get_turn(lease.turn_id)
    assert turn is not None
    assert turn["status"] == "failed"
    assert turn["failure_code"] == "worker_lost"
    assert turn["retryable"] is True
    assert (await repository.get_events(lease.turn_id))[0]["content"] == "survives"
    assert await coordinator.list_expired_turn_ids() == []


@pytest.mark.asyncio
async def test_wrong_user_repository_does_not_acknowledge_expired_turn(tmp_path) -> None:
    owner_repository = SQLiteSessionStore(tmp_path / "owner.db")
    other_repository = SQLiteSessionStore(tmp_path / "other.db")
    session = await owner_repository.ensure_session(None)
    coordinator = MemoryCoordinator(lease_ttl_seconds=0.01)
    lease = await coordinator.acquire_turn("turn-scoped", session["id"], "worker-a")
    assert lease is not None
    await owner_repository.begin_turn(
        session["id"],
        "chat",
        turn_id=lease.turn_id,
        owner_id=lease.owner_id,
        fencing_token=lease.fencing_token,
    )
    await asyncio.sleep(0.02)

    assert await TurnRecoveryService(coordinator, other_repository).recover_once() == 0
    assert await coordinator.list_expired_turn_ids() == [lease.turn_id]

    assert await TurnRecoveryService(coordinator, owner_repository).recover_once() == 1
    assert await coordinator.list_expired_turn_ids() == []


@pytest.mark.asyncio
async def test_startup_sweep_fails_only_leaseless_active_turns(tmp_path) -> None:
    repository = SQLiteSessionStore(tmp_path / "turns.db")
    session = await repository.ensure_session(None)
    coordinator = MemoryCoordinator()
    await repository.begin_turn(
        session["id"],
        "chat",
        turn_id="orphaned-running",
        owner_id="crashed-worker",
        fencing_token=1,
    )
    await repository.append_turn_event(
        "orphaned-running", {"type": "content", "content": "The saved partial response"}
    )
    [partial] = await repository.get_events("orphaned-running")
    live_session = await repository.ensure_session(None)
    lease = await coordinator.acquire_turn("live-turn", live_session["id"], "worker-a")
    assert lease is not None
    await repository.begin_turn(
        live_session["id"],
        "chat",
        turn_id=lease.turn_id,
        owner_id=lease.owner_id,
        fencing_token=lease.fencing_token,
    )

    recovery = TurnRecoveryService(coordinator, repository)
    assert await recovery.recover_unowned_once() == 1

    orphaned = await repository.get_turn("orphaned-running")
    assert orphaned is not None
    assert orphaned["status"] == "failed"
    assert orphaned["failure_code"] == "worker_lost"
    assert orphaned["retryable"] is True
    assert "interrupted" in orphaned["error"]
    events = await repository.get_events("orphaned-running")
    assert events[0] == partial
    assert [event["seq"] for event in events] == [1, 2, 3]
    assert [event["type"] for event in events] == ["content", "error", "done"]
    assert any(
        event["type"] == "done" and event["metadata"]["status"] == "failed" for event in events
    )

    live = await repository.get_turn(lease.turn_id)
    assert live is not None
    assert live["status"] == "running"
    assert await repository.get_events(lease.turn_id) == []
    assert await recovery.recover_unowned_once() == 0
    assert await repository.get_events("orphaned-running") == events


@pytest.mark.asyncio
async def test_failed_recovery_write_rolls_back_terminal_events_before_retry(tmp_path, monkeypatch):
    repository = SQLiteSessionStore(tmp_path / "turns.db")
    session = await repository.ensure_session(None)
    turn = await repository.begin_turn(session["id"], "chat")
    turn_id = turn["id"]
    await repository.append_turn_event(turn_id, {"type": "content", "content": "partial"})
    original = await repository.get_events(turn_id)
    append = repository._append_turn_events_sync

    def broken_append(*args, **kwargs):
        append(*args, **kwargs)
        raise OSError("simulated interrupted recovery write")

    monkeypatch.setattr(repository, "_append_turn_events_sync", broken_append)
    recovery = TurnRecoveryService(MemoryCoordinator(), repository)
    assert await recovery.recover_unowned_once() == 0
    assert (await repository.get_turn(turn_id))["status"] == "running"
    assert await repository.get_events(turn_id) == original
    monkeypatch.setattr(repository, "_append_turn_events_sync", append)

    assert await recovery.recover_unowned_once() == 1
    assert await recovery.recover_unowned_once() == 0
    assert [event["type"] for event in await repository.get_events(turn_id)] == [
        "content",
        "error",
        "done",
    ]
