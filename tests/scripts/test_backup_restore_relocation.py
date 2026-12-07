"""Restore relocation: managed built-in roots follow the recovery home."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import uuid

import pytest

LOCAL_RUNTIME = Path(__file__).resolve().parents[2] / "scripts" / "local_runtime"
ADMIN = "local-admin"


def _load_backup_module():
    sys.path.insert(0, str(LOCAL_RUNTIME))
    try:
        spec = importlib.util.spec_from_file_location(
            "local_runtime_backup_under_test", LOCAL_RUNTIME / "backup.py"
        )
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(LOCAL_RUNTIME))


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _builtin_row(owner: str, kind: str, root: Path) -> dict:
    workspace_id = f"ws_{uuid.uuid5(uuid.NAMESPACE_URL, f'{owner}:workspace:{kind}').hex}"
    return {
        "workspace_id": workspace_id,
        "owner_id": owner,
        "path": str(root / workspace_id),
        "display_name": f"{kind.title()} workspace",
        "kind": kind,
        "follows_root": True,
        "archived": False,
        "created_at": "2026-01-01T00:00:00+00:00",
    }


def _catalog(path: Path, rows: list[dict], metadata: dict | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE workspaces (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        conn.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        for row in rows:
            conn.execute(
                "INSERT INTO workspaces VALUES (?, ?)",
                (row["workspace_id"], json.dumps(row, ensure_ascii=False)),
            )
        for key, value in (metadata or {}).items():
            conn.execute("INSERT INTO metadata VALUES (?, ?)", (key, json.dumps(value)))


def _snapshot(tmp_path: Path, files: dict[str, tuple[str, Path | bytes]]) -> Path:
    snapshot = tmp_path / "snapshot"
    entries = []
    for relative, (kind, payload) in files.items():
        target = snapshot / "home" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(payload, bytes):
            target.write_bytes(payload)
        else:
            shutil.copy2(payload, target)
        entries.append(
            {
                "path": relative,
                "sha256": _sha256(target),
                "size": target.stat().st_size,
                "kind": kind,
            }
        )
    (snapshot / "manifest.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "scope": "content-only",
                "source": str(tmp_path / "old-home"),
                "entries": entries,
            }
        )
    )
    return snapshot


def _admin_rows(old_home: Path) -> list[dict]:
    managed = old_home / "data/user/workspaces"
    return [
        _builtin_row(ADMIN, "system", managed),
        _builtin_row(ADMIN, "general", managed),
    ]


def _rows(path: Path) -> dict[str, dict]:
    with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as conn:
        return {
            row[0]: json.loads(row[1]) for row in conn.execute("SELECT id, payload FROM workspaces")
        }


@pytest.fixture(name="module")
def backup_module():
    return _load_backup_module()


def _fixture(tmp_path: Path, rows: list[dict], metadata: dict | None = None) -> Path:
    catalog = tmp_path / "db/workspaces.sqlite3"
    _catalog(catalog, rows, metadata)
    return _snapshot(
        tmp_path,
        {
            "data/user/.runtime/workspaces.sqlite3": ("sqlite-backup-api", catalog),
            "data/user/workspace/note.txt": ("bytes", b"content"),
        },
    )


def test_relocates_builtins_with_old_home_gone(module, tmp_path):
    old_home = tmp_path / "old-home"
    rows = _admin_rows(old_home)
    snapshot = _fixture(tmp_path, rows)
    before = _sha256(snapshot / "home/data/user/.runtime/workspaces.sqlite3")

    destination = tmp_path / "recovered"
    receipt = module.restore(snapshot, destination)

    restored = _rows(destination / "data/user/.runtime/workspaces.sqlite3")
    assert receipt["restored_files"] == 2 and receipt["all_hashes_equal"]
    for row in rows:
        entry = restored[row["workspace_id"]]
        expected = destination / "data/user/workspaces" / row["workspace_id"]
        assert entry["path"] == str(expected)
        assert expected.is_dir()
        for key in ("owner_id", "kind", "display_name", "created_at"):
            assert entry[key] == row[key]
    adjustments = receipt["registry_adjustments"]
    assert [item["workspace_id"] for item in adjustments[0]["relocated"]] == [
        row["workspace_id"] for row in rows
    ]
    assert all(item["old_path"].startswith(str(old_home)) for item in adjustments[0]["relocated"])
    # The snapshot itself is never rewritten.
    assert _sha256(snapshot / "home/data/user/.runtime/workspaces.sqlite3") == before


def test_relocates_builtins_with_old_home_present(module, tmp_path):
    old_home = tmp_path / "old-home"
    rows = _admin_rows(old_home)
    snapshot = _fixture(tmp_path, rows)
    sentinel = old_home / "data/user/workspaces" / rows[0]["workspace_id"] / "old.txt"
    sentinel.parent.mkdir(parents=True)
    sentinel.write_text("original")

    destination = tmp_path / "recovered"
    module.restore(snapshot, destination)

    restored = _rows(destination / "data/user/.runtime/workspaces.sqlite3")
    for row in rows:
        assert restored[row["workspace_id"]]["path"] == str(
            destination / "data/user/workspaces" / row["workspace_id"]
        )
    # The old home is never a write target.
    assert sentinel.read_text() == "original"
    old_registry = old_home / "data/user/.runtime/workspaces.sqlite3"
    assert not old_registry.exists()


def test_member_scope_catalog_relocates(module, tmp_path):
    old_home = tmp_path / "old-home"
    member_rows = [
        _builtin_row("member-1", "system", old_home / "data/users/member-1/user/workspaces"),
        _builtin_row("member-1", "general", old_home / "data/users/member-1/user/workspaces"),
    ]
    catalog = tmp_path / "db/workspaces.sqlite3"
    _catalog(catalog, member_rows)
    snapshot = _snapshot(
        tmp_path,
        {"data/users/member-1/user/.runtime/workspaces.sqlite3": ("sqlite-backup-api", catalog)},
    )

    destination = tmp_path / "recovered"
    module.restore(snapshot, destination)

    restored = _rows(destination / "data/users/member-1/user/.runtime/workspaces.sqlite3")
    for row in member_rows:
        assert restored[row["workspace_id"]]["path"] == str(
            destination / "data/users/member-1/user/workspaces" / row["workspace_id"]
        )


def test_external_and_unproven_rows_kept(module, tmp_path):
    old_home = tmp_path / "old-home"
    rows = _admin_rows(old_home)
    external = {
        "workspace_id": "ws_external",
        "owner_id": ADMIN,
        "path": str(tmp_path / "external-vault"),
        "display_name": "External",
        "kind": "workspace",
        "follows_root": False,
        "archived": False,
        "created_at": "2026-01-01T00:00:00+00:00",
    }
    odd = _builtin_row(ADMIN, "system", old_home / "elsewhere")
    odd["workspace_id"] = "ws_custom_system"
    rows += [external, odd]
    snapshot = _fixture(tmp_path, rows)

    destination = tmp_path / "recovered"
    receipt = module.restore(snapshot, destination)

    restored = _rows(destination / "data/user/.runtime/workspaces.sqlite3")
    assert restored["ws_external"]["path"] == external["path"]
    assert restored["ws_custom_system"]["path"] == odd["path"]
    kept = receipt["registry_adjustments"][0]["kept"]
    assert kept and kept[0]["workspace_id"] == "ws_custom_system"
    assert len(receipt["registry_adjustments"][0]["relocated"]) == 2


def test_configured_managed_root_kept_and_reported(module, tmp_path):
    old_home = tmp_path / "old-home"
    rows = _admin_rows(old_home)
    snapshot = _fixture(tmp_path, rows, metadata={"root": str(old_home / "custom-root")})

    destination = tmp_path / "recovered"
    receipt = module.restore(snapshot, destination)

    restored = _rows(destination / "data/user/.runtime/workspaces.sqlite3")
    for row in rows:
        assert restored[row["workspace_id"]]["path"] == row["path"]
    kept = receipt["registry_adjustments"][0]["kept"]
    assert {item["workspace_id"] for item in kept} == {row["workspace_id"] for row in rows}
    assert not receipt["registry_adjustments"][0]["relocated"]


def test_restore_retry_and_repeat(module, tmp_path):
    snapshot = _fixture(tmp_path, _admin_rows(tmp_path / "old-home"))
    first = module.restore(snapshot, tmp_path / "recovered-a")
    second = module.restore(snapshot, tmp_path / "recovered-b")
    assert first["restored_files"] == second["restored_files"] == 2
    for receipt, destination in ((first, "recovered-a"), (second, "recovered-b")):
        relocated = receipt["registry_adjustments"][0]["relocated"]
        assert all(str(tmp_path / destination) in item["new_path"] for item in relocated)
    with pytest.raises(ValueError, match="already exists"):
        module.restore(snapshot, tmp_path / "recovered-a")
