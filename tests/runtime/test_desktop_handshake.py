from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from deeptutor.runtime import launcher


class _FakeChild:
    def __init__(self, pid: int) -> None:
        self.pid = pid

    def poll(self) -> int | None:
        return None

    def wait(self, timeout: float | None = None) -> int:
        return 0


@pytest.fixture
def start_harness(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, object]:
    from deeptutor.services import config as config_module
    from deeptutor.services import setup as setup_module

    settings_dir = tmp_path / "data" / "user" / "settings"
    settings = config_module.LaunchSettings(
        backend_port=8001,
        frontend_port=3782,
        language="en",
        source="test",
        settings_dir=settings_dir,
        interface_json_path=settings_dir / "interface.json",
        system_json_path=settings_dir / "system.json",
    )
    harness: dict[str, object] = {
        "resolved_ports": (8001, 3782),
        "frontend_calls": [],
        "port_conflict_calls": [],
        "spawned": {},
        "terminated": [],
        "stdin_callbacks": [],
        "waited": [],
        "browser_opened": [],
    }

    monkeypatch.setattr(launcher, "_relax_console_encoding", lambda: None)
    monkeypatch.setattr(launcher, "_reset_runtime_singletons", lambda: None)
    monkeypatch.setattr(config_module, "ensure_runtime_settings_files", lambda: None)
    monkeypatch.setattr(config_module, "load_launch_settings", lambda _home: settings)
    monkeypatch.setattr(config_module, "load_system_settings", lambda: {"backend_workers": 1})
    monkeypatch.setattr(config_module, "export_runtime_settings_to_env", lambda **_kwargs: {})
    monkeypatch.setattr(config_module, "load_auth_settings", lambda: {"enabled": False})
    monkeypatch.setattr(config_module, "get_ws_max_size", lambda: 1024)
    monkeypatch.setattr(
        config_module,
        "get_runtime_settings_service",
        lambda: SimpleNamespace(settings_derived_keys=lambda: set()),
    )
    monkeypatch.setattr(setup_module, "init_user_directories", lambda _home: None)
    monkeypatch.setattr(launcher, "resolve_language", lambda: "en")
    monkeypatch.setattr(launcher, "print_banner", lambda **_kwargs: None)
    monkeypatch.setattr(launcher, "_log", lambda _message: None)
    monkeypatch.setattr(
        launcher,
        "_resolve_frontend",
        lambda *args, **kwargs: (
            harness["frontend_calls"].append((args, kwargs))
            or launcher.FrontendRuntime("source-production", ["node", "server.js"], tmp_path)
        ),
    )
    monkeypatch.setattr(launcher, "_detect_existing_source_frontend", lambda _runtime: None)

    def resolve_ports(**kwargs):
        harness["port_conflict_calls"].append(kwargs)
        return harness["resolved_ports"]

    monkeypatch.setattr(launcher, "_resolve_port_conflicts", resolve_ports)
    monkeypatch.setattr(launcher, "_install_signal_handlers", lambda _callback, **_kwargs: None)
    monkeypatch.setattr(launcher.atexit, "register", lambda _callback: None)
    monkeypatch.setattr(
        launcher,
        "_wait_for_http",
        lambda **kwargs: harness["waited"].append(kwargs),
    )
    monkeypatch.setattr(
        launcher,
        "_terminate",
        lambda process: harness["terminated"].append(process.name) if process else None,
    )
    monkeypatch.setattr(
        launcher,
        "_open_frontend_in_browser",
        lambda url: harness["browser_opened"].append(url),
    )
    monkeypatch.setattr(launcher, "_complete_restarted_update", lambda _home: False)

    def spawn(command, *, cwd, env, name, share_process_group=False):
        pid = 5101 if name == "backend" else 5102
        harness["spawned"][name] = {
            "command": command,
            "cwd": cwd,
            "env": env,
            "pid": pid,
            "share_process_group": share_process_group,
        }
        return launcher.ManagedProcess(name, _FakeChild(pid), None)

    monkeypatch.setattr(launcher, "_spawn", spawn)

    def watch_stdin(callback):
        harness["stdin_callbacks"].append(callback)
        return object()

    # The desktop seam does not exist in the regression version; raising=False
    # keeps this test pointed at behavior rather than at the helper's name.
    monkeypatch.setattr(launcher, "_watch_stdin_eof", watch_stdin, raising=False)
    return harness


