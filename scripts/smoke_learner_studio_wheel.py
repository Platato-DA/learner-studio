#!/usr/bin/env python3
"""Install one hashed Learner Studio wheel, check its local UI and stop it."""

from __future__ import annotations

import argparse
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import subprocess
import tempfile
import time
import traceback
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
import venv


def _candidate(directory: Path) -> tuple[Path, str]:
    wheels = list(directory.glob("*.whl"))
    if len(wheels) != 1 or not re.fullmatch(
        r"learner_studio-(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:(?:b|rc)(?:0|[1-9]\d*))?-py3-none-any\.whl",
        wheels[0].name,
    ):
        raise _CandidateError("Expected exactly one universal Learner Studio candidate wheel.")
    expected = (directory / "sha256.txt").read_text(encoding="ascii").strip()
    with wheels[0].open("rb") as file:
        actual = hashlib.file_digest(file, "sha256").hexdigest()
    if expected != actual:
        raise _CandidateError("The wheel does not match the build job's SHA-256 digest.")
    return wheels[0], actual


def _isolated_env(home: Path) -> dict[str, str]:
    # Retain tools and OS requirements, without inheriting provider credentials,
    # optional proxies, existing learner configuration, or Python module paths.
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper()
        in {
            "PATH",
            "SYSTEMROOT",
            "WINDIR",
            "SYSTEMDRIVE",
            "COMSPEC",
            "PATHEXT",
            "TMP",
            "TEMP",
            "TMPDIR",
            "LANG",
            "LC_ALL",
            "TZ",
        }
    }
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        APPDATA=str(home / "AppData" / "Roaming"),
        LOCALAPPDATA=str(home / "AppData" / "Local"),
        XDG_DATA_HOME=str(home / ".local" / "share"),
        XDG_CONFIG_HOME=str(home / ".config"),
        PYTHONUTF8="1",
        PYTHONNOUSERSITE="1",
        PIP_CONFIG_FILE=os.devnull,
        PIP_NO_INPUT="1",
        DEEPTUTOR_VERSION_CHECK_ENABLED="false",
        NEXT_TELEMETRY_DISABLED="1",
        HF_HUB_OFFLINE="1",
    )
    return env


class _CandidateError(ValueError):
    """A fixed candidate diagnostic safe to publish."""


class _SmokeCheckError(RuntimeError):
    """A diagnostic containing only known checks, routes, or numeric status codes."""


class _ReadinessTimeout(TimeoutError):
    """A fixed deadline for the detached launcher's ready check."""


class _CommandFailure(subprocess.SubprocessError):
    """A command action and structured failure with no argv or child output."""


class _SmokeArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # argparse otherwise repeats arbitrary arguments, including local paths.
        super().error("invalid smoke arguments (see --help)")


def _public_error(exc: Exception) -> str:
    if isinstance(exc, _CommandFailure):
        return str(exc)
    if isinstance(exc, _CandidateError):
        return f"ValueError: {exc}"
    if isinstance(exc, _SmokeCheckError):
        return f"RuntimeError: {exc}"
    if isinstance(exc, _ReadinessTimeout):
        return f"TimeoutError: {exc}"
    if isinstance(exc, subprocess.TimeoutExpired):
        return f"TimeoutExpired after {exc.timeout:g} seconds"
    if isinstance(exc, subprocess.CalledProcessError):
        return f"CalledProcessError (exit {exc.returncode})"
    # The request label is set before opening a known probe. Redirect URLs, HTTP
    # reason phrases and OS exception text can contain arbitrary local paths.
    action = getattr(exc, "_smoke_http_check", "")
    if isinstance(exc, HTTPError):
        return f"{action} HTTPError (status {exc.code})".strip()
    kind = type(exc).__name__
    if isinstance(exc, OSError) and exc.errno is not None:
        kind += f" (errno {exc.errno})"
    return f"{action} {kind}".strip()


