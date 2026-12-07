from __future__ import annotations

from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path, PureWindowsPath
import subprocess
import sys
from threading import Thread
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from scripts import smoke_learner_studio_wheel as smoke


def test_candidate_rejects_wheel_mismatch_or_substitution(tmp_path: Path) -> None:
    wheel = tmp_path / "learner_studio-0.9.0b1-py3-none-any.whl"
    wheel.write_bytes(b"same wheel bytes")
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    (tmp_path / "sha256.txt").write_text(digest + "\n", encoding="ascii")
    assert smoke._candidate(tmp_path) == (wheel, digest)

    wheel.write_bytes(b"different wheel bytes")
    with pytest.raises(ValueError, match="SHA-256"):
        smoke._candidate(tmp_path)

    (tmp_path / "extra.whl").touch()
    with pytest.raises(ValueError, match="exactly one"):
        smoke._candidate(tmp_path)


@contextmanager
def _server(responses):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            status, headers, body = responses.get(self.path, (404, {}, b""))
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def do_PUT(self):
            self.send_response(401)
            self.end_headers()

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


def _runtime_home(tmp_path: Path) -> Path:
    home = tmp_path / "runtime"
    token_dir = home / "data" / "user"
    token_dir.mkdir(parents=True)
    (token_dir / ".local_auth_token").write_text("t" * 48, encoding="utf-8")
    return home


def _check_web(port: int, home: Path, source: bytes) -> None:
    smoke._check_web(
        port,
        port,
        home,
        version="0.9.0b1",
        build_id="build",
        source_sha256=hashlib.sha256(source).hexdigest(),
    )


def test_web_smoke_checks_home_static_bundle_auth_version_source_and_routes(tmp_path: Path) -> None:
    source = b"corresponding source"
    digest = hashlib.sha256(source).hexdigest()
    studio = (
        '<title>learner studio</title><script src="/_next/static/main.js"></script>'
        '\\"b\\":\\"build\\"'
    ).encode()
    responses = {
        "/health/ready": (200, {}, b'{"status":"ready"}'),
        "/": (308, {"Location": "/studio"}, b""),
        "/studio": (200, {}, studio),
        "/_next/static/main.js": (
            200,
            {"Content-Type": "application/javascript"},
            b"window.ready = true",
        ),
        "/learner-studio-32.png": (200, {}, b"\x89PNG\r\n\x1a\n"),
        "/api/settings/studio-setup": (200, {}, b'{"completed":false,"configured":false}'),
        "/settings/about": (200, {}, b"<title>learner studio</title>"),
        "/api/system/update": (
            200,
            {},
            (
                '{"current_version":"0.9.0b1","corresponding_source":{"sha256":"' + digest + '"}}'
            ).encode(),
        ),
        "/api/system/corresponding-source": (200, {}, source),
        "/settings/catalog": (200, {}, b"<title>learner studio</title>"),
        "/study-desk": (307, {"Location": "/courses"}, b""),
        "/learning/today": (307, {"Location": "/studio"}, b""),
        **{
            path: (
                200,
                {},
                json.dumps(
                    json.dumps(
                        {"c": path.split("?")[0].split("/"), "b": "build"}, separators=(",", ":")
                    )
                ).encode(),
            )
            for path in (
                "/courses",
                "/tasks",
                "/chat",
                "/learning/practice",
                "/learning/today?view=library",
                "/studio/setup",
            )
        },
    }
    home = _runtime_home(tmp_path)
    with _server(responses) as port:
        _check_web(port, home, source)
        bare_today = responses["/learning/today"]
        responses["/learning/today"] = (500, {}, b"")
        with pytest.raises(HTTPError, match="500"):
            _check_web(port, home, source)
        responses["/learning/today"] = (307, {"Location": "/courses"}, b"")
        with pytest.raises(RuntimeError, match="did not redirect to /studio"):
            _check_web(port, home, source)
        responses["/learning/today"] = bare_today
        courses = responses["/courses"]
        responses["/courses"] = responses["/tasks"]
        with pytest.raises(RuntimeError, match="/courses page did not render its own route"):
            _check_web(port, home, source)
        responses["/courses"] = courses
        del responses["/_next/static/main.js"]
        with pytest.raises(HTTPError, match="404"):
            _check_web(port, home, source)