@pytest.mark.parametrize("mode", ["desktop", "detach", "explicit"])
def test_start_rejects_same_port_before_launch(monkeypatch, tmp_path, start_harness, mode):
    from dataclasses import replace

    from deeptutor.services import config

    settings = config.load_launch_settings(tmp_path)
    if mode != "explicit":
        settings = replace(settings, frontend_port=settings.backend_port)
        monkeypatch.setattr(config, "load_launch_settings", lambda _home: settings)
    monkeypatch.setattr(
        launcher, "_launch_detached", lambda *_args, **_kwargs: pytest.fail("started worker")
    )
    monkeypatch.setattr(launcher, "_handoff_pending_update", lambda *_args, **_kwargs: True)
    ready_file = tmp_path / "desktop-ready.json"
    with pytest.raises(SystemExit, match="ports must be different"):
        launcher.start(
            tmp_path,
            desktop=mode == "desktop",
            detach=mode == "detach",
            port=settings.backend_port if mode == "explicit" else None,
            ready_file=ready_file if mode == "desktop" else None,
            open_browser=False,
        )
    assert not start_harness["frontend_calls"]
    assert not start_harness["spawned"]
    assert not ready_file.exists()


def test_desktop_ready_payload_file_and_stdin_shutdown(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    start_harness: dict[str, object],
) -> None:
    from deeptutor.services import local_auth

    start_harness["resolved_ports"] = (8123, 4567)
    ready_file = tmp_path / "desktop-ready.json"
    monkeypatch.setattr(local_auth, "rotate_local_bootstrap_token", lambda: "one-time-token")

    def close_stdin_after_ready(*_args, **_kwargs) -> bool:
        callbacks = start_harness["stdin_callbacks"]
        assert len(callbacks) == 1
        callbacks[0]("STDIN_EOF")
        return True

    monkeypatch.setattr(launcher, "_handoff_pending_update", close_stdin_after_ready)

    launcher.start(
        tmp_path,
        dev=True,
        open_browser=False,
        desktop=True,
        ready_file=ready_file,
    )

    ready_lines = [
        line
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("LEARNER_STUDIO_DESKTOP_READY ")
    ]
    assert len(ready_lines) == 1
    payload = json.loads(ready_lines[0].removeprefix("LEARNER_STUDIO_DESKTOP_READY "))

    assert payload["url"] == "http://127.0.0.1:4567"
    assert payload["backend_url"] == "http://127.0.0.1:8123"
    assert payload["frontend_port"] == 4567
    assert payload["backend_port"] == 8123
    assert payload["launcher_pid"] == os.getpid()
    assert payload["pids"] == {"backend": 5101, "frontend": 5102}
    assert start_harness["waited"][-1]["url"] == "http://127.0.0.1:4567/studio"
    assert start_harness["spawned"]["backend"]["share_process_group"] is True
    assert start_harness["spawned"]["frontend"]["share_process_group"] is True
    assert Path(payload["home"]) == tmp_path.resolve()

    bootstrap = payload["bootstrap_url"]
    assert bootstrap.startswith("http://127.0.0.1:4567/api/auth/local-bootstrap?")
    assert "next=/studio" in bootstrap
    query = parse_qs(urlsplit(bootstrap).query)
    assert query["token"] == ["one-time-token"]
    assert query["next"] == ["/studio"]

    assert json.loads(ready_file.read_text(encoding="utf-8")) == payload
    assert start_harness["browser_opened"] == []
    assert start_harness["terminated"] == ["backend", "frontend"]
    assert len(start_harness["stdin_callbacks"]) == 1
    assert all(kwargs.get("dev") is False for _args, kwargs in start_harness["frontend_calls"])
    assert start_harness["port_conflict_calls"]
    assert all(call.get("interactive") is False for call in start_harness["port_conflict_calls"])


def test_desktop_start_tolerates_banner_stdout_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    start_harness: dict[str, object],
) -> None:
    def fail_banner(**_kwargs: object) -> None:
        raise OSError(22, "Invalid argument")

    monkeypatch.setattr(launcher, "print_banner", fail_banner)
    monkeypatch.setattr(launcher, "_handoff_pending_update", lambda *_args, **_kwargs: True)
    ready_file = tmp_path / "desktop-ready.json"

    launcher.start(
        tmp_path,
        dev=True,
        open_browser=False,
        desktop=True,
        ready_file=ready_file,
    )

    assert ready_file.is_file()
    assert start_harness["spawned"]["backend"]
    assert start_harness["terminated"] == ["backend", "frontend"]


def test_desktop_start_tolerates_real_closed_text_stdout(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    start_harness: dict[str, object],
) -> None:
    from deeptutor.runtime.banner import print_banner as real_print_banner

    closed_stdout = (tmp_path / "closed-stdout.txt").open("w", encoding="utf-8")
    closed_stdout.close()
    monkeypatch.setattr(launcher.sys, "stdout", closed_stdout)
    monkeypatch.setattr(launcher, "print_banner", real_print_banner)
    monkeypatch.setattr(launcher, "_handoff_pending_update", lambda *_args, **_kwargs: True)
    ready_file = tmp_path / "desktop-ready.json"

    launcher.start(
        tmp_path,
        dev=True,
        open_browser=False,
        desktop=True,
        ready_file=ready_file,
    )

    assert ready_file.is_file()
    assert start_harness["spawned"]["backend"]
    assert start_harness["terminated"] == ["backend", "frontend"]


