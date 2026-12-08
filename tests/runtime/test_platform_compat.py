from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
from types import SimpleNamespace

import pytest

from deeptutor.runtime import launcher
from deeptutor.services import office_preview
import deeptutor.services.study_backup.locking as study_locking
import deeptutor.services.workspace.catalog as workspace_catalog


class _OsAs:
    """Delegate to the real os module while simulating another os.name."""

    def __init__(self, name: str) -> None:
        self.name = name

    def __getattr__(self, item: str):
        return getattr(os, item)


def test_study_data_lock_uses_msvcrt_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[int, int]] = []
    fake_msvcrt = SimpleNamespace(
        LK_NBLCK=301,
        LK_UNLCK=302,
        locking=lambda _fileno, mode, length: calls.append((mode, length)),
    )
    monkeypatch.setattr(study_locking, "os", _OsAs("nt"))
    monkeypatch.setitem(sys.modules, "msvcrt", fake_msvcrt)

    with study_locking.study_data_lock(tmp_path / "workspace", timeout=1):
        assert calls == [(fake_msvcrt.LK_NBLCK, 1)]

    assert calls == [(fake_msvcrt.LK_NBLCK, 1), (fake_msvcrt.LK_UNLCK, 1)]


def test_workspace_migration_probe_never_uses_destructive_windows_os_kill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.path_service import PathService
    from deeptutor.services.workspace import ContentWorkspaceService
    from deeptutor.services.workspace import service as workspace_service_module

    paths = PathService(workspace_root=tmp_path / "runtime")
    paths.ensure_all_directories()
    monkeypatch.setattr(workspace_service_module, "get_path_service", lambda: paths)
    service = ContentWorkspaceService()
    service.list_workspaces()

    migration = {"id": "migration", "pid": 4321, "host": socket.gethostname()}
    with service._catalog_connection() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO metadata VALUES ('migration', ?)",
            (json.dumps(migration),),
        )

    class NoOsKill(_OsAs):
        @staticmethod
        def kill(*_args: object) -> None:
            pytest.fail("os.kill(pid, 0) terminates the process on Windows")

    probes: list[int] = []
    monkeypatch.setattr(workspace_catalog, "os", NoOsKill("nt"))
    monkeypatch.setattr(
        workspace_catalog,
        "is_process_alive",
        lambda pid: probes.append(pid) or False,
        raising=False,
    )

    service.assert_available()

    assert probes == [4321]
    assert service._catalog_metadata("migration") is None


def test_office_preview_windows_timeout_kills_only_the_child_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    popen_kwargs: dict[str, object] = {}
    killed: list[int] = []

    class TimeoutProcess:
        pid = 4321

        def __init__(self, command: list[str], **kwargs: object) -> None:
            popen_kwargs.update(kwargs)
            self.command = command
            self.returncode: int | None = None
            self._first = True

        def communicate(self, timeout: float | None = None):
            if self._first:
                self._first = False
                raise subprocess.TimeoutExpired(cmd=self.command, timeout=timeout)
            return b"", b""

        def kill(self) -> None:
            killed.append(self.pid)

    class WindowsOfficeOs(_OsAs):
        @staticmethod
        def killpg(*_args: object) -> None:
            pytest.fail("os.killpg is not available on Windows")

    monkeypatch.setattr(office_preview, "os", WindowsOfficeOs("nt"))
    monkeypatch.setattr(office_preview.subprocess, "Popen", TimeoutProcess)

    with pytest.raises(office_preview.OfficePreviewTimeout):
        office_preview._render_sync(
            b"docx bytes",
            ".docx",
            tmp_path / "cache",
            "synthetic-key",
            "soffice",
        )

    assert popen_kwargs["start_new_session"] is False
    assert killed == [4321]


def test_windows_kill_signal_fallback_is_distinct_from_graceful_sigterm() -> None:
    fallback = launcher._FallbackKillSignal(9)

    assert fallback != signal.SIGTERM
    assert fallback == 9
    assert fallback.name == "SIGKILL"
