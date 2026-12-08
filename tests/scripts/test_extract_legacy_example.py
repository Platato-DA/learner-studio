from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2] / "tests/fixtures/lightrag_bridge/extract_legacy_example.py"
)
spec = importlib.util.spec_from_file_location("extract_legacy_example", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_repository_requires_explicit_checkout(monkeypatch):
    monkeypatch.delenv("MINERU_REPO", raising=False)
    with pytest.raises(SystemExit, match="Provide --repository or MINERU_REPO"):
        module.repository_from_args([])


def test_repository_accepts_cli_and_environment(tmp_path, monkeypatch):
    cli = tmp_path / "cli-mineru"
    env = tmp_path / "env-mineru"
    cli.mkdir()
    env.mkdir()
    assert module.repository_from_args(["--repository", str(cli)]) == cli
    monkeypatch.setenv("MINERU_REPO", str(env))
    assert module.repository_from_args([]) == env
