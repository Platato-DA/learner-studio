# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
from __future__ import annotations

import asyncio

from hypothesis import given, settings
from hypothesis import strategies as st
import pytest

from deeptutor.runtime.background_leader import BackgroundLeaderSupervisor
from deeptutor.runtime.coordination import MemoryCoordinator


@pytest.mark.asyncio
async def test_only_one_supervisor_runs_services_and_successor_takes_over() -> None:
    coordinator = MemoryCoordinator(lease_ttl_seconds=0.08)
    running: set[str] = set()
    max_running = 0

    def callbacks(worker_id: str):
        async def start() -> None:
            nonlocal max_running
            running.add(worker_id)
            max_running = max(max_running, len(running))

        async def stop() -> None:
            running.discard(worker_id)

        return start, stop

    start_a, stop_a = callbacks("a")
    start_b, stop_b = callbacks("b")
    first = BackgroundLeaderSupervisor(
        coordinator,
        "a",
        start_callbacks=[start_a],
        stop_callbacks=[stop_a],
        renew_interval_seconds=0.02,
        election_interval_seconds=0.01,
    )
    second = BackgroundLeaderSupervisor(
        coordinator,
        "b",
        start_callbacks=[start_b],
        stop_callbacks=[stop_b],
        renew_interval_seconds=0.02,
        election_interval_seconds=0.01,
    )
    await first.start()
    await second.start()
    await asyncio.sleep(0.05)
    assert len(running) == 1
    assert max_running == 1

    leader = next(iter(running))
    await (first if leader == "a" else second).close()
    await asyncio.sleep(0.05)
    assert running == ({"b"} if leader == "a" else {"a"})
    assert max_running == 1

    await first.close()
    await second.close()


@pytest.mark.asyncio
async def test_background_commands_run_once_and_continue_after_leader_transfer() -> None:
    coordinator = MemoryCoordinator(lease_ttl_seconds=0.08)
    handled: list[tuple[str, str]] = []

    def callback(worker_id: str):
        async def handle(command) -> None:
            handled.append((worker_id, command.command_id))

        return handle

    first = BackgroundLeaderSupervisor(
        coordinator,
        "a",
        control_callback=callback("a"),
        renew_interval_seconds=0.02,
        election_interval_seconds=0.01,
    )
    second = BackgroundLeaderSupervisor(
        coordinator,
        "b",
        control_callback=callback("b"),
        renew_interval_seconds=0.02,
        election_interval_seconds=0.01,
    )
    await coordinator.submit_background_command("cron_reload", command_id="before")
    await first.start()
    await second.start()
    await asyncio.sleep(0.05)
    assert [command_id for _, command_id in handled] == ["before"]

    leader = await coordinator.leader_id()
    assert leader in {"a", "b"}
    await (first if leader == "a" else second).close()
    await asyncio.sleep(0.05)
    await coordinator.submit_background_command("cron_reload", command_id="after")
    await asyncio.sleep(0.05)

    assert [command_id for _, command_id in handled] == ["before", "after"]
    assert handled[-1][0] != leader
    await first.close()
    await second.close()


@pytest.mark.asyncio
async def test_slow_service_start_keeps_leader_lease_alive() -> None:
    coordinator = MemoryCoordinator(lease_ttl_seconds=0.05)
    started = asyncio.Event()
    release_start = asyncio.Event()
    contenders: list[str] = []

    async def slow_start() -> None:
        started.set()
        await release_start.wait()

    supervisor = BackgroundLeaderSupervisor(
        coordinator,
        "leader",
        start_callbacks=[slow_start],
        stop_callbacks=[lambda: asyncio.sleep(0)],
        renew_interval_seconds=0.01,
        election_interval_seconds=0.005,
    )
    await supervisor.start()
    await asyncio.wait_for(started.wait(), timeout=0.1)
    await asyncio.sleep(0.08)
    contender = await coordinator.acquire_leader("contender")
    if contender is not None:
        contenders.append(contender.owner_id)

    assert contenders == []
    assert await coordinator.leader_id() == "leader"

    release_start.set()
    await supervisor.close()


@pytest.mark.asyncio
@settings(max_examples=16, deadline=None)
@given(
    after_operation=st.integers(min_value=1, max_value=3),
    services=st.lists(
        st.text(alphabet="abcXY", min_size=1, max_size=8), min_size=1, max_size=5, unique=True
    ),
)
async def test_close_during_leadership_waiter_cleanup_releases_the_lease(
    after_operation, services
) -> None:
    coordinator = MemoryCoordinator(lease_ttl_seconds=1)
    started = []
    stopped = []

    def record(target, name):
        async def callback():
            target.append(name)

        return callback

    supervisor = BackgroundLeaderSupervisor(
        coordinator,
        "first",
        start_callbacks=[record(started, name) for name in services],
        stop_callbacks=[record(stopped, name) for name in services],
        recovery_callback=lambda: asyncio.sleep(0),
        renew_interval_seconds=0.02,
        election_interval_seconds=0.01,
    )
    cleanup_started = asyncio.Event()
    release_cleanup = asyncio.Event()
    completed_operations = 0

    class PausedWaiter(asyncio.Event):
        async def wait(self) -> bool:
            nonlocal completed_operations
            try:
                return await super().wait()
            except asyncio.CancelledError:
                completed_operations += 1
                if completed_operations == after_operation:
                    cleanup_started.set()
                    await release_cleanup.wait()
                raise

    # Hold the losing waiter's cleanup after startup, command drain, or recovery.
    supervisor._leadership_lost = PausedWaiter()
    await supervisor.start()
    owner = supervisor._task
    assert owner is not None
    await asyncio.wait_for(cleanup_started.wait(), timeout=1)
    closing = asyncio.create_task(supervisor.close())
    try:
        done, _ = await asyncio.wait({closing}, timeout=0.3)
        assert closing in done, "outer cancellation was swallowed while awaiting the child"
        await closing
        assert started == services and stopped == list(reversed(services))
        assert owner.done() and supervisor._heartbeat_task is None
        assert await coordinator.leader_id() is None
        successor = await coordinator.acquire_leader("successor")
        assert successor is not None and successor.owner_id == "successor"
        await coordinator.release_leader(successor)
    finally:
        # If the regression occurs, stop only this test's worker so pytest can report it.
        release_cleanup.set()
        if not owner.done():
            owner.cancel()
        await asyncio.gather(owner, closing, return_exceptions=True)
