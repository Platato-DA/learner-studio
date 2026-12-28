"""Subprocess regressions for CLI runtime-home selection before logging starts."""

from __future__ import annotations

import os
from pathlib import Path
import site
import socket
import subprocess
import sys
import time

REPO = Path(__file__).resolve().parents[2]


def _snapshot(root: Path) -> dict[str, int]:
    return {
        str(path.relative_to(root)): path.stat().st_mtime_ns
        for path in root.rglob("*")
        if path.is_file()
    }


def _env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env.pop("DEEPTUTOR_HOME", None)
    # Runtime dependencies may live in the invoking interpreter's user site.
    # Keep that dependency location visible when a test substitutes HOME.
    pythonpath = [str(REPO)]
    user_site = site.getusersitepackages()
    if Path(user_site).is_dir():
        pythonpath.append(user_site)
    env["PYTHONPATH"] = os.pathsep.join(pythonpath)
    if extra:
        env.update(extra)
    return env


def _run(
    args: list[str],
    default_home: Path,
    timeout: int = 20,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "deeptutor_cli.main", *args],
        cwd=default_home,
        env=_env(extra_env),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
        check=False,
    )


def _run_installed_wheel_simulation(
    args: list[str], fake_user_home: Path, timeout: int = 20
) -> subprocess.CompletedProcess:
    code = """
import os
import sys
from pathlib import Path
sys.argv = ['learner-studio'] + sys.argv[1:]
import deeptutor.runtime.home as runtime_home
runtime_home.PACKAGE_ROOT = Path(os.environ['SIMULATED_SITE_PACKAGES'])
runtime_home.installed_studio_wheel = lambda: True
from deeptutor_cli.main import app
app()
"""
    env = _env(
        {
            "HOME": str(fake_user_home),
            "USERPROFILE": str(fake_user_home),
            "SIMULATED_SITE_PACKAGES": str(fake_user_home.parent / "site-packages"),
        }
    )
    isolated_cwd = fake_user_home.parent / "isolated-cwd"
    isolated_cwd.mkdir(exist_ok=True)
    return subprocess.run(
        [sys.executable, "-c", code, *args],
        cwd=isolated_cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
        check=False,
    )


def test_version_and_status_do_not_touch_default_home_and_log_in_custom_home(tmp_path) -> None:
    default_home = tmp_path / "default"
    custom_home = tmp_path / "custom"
    default_home.mkdir()
    default_home.chmod(0o555)
    before = _snapshot(default_home)

    version = _run(["--version"], default_home)
    assert version.returncode == 0, version.stderr
    assert _snapshot(default_home) == before

    help_result = _run(["--help"], default_home)
    assert help_result.returncode == 0, help_result.stderr
    source_result = _run(["source"], default_home)
    assert source_result.returncode == 1
    assert "No bundled source archive" in source_result.stderr
    assert _snapshot(default_home) == before

    split = _run(["status", "--home", str(custom_home)], default_home)
    assert split.returncode == 0, split.stderr
    assert "Stopped" in split.stdout
    assert _snapshot(default_home) == before
    assert (custom_home / "data" / "user" / "logs" / "deeptutor.jsonl").is_file()

    equals = _run(["status", f"--home={custom_home}"], default_home)
    assert equals.returncode == 0, equals.stderr
    assert _snapshot(default_home) == before
    default_home.chmod(0o755)


def test_detached_start_uses_custom_home_before_logging_and_stops_cleanly(tmp_path) -> None:
    default_home = tmp_path / "default"
    custom_home = tmp_path / "custom"
    default_home.mkdir()
    default_home.chmod(0o555)
    before = _snapshot(default_home)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        backend_port = probe.getsockname()[1]

    stub_pkg_root = tmp_path / "stub_web_pkg"
    stub_web = stub_pkg_root / "deeptutor_web"
    stub_web.mkdir(parents=True)
    (stub_web / "__init__.py").write_text("", encoding="utf-8")
    (stub_web / "server.js").write_text(
        "const http = require('http');\n"
        "const server = http.createServer((request, response) => {\n"
        "  response.writeHead(request.url === '/studio' ? 200 : 404, "
        "{ 'content-type': 'text/html; charset=utf-8' });\n"
        "  response.end('<html><script src=\"/_next/static/app.js\"></script></html>');\n"
        "});\n"
        "server.listen(Number(process.env.PORT), process.env.HOSTNAME || '127.0.0.1');\n",
        encoding="utf-8",
    )

    started = _run(
        [
            "start",
            f"--home={custom_home}",
            "--detach",
            "--no-browser",
            "--port",
            str(port),
        ],
        default_home,
        timeout=30,
        extra_env={
            "BACKEND_PORT": str(backend_port),
            "PYTHONPATH": f"{stub_pkg_root}{os.pathsep}{REPO}",
        },
    )
    assert started.returncode == 0, started.stderr
    try:
        deadline = time.time() + 90
        while (
            time.time() < deadline
            and "Ready" not in _run(["status", "--home", str(custom_home)], default_home).stdout
        ):
            time.sleep(0.5)
        status = _run(["status", "--home", str(custom_home)], default_home)
        assert status.returncode == 0, status.stderr
        assert "Ready" in status.stdout, status.stdout + status.stderr
        assert _snapshot(default_home) == before
        assert (custom_home / "data" / "user" / "logs" / "deeptutor.jsonl").is_file()
        assert (custom_home / "data" / "user" / "runtime" / "web" / "server.js").is_file()
    finally:
        stopped = _run(["stop", "--home", str(custom_home)], default_home, timeout=30)
    assert stopped.returncode == 0, stopped.stderr
    assert _snapshot(default_home) == before
    default_home.chmod(0o755)


def test_status_honors_custom_home_logging_settings(tmp_path) -> None:
    default_home = tmp_path / "default"
    custom_home = tmp_path / "custom"
    settings_dir = custom_home / "data" / "user" / "settings"
    settings_dir.mkdir(parents=True)
    (settings_dir / "main.yaml").write_text(
        "logging:\n  save_to_file: false\n  console_output: false\n  level: ERROR\n",
        encoding="utf-8",
    )
    default_home.mkdir()
    default_home.chmod(0o555)
    before = _snapshot(default_home)

    result = _run(["status", "--home", str(custom_home)], default_home)

    assert result.returncode == 0, result.stderr
    assert "Stopped" in result.stdout
    assert _snapshot(default_home) == before
    assert not (custom_home / "data" / "user" / "logs" / "deeptutor.jsonl").exists()
    default_home.chmod(0o755)


def test_installed_wheel_simulation_defers_default_home_until_custom_home_is_selected(
    tmp_path,
) -> None:
    fake_user_home = tmp_path / "user-home"
    custom_home = tmp_path / "custom"
    fake_user_home.mkdir()
    fake_user_home.chmod(0o555)
    before = _snapshot(fake_user_home)

    version = _run_installed_wheel_simulation(["--version"], fake_user_home)
    assert version.returncode == 0, version.stderr
    assert _snapshot(fake_user_home) == before

    status = _run_installed_wheel_simulation(["status", "--home", str(custom_home)], fake_user_home)
    assert status.returncode == 0, status.stderr
    assert "Stopped" in status.stdout
    assert _snapshot(fake_user_home) == before
    assert (custom_home / "data" / "user" / "logs" / "deeptutor.jsonl").is_file()
    fake_user_home.chmod(0o755)
