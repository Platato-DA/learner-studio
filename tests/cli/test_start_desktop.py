from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from deeptutor.runtime import launcher
from deeptutor_cli import main


def test_start_desktop_contract_options_are_forwarded(monkeypatch, tmp_path: Path) -> None:
    captured: dict[str, object] = {}

    def fake_start(*args: object, **kwargs: object) -> None:
        captured["args"] = args
        captured.update(kwargs)

    monkeypatch.setattr(launcher, "start", fake_start)
    home = tmp_path / "home"
    ready_file = tmp_path / "ready.json"

    result = CliRunner().invoke(
        main.app,
        [
            "start",
            "--home",
            str(home),
            "--desktop",
            "--no-browser",
            "--ready-file",
            str(ready_file),
        ],
    )

    assert result.exit_code == 0, result.output
    assert captured["home"] == home
    assert captured["desktop"] is True
    assert captured["ready_file"] == ready_file
    assert captured["open_browser"] is False


def test_start_without_desktop_options_keeps_cli_defaults(monkeypatch, tmp_path: Path) -> None:
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        launcher,
        "start",
        lambda *args, **kwargs: captured.update(kwargs),
    )

    result = CliRunner().invoke(main.app, ["start", "--home", str(tmp_path), "--no-browser"])

    assert result.exit_code == 0, result.output
    assert "desktop" not in captured
    assert "ready_file" not in captured
    assert captured["open_browser"] is False