def _run(
    action: str,
    command: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    log: Path,
    private_logs: Path,
    timeout: int,
    capture: bool = False,
) -> str:
    with log.open("a", encoding="utf-8") as public, (private_logs / log.name).open("ab") as private:
        public.write(f"{action}: started (timeout {timeout} seconds)\n")
        public.flush()
        private.write(f"\n{command!r}\n".encode("utf-8", errors="replace"))
        private.flush()
        try:
            completed = subprocess.run(
                command,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE if capture else private,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                check=True,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            if (
                capture
                and isinstance(exc, (subprocess.CalledProcessError, subprocess.TimeoutExpired))
                and exc.output
            ):
                private.write(exc.output)
            message = f"{action}: {_public_error(exc)}"
            public.write(message + "\n")
            raise _CommandFailure(message) from exc
        public.write(f"{action}: passed\n")
        if capture:
            private.write(completed.stdout)
            return completed.stdout.decode("utf-8", errors="replace")
        return ""


class _SameOriginRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = urlsplit(req.full_url), urlsplit(newurl)
        if (old.scheme, old.netloc) != (new.scheme, new.netloc):
            raise HTTPError(newurl, code, "Unexpected cross-origin redirect", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _authorized_request(
    url: str, token: str, *, method: str = "GET", payload: object = None
) -> Request:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Authorization": f"Bearer {token}"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    return Request(url, data=data, headers=headers, method=method)


def _check_web(
    backend: int,
    frontend: int,
    runtime_home: Path,
    *,
    version: str,
    build_id: str,
    source_sha256: str,
) -> None:
    http = build_opener(ProxyHandler({}), _SameOriginRedirect())
    origin = f"http://127.0.0.1:{frontend}"

    def open_check(target: str | Request, *, timeout: int):
        url = target.full_url if isinstance(target, Request) else target
        method = target.get_method() if isinstance(target, Request) else "GET"
        path = urlsplit(url).path
        route = "Next.js client chunk" if path.startswith("/_next/static/") else path
        try:
            return http.open(target, timeout=timeout)
        except OSError as exc:
            exc._smoke_http_check = f"{method} {route}"
            raise

    with open_check(f"http://127.0.0.1:{backend}/health/ready", timeout=10) as response:
        if json.load(response).get("status") != "ready":
            raise _SmokeCheckError("The packaged backend was not ready.")
    with open_check(origin + "/", timeout=15) as response:
        page = response.read(4 * 1024 * 1024).decode("utf-8")
        if urlsplit(response.url).path != "/studio" or not re.search(
            r"<title>learner studio", page, re.IGNORECASE
        ):
            raise _SmokeCheckError("Opening the root did not show the Learner Studio homepage.")
    embedded_build = re.search(r'\\"b\\":\\"([^\\"]+)\\"', page)
    if embedded_build is None or embedded_build[1] != build_id:
        raise _SmokeCheckError(
            "The running /studio Build ID does not match RELEASE-COORDINATES.md."
        )
    script = re.search(r'<script\b[^>]*\bsrc="(/_next/static/[^"?]+)', page)
    if script is None:
        raise _SmokeCheckError("The packaged homepage did not reference a Next.js client chunk.")
    with open_check(origin + script[1], timeout=10) as response:
        if "javascript" not in response.headers.get_content_type() or not response.read(1):
            raise _SmokeCheckError("The packaged Next.js client chunk was unavailable.")
    with open_check(origin + "/learner-studio-32.png", timeout=10) as response:
        if response.read(8) != b"\x89PNG\r\n\x1a\n":
            raise _SmokeCheckError("The packaged homepage icon was unavailable.")

    token_path = runtime_home / "data" / "user" / ".local_auth_token"
    try:
        token = token_path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise _SmokeCheckError(
            "The launcher did not create its per-home local admin token."
        ) from exc
    if len(token) < 32:
        raise _SmokeCheckError("The per-home local admin token is missing or malformed.")

    write_probe = Request(
        origin + "/api/settings/studio-setup",
        data=b"{}",
        headers={"Content-Type": "application/json"},
        method="PUT",
    )
    try:
        with open_check(write_probe, timeout=10):
            pass
    except HTTPError as exc:
        if exc.code != 401:
            raise _SmokeCheckError(
                f"Unauthenticated setup write returned {exc.code}, not 401."
            ) from exc
    else:
        raise _SmokeCheckError("Unauthenticated setup write was not rejected with 401.")

    with open_check(
        _authorized_request(origin + "/api/settings/studio-setup", token), timeout=10
    ) as response:
        data = json.load(response)
        if data.get("completed") is not False or data.get("configured") is not False:
            raise _SmokeCheckError("The frontend did not reach a clean local setup endpoint.")

    with open_check(origin + "/settings/about", timeout=15) as response:
        about = response.read(1024 * 1024).decode("utf-8", errors="replace")
        if "<title>learner studio" not in about.lower():
            raise _SmokeCheckError("The packaged /settings/about page was unavailable.")
    with open_check(
        _authorized_request(origin + "/api/system/update", token), timeout=10
    ) as response:
        update = json.load(response)
        if update.get("current_version") != version:
            raise _SmokeCheckError("/settings/about version data does not match the CLI version.")
        receipt = update.get("corresponding_source") or {}
        if receipt.get("sha256") != source_sha256:
            raise _SmokeCheckError(
                "/settings/about source receipt does not match the companion source SHA-256."
            )
    with open_check(
        _authorized_request(origin + "/api/system/corresponding-source", token), timeout=30
    ) as response:
        downloaded = response.read()
        if hashlib.sha256(downloaded).hexdigest() != source_sha256:
            raise _SmokeCheckError(
                "The downloaded Corresponding Source SHA-256 does not match the candidate."
            )

    with open_check(origin + "/learning/today", timeout=15) as response:
        if urlsplit(response.url).path != "/studio":
            raise _SmokeCheckError(
                "The unqualified /learning/today entry did not redirect to /studio."
            )
    for route in (
        "/courses",
        "/tasks",
        "/chat",
        "/learning/practice",
        "/learning/today?view=library",
        "/studio/setup",
    ):
        with open_check(origin + route, timeout=15) as response:
            content = response.read(4 * 1024 * 1024).decode("utf-8")
            # Next serializes the canonical path and build ID inside the HTML's flight payload.
            expected = urlsplit(route)
            actual = urlsplit(response.url)
            parts = json.dumps(expected.path.split("/"), separators=(",", ":"))
            path_marker = json.dumps('"c":' + parts)[1:-1]
            build_marker = json.dumps('"b":' + json.dumps(build_id))[1:-1]
            if (
                (actual.path, actual.query) != (expected.path, expected.query)
                or path_marker not in content
                or build_marker not in content
            ):
                raise _SmokeCheckError(
                    f"The packaged {route} page did not render its own route and build."
                )
            if route == "/chat" and (
                "network error" in content.lower() or "err_internet_disconnected" in content.lower()
            ):
                raise _SmokeCheckError("Zero-key /chat rendered a network-error diversion.")
    with open_check(origin + "/settings/catalog", timeout=15) as response:
        if urlsplit(response.url).path not in {
            "/settings/catalog",
            "/settings/general",
            "/settings/providers",
        }:
            raise _SmokeCheckError(
                "/settings/catalog did not resolve to a supported settings alias."
            )
    with open_check(origin + "/study-desk", timeout=15) as response:
        if urlsplit(response.url).path != "/courses":
            raise _SmokeCheckError("/study-desk did not redirect to /courses.")


def _free_ports() -> tuple[int, int]:
    with socket.socket() as backend, socket.socket() as frontend:
        backend.bind(("127.0.0.1", 0))
        frontend.bind(("127.0.0.1", 0))
        return backend.getsockname()[1], frontend.getsockname()[1]


def _ready(state_file: Path, backend: int, frontend: int) -> None:
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        try:
            state = json.loads(state_file.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise _SmokeCheckError("The detached launcher exited before startup.") from exc
        if state["status"] == "ready":
            if (state["backend_port"], state["frontend_port"]) != (backend, frontend):
                raise _SmokeCheckError(
                    "The detached launcher did not bind the requested smoke ports."
                )
            return
        time.sleep(0.25)
    raise _ReadinessTimeout("Waiting for the packaged launcher timed out after 150 seconds.")


def _running_port(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def _stop(
    launcher: str,
    python: str,
    home: Path,
    cwd: Path,
    env: dict[str, str],
    artifacts: Path,
    private_logs: Path,
    ports: tuple[int, int],
) -> None:
    runtime_dir = home / "data" / "user" / "runtime"
    state_file = runtime_dir / "launcher.json"
    launch_log = runtime_dir / "launcher.log"
    try:
        if state_file.exists():
            try:
                _run(
                    "learner-studio stop",
                    [launcher, "stop", "--home", str(home)],
                    cwd=cwd,
                    env=env,
                    log=artifacts / "commands.log",
                    private_logs=private_logs,
                    timeout=25,
                )
            except (subprocess.SubprocessError, OSError):
                # The installed package includes psutil. Check the supervisor's
                # runtime and token before attempting emergency termination.
                cleanup = """
import json, sys
from pathlib import Path
import psutil
try:
    state = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    supervisor = psutil.Process(state['pid'])
    inherited = supervisor.environ()
    if not state.get('token') or not state.get('home') or (
        inherited.get('DEEPTUTOR_DETACHED_TOKEN') != state['token']
        or inherited.get('DEEPTUTOR_HOME') != state['home']
    ):
        raise SystemExit('Detached launcher ownership no longer matches.')
    processes = supervisor.children(recursive=True) + [supervisor]
    for process in processes:
        try:
            process.terminate()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(processes, timeout=5)
    for process in alive:
        try:
            process.kill()
        except psutil.NoSuchProcess:
            pass
except (FileNotFoundError, psutil.NoSuchProcess):
    pass
"""
                _run(
                    "stop verified detached supervisor",
                    [python, "-I", "-c", cleanup, str(state_file)],
                    cwd=cwd,
                    env=env,
                    log=artifacts / "commands.log",
                    private_logs=private_logs,
                    timeout=15,
                )
                raise
        if state_file.exists() or any(_running_port(port) for port in ports):
            raise _SmokeCheckError(
                "The detached launcher or one of its ports stayed active after stop."
            )
    finally:
        if launch_log.is_file():
            shutil.copyfile(launch_log, private_logs / "launcher.log")
            with (artifacts / "launcher.log").open("a", encoding="utf-8") as public:
                public.write(f"Detached launcher recorded {launch_log.stat().st_size} bytes.\n")


def _smoke(
    wheel: Path, scratch: Path, artifacts: Path, wheelhouse: Path | None, private_logs: Path
) -> None:
    runtime_home = scratch / "runtime"
    process_home = scratch / "user"
    process_home.mkdir()
    env = _isolated_env(process_home)
    tools = scratch / "venv"
    try:
        venv.EnvBuilder(with_pip=True).create(tools)
    except Exception as exc:
        raise _CommandFailure(f"create Python environment: {_public_error(exc)}") from exc
    executable_dir = tools / ("Scripts" if os.name == "nt" else "bin")
    suffix = ".exe" if os.name == "nt" else ""
    python = str(executable_dir / ("python" + suffix))
    base_run = {"cwd": scratch, "env": env, "private_logs": private_logs}
    install = [python, "-I", "-m", "pip", "install", "--disable-pip-version-check"]
    if wheelhouse is not None:
        install.extend(("--no-index", "--find-links", str(wheelhouse)))
    _run(
        "pip install candidate wheel",
        [*install, str(wheel)],
        **base_run,
        log=artifacts / "install.log",
        timeout=600,
    )
    version = wheel.name.split("-")[1]
    _run(
        "verify installed package metadata and default data home",
        [
            python,
            "-I",
            "-c",
            "from importlib.metadata import version; from pathlib import Path; import sys; "
            "from deeptutor.runtime.home import get_runtime_home; "
            "assert version('learner-studio') == sys.argv[1]; "
            "default = get_runtime_home(); print(f'Default data home: {default}'); "
            "assert default.is_relative_to(Path.home().resolve()) and "
            "default.name.lower().replace(' ', '-') == 'learner-studio', default",
            version,
        ],
        **base_run,
        log=artifacts / "commands.log",
        timeout=45,
    )
    launcher = str(executable_dir / ("learner-studio" + suffix))
    cli_version = _run(
        "learner-studio --version",
        [launcher, "--version"],
        **base_run,
        log=artifacts / "commands.log",
        timeout=45,
        capture=True,
    ).strip()
    if cli_version != f"learner-studio {version}":
        raise _SmokeCheckError("CLI --version did not match the candidate wheel version.")
    coordinates = (wheel.parent / "RELEASE-COORDINATES.md").read_text(encoding="utf-8")
    build_match = re.search(r"Page Build ID `([^`]+)`", coordinates)
    if build_match is None:
        raise _SmokeCheckError("RELEASE-COORDINATES.md does not name the candidate Page Build ID.")
    source_sidecar = wheel.parent / f"learner-studio-{version}-source.tar.gz.sha256"
    source_sha256 = source_sidecar.read_text(encoding="ascii").split()[0]
    for name in ("learner-studio", "deeptutor"):
        command = str(executable_dir / (name + suffix))
        _run(
            f"{name} start --help",
            [command, "start", "--help"],
            **base_run,
            log=artifacts / "commands.log",
            timeout=45,
        )
    backend, frontend = _free_ports()
    env.update(BACKEND_PORT=str(backend), FRONTEND_PORT=str(frontend), AUTH_ENABLED="false")
    try:
        _run(
            "learner-studio start (detached)",
            [launcher, "start", "--home", str(runtime_home), "--detach", "--no-browser"],
            **base_run,
            log=artifacts / "commands.log",
            timeout=60,
        )
        packaged = runtime_home / "data" / "user" / "runtime"
        _ready(packaged / "launcher.json", backend, frontend)
        with (artifacts / "launcher.log").open("a", encoding="utf-8") as public:
            public.write("Detached launcher reported ready on the requested ports.\n")
        status_cmd = [launcher, "status", "--home", str(runtime_home)]
        status = _run(
            "learner-studio status (running)",
            status_cmd,
            **base_run,
            log=artifacts / "commands.log",
            timeout=15,
            capture=True,
        )
        if status.strip() != f"Ready at http://127.0.0.1:{frontend}":
            raise _SmokeCheckError(
                "The installed status command did not identify the ready local launcher."
            )
        if not (packaged / "web" / "server.js").is_file():
            raise _SmokeCheckError(
                "The installed launcher did not prepare its packaged web server."
            )
        _check_web(
            backend,
            frontend,
            runtime_home,
            version=version,
            build_id=build_match[1],
            source_sha256=source_sha256,
        )
    finally:
        _stop(
            launcher,
            python,
            runtime_home,
            scratch,
            env,
            artifacts,
            private_logs,
            (backend, frontend),
        )
    status = _run(
        "learner-studio status (stopped)",
        status_cmd,
        **base_run,
        log=artifacts / "commands.log",
        timeout=15,
        capture=True,
    )
    if status.strip() != "Stopped":
        raise _SmokeCheckError("The installed status command did not report the stopped launcher.")


def main() -> None:
    parser = _SmokeArgumentParser(prog="smoke_learner_studio_wheel.py", description=__doc__)
    parser.add_argument("candidate", type=Path, help="Directory holding the wheel and sha256.txt.")
    parser.add_argument(
        "--artifacts", type=Path, required=True, help="Directory for smoke evidence."
    )
    parser.add_argument(
        "--wheelhouse", type=Path, help="Install dependencies from local files only."
    )
    parser.add_argument(
        "--private-logs",
        type=Path,
        help="Keep raw diagnostics in a new local directory outside the upload directory.",
    )
    args = parser.parse_args()
    result = {"platform": f"{platform.system()} {platform.machine()}", "status": "failed"}
    artifacts = None
    action = "prepare smoke artifacts"
    try:
        destination = args.artifacts.resolve()
        private = args.private_logs.resolve() if args.private_logs is not None else None
        destination.mkdir(parents=True, exist_ok=True)
        artifacts = destination
        # An upload directory can be reused after an earlier, unsanitized run.
        for name in ("install.log", "commands.log", "launcher.log"):
            (artifacts / name).write_text("", encoding="utf-8")
        if private is not None and (
            private.is_relative_to(destination) or destination.is_relative_to(private)
        ):
            raise _SmokeCheckError(
                "Keep private diagnostics and upload artifacts in separate directories."
            )
        action = "validate candidate wheel and digest"
        wheel, digest = _candidate(args.candidate.resolve())
        result.update(wheel=wheel.name, sha256=digest)
        wheelhouse = args.wheelhouse.resolve() if args.wheelhouse is not None else None
        action = "prepare private diagnostics"
        with tempfile.TemporaryDirectory(prefix="learner-studio-smoke-") as temporary:
            scratch = Path(temporary)
            private_logs = private if private is not None else scratch / "private-logs"
            if scratch.resolve().is_relative_to(artifacts):
                raise _SmokeCheckError(
                    "The temporary runtime directory is inside the upload directory."
                )
            private_logs.mkdir(mode=0o700, parents=True)
            action = "run installed wheel checks"
            with (private_logs / "driver.log").open("w", encoding="utf-8") as driver:
                with redirect_stdout(driver), redirect_stderr(driver):
                    try:
                        _smoke(wheel, scratch, artifacts, wheelhouse, private_logs)
                    except Exception:
                        traceback.print_exc(file=driver)
                        raise
        result["status"] = "passed"
    except Exception as exc:
        result["error"] = f"{action}: {_public_error(exc)}"
        raise SystemExit(
            f"Wheel smoke failed: {result['error']}. See the smoke artifacts."
        ) from None
    finally:
        if artifacts is not None:
            try:
                (artifacts / "result.json").write_text(
                    json.dumps(result, indent=2) + "\n", encoding="utf-8"
                )
            except OSError as exc:
                raise SystemExit(f"Could not write smoke result: {_public_error(exc)}.") from None
    print(f"Wheel smoke passed: {wheel.name} ({digest})")


if __name__ == "__main__":
    main()