def test_web_smoke_rejects_a_redirect_to_another_origin(tmp_path: Path) -> None:
    responses = {
        "/health/ready": (200, {}, b'{"status":"ready"}'),
        "/": (308, {"Location": "http://127.0.0.1:1/studio"}, b""),
    }
    home = _runtime_home(tmp_path)
    with _server(responses) as port, pytest.raises(HTTPError, match="cross-origin"):
        _check_web(port, home, b"source")


def test_smoke_does_not_inherit_model_settings_or_user_home(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "SYNTHETIC")
    monkeypatch.setenv("DEEPTUTOR_HOME", "/some-existing-study-space")
    monkeypatch.setenv("PYTHONPATH", "/source-checkout")

    env = smoke._isolated_env(tmp_path)
    assert {"OPENAI_API_KEY", "DEEPTUTOR_HOME", "PYTHONPATH"}.isdisjoint(env)
    assert env["HOME"] == env["USERPROFILE"] == str(tmp_path)


@pytest.mark.parametrize(
    "outcome",
    ["passed", "install timeout", "status failed", "unexpected version", "readiness timeout"],
)
def test_uploaded_smoke_evidence_keeps_actions_but_never_local_paths(
    tmp_path: Path, monkeypatch, capsys, outcome: str
) -> None:
    canary = "personal-example-842"
    base = tmp_path / f"{canary} with spaces"
    candidate = base / "wheel download"
    candidate.mkdir(parents=True)
    wheel = candidate / "learner_studio-1.2.3rc1-py3-none-any.whl"
    wheel.write_bytes(b"example")
    (candidate / "sha256.txt").write_text(hashlib.sha256(wheel.read_bytes()).hexdigest())
    (candidate / "RELEASE-COORDINATES.md").write_text("Page Build ID `public-build`")
    (candidate / "learner-studio-1.2.3rc1-source.tar.gz.sha256").write_text("a" * 64)
    artifacts, private = base / "upload", base / "local"
    artifacts.mkdir()
    for name in ("install.log", "commands.log", "launcher.log"):
        (artifacts / name).write_text(f"old raw log {canary}")
    foreign_home = PureWindowsPath("C:/", "Users", canary, "My Projects")
    raw = f"{canary} {Path.home()} {tmp_path} {wheel} {wheel.as_uri()} {foreign_home}\n".encode()
    monkeypatch.setattr(
        sys,
        "argv",
        ["smoke", str(candidate), "--artifacts", str(artifacts), "--private-logs", str(private)],
    )
    monkeypatch.setattr(smoke.venv.EnvBuilder, "create", lambda self, target: None)
    monkeypatch.setattr(smoke, "_free_ports", lambda: (12340, 12341))
    monkeypatch.setattr(smoke, "_running_port", lambda port: False)
    if outcome == "readiness timeout":
        times = iter((0, 151))
        monkeypatch.setattr(smoke, "time", SimpleNamespace(monotonic=lambda: next(times)))
    checked_web = []

    def web(*args, **kwargs):
        checked_web.append(True)
        print(raw.decode(), file=sys.stderr)

    monkeypatch.setattr(smoke, "_check_web", web)

    def run(command, *, cwd, stdout, timeout, **kwargs):
        state_dir = cwd / "runtime/data/user/runtime"
        state = state_dir / "launcher.json"
        captured = stdout == subprocess.PIPE
        if not captured:
            stdout.write(raw)
        if "pip" in command and outcome == "install timeout":
            assert timeout == 600
            raise subprocess.TimeoutExpired(command, timeout, output=raw)
        if "--version" in command:
            output = raw if outcome == "unexpected version" else b"learner-studio 1.2.3rc1\n"
        elif "status" in command:
            if outcome == "status failed":
                raise subprocess.CalledProcessError(19, command, output=raw)
            output = b"Ready at http://127.0.0.1:12341\n" if state.is_file() else b"Stopped\n"
        else:
            output = b""
            if "--detach" in command:
                state_dir.mkdir(parents=True)
                state.write_text(
                    json.dumps({"status": "ready", "backend_port": 12340, "frontend_port": 12341})
                )
                (state_dir / "launcher.log").write_bytes(raw)
                (state_dir / "web").mkdir()
                (state_dir / "web/server.js").touch()
            if "stop" in command:
                state.unlink()
        return subprocess.CompletedProcess(command, 0, output if captured else None)

    monkeypatch.setattr(smoke.subprocess, "run", run)
    if outcome == "passed":
        smoke.main()
        assert checked_web
        message = ""
    else:
        with pytest.raises(SystemExit) as failure:
            smoke.main()
        message = str(failure.value)

    public = {file.name: file.read_text() for file in artifacts.iterdir()}
    assert set(public) == {"install.log", "commands.log", "launcher.log", "result.json"}
    terminal = capsys.readouterr()
    published = "\n".join([*public.values(), message, terminal.out, terminal.err])
    for secret in (
        canary,
        str(tmp_path),
        str(Path.home()),
        str(wheel),
        wheel.as_uri(),
        str(foreign_home),
    ):
        assert secret not in published
    assert canary.encode() in (private / "install.log").read_bytes()
    result = json.loads(public["result.json"])
    if outcome == "passed":
        assert result["status"] == "passed" and "error" not in result
        assert "pip install candidate wheel: passed" in public["install.log"]
        assert "learner-studio status (stopped): passed" in public["commands.log"]
        assert "ready" in public["launcher.log"] and (private / "launcher.log").read_bytes() == raw
    else:
        assert result["status"] == "failed"
        diagnostic = {
            "install timeout": "pip install candidate wheel: TimeoutExpired after 600 seconds",
            "status failed": "learner-studio status (running): CalledProcessError (exit 19)",
            "unexpected version": "RuntimeError: CLI --version did not match the candidate wheel version",
            "readiness timeout": "TimeoutError: Waiting for the packaged launcher timed out after 150 seconds",
        }[outcome]
        assert diagnostic in result["error"] and diagnostic in message
        if outcome in {"install timeout", "status failed"}:
            assert diagnostic in public["install.log"] + public["commands.log"]


