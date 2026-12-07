#!/usr/bin/env python3
"""Lifecycle for the project-owned, loopback-only G1 test profile."""

import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / ".local"
STATE = LOCAL / "runtime-processes.json"
EVIDENCE = LOCAL / "runtime-evidence"
RUNTIME_HOME = LOCAL / "runtime-home"
PYTHON = ROOT / ".venv/bin/python"


def environment():
    cache_root = Path(tempfile.gettempdir()) / f"deeptutor-learning-pycache-{os.getuid()}"
    if cache_root.is_symlink():
        raise ValueError("The owned Python cache cannot be a symbolic link")
    cache_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    safe = {
        k: v
        for k, v in os.environ.items()
        if k in {"PATH", "TMPDIR", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR"}
    }
    safe.update(
        {
            "DEEPTUTOR_LOCAL_PROFILE": "learning" if RUNTIME_HOME.name == "learning-home" else "g1",
            "DEEPTUTOR_HOME": str(RUNTIME_HOME),
            "PYTHONPATH": str(ROOT),
            "NEXT_TELEMETRY_DISABLED": "1",
            "BACKEND_PORT": "8019",
            "NEXT_PUBLIC_API_BASE": "http://127.0.0.1:8019",
            "NEXT_PUBLIC_AUTH_ENABLED": "false",
            "DEEPTUTOR_SELECTED_READING": "1",
            "PYTHONPYCACHEPREFIX": str(cache_root),
            "TIKTOKEN_CACHE_DIR": str(LOCAL / "tokenizer-cache"),
            "DEEPTUTOR_NEXT_DIST_DIR": ".next-local-learning",
            "NODE_OPTIONS": "--max-old-space-size=1536",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "DEEPTUTOR_VERSION_CHECK_ENABLED": "false",
            "DEEPTUTOR_CODEBUDDY_AUTH_FILE": "/nonexistent/g1-codebuddy-auth",
        }
    )
    return safe


def active(record):
    import psutil

    try:
        p = psutil.Process(record["pid"])
        return (
            abs(p.create_time() - record["created"]) < 1
            and p.is_running()
            and p.status() != psutil.STATUS_ZOMBIE
        )
    except psutil.NoSuchProcess:
        return False


def stop():
    if not STATE.exists():
        print("No owned process record")
        return
    import psutil

    state = json.loads(STATE.read_text())
    result = []
    for record in reversed(state.get("processes", [])):
        if active(record):
            try:
                children = psutil.Process(record["pid"]).children(recursive=True)
                os.killpg(record["pid"], signal.SIGTERM)
                _, alive = psutil.wait_procs([psutil.Process(record["pid"]), *children], timeout=8)
                for p in alive:
                    try:
                        p.kill()
                    except psutil.NoSuchProcess:
                        pass
                psutil.wait_procs(alive, timeout=3)
            except ProcessLookupError:
                pass
        result.append({"name": record["name"], "pid": record["pid"], "exited": not active(record)})
    state.update({"stopped_at": time.time(), "cleanup": result})
    STATE.write_text(json.dumps(state, indent=2))
    print(json.dumps(result))


def start(no_web, test_double, production=False):
    import psutil

    if STATE.exists():
        state = json.loads(STATE.read_text())
        if any(active(r) for r in state.get("processes", [])):
            raise SystemExit("This profile has active owned processes. Run status or stop first.")
    ports = [8019] + ([] if no_web else [3019]) + ([8020] if test_double else [])
    for port in ports:
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                raise SystemExit(f"Port {port} occupied; no process was stopped")
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    RUNTIME_HOME.mkdir(parents=True, exist_ok=True)
    env = environment()
    commands = []
    if test_double:
        commands.append(
            (
                "test-double",
                [str(PYTHON), str(ROOT / "scripts/local_runtime/fake_provider.py")],
                ROOT,
            )
        )
    api = [str(PYTHON), str(ROOT / "scripts/local_runtime/offline_backend.py")]
    if test_double:
        api.append("--test-double")
    commands.append(("api", api, ROOT))
    if not no_web:
        if production:
            from frontend_build import SERVER, production_ready

            if not production_ready():
                raise SystemExit(
                    "The production preview is missing or differs from current sources; rebuild first."
                )
            env.update({"PORT": "3019", "HOSTNAME": "127.0.0.1"})
            commands.append(("web", [shutil.which("node"), str(SERVER)], SERVER.parent))
        else:
            subprocess.run(
                [shutil.which("node"), str(ROOT / "web/scripts/copy-pdfjs-assets.mjs")],
                cwd=ROOT,
                env=env,
                check=True,
                capture_output=True,
            )
            commands.append(
                (
                    "web",
                    [
                        shutil.which("node"),
                        "./scripts/dev.mjs",
                        "--hostname",
                        "127.0.0.1",
                        "--port",
                        "3019",
                    ],
                    ROOT / "web",
                )
            )
    records = []
    try:
        for name, command, cwd in commands:
            with (EVIDENCE / f"{name}.log").open("ab") as log:
                p = subprocess.Popen(
                    command,
                    cwd=cwd,
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            records.append(
                {
                    "name": name,
                    "pid": p.pid,
                    "created": psutil.Process(p.pid).create_time(),
                    "port": {"api": 8019, "web": 3019, "test-double": 8020}[name],
                }
            )
            STATE.write_text(
                json.dumps(
                    {
                        "frontend": "production" if production else "development",
                        "mode": "offline G1 test double" if test_double else "offline no-model",
                        "runtime_home": str(RUNTIME_HOME),
                        "processes": records,
                    },
                    indent=2,
                )
            )
        print(json.dumps(records))
    except BaseException:
        stop()
        raise


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["start", "stop", "status"])
    p.add_argument("--no-web", action="store_true")
    p.add_argument("--test-double", action="store_true")
    p.add_argument("--profile", choices=["g1", "learning"], default="g1")
    p.add_argument("--production", action="store_true")
    a = p.parse_args()
    global RUNTIME_HOME, STATE
    if a.profile == "learning":
        RUNTIME_HOME = LOCAL / "learning-home"
        STATE = LOCAL / "learning-processes.json"
        os.environ["DEEPTUTOR_LOCAL_PROFILE"] = "learning"
    if a.action == "stop":
        stop()
    elif a.action == "start":
        start(a.no_web, a.test_double, a.production)
    elif STATE.exists():
        state = json.loads(STATE.read_text())
        print(json.dumps([{**r, "active": active(r)} for r in state["processes"]], indent=2))
    else:
        print("No owned process record")


if __name__ == "__main__":
    main()
