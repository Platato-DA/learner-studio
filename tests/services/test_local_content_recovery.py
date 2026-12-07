"""Use real local stores to prove content restore preserves current control state."""

from contextlib import closing
import json
import sqlite3

import pytest

from scripts.local_runtime import backup as recovery


def test_restore_content_preserves_legacy_control_state(tmp_path, monkeypatch):
    home = tmp_path / "active-synthetic-home"
    system = home / "data" / "system"
    control = system / "institutions.sqlite3"
    auth = system / "auth" / "users.json"
    monkeypatch.setattr(recovery, "RUNTIME_HOME", home)
    monkeypatch.setattr(recovery, "STATE", tmp_path / "owned-processes.json")
    monkeypatch.setenv("DEEPTUTOR_HOME", str(home))
    control.parent.mkdir(parents=True)
    with closing(sqlite3.connect(control)) as conn, conn:
        conn.execute("CREATE TABLE historical_usage (used_tokens INTEGER)")
        conn.execute("INSERT INTO historical_usage VALUES (25)")
    auth.parent.mkdir(parents=True)
    auth.write_text('{"auth_version":1}')
    data = home / "data" / "user" / "workspace" / "example.sqlite3"
    data.parent.mkdir(parents=True)
    with closing(sqlite3.connect(data)) as conn, conn:
        conn.execute("CREATE TABLE study (title TEXT)")
        conn.execute("INSERT INTO study VALUES ('Learner note')")

    old = tmp_path / "content-before-changes"
    recovery.backup(old)
    manifest = json.loads((old / "manifest.json").read_text())
    assert [entry["path"] for entry in manifest["entries"]] == [data.relative_to(home).as_posix()]

    auth.write_text('{"auth_version":2}')
    authority_hashes = (recovery.digest(control), recovery.digest(auth))

    restored = tmp_path / "isolated-contents"
    assert recovery.restore(old, restored) == {
        "restored_files": 1,
        "all_hashes_equal": True,
        "registry_adjustments": [],
    }
    assert not (restored / "data" / "system").exists()
    with closing(sqlite3.connect(restored / data.relative_to(home))) as conn:
        assert conn.execute("SELECT title FROM study").fetchall() == [("Learner note",)]
    assert authority_hashes == (recovery.digest(control), recovery.digest(auth))

    # A stale full-home snapshot cannot be promoted through this tool, even
    # with a matching manifest and valid bytes.
    injected = old / "home" / "data" / "system" / "auth" / "users.json"
    injected.parent.mkdir(parents=True)
    injected.write_text('{"auth_version":1}')
    manifest["entries"].append(
        {
            "path": "data/system/auth/users.json",
            "sha256": recovery.digest(injected),
            "size": injected.stat().st_size,
            "kind": "bytes",
        }
    )
    (old / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="protected control state"):
        recovery.restore(old, tmp_path / "reject-stale-control")
    assert not (tmp_path / "reject-stale-control").exists()


def _entry(root, relative, *, kind="bytes"):
    source = root / relative
    return {
        "path": relative,
        "sha256": recovery.digest(source),
        "size": source.stat().st_size,
        "kind": kind,
    }


def test_content_snapshots_exclude_and_never_restore_private_runtime_tokens(tmp_path, monkeypatch):
    home = tmp_path / "source"
    monkeypatch.setattr(recovery, "RUNTIME_HOME", home)
    monkeypatch.setattr(recovery, "STATE", tmp_path / "owned-processes.json")
    user = home / "data/user"
    user.mkdir(parents=True)
    note = "data/user/note.txt"
    (home / note).write_text("Restorable study note")
    control_files = [
        "data/user/.local_auth_token",
        "data/user/.local_bootstrap_token",
        "data/user/.settings_secret_key",
        "data/user/..SETTINGS_SECRET_KEY.staged.tmp",
    ]
    for name in control_files:
        (home / name).write_text("Invalid synthetic token")

    snapshot = tmp_path / "backup"
    assert recovery.backup(snapshot) == {"files": 1, "databases": 0}
    manifest_path = snapshot / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    assert [entry["path"] for entry in manifest["entries"]] == [note]
    for name in control_files:
        (snapshot / "home" / name).write_text("Invalid synthetic token")
        manifest["entries"].append(_entry(snapshot / "home", name))
    manifest_path.write_text(json.dumps(manifest))

    destination = tmp_path / "restored"
    assert recovery.restore(snapshot, destination)["restored_files"] == 1
    assert (destination / note).read_text() == "Restorable study note"
    assert not any((destination / name).exists() for name in control_files)


def test_content_copy_rejects_case_alias_of_valid_ledger(tmp_path, monkeypatch):
    snapshot = tmp_path / "synthetic-snapshot"
    home = snapshot / "home"
    relative = "DATA/System/Institutions.sqlite3"
    ledger = home / relative
    ledger.parent.mkdir(parents=True)
    with closing(sqlite3.connect(ledger)) as conn, conn:
        conn.execute("CREATE TABLE synthetic_ledger (used INTEGER NOT NULL)")
        conn.execute("INSERT INTO synthetic_ledger VALUES (100)")
    entry = _entry(home, relative, kind="sqlite-backup-api")
    (snapshot / "manifest.json").write_text(json.dumps({"schema_version": 1, "entries": [entry]}))

    restored = tmp_path / "rejected-restore"
    with pytest.raises(ValueError, match="protected control state"):
        recovery.restore(snapshot, restored)
    assert not restored.exists()
    assert recovery.digest(ledger) == entry["sha256"]

    monkeypatch.setattr(recovery, "RUNTIME_HOME", home)
    monkeypatch.setattr(recovery, "STATE", tmp_path / "owned-processes.json")
    exported = tmp_path / "content-only"
    assert recovery.backup(exported) == {"files": 0, "databases": 0}
    assert json.loads((exported / "manifest.json").read_text())["entries"] == []


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("data/workspace/Notes.txt", "data/workspace/notes.txt"),
        ("data/workspace/caf\u00e9.txt", "data/workspace/cafe\u0301.txt"),
        ("data/Workspace/one.txt", "data/workspace/two.txt"),
    ],
)
def test_restore_rejects_valid_hashes_with_aliased_names(tmp_path, first, second):
    snapshot = tmp_path / "synthetic-snapshot"
    home = snapshot / "home"
    entries = []
    for relative in (first, second):
        source = home / relative
        source.parent.mkdir(parents=True, exist_ok=True)
        # Use identical bytes so both manifest entries have valid hashes
        # even on a volume that stores both names as one physical file.
        source.write_bytes(b"Synthetic note")
        entries.append(_entry(home, relative))
    (snapshot / "manifest.json").write_text(json.dumps({"schema_version": 1, "entries": entries}))

    restored = tmp_path / "rejected-restore"
    with pytest.raises(ValueError, match="Duplicate or aliased"):
        recovery.restore(snapshot, restored)
    assert not restored.exists()
