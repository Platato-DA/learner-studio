"""Shared workspace mutation boundary for study writers and snapshots.

Lock order: workspace mutation lock, then notebook lock / SQLite transaction.
The same thread can nest the lock; other threads and processes serialize.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import os
from pathlib import Path
import stat
import threading
import time
from typing import Any


@dataclass
class _State:
    lock: Any = field(default_factory=threading.RLock)
    depth: int = 0
    descriptor: int | None = None


_guard = threading.Lock()
_states: dict[str, _State] = {}


def _after_fork() -> None:
    global _guard, _states
    for state in _states.values():
        if state.descriptor is not None:
            try:
                os.close(state.descriptor)
            except OSError:
                pass
    _guard = threading.Lock()
    _states = {}


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_after_fork)


def _file_lock(descriptor: int, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            if os.name == "nt":
                import msvcrt

                os.lseek(descriptor, 0, os.SEEK_SET)
                msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except (BlockingIOError, OSError):
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    "Study data is busy; retry after the current save finishes."
                ) from None
            time.sleep(0.02)


def _file_unlock(descriptor: int) -> None:
    if os.name == "nt":
        import msvcrt

        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(descriptor, fcntl.LOCK_UN)


@contextmanager
def study_data_lock(workspace_dir: Path, *, timeout: float = 30.0):
    """Hold the cooperative cross-process snapshot/write lock for this scope."""
    if not isinstance(timeout, (int, float)) or not 0 < timeout <= 300:
        raise ValueError("Lock timeout must be in (0, 300] seconds.")
    raw = Path(workspace_dir)
    if raw.is_symlink():
        raise ValueError("Study workspace cannot be a symbolic link.")
    root = raw.resolve()
    root.mkdir(parents=True, exist_ok=True)
    with _guard:
        state = _states.setdefault(str(root), _State())
    if not state.lock.acquire(timeout=timeout):
        raise TimeoutError("Study data is busy; retry after the current save finishes.")
    try:
        if state.depth == 0:
            flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(root / ".study-data.lock", flags, 0o600)
            try:
                if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                    raise ValueError("Invalid study lock file.")
                if os.name != "nt":
                    os.fchmod(descriptor, 0o600)
                if os.fstat(descriptor).st_size == 0:
                    os.write(descriptor, b"0")
                _file_lock(descriptor, timeout)
                state.descriptor = descriptor
            except BaseException:
                os.close(descriptor)
                raise
        state.depth += 1
        try:
            yield
        finally:
            state.depth -= 1
            if state.depth == 0:
                descriptor = state.descriptor
                state.descriptor = None
                assert descriptor is not None
                try:
                    _file_unlock(descriptor)
                finally:
                    os.close(descriptor)
    finally:
        state.lock.release()


workspace_mutation_lock = study_data_lock
