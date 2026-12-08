import sys

import pytest
from typer.testing import CliRunner
import uvicorn

from deeptutor.services import config
from deeptutor_cli import main


def test_serve_without_api_dependencies_shows_full_install_guides(monkeypatch):
    monkeypatch.setattr(main, "set_mode", lambda _mode: None)
    monkeypatch.setitem(sys.modules, "uvicorn", None)

    result = CliRunner().invoke(main.app, ["serve", "--port", "8123"])

    assert result.exit_code == 1
    assert "API server dependencies not installed" in result.output
    assert "docs-for-user/INSTALL-MACOS.md" in result.output
    assert "CONTRIBUTING.md" in result.output


@pytest.mark.parametrize(
    ("option", "auth_enabled", "expected_host"),
    [
        ([], False, "127.0.0.1"),
        (["--host", "localhost"], False, "127.0.0.1"),
        (["--host", "::1"], False, "::1"),
        (["--host", "0.0.0.0"], False, None),
        (["--host", "0.0.0.0"], True, "0.0.0.0"),
    ],
)
def test_serve_binds_local_mode_to_loopback(monkeypatch, option, auth_enabled, expected_host):
    captured = {}
    monkeypatch.setattr(main, "set_mode", lambda _mode: None)
    monkeypatch.setattr(config, "load_auth_settings", lambda: {"enabled": auth_enabled})
    monkeypatch.setattr(config, "load_system_settings", lambda: {"backend_workers": 1})
    monkeypatch.setattr(config, "get_ws_max_size", lambda: 1024)
    monkeypatch.setattr(uvicorn, "run", lambda _app, **kwargs: captured.update(kwargs))

    result = CliRunner().invoke(main.app, ["serve", "--port", "8123", *option])

    if expected_host is None:
        assert result.exit_code == 2
        assert "requires a loopback bind address" in result.output
        assert not captured
    else:
        assert result.exit_code == 0
        assert captured["host"] == expected_host
        assert captured["port"] == 8123