def test_http_failure_reports_the_original_probe_and_status_without_redirect_details(
    monkeypatch, tmp_path
):
    class Unavailable:
        def open(self, *args, **kwargs):
            raise HTTPError(tmp_path.as_uri(), 503, str(tmp_path), None, None)

    monkeypatch.setattr(smoke, "build_opener", lambda *args: Unavailable())
    with pytest.raises(HTTPError) as failure:
        _check_web(1, tmp_path, b"")
    assert smoke._public_error(failure.value) == "GET /health/ready HTTPError (status 503)"


def test_private_diagnostics_cannot_be_written_into_the_upload(tmp_path, monkeypatch):
    upload = tmp_path / "upload"
    private = upload / "private"
    monkeypatch.setattr(
        sys,
        "argv",
        ["smoke", str(tmp_path), "--artifacts", str(upload), "--private-logs", str(private)],
    )
    with pytest.raises(SystemExit, match="separate directories") as failure:
        smoke.main()
    assert not private.exists()
    assert str(tmp_path) not in str(failure.value) + (upload / "result.json").read_text()


def test_invalid_arguments_cannot_echo_personal_paths(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        sys,
        "argv",
        [
            str(tmp_path / "smoke.py"),
            str(tmp_path),
            "--artifacts",
            str(tmp_path),
            "--unknown",
            str(tmp_path),
        ],
    )
    with pytest.raises(SystemExit) as failure:
        smoke.main()
    terminal = capsys.readouterr()
    assert failure.value.code == 2
    assert "invalid smoke arguments" in terminal.err
    assert str(tmp_path) not in terminal.err + terminal.out
