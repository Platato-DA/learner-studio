#!/usr/bin/env python3
"""Copy stopped local content to an isolated recovery home."""

import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
from unicodedata import normalize
import uuid

if __package__:
    from .manage import RUNTIME_HOME, STATE, active
else:
    from manage import RUNTIME_HOME, STATE, active


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _folded_parts(path: Path) -> tuple[str, ...]:
    # Treat canonical Unicode spellings and case aliases as the same path
    # before copying to a volume that may use either convention.
    return tuple(normalize("NFD", normalize("NFD", part).casefold()) for part in path.parts)


def _is_within(path: Path, root: Path) -> bool:
    parent = _folded_parts(root)
    return _folded_parts(path)[: len(parent)] == parent


def _private_runtime_control(parts: tuple[str, ...]) -> bool:
    names = {"local_auth_token", "local_bootstrap_token", "settings_secret_key"}
    return any(
        part.startswith(".") and part.lstrip(".").partition(".")[0] in names for part in parts
    )


def _protected(relative: Path) -> bool:
    parts = _folded_parts(relative)
    return (
        parts[:2] in {("data", "system"), ("multi-user", "_system")}
        or any(pair == ("user", "settings") for pair in zip(parts, parts[1:]))
        or parts[-1] in {"auth_users.json", "auth_secret", "institutions.sqlite3"}
        or _private_runtime_control(parts)
    )


def _register_path(
    relative: Path,
    namespace: dict[tuple[str, ...], tuple[tuple[str, ...], bool]],
) -> None:
    folded = _folded_parts(relative)
    for length in range(1, len(folded) + 1):
        key = folded[:length]
        original = relative.parts[:length]
        is_file = length == len(folded)
        previous = namespace.get(key)
        if previous is not None and (previous[0] != original or previous[1] or is_file):
            raise ValueError("Duplicate or aliased snapshot path")
        namespace[key] = (original, is_file)


def _content_files(root: Path):
    for directory, folders, filenames in os.walk(root):
        parent = Path(directory)
        for name in sorted(folders + filenames):
            path = parent / name
            relative = path.relative_to(root)
            if _protected(relative):
                if name in folders:
                    folders.remove(name)
                continue
            if path.is_symlink():
                raise ValueError("Refusing symlink in runtime snapshot")
            if (
                name in filenames
                and path.is_file()
                and not name.endswith(("-wal", "-shm", "-journal"))
            ):
                yield path


def _sqlite_check(path: Path):
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as connection:
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity failed")


_LOCAL_ADMIN_ID = "local-admin"
_BUILTIN_KINDS = {"system", "general"}


def _catalog_account_owner(account_dir: Path):
    # ``data/user`` is the admin scope; ``data/users/<uid>/user`` a member's.
    if account_dir.name != "user":
        return None
    if account_dir.parent.name == "data":
        return _LOCAL_ADMIN_ID
    if account_dir.parent.parent.name == "users":
        return account_dir.parent.name
    return None


def _builtin_id(owner_id: str, kind: str) -> str:
    return f"ws_{uuid.uuid5(uuid.NAMESPACE_URL, f'{owner_id}:workspace:{kind}').hex}"


