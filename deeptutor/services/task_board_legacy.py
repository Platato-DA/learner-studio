"""Find the current account's old task files without registering or creating workspaces."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path

from deeptutor.multi_user.context import get_current_user_or_none
from deeptutor.multi_user.models import CurrentUser
from deeptutor.multi_user.paths import get_path_service_for_scope, local_admin_user, user_context
from deeptutor.services.path_service import PathService
from deeptutor.services.workspace import ContentWorkspaceService, WorkspaceBinding, WorkspaceError


def readonly_account_paths() -> PathService:
    user = get_current_user_or_none()
    return (
        get_path_service_for_scope(user.scope) if user is not None else PathService.get_instance()
    )


def _card_file(source: Path) -> Path | None:
    if not os.path.isfile(source) or source.parent.is_symlink() or source.is_symlink():
        return None
    return source if os.access(source, os.R_OK) else None


def _workspace_bindings(service: ContentWorkspaceService) -> Iterator[WorkspaceBinding]:
    # list_workspaces also publishes missing registrations. Its order is existing
    # registrations, then the old active folder, then the other saved bindings.
    rows = service._catalog()
    known_ids = {row["workspace_id"] for row in rows}
    known_roots = {Path(row["path"]).expanduser().resolve() for row in rows}
    for row in rows:
        if row["kind"] == "workspace":
            try:
                yield service._registered_binding(row)
            except WorkspaceError:
                continue

    current = service.current_binding()
    old_ids = [] if current.is_default else [current.workspace_id]
    old_ids.extend(
        row["id"]
        for row in service._read_settings().get("bindings") or []
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    )
    for workspace_id in old_ids:
        if workspace_id in known_ids:
            continue
        known_ids.add(workspace_id)
        try:
            binding = service.binding_by_id(workspace_id)
        except WorkspaceError:
            continue
        if binding.root not in known_roots:
            known_roots.add(binding.root)
            yield binding


def _file_stamp(path: Path) -> tuple[int, int, int, int, int] | None:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


_LEGACY_CARDS = Path(".deeptutor/data/user/workspace/task-board/cards.sqlite")


@dataclass(frozen=True)
class _BoundCards:
    workspace_id: str
    root: Path
    file: Path
    private_dirs: tuple[Path, ...]
    outputs: Path

    @classmethod
    def from_binding(cls, binding: WorkspaceBinding) -> _BoundCards:
        file = binding.root / _LEGACY_CARDS
        # WorkspacePathService refuses links at every level of its private store.
        private_dirs = tuple(
            p for p in file.parents if p.is_relative_to(binding.root) and p != binding.root
        )
        return cls(binding.workspace_id, binding.root, file, private_dirs, binding.root / "outputs")

    def readable(self) -> bool:
        if not os.path.isfile(self.file) or not os.access(self.file, os.R_OK):
            return False
        if self.file.is_symlink() or any(path.is_symlink() for path in self.private_dirs):
            return False
        if not os.access(self.root, os.R_OK | os.X_OK):
            return False
        # Keep the normal output readiness check read-only. A link is permitted
        # only when it still leads into this workspace.
        if self.outputs.is_symlink() and not Path(os.path.realpath(self.outputs)).is_relative_to(
            self.root
        ):
            return False
        if os.path.lexists(self.outputs):
            return self.outputs.is_dir() and os.access(self.outputs, os.W_OK | os.X_OK)
        return os.access(self.root, os.W_OK | os.X_OK)


def _policy_targets(paths: list[Path]) -> Callable[[], tuple[str, ...]]:
    """Check shared ancestors once per poll; resolve full targets only for actual links."""
    paths = list(dict.fromkeys(path.absolute() for path in paths))
    parents = tuple(
        dict.fromkeys(
            part for path in paths for part in (path, *path.parents) if part.parent != part
        )
    )
    plain_targets = tuple(os.path.normpath(path) for path in paths)

    def current() -> tuple[str, ...]:
        if any(os.path.islink(parent) for parent in parents):
            return tuple(os.path.realpath(path) for path in paths)
        return plain_targets

    return current


@lru_cache(maxsize=128)
def bind_legacy_card_sources(
    account: PathService, user: CurrentUser | None
) -> Callable[[], list[tuple[str, Path]]]:
    """Capture the subscriber's account and paths; observe its files anew on each read."""
    expected = (
        get_path_service_for_scope(user.scope) if user is not None else PathService.get_instance()
    )
    if account.get_runtime_state_dir() != expected.get_runtime_state_dir():
        return lambda: []

    bound_user = user if user is not None else local_admin_user()
    default_file = account.get_workspace_dir() / "task-board/cards.sqlite"
    service = ContentWorkspaceService(account_paths=account)
    catalog = service._catalog_file()
    journal = catalog.with_name(catalog.name + "-wal")
    settings = service._settings_file()

    @lru_cache(maxsize=1)
    def bind_mounted_files(catalog_stamp, journal_stamp, settings_stamp, deployment, allowed):
        # The signatures invalidate only names. Permissions and returning volumes
        # are checked live before any candidate becomes a readable source.
        roots = [row["path"] for row in service._catalog() if row["kind"] == "workspace"]
        roots.extend(
            row["path"]
            for row in service._read_settings().get("bindings") or []
            if isinstance(row, dict) and isinstance(row.get("path"), str) and row["path"]
        )
        if deployment:
            roots.append(deployment)
        candidates = tuple(
            (parent, parent / _LEGACY_CARDS)
            for parent in dict.fromkeys(Path(root).expanduser() for root in roots)
        )
        # The administrator can move an allowed directory, including through a
        # symlink, without changing the registry. Keep its live physical target.
        policy_paths = []
        if not bound_user.is_admin:
            policy_paths = [
                Path(value).expanduser() for value in allowed.split(os.pathsep) if value.strip()
            ]
            policy_paths.extend(
                (account.get_workspace_dir(), service._managed_root(), service._session_root())
            )
            if configured := service._catalog_metadata("root"):
                policy_paths.append(Path(configured).expanduser())
            if deployment:
                policy_paths.append(Path(deployment).expanduser())
        current_policy_targets = _policy_targets(policy_paths)

        @lru_cache(maxsize=1)
        def bindings(physical_roots, policy_targets):
            # Binding construction opens the catalog and settings and checks
            # ownership and allowed roots. Only cache this work for their
            # current stamps and physical targets, including previously denied ones.
            return tuple(
                _BoundCards.from_binding(binding)
                for binding in _workspace_bindings(service)
                if str(binding.root) in physical_roots
            )

        def mounted():
            # Keep each registration's slot. A drive can move between two
            # registered names while its physical path and file stay identical.
            physical_roots = tuple(
                os.path.realpath(root) if os.path.isfile(file) else None
                for root, file in candidates
            )
            if not any(physical_roots):
                return []
            return [
                (binding.workspace_id, binding.file)
                for binding in bindings(physical_roots, current_policy_targets())
                if binding.readable()
            ]

        return mounted

    def discover() -> list[tuple[str, Path]]:
        default = _card_file(default_file)
        sources = [("", default)] if default is not None else []
        catalog_stamp = _file_stamp(catalog)
        settings_stamp = _file_stamp(settings)
        deployment = os.environ.get("DEEPTUTOR_WORKSPACE_ROOT", "").strip()
        if catalog_stamp is None and settings_stamp is None and not deployment:
            return sources
        mounted = bind_mounted_files(
            catalog_stamp,
            _file_stamp(journal),
            settings_stamp,
            deployment,
            os.environ.get("DEEPTUTOR_WORKSPACE_ALLOWED_ROOTS", ""),
        )
        sources.extend(mounted())
        return sources

    def read() -> list[tuple[str, Path]]:
        active = get_current_user_or_none()
        if active is user or active == bound_user:
            return discover()
        with user_context(bound_user):
            return discover()

    return read


def account_legacy_card_sources() -> list[tuple[str, Path]]:
    """Existing sources in the same precedence order as the account's legacy importer."""
    return bind_legacy_card_sources(readonly_account_paths(), get_current_user_or_none())()
