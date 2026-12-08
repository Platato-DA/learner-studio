"""Credential settings keep owner-only modes without rewriting valid contents."""

import json
import os
from pathlib import Path
import stat
from typing import Any

import pytest

from deeptutor.services.config import runtime_settings
from deeptutor.services.config.model_catalog import ModelCatalogService
from deeptutor.services.config.runtime_settings import RuntimeSettingsService
from deeptutor.services.config.settings_draft import SettingsDraftService

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX file permissions")


@pytest.mark.parametrize(
    ("name", "settings"),
    [
        ("auth", {"password_hash": "test-hash"}),
        ("integrations", {"pocketbase_admin_password": "test-password"}),
        ("document_parsing", {"engines": {"mineru": {"api_token": "test-parser-token"}}}),
        ("pageindex", {"api_key": "test-pageindex-key"}),
        ("ima", {"api_key": "test-ima-key"}),
        ("lightrag_server", {"api_key": "test-lightrag-key"}),
    ],
)
def test_loading_runtime_settings_repairs_an_imported_file(
    tmp_path: Path, name: str, settings: dict[str, Any]
) -> None:
    service = RuntimeSettingsService(tmp_path, process_env={})
    path = service.path_for(name)
    expected = getattr(service, f"save_{name}")(settings)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600

    original = path.read_bytes()
    inode = path.stat().st_ino
    path.chmod(0o664)

    assert getattr(service, f"load_{name}")() == expected
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert path.stat().st_ino == inode
    assert path.read_bytes() == original


@pytest.mark.parametrize("draft", [False, True])
def test_loading_model_credentials_repairs_an_imported_file(tmp_path: Path, draft: bool) -> None:
    catalog = ModelCatalogService(tmp_path / "model_catalog.json")
    current = catalog.load()
    current["connections"] = [{"provider": "openai", "api_key": "test-model-key"}]
    service: SettingsDraftService | ModelCatalogService
    if draft:
        service = SettingsDraftService(tmp_path / "settings_draft.json")
        expected = service.save({"catalog": current})
    else:
        service = catalog
        expected = service.save(current)
    path = service.path
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    original = path.read_bytes()
    inode = path.stat().st_ino
    path.chmod(0o644)

    assert service.load() == expected
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert path.stat().st_ino == inode
    assert path.read_bytes() == original


def test_bootstrap_protects_existing_draft(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    draft = SettingsDraftService(tmp_path / "settings_draft.json")
    saved = draft.save({"catalog": {"api_key": "test-draft-key"}})
    draft.path.chmod(0o644)
    monkeypatch.setattr(runtime_settings, "_global_settings_dir", lambda: tmp_path)
    monkeypatch.setattr(
        runtime_settings.get_path_service(),
        "get_settings_file",
        lambda name: tmp_path / f"{name}.json",
    )

    runtime_settings.ensure_runtime_settings_files()

    assert stat.S_IMODE(draft.path.stat().st_mode) == 0o600
    assert draft.load() == saved


def test_loading_legacy_parser_credentials_keeps_key_private(tmp_path: Path) -> None:
    service = RuntimeSettingsService(tmp_path, process_env={})
    legacy = service.path_for("mineru")
    legacy.write_text(json.dumps({"api_token": "test-legacy-token"}), encoding="utf-8")
    legacy.chmod(0o644)

    assert service.load_mineru()["api_token"] == "test-legacy-token"
    assert not legacy.exists()
    assert stat.S_IMODE(service.path_for("document_parsing").stat().st_mode) == 0o600


def test_permission_failure_keeps_existing_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = RuntimeSettingsService(tmp_path, process_env={})
    service.save_pageindex({"api_key": "test-pageindex-key"})
    path = service.path_for("pageindex")
    original = path.read_bytes()
    path.chmod(0o644)

    def deny_permission_change(_fd: int, _mode: int) -> None:
        raise PermissionError("test private file is locked")

    monkeypatch.setattr(os, "fchmod", deny_permission_change)

    with pytest.raises(PermissionError, match="test private file is locked"):
        service.load_pageindex()
    assert path.read_bytes() == original