def _relocate_builtin_workspaces(destination: Path, relatives) -> list:
    """Re-point managed built-in roots inside the restored registry copy.

    Catalog rows copied from the old runtime still carry its absolute
    paths.  A row is re-pointed only when it provably belongs to the
    account scope holding the catalog: built-in kind, ``follows_root``,
    the derived built-in ID for the row's owner, and a stored path in
    the managed ``<account>/user/workspaces/<id>`` layout.  Registrations
    that cannot be proven managed — including explicit external roots —
    stay untouched and are reported.  One transaction per catalog; the
    snapshot and the old home are never written.
    """
    adjustments = []
    for relative in sorted(relatives):
        if relative.name != "workspaces.sqlite3" or relative.parent.name != ".runtime":
            continue
        catalog = destination / relative
        account_dir = catalog.parent.parent
        managed_root = account_dir / "workspaces"
        owner = _catalog_account_owner(account_dir)
        relocated, kept = [], []
        with closing(sqlite3.connect(catalog, timeout=30)) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                tables = {
                    row[0]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                if "workspaces" in tables:
                    configured = None
                    if "metadata" in tables:
                        record = connection.execute(
                            "SELECT value FROM metadata WHERE key = 'root'"
                        ).fetchone()
                        configured = json.loads(record[0]) if record else None
                    for workspace_id, payload in connection.execute(
                        "SELECT id, payload FROM workspaces"
                    ).fetchall():
                        row = json.loads(payload)
                        kind = row.get("kind")
                        if kind not in _BUILTIN_KINDS:
                            continue
                        stored = row.get("path")
                        keep = None
                        if owner is not None and row.get("owner_id") != owner:
                            keep = "owner does not match the catalog account"
                        elif not row.get("follows_root") or workspace_id != _builtin_id(
                            str(row.get("owner_id")), kind
                        ):
                            keep = "not a managed built-in registration"
                        elif configured is not None:
                            keep = "managed root is configured explicitly"
                        elif not isinstance(stored, str) or not (
                            Path(stored).name == workspace_id
                            and Path(stored).parent.name == "workspaces"
                        ):
                            keep = "path does not follow the managed layout"
                        if keep is not None:
                            kept.append(
                                {
                                    "workspace_id": workspace_id,
                                    "path": stored,
                                    "reason": keep,
                                }
                            )
                            continue
                        target = managed_root / workspace_id
                        target.mkdir(mode=0o700, parents=True, exist_ok=True)
                        row["path"] = str(target)
                        connection.execute(
                            "UPDATE workspaces SET payload = ? WHERE id = ?",
                            (json.dumps(row, ensure_ascii=False), workspace_id),
                        )
                        relocated.append(
                            {
                                "workspace_id": workspace_id,
                                "kind": kind,
                                "old_path": stored,
                                "new_path": str(target),
                            }
                        )
                if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("Workspace registry integrity failed after relocation")
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        if relocated or kept:
            adjustments.append(
                {
                    "catalog": relative.as_posix(),
                    "relocated": relocated,
                    "kept": kept,
                }
            )
    return adjustments


def backup(destination):
    home = RUNTIME_HOME.resolve()
    if not home.is_dir():
        raise ValueError("The local test runtime home is missing")
    destination = destination.resolve()
    if _is_within(destination, home):
        raise ValueError("Backup destination must be outside the active runtime home")
    if destination.exists():
        raise ValueError("Backup target already exists")
    if STATE.exists() and any(
        active(record) for record in json.loads(STATE.read_text()).get("processes", [])
    ):
        raise ValueError("Stop the owned test services first for a consistent snapshot")
    sources = sorted(_content_files(home))
    namespace = {}
    for source in sources:
        _register_path(source.relative_to(home), namespace)
    destination.mkdir(parents=True, mode=0o700)
    entries = []
    for source in sources:
        relative = source.relative_to(home)
        target = destination / "home" / relative
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if source.suffix in {".db", ".sqlite", ".sqlite3"}:
            with (
                closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as src,
                closing(sqlite3.connect(target)) as dst,
            ):
                src.backup(dst)
            _sqlite_check(target)
            kind = "sqlite-backup-api"
        else:
            shutil.copy2(source, target)
            if digest(source) != digest(target):
                raise ValueError("File copy hash mismatch")
            kind = "bytes"
        target.chmod(0o600)
        entries.append(
            {
                "path": relative.as_posix(),
                "sha256": digest(target),
                "size": target.stat().st_size,
                "kind": kind,
            }
        )
    manifest = destination / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "scope": "content-only",
                "source": str(home),
                "entries": entries,
            },
            indent=2,
        )
    )
    manifest.chmod(0o600)
    return {
        "files": len(entries),
        "databases": sum(e["kind"] == "sqlite-backup-api" for e in entries),
    }


def restore(snapshot, destination):
    snapshot = snapshot.resolve()
    destination = destination.resolve()
    configured_home = os.environ.get("DEEPTUTOR_HOME")
    protected_roots = [RUNTIME_HOME.resolve()]
    if configured_home:
        protected_roots.append(Path(configured_home).expanduser().resolve())
    if _is_within(destination, snapshot) or any(
        _is_within(destination, root) for root in protected_roots
    ):
        raise ValueError("Restore must create a separate offline recovery home")
    if destination.exists():
        raise ValueError("Restore directory already exists")
    manifest = json.loads((snapshot / "manifest.json").read_text())
    if manifest.get("schema_version") != 1 or not isinstance(manifest.get("entries"), list):
        raise ValueError("Unsupported runtime snapshot")
    home = snapshot / "home"
    if home.is_symlink():
        raise ValueError("Unsafe snapshot symlink")
    sources = {}
    namespace = {}
    for entry in manifest["entries"]:
        relative = Path(entry["path"])
        if (
            relative.is_absolute()
            or not relative.parts
            or ".." in relative.parts
            or entry["kind"] not in {"bytes", "sqlite-backup-api"}
        ):
            raise ValueError("Unsafe or duplicate snapshot path")
        legacy_private_control = manifest.get(
            "scope"
        ) == "content-only" and _private_runtime_control(_folded_parts(relative))
        if _protected(relative) and not legacy_private_control:
            raise ValueError(
                "The snapshot contains protected control state. Use a content-only export."
            )
        _register_path(relative, namespace)
        source = home / relative
        if not source.is_file() or any(
            path.is_symlink() for path in (source, *source.parents) if path.is_relative_to(home)
        ):
            raise ValueError("Unsafe snapshot file or symlink")
        if source.stat().st_size != entry["size"] or digest(source) != entry["sha256"]:
            raise ValueError("Snapshot hash or size mismatch")
        if not legacy_private_control:
            sources[relative] = (source, entry)
    destination.mkdir(parents=True, mode=0o700)
    for relative, (source, entry) in sources.items():
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        shutil.copy2(source, target)
        target.chmod(0o600)
        if digest(target) != entry["sha256"]:
            raise ValueError("Restored hash mismatch")
        if entry["kind"] == "sqlite-backup-api":
            _sqlite_check(target)
    return {
        "restored_files": len(sources),
        "all_hashes_equal": True,
        # Built-in registry paths are re-pointed after byte verification;
        # the catalog copy now differs from the snapshot on purpose.
        "registry_adjustments": _relocate_builtin_workspaces(destination, sources),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    backup_parser = sub.add_parser("backup")
    backup_parser.add_argument("destination", type=Path)
    restore_parser = sub.add_parser("restore")
    restore_parser.add_argument("snapshot", type=Path)
    restore_parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    result = (
        backup(args.destination)
        if args.action == "backup"
        else restore(
            args.snapshot,
            args.destination,
        )
    )
    print(json.dumps(result))
