# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Guards that every uvicorn launch point wires the shared serving flags.

The browser never reaches the backend directly: ``web/proxy.ts`` rewrites
``/api/*`` and Next.js forwards over Node's ``http.globalAgent``, which reaps
idle pooled sockets on its own 5s timer. uvicorn's ``timeout_keep_alive``
defaults to the same 5s, so both ends armed an identical idle timer on the same
socket and raced to close it; a FIN landing on a socket the pool was handing to
a new request killed it with ``ECONNRESET``, which the proxy turned into a 500
("Failed to proxy ... socket hang up" -> "Failed to load sessions" in the UI).
``--timeout-keep-alive`` fixes it, and ``--ws-max-size`` has the same shape:
correct only if *every* launch point passes it, and Learner Studio has three
(the ``deeptutor start`` launcher, the CLI, run_server). A
launch point that forgets one reintroduces the bug for whoever starts the
backend that way, which no per-module test would catch.
"""

from __future__ import annotations

from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]

# (path, marker anchoring the uvicorn invocation, flag spellings for this style)
_PYTHON_FLAGS = ("proxy_headers", "ws_max_size", "timeout_keep_alive")
_CLI_FLAGS = ("--no-proxy-headers", "--ws-max-size", "--timeout-keep-alive")
_LAUNCH_POINTS = [
    ("deeptutor/runtime/launcher.py", '"uvicorn",', _CLI_FLAGS),
    ("deeptutor/api/run_server.py", "uvicorn.run(", _PYTHON_FLAGS),
    ("deeptutor_cli/main.py", "uvicorn.run(", _PYTHON_FLAGS),
]


@pytest.mark.parametrize(("relpath", "marker", "flags"), _LAUNCH_POINTS)
def test_python_launch_point_wires_serving_flags(
    relpath: str, marker: str, flags: tuple[str, ...]
) -> None:
    source = (_REPO / relpath).read_text(encoding="utf-8")
    assert marker in source, f"{relpath} no longer launches uvicorn as expected"
    for flag in flags:
        assert flag in source, f"{relpath} launches uvicorn without {flag}"


def test_keep_alive_outlasts_the_proxy_socket_reaper() -> None:
    """Must stay clear of the 5s idle timer on Node's ``http.globalAgent``.

    Matching it is what caused the collision, so a value anywhere near 5s puts
    the two timers back in contention.
    """
    from deeptutor.services.config import HTTP_KEEP_ALIVE_TIMEOUT

    assert HTTP_KEEP_ALIVE_TIMEOUT >= 60, "too close to the proxy's 5s socket reaper"
