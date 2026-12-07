"""The account's legacy task files are discovered without modifying their registration."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3

import pytest

from deeptutor.multi_user import paths as user_paths
from deeptutor.multi_user.context import get_current_user_or_none
from deeptutor.multi_user.models import CurrentUser, UserScope
from deeptutor.multi_user.paths import user_context
from deeptutor.services import task_board_legacy
from deeptutor.services.path_service import PathService
from deeptutor.services.task_board_legacy import (
    account_legacy_card_sources,
    bind_legacy_card_sources,
    readonly_account_paths,
)
from deeptutor.services.workspace import ContentWorkspaceService


def _user(root: Path, name: str) -> CurrentUser:
    return CurrentUser(
        id=name, username=name, role="user", scope=UserScope(kind="user", user_id=name, root=root)
    )


def _write_old_card(workspace_dir: Path, title: str) -> Path:
    path = workspace_dir / "task-board" / "cards.sqlite"
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("CREATE TABLE cards(id TEXT PRIMARY KEY, title TEXT)")
        connection.execute("INSERT INTO cards VALUES (?, ?)", (title, title))
    return path


def test_an_empty_account_lookup_creates_no_database_or_directories(tmp_path, monkeypatch):
    root = tmp_path / "first-account"
    monkeypatch.delenv("DEEPTUTOR_WORKSPACE_ROOT", raising=False)
    with user_context(_user(root, "learner")):
        assert readonly_account_paths().workspace_root == root
        assert account_legacy_card_sources() == []
    assert not root.exists()


def test_a_bound_empty_poll_reuses_paths_and_context_without_creating_directories(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("DEEPTUTOR_WORKSPACE_ROOT", raising=False)
    user = _user(tmp_path / "unused", "learner")
    with user_context(user):
        read = bind_legacy_card_sources(readonly_account_paths(), user)

        def reject_reconstruction(*args):
            raise AssertionError("An idle subscription rebuilt its account, paths or context")

        monkeypatch.setattr(task_board_legacy, "user_context", reject_reconstruction)
        monkeypatch.setattr(task_board_legacy, "readonly_account_paths", reject_reconstruction)
        monkeypatch.setattr(ContentWorkspaceService, "_catalog_file", reject_reconstruction)
        monkeypatch.setattr(ContentWorkspaceService, "_settings_file", reject_reconstruction)
        monkeypatch.setattr(PathService, "get_workspace_dir", reject_reconstruction)
        assert read() == []
        assert read() == []
    assert not user.scope.root.exists()


def test_a_subscriber_retains_its_owner_including_local_admin_across_contexts(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("DEEPTUTOR_WORKSPACE_ROOT", raising=False)
    monkeypatch.setenv("DEEPTUTOR_WORKSPACE_ALLOWED_ROOTS", str(tmp_path))
    admin_paths = PathService(tmp_path / "local")
    monkeypatch.setattr(PathService, "_instance", admin_paths)
    monkeypatch.setattr(user_paths, "ADMIN_WORKSPACE_ROOT", admin_paths.workspace_root)
    alice = _user(tmp_path / "alice", "alice")
    bob = _user(tmp_path / "bob", "bob")

    def registered_source(account, name):
        folder = tmp_path / name
        folder.mkdir()
        registration = ContentWorkspaceService(account_paths=account).create_workspace(
            name, str(folder)
        )
        file = _write_old_card(folder / ".deeptutor/data/user/workspace", name)
        return [(registration["workspace_id"], file)]

    assert get_current_user_or_none() is None
    admin_read = bind_legacy_card_sources(admin_paths, None)
    admin_expected = registered_source(admin_paths, "local-folder")
    with user_context(alice):
        alice_paths = readonly_account_paths()
        alice_read = bind_legacy_card_sources(alice_paths, alice)
        alice_expected = registered_source(alice_paths, "alice-folder")
    with user_context(bob):
        assert account_legacy_card_sources() == []
        assert bind_legacy_card_sources(alice_paths, bob)() == []
        assert alice_read() == alice_expected
        assert admin_read() == admin_expected
        assert get_current_user_or_none() is bob
    assert alice_read() == alice_expected
    assert admin_read() == admin_expected
    assert get_current_user_or_none() is None


def test_late_workspace_registration_and_offline_volume_keep_source_precedence(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("DEEPTUTOR_WORKSPACE_ROOT", raising=False)
    monkeypatch.setenv("DEEPTUTOR_WORKSPACE_ALLOWED_ROOTS", str(tmp_path))
    alice = _user(tmp_path / "accounts" / "alice", "alice")
    bob = _user(tmp_path / "accounts" / "bob", "bob")
    volume = tmp_path / "media" / "registered"
    old_folder = tmp_path / "media" / "old-setting"
    volume.mkdir(parents=True)
    old_folder.mkdir()
    with user_context(alice):
        service = ContentWorkspaceService()
        default = _write_old_card(readonly_account_paths().get_workspace_dir(), "default")
        assert account_legacy_card_sources() == [("", default)]
        registered_file = _write_old_card(volume / ".deeptutor/data/user/workspace", "registered")
        registration = service.create_workspace("Registered", str(volume))
        old_file = _write_old_card(old_folder / ".deeptutor/data/user/workspace", "old")
        old = service.set_workspace(old_folder)
        original_rows = service._catalog()
        assert old.workspace_id not in {r["workspace_id"] for r in original_rows}

        # A normal lookup must not invoke a writable validation probe or enroll the old binding.
        def require_no_probe(*args):
            raise AssertionError("A task read tried to write a workspace readiness probe")

        monkeypatch.setattr(ContentWorkspaceService, "_ensure_ready", require_no_probe)
        expected = [
            ("", default),
            (registration["workspace_id"], registered_file),
            (old.workspace_id, old_file),
        ]
        assert account_legacy_card_sources() == expected
        hidden = volume.with_name("disconnected")
        volume.rename(hidden)
        assert account_legacy_card_sources() == [("", default), (old.workspace_id, old_file)]
        hidden.rename(volume)
        assert account_legacy_card_sources() == expected
        with monkeypatch.context() as mount:
            real_stat = os.stat

            def revoked_volume(path, *args, **kwargs):
                if path == registered_file:
                    raise PermissionError("The mounted folder is unavailable")
                return real_stat(path, *args, **kwargs)

            mount.setattr(os, "stat", revoked_volume)
            assert account_legacy_card_sources() == [("", default), (old.workspace_id, old_file)]
        assert account_legacy_card_sources() == expected
        assert service._catalog() == original_rows
    with user_context(bob):
        assert account_legacy_card_sources() == []
        bob_default = _write_old_card(readonly_account_paths().get_workspace_dir(), "bob")
        assert account_legacy_card_sources() == [("", bob_default)]
    with user_context(alice):
        assert account_legacy_card_sources() == expected


def test_an_explicitly_saved_default_folder_can_have_workspace_scoped_legacy_cards(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("DEEPTUTOR_WORKSPACE_ROOT", raising=False)
    monkeypatch.setenv("DEEPTUTOR_WORKSPACE_ALLOWED_ROOTS", str(tmp_path))
    with user_context(_user(tmp_path / "alice", "alice")):
        service = ContentWorkspaceService()
        default = service.default_binding()
        account_card = _write_old_card(default.root, "account")
        workspace_card = _write_old_card(default.root / ".deeptutor/data/user/workspace", "folder")
        assert account_legacy_card_sources() == [("", account_card)]
        service.set_workspace(None)
        expected = [("", account_card), (default.workspace_id, workspace_card)]
        assert account_legacy_card_sources() == expected
        assert not service._catalog_file().exists()
        assert default.workspace_id in {row["workspace_id"] for row in service.list_workspaces()}
        assert account_legacy_card_sources() == expected


def test_a_new_registration_in_an_uncheckpointed_wal_is_visible_to_an_existing_reader(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("DEEPTUTOR_WORKSPACE_ROOT", raising=False)
    monkeypatch.setenv("DEEPTUTOR_WORKSPACE_ALLOWED_ROOTS", str(tmp_path))
    with user_context(_user(tmp_path / "alice", "alice")):
        service = ContentWorkspaceService()
        first, second = tmp_path / "first", tmp_path / "second"
        first.mkdir()
        second.mkdir()
        service.create_workspace("First", str(first))
        card = _write_old_card(second / ".deeptutor/data/user/workspace", "second")
        registry = service._catalog_file()
        with closing(sqlite3.connect(f"{registry.as_uri()}?mode=ro", uri=True)) as observer:
            observer.execute("BEGIN")
            count_sql = "SELECT count(*) FROM workspaces"
            previous_count = observer.execute(count_sql).fetchone()
            assert account_legacy_card_sources() == []
            registration = service.create_workspace("Second", str(second))
            assert registry.with_name(registry.name + "-wal").stat().st_size > 0
            assert observer.execute(count_sql).fetchone() == previous_count
            assert account_legacy_card_sources() == [(registration["workspace_id"], card)]


def test_hot_bound_source_rechecks_permissions_without_reopening_its_catalog(tmp_path, monkeypatch):
    monkeypatch.delenv("DEEPTUTOR_WORKSPACE_ROOT", raising=False)
    volume = tmp_path / "chemistry"
    volume.mkdir()
    monkeypatch.setenv("DEEPTUTOR_WORKSPACE_ALLOWED_ROOTS", str(volume))
    user = _user(tmp_path / "account", "learner")
    with user_context(user):
        paths = readonly_account_paths()
        service = ContentWorkspaceService(account_paths=paths)
        registration = service.create_workspace("Chemistry", str(volume))
        file = _write_old_card(volume / ".deeptutor/data/user/workspace", "Lab notes")
        read = bind_legacy_card_sources(paths, user)
        expected = [(registration["workspace_id"], file)]
        assert read() == expected
        real_catalog = ContentWorkspaceService._catalog
        counts = []

        def counted_catalog(self):
            counts.append(True)
            return real_catalog(self)

        monkeypatch.setattr(ContentWorkspaceService, "_catalog", counted_catalog)
        assert read() == expected
        real_access = os.access
        for revoked in (volume, volume / "outputs", file):
            with monkeypatch.context() as mount:
                mount.setattr(
                    os, "access", lambda path, mode: path != revoked and real_access(path, mode)
                )
                assert read() == []
            assert read() == expected
        assert counts == []
        mode = file.stat().st_mode
        file.chmod(0)
        try:
            if not os.access(file, os.R_OK):  # The OS may allow the superuser to read.
                assert read() == []
        finally:
            file.chmod(mode)
        authorizations = tmp_path / "other"
        authorizations.mkdir()
        monkeypatch.setenv("DEEPTUTOR_WORKSPACE_ALLOWED_ROOTS", str(authorizations))
        assert read() == []
        monkeypatch.setenv("DEEPTUTOR_WORKSPACE_ALLOWED_ROOTS", str(volume))
        assert read() == expected
        assert counts


@pytest.mark.parametrize(
    "part",
    [
        ".deeptutor",
        ".deeptutor/data",
        ".deeptutor/data/user",
        ".deeptutor/data/user/workspace",
        ".deeptutor/data/user/workspace/task-board",
        ".deeptutor/data/user/workspace/task-board/cards.sqlite",
    ],
)
def test_warm_source_rejects_a_redirected_private_component_then_recovers(
    tmp_path, monkeypatch, part
):
    monkeypatch.delenv("DEEPTUTOR_WORKSPACE_ROOT", raising=False)
    monkeypatch.setenv("DEEPTUTOR_WORKSPACE_ALLOWED_ROOTS", str(tmp_path))
    volume = tmp_path / "course"
    volume.mkdir()
    user = _user(tmp_path / "account", "learner")
    with user_context(user):
        paths = readonly_account_paths()
        registration = ContentWorkspaceService(account_paths=paths).create_workspace(
            "Course", str(volume)
        )
        file = _write_old_card(volume / ".deeptutor/data/user/workspace", "Original")
        read = bind_legacy_card_sources(paths, user)
        expected = [(registration["workspace_id"], file)]
        assert read() == expected
        named, detached = volume / part, tmp_path / "detached"
        named.rename(detached)
        named.symlink_to(detached, target_is_directory=detached.is_dir())
        assert file.is_file() and read() == []
        named.unlink()
        detached.rename(named)
        assert read() == expected


def test_cached_scope_observes_retargeted_allowed_root_and_output_links(tmp_path, monkeypatch):
    monkeypatch.delenv("DEEPTUTOR_WORKSPACE_ROOT", raising=False)
    allowed, other, grant = (tmp_path / name for name in ("allowed", "other", "grant"))
    volume = allowed / "mathematics"
    volume.mkdir(parents=True)
    other.mkdir()
    grant.symlink_to(allowed, target_is_directory=True)
    monkeypatch.setenv("DEEPTUTOR_WORKSPACE_ALLOWED_ROOTS", str(grant))
    user = _user(tmp_path / "account", "learner")
    with user_context(user):
        paths = readonly_account_paths()
        registration = ContentWorkspaceService(account_paths=paths).create_workspace(
            "Math", str(volume)
        )
        file = _write_old_card(volume / ".deeptutor/data/user/workspace", "Original")
        expected = [(registration["workspace_id"], file)]
        read = bind_legacy_card_sources(paths, user)
        assert read() == expected
        grant.unlink()
        grant.symlink_to(other, target_is_directory=True)
        assert file.is_file() and read() == []
        grant.unlink()
        grant.symlink_to(allowed, target_is_directory=True)
        assert read() == expected

        outputs, inside = volume / "outputs", volume / "own outputs"
        outputs.rename(inside)
        outputs.symlink_to(other, target_is_directory=True)
        assert read() == []
        outputs.unlink()
        outputs.symlink_to(inside, target_is_directory=True)
        assert read() == expected

        moved = other / "relocated mathematics"
        volume.rename(moved)
        volume.symlink_to(moved, target_is_directory=True)
        assert file.is_file() and read() == []
        volume.unlink()
        moved.rename(volume)
        assert read() == expected


def test_a_returning_volume_follows_its_current_registration(tmp_path, monkeypatch):
    monkeypatch.delenv("DEEPTUTOR_WORKSPACE_ROOT", raising=False)
    monkeypatch.setenv("DEEPTUTOR_WORKSPACE_ALLOWED_ROOTS", str(tmp_path))
    first, second, drive = (tmp_path / name for name in ("First", "Second", "Drive"))
    user = _user(tmp_path / "account", "learner")
    with user_context(user):
        paths = readonly_account_paths()
        service = ContentWorkspaceService(account_paths=paths)
        ids = []
        for folder in (first, second):
            folder.mkdir()
            ids.append(service.create_workspace(folder.name, str(folder))["workspace_id"])
            folder.rename(tmp_path / (folder.name + "-unplugged"))
        file = _write_old_card(drive / ".deeptutor/data/user/workspace", "Same physical card")
        read = bind_legacy_card_sources(paths, user)
        first.symlink_to(drive, target_is_directory=True)
        assert read() == [(ids[0], file)]
        first.unlink()
        second.symlink_to(drive, target_is_directory=True)
        assert read() == [(ids[1], file)]