def test_non_desktop_no_browser_start_keeps_existing_contract(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    start_harness: dict[str, object],
) -> None:
    from deeptutor.services import local_auth

    monkeypatch.setattr(
        local_auth,
        "rotate_local_bootstrap_token",
        lambda: pytest.fail("non-desktop --no-browser must not mint a bootstrap token"),
    )
    monkeypatch.setattr(launcher, "_handoff_pending_update", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(launcher.sys, "stdin", SimpleNamespace(isatty=lambda: True))

    launcher.start(tmp_path, open_browser=False)

    output = capsys.readouterr().out
    assert "LEARNER_STUDIO_DESKTOP_READY " not in output
    assert start_harness["stdin_callbacks"] == []
    assert start_harness["browser_opened"] == []
    assert start_harness["spawned"]["backend"]["share_process_group"] is False
    assert start_harness["spawned"]["frontend"]["share_process_group"] is False
    assert all(call.get("interactive") is True for call in start_harness["port_conflict_calls"])


def test_stdin_eof_watch_requests_shutdown_when_parent_closes_pipe() -> None:
    read_fd, write_fd = os.pipe()
    reader = os.fdopen(read_fd, "rb", buffering=0)
    writer = os.fdopen(write_fd, "wb", buffering=0)
    reasons: list[str | None] = []
    thread = None
    try:
        thread = launcher._watch_stdin_eof(reasons.append, stream=reader)
        assert thread is not None
        assert reasons == []
        writer.close()
        thread.join(2)
    finally:
        if not reader.closed:
            reader.close()
        if not writer.closed:
            writer.close()

    assert thread is not None and not thread.is_alive()
    assert reasons == ["STDIN_EOF"]


def test_stdin_watch_allows_interpreter_shutdown_while_parent_keeps_pipe_open() -> None:
    script = (
        "import time;"
        "from deeptutor.runtime.launcher import _watch_stdin_eof;"
        "thread = _watch_stdin_eof(lambda reason: None);"
        "assert thread is not None;"
        "time.sleep(0.05)"
    )
    repo = Path(launcher.__file__).resolve().parents[2]
    process = subprocess.Popen(
        [sys.executable, "-c", script],
        cwd=repo,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        try:
            returncode = process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
            pytest.fail("stdin EOF watcher prevented interpreter shutdown")
    finally:
        if process.stdin is not None:
            process.stdin.close()

    assert process.stderr is not None
    stderr = process.stderr.read().decode("utf-8", errors="replace")
    assert returncode == 0
    assert "Fatal Python error" not in stderr


def test_forced_noninteractive_port_conflicts_never_prompt_and_shift_upward(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    occupied = {8001}
    monkeypatch.setattr(launcher.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(launcher, "_port_accepts_connection", lambda port: port in occupied)
    monkeypatch.setattr(launcher, "_port_listeners", lambda _port: [])
    monkeypatch.setattr(launcher, "_log", lambda _message: None)
    monkeypatch.setattr(
        "builtins.input",
        lambda *_args, **_kwargs: pytest.fail("desktop port selection must not prompt"),
    )

    assert launcher._resolve_port_conflicts(
        backend_port=8001,
        frontend_port=3782,
        check_frontend=True,
        settings_dir=tmp_path,
        interactive=False,
    ) == (8002, 3782)


def test_bootstrap_url_encoding_keeps_browser_default_and_desktop_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from deeptutor.services import local_auth

    monkeypatch.setattr(local_auth, "rotate_local_bootstrap_token", lambda: "token")

    browser_url = launcher._local_bootstrap_url("http://127.0.0.1:3000")
    desktop_url = launcher._local_bootstrap_url("http://127.0.0.1:3000", readable_next=True)

    assert "next=%2Fstudio" in browser_url
    assert "next=/studio" in desktop_url
    assert parse_qs(urlsplit(browser_url).query)["next"] == ["/studio"]
    assert parse_qs(urlsplit(desktop_url).query)["next"] == ["/studio"]


def test_desktop_option_combinations_fail_before_starting(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="--desktop cannot be combined with --detach"):
        launcher.start(tmp_path / "desktop-detach", desktop=True, detach=True)

    with pytest.raises(SystemExit, match="--ready-file requires --desktop"):
        launcher.start(
            tmp_path / "ready-without-desktop",
            ready_file=tmp_path / "ready.json",
        )


def test_non_desktop_browser_bootstrap_url_keeps_existing_encoded_shape(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    start_harness: dict[str, object],
) -> None:
    from deeptutor.services import local_auth

    monkeypatch.setattr(local_auth, "rotate_local_bootstrap_token", lambda: "token")
    monkeypatch.setattr(launcher, "_handoff_pending_update", lambda *_args, **_kwargs: True)

    launcher.start(tmp_path, open_browser=True)

    opened = start_harness["browser_opened"]
    assert len(opened) == 1
    assert "next=%2Fstudio" in opened[0]
    assert "next=/studio" not in opened[0]
