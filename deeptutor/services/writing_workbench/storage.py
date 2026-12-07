"""Workspace-local persistence and task-board binding for writing projects."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import errno
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
from typing import Any
import unicodedata
from uuid import uuid4

from pydantic import ValidationError

from deeptutor.services.file_io import atomic_write_json, read_text
from deeptutor.services.path_service import get_path_service
from deeptutor.services.study_backup.locking import study_data_lock
from deeptutor.services.study_library import (
    LibraryAccessError,
    LibraryAmbiguousError,
    LibraryIdError,
    LibraryNotFoundError,
    resolve_library_access,
)
from deeptutor.services.task_board import (
    CreateCard,
    TaskBoardConflict,
    UpdateCard,
    get_task_board_store,
)
from deeptutor.services.workspace.context import workspace_context
from deeptutor.services.workspace.models import WorkspaceError
from deeptutor.services.writing_workbench.models import (
    CreateFromLibraryRequest,
    CreateFromLibraryResponse,
    GateId,
    GateState,
    InitWritingProjectRequest,
    InitWritingProjectResponse,
    ListLibraryProjectsRequest,
    ListLibraryProjectsResponse,
    SampleClassification,
    WritingProject,
    WritingProjectSummary,
    WritingSample,
    utc_now_iso,
)
from deeptutor.services.writing_workbench.presets import get_preset
from deeptutor.utils.secret_files import ensure_private_directory

MAX_SAMPLE_BYTES = 10 * 1024 * 1024
ALLOWED_SAMPLE_EXTENSIONS = frozenset({".docx", ".pdf", ".md", ".txt"})
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
DOCX_EXPORT_FILENAME = "latest.docx"
PDF_EXPORT_FILENAME = "latest.pdf"
MEASURED_PDF_EXPORT_FILENAME = "measurement.pdf"

__all__ = [
    "ALLOWED_SAMPLE_EXTENSIONS",
    "MAX_SAMPLE_BYTES",
    "WritingWorkbenchError",
    "DOCX_EXPORT_FILENAME",
    "MEASURED_PDF_EXPORT_FILENAME",
    "PDF_EXPORT_FILENAME",
    "add_sample",
    "assert_coursework_task",
    "create_project_from_library",
    "delete_sample",
    "docx_export_path",
    "ensure_project_exports_dir",
    "init_project",
    "measured_pdf_export_path",
    "list_library_projects",
    "list_samples",
    "load_project",
    "mutate_project",
    "pdf_export_path",
    "project_exports_dir",
    "project_file_path",
    "read_sample_bytes",
    "save_project",
]


class WritingWorkbenchError(Exception):
    """Caller-visible storage failure with a stable machine-readable reason."""

    def __init__(
        self,
        reason: str,
        status: int,
        message: str | None = None,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message or reason)
        self.reason = reason
        self.status = status
        self.details = details or {}


def _failure(
    reason: str,
    status: int,
    message: str,
    *,
    details: dict[str, Any] | None = None,
) -> WritingWorkbenchError:
    return WritingWorkbenchError(reason, status, message, details=details)


def _invalid(
    reason: str, message: str, *, details: dict[str, Any] | None = None
) -> WritingWorkbenchError:
    return _failure(reason, 400, message, details=details)


def _forbidden(
    reason: str, message: str, *, details: dict[str, Any] | None = None
) -> WritingWorkbenchError:
    return _failure(reason, 403, message, details=details)


def _not_found(
    reason: str, message: str, *, details: dict[str, Any] | None = None
) -> WritingWorkbenchError:
    return _failure(reason, 404, message, details=details)


def _corrupted(message: str, *, details: dict[str, Any] | None = None) -> WritingWorkbenchError:
    return _failure("project_corrupted", 500, message, details=details)


def _insecure(message: str, *, details: dict[str, Any] | None = None) -> WritingWorkbenchError:
    return _invalid("insecure_path", message, details=details)


def _normalize_workspace_id(workspace_id: str) -> str:
    if workspace_id is None:
        raise _invalid(
            "invalid_workspace_id",
            "Writing projects require a valid content workspace id.",
        )
    text = str(workspace_id).strip()
    if len(text) > 200 or "/" in text or "\\" in text or "\x00" in text:
        raise _invalid(
            "invalid_workspace_id",
            "Writing projects require a valid content workspace id.",
        )
    return text


def _normalize_safe_id(value: str, *, kind: str) -> str:
    text = str(value or "").strip()
    if not _SAFE_ID.fullmatch(text):
        raise _invalid(
            f"invalid_{kind}_id",
            f"Invalid {kind} id.",
            details={f"{kind}_id": text[:32]},
        )
    return text


def _validate_expected_updated_at(value: str) -> str:
    text = str(value or "").strip()
    if not text or "\x00" in text or len(text) > 64:
        raise _invalid(
            "invalid_expected_updated_at", "Pass the project's current updated_at value."
        )
    return text


@contextmanager
def _writing_workspace(workspace_id: str, *, mutation: bool) -> Iterator[str]:
    normalized = _normalize_workspace_id(workspace_id)
    try:
        with workspace_context(normalized) as scope:
            # workspace_context owns canonicalization: the built-in/default scope is
            # always the empty string, while registered explicit ids remain exact.
            canonical = scope.workspace_id
            if mutation and scope.archived:
                raise _forbidden(
                    "workspace_archived",
                    "Restore this workspace before changing writing projects.",
                    details={"workspace_id": canonical},
                )
            yield canonical
    except WorkspaceError as exc:
        raise _not_found(
            "workspace_not_found",
            "The writing workspace is unavailable.",
            details={"workspace_id": normalized, "message": str(exc)[:500]},
        ) from exc


def _assert_within(base: Path, candidate: Path) -> None:
    try:
        base_resolved = base.resolve()
        candidate_resolved = candidate.resolve(strict=False)
        candidate_resolved.relative_to(base_resolved)
    except (OSError, ValueError) as exc:
        raise _insecure("The writing storage path leaves its workspace root.") from exc


def _assert_no_symlink_chain(base: Path, candidate: Path) -> None:
    try:
        relative = candidate.relative_to(base)
    except ValueError as exc:
        raise _insecure("The writing storage path leaves its workspace root.") from exc
    if base.is_symlink():
        raise _insecure("Writing storage directories cannot be symbolic links.")
    cursor = base
    for part in relative.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise _insecure("Writing storage paths cannot contain symbolic links.")


def _assert_safe_storage_path(workspace_dir: Path, candidate: Path) -> None:
    _assert_within(workspace_dir, candidate)
    _assert_no_symlink_chain(workspace_dir, candidate)


def _ensure_private_dir(path: Path) -> None:
    if path.is_symlink():
        raise _insecure("Writing storage directories cannot be symbolic links.")
    try:
        ensure_private_directory(path)
    except OSError as exc:
        raise _failure(
            "storage_io_error",
            500,
            "The writing storage directory could not be created or private permissions could not be applied.",
        ) from exc
    if path.is_symlink() or not path.is_dir():
        raise _failure(
            "storage_not_directory",
            500,
            "A writing storage path exists but is not a directory.",
        )


def _workspace_data_dir() -> Path:
    workspace_dir = get_path_service().get_workspace_dir()
    if workspace_dir.is_symlink():
        raise _insecure("The workspace data directory cannot be a symbolic link.")
    return workspace_dir


def _writing_root(workspace_dir: Path) -> Path:
    root = workspace_dir / "writing-projects"
    _assert_safe_storage_path(workspace_dir, root)
    if root.exists() and not root.is_dir():
        raise _failure(
            "storage_not_directory",
            500,
            "The writing project root exists but is not a directory.",
        )
    return root


def _ensure_writing_root(workspace_dir: Path) -> Path:
    _ensure_private_dir(workspace_dir)
    root = _writing_root(workspace_dir)
    _ensure_private_dir(root)
    _assert_safe_storage_path(workspace_dir, root)
    return root


def _project_path_in(workspace_dir: Path, task_id: str) -> Path:
    task_id = _normalize_safe_id(task_id, kind="task")
    path = _writing_root(workspace_dir) / f"{task_id}.json"
    _assert_safe_storage_path(workspace_dir, path)
    return path


def _project_dir_in(workspace_dir: Path, task_id: str) -> Path:
    task_id = _normalize_safe_id(task_id, kind="task")
    path = _writing_root(workspace_dir) / task_id
    _assert_safe_storage_path(workspace_dir, path)
    return path


def _samples_dir_in(workspace_dir: Path, task_id: str) -> Path:
    path = _project_dir_in(workspace_dir, task_id) / "samples"
    _assert_safe_storage_path(workspace_dir, path)
    return path


def _exports_dir_in(workspace_dir: Path, task_id: str) -> Path:
    path = _project_dir_in(workspace_dir, task_id) / "exports"
    _assert_safe_storage_path(workspace_dir, path)
    return path


def _export_file_path_in(workspace_dir: Path, task_id: str, filename: str) -> Path:
    path = _exports_dir_in(workspace_dir, task_id) / filename
    _assert_safe_storage_path(workspace_dir, path)
    return path


def _ensure_sample_dirs(workspace_dir: Path, task_id: str) -> Path:
    _ensure_writing_root(workspace_dir)
    project_dir = _project_dir_in(workspace_dir, task_id)
    samples_dir = project_dir / "samples"
    _ensure_private_dir(project_dir)
    _ensure_private_dir(samples_dir)
    _assert_safe_storage_path(workspace_dir, samples_dir)
    return samples_dir


def _safe_sample_relative_parts(stored_relative_filename: str) -> tuple[str, ...]:
    value = str(stored_relative_filename or "")
    path = PurePosixPath(value)
    if (
        not value
        or value != str(path)
        or "\\" in value
        or "\x00" in value
        or path.is_absolute()
        or any(part in {"", ".", ".."} for part in path.parts)
        or ":" in path.parts[0]
    ):
        raise _insecure("The stored sample filename is not a safe relative path.")
    return tuple(path.parts)


def _sample_path_in(
    workspace_dir: Path,
    task_id: str,
    stored_relative_filename: str,
) -> Path:
    parts = _safe_sample_relative_parts(stored_relative_filename)
    samples_dir = _samples_dir_in(workspace_dir, task_id)
    target = samples_dir.joinpath(*parts)
    if target == samples_dir:
        raise _insecure("The stored sample filename must name a file.")
    _assert_safe_storage_path(workspace_dir, target)
    return target


def _project_corruption_error(
    task_id: str, exc: ValidationError | UnicodeDecodeError
) -> WritingWorkbenchError:
    return _corrupted(
        "The writing project file is damaged; restore it from a backup rather than overwriting it.",
        details={"task_id": task_id, "error": str(exc)[:500]},
    )


def _read_project_file(path: Path, *, task_id: str, workspace_id: str) -> WritingProject:
    if path.is_symlink():
        raise _insecure("A writing project file cannot be a symbolic link.")
    if not path.exists():
        raise _not_found(
            "project_not_found",
            "No writing project exists for this task.",
            details={"task_id": task_id},
        )
    if not path.is_file():
        raise _corrupted(
            "The writing project path exists but is not a regular file.",
            details={"task_id": task_id},
        )
    try:
        text = read_text(path)
    except FileNotFoundError as exc:
        raise _not_found(
            "project_not_found",
            "No writing project exists for this task.",
            details={"task_id": task_id},
        ) from exc
    except UnicodeDecodeError as exc:
        raise _project_corruption_error(task_id, exc) from exc
    try:
        raw_payload = json.loads(text)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raw_payload = None
    if isinstance(raw_payload, dict) and isinstance(raw_payload.get("samples"), list):
        for index, sample in enumerate(raw_payload["samples"]):
            if isinstance(sample, dict) and "stored_relative_filename" in sample:
                try:
                    _safe_sample_relative_parts(str(sample["stored_relative_filename"]))
                except WritingWorkbenchError as exc:
                    raise _insecure(
                        "The writing project metadata contains an unsafe stored sample filename.",
                        details={"task_id": task_id, "sample_index": index},
                    ) from exc
    try:
        project = WritingProject.model_validate_json(text, strict=True)
    except (ValidationError, UnicodeDecodeError) as exc:
        raise _project_corruption_error(task_id, exc) from exc
    if project.task_id != task_id:
        raise _corrupted(
            "The writing project file identity does not match its filename.",
            details={"task_id": task_id},
        )
    if project.workspace_id != workspace_id:
        raise _forbidden(
            "project_workspace_mismatch",
            "This writing project belongs to a different workspace.",
            details={"task_id": task_id},
        )
    return project


def _validated_project(candidate: WritingProject) -> WritingProject:
    try:
        return WritingProject.model_validate_json(candidate.model_dump_json(), strict=True)
    except ValidationError as exc:
        raise _invalid(
            "invalid_project_mutation",
            "The writing project mutation does not satisfy the persisted contract.",
            details={"error": str(exc)[:500]},
        ) from exc


def _next_timestamp(previous: str) -> str:
    now = datetime.now(timezone.utc)
    try:
        before = datetime.fromisoformat(previous)
    except ValueError:
        return now.isoformat()
    if before.tzinfo is not None:
        before_utc = before.astimezone(timezone.utc)
        if now <= before_utc:
            now = before_utc + timedelta(microseconds=1)
    return now.isoformat()


def _write_project_file(workspace_dir: Path, project: WritingProject) -> None:
    _ensure_writing_root(workspace_dir)
    path = _project_path_in(workspace_dir, project.task_id)
    atomic_write_json(path, project.model_dump(mode="json"))


def _load_project_for_update(
    workspace_dir: Path,
    task_id: str,
    workspace_id: str,
    expected_updated_at: str,
) -> WritingProject:
    stored = _read_project_file(
        _project_path_in(workspace_dir, task_id), task_id=task_id, workspace_id=workspace_id
    )
    if stored.updated_at != expected_updated_at:
        raise _failure(
            "stale_project_version",
            409,
            "This writing project changed. Read its latest version before saving.",
            details={"task_id": task_id},
        )
    return stored


def _persist_project_mutation(
    workspace_dir: Path,
    stored: WritingProject,
    candidate: WritingProject,
) -> WritingProject:
    validated = _validated_project(candidate)
    if validated.task_id != stored.task_id or validated.workspace_id != stored.workspace_id:
        raise _invalid(
            "immutable_project_identity",
            "A writing project mutation cannot change its task or workspace identity.",
        )
    if validated.created_at != stored.created_at:
        raise _invalid(
            "immutable_project_created_at",
            "A writing project mutation cannot change created_at.",
        )
    updated = validated.model_copy(update={"updated_at": _next_timestamp(stored.updated_at)})
    _write_project_file(workspace_dir, updated)
    return updated


def _assert_coursework_task_in_scope(task_id: str, workspace_id: str):
    task_id = _normalize_safe_id(task_id, kind="task")
    try:
        card = get_task_board_store().card(task_id)
    except KeyError as exc:
        raise _not_found(
            "task_not_found",
            "No task exists for this writing project.",
            details={"task_id": task_id},
        ) from exc
    except TaskBoardConflict as exc:
        raise _failure(
            "task_board_conflict",
            409,
            str(exc),
            details={"task_id": task_id},
        ) from exc
    if (card.workspace_id or "") != workspace_id:
        raise _forbidden(
            "task_workspace_mismatch",
            "This task belongs to a different workspace.",
            details={"task_id": task_id},
        )
    if card.archived:
        raise _forbidden(
            "task_archived",
            "Restore this task before changing its writing project.",
            details={"task_id": task_id},
        )
    if card.kind != "coursework":
        raise _invalid(
            "task_not_coursework",
            "Writing projects can only bind to coursework tasks.",
            details={"task_id": task_id, "kind": card.kind},
        )
    return card


def assert_coursework_task(task_id: str, workspace_id: str):
    """Resolve and validate the coursework card bound to a writing project."""

    normalized = _normalize_workspace_id(workspace_id)
    with _writing_workspace(normalized, mutation=True) as canonical:
        return _assert_coursework_task_in_scope(task_id, canonical)


def project_file_path(workspace_id: str, task_id: str) -> Path:
    """Resolve the canonical project JSON path inside the selected workspace."""

    normalized = _normalize_workspace_id(workspace_id)
    with _writing_workspace(normalized, mutation=False):
        return _project_path_in(_workspace_data_dir(), task_id)


def project_exports_dir(workspace_id: str, task_id: str) -> Path:
    """Resolve the fixed exports directory without creating it."""

    normalized = _normalize_workspace_id(workspace_id)
    with _writing_workspace(normalized, mutation=False):
        return _exports_dir_in(_workspace_data_dir(), task_id)


def ensure_project_exports_dir(workspace_id: str, task_id: str) -> Path:
    """Create and return the private fixed exports directory for one writing project."""

    normalized = _normalize_workspace_id(workspace_id)
    with _writing_workspace(normalized, mutation=True):
        workspace_dir = _workspace_data_dir()
        _ensure_writing_root(workspace_dir)
        project_dir = _project_dir_in(workspace_dir, task_id)
        exports_dir = _exports_dir_in(workspace_dir, task_id)
        _ensure_private_dir(project_dir)
        _ensure_private_dir(exports_dir)
        _assert_safe_storage_path(workspace_dir, exports_dir)
        return exports_dir


def _project_export_file_path(workspace_id: str, task_id: str, filename: str) -> Path:
    normalized = _normalize_workspace_id(workspace_id)
    with _writing_workspace(normalized, mutation=False):
        return _export_file_path_in(_workspace_data_dir(), task_id, filename)


def docx_export_path(workspace_id: str, task_id: str) -> Path:
    """Resolve the fixed latest DOCX artifact path without persisting that path in models."""

    return _project_export_file_path(workspace_id, task_id, DOCX_EXPORT_FILENAME)


def pdf_export_path(workspace_id: str, task_id: str) -> Path:
    """Resolve the fixed self-converted PDF artifact path."""

    return _project_export_file_path(workspace_id, task_id, PDF_EXPORT_FILENAME)


def measured_pdf_export_path(workspace_id: str, task_id: str) -> Path:
    """Resolve the fixed PDF path used for measurement previews."""

    return _project_export_file_path(workspace_id, task_id, MEASURED_PDF_EXPORT_FILENAME)


def load_project(task_id: str, workspace_id: str) -> WritingProject:
    """Load one project strictly, rejecting cross-workspace and symlinked paths."""

    normalized = _normalize_workspace_id(workspace_id)
    with _writing_workspace(normalized, mutation=False) as canonical:
        workspace_dir = _workspace_data_dir()
        return _read_project_file(
            _project_path_in(workspace_dir, task_id),
            task_id=_normalize_safe_id(task_id, kind="task"),
            workspace_id=canonical,
        )


def mutate_project(
    task_id: str,
    workspace_id: str,
    expected_updated_at: str,
    mutator: Callable[[WritingProject], WritingProject],
) -> WritingProject:
    """Mutate a project under the workspace lock with exact optimistic concurrency."""

    normalized = _normalize_workspace_id(workspace_id)
    task_id = _normalize_safe_id(task_id, kind="task")
    expected_updated_at = _validate_expected_updated_at(expected_updated_at)
    with _writing_workspace(normalized, mutation=True) as canonical:
        _assert_coursework_task_in_scope(task_id, canonical)
        workspace_dir = _workspace_data_dir()
        with study_data_lock(workspace_dir):
            stored = _load_project_for_update(
                workspace_dir, task_id, canonical, expected_updated_at
            )
            candidate = mutator(stored.model_copy(deep=True))
            if not isinstance(candidate, WritingProject):
                raise _invalid(
                    "invalid_project_mutation",
                    "A writing project mutator must return a WritingProject.",
                )
            return _persist_project_mutation(workspace_dir, stored, candidate)


def save_project(
    project: WritingProject,
    *,
    expected_updated_at: str,
    workspace_id: str | None = None,
) -> WritingProject:
    """Persist a modified project only when its stored updated_at still matches exactly."""

    if not isinstance(project, WritingProject):
        raise _invalid("invalid_project", "save_project requires a WritingProject.")
    normalized = _normalize_workspace_id(
        project.workspace_id if workspace_id is None else workspace_id
    )
    with _writing_workspace(normalized, mutation=True) as canonical:
        if project.workspace_id != canonical:
            raise _forbidden(
                "project_workspace_mismatch",
                "This writing project belongs to a different workspace.",
            )
        return mutate_project(
            project.task_id,
            canonical,
            expected_updated_at,
            lambda _stored: project,
        )


def init_project(request: InitWritingProjectRequest) -> InitWritingProjectResponse:
    """Initialize a writing project for an existing coursework task, once."""

    normalized = _normalize_workspace_id(request.workspace_id)
    with _writing_workspace(normalized, mutation=True) as canonical:
        _assert_coursework_task_in_scope(request.task_id, canonical)
        workspace_dir = _workspace_data_dir()
        with study_data_lock(workspace_dir):
            path = _project_path_in(workspace_dir, request.task_id)
            if path.exists() or path.is_symlink():
                existing = _read_project_file(path, task_id=request.task_id, workspace_id=canonical)
                return InitWritingProjectResponse(project=existing, created=False)

            now = utc_now_iso()
            layout = request.layout or get_preset(request.discipline_preset).layout
            project = WritingProject(
                task_id=request.task_id,
                workspace_id=canonical,
                library_id=request.library_id,
                assignment_prompt=request.assignment_prompt,
                target_pages=request.target_pages,
                discipline_preset=request.discipline_preset,
                layout=layout.model_copy(deep=True),
                selected_sources=[
                    source.model_copy(deep=True) for source in request.selected_sources
                ],
                created_at=now,
                updated_at=now,
            )
            _write_project_file(workspace_dir, project)
            return InitWritingProjectResponse(project=project, created=True)


def _archive_orphaned_created_card(task_id: str) -> tuple[bool, str]:
    """Best-effort compensation for a card created by a failed library initialization."""

    try:
        board = get_task_board_store()
        card = board.card(task_id)
        if not card.archived:
            board.update(
                task_id,
                UpdateCard(archived=True, expected_updated_at=card.updated_at),
            )
        return True, ""
    except Exception as exc:
        return False, f"{type(exc).__name__}: {str(exc)[:300]}"


def _attach_orphan_compensation_details(
    error: Exception,
    task_id: str,
    compensation_succeeded: bool,
    compensation_error: str,
) -> None:
    details: dict[str, Any] = {
        "created_task_id": task_id,
        "orphan_task_id": task_id,
        "compensation_action": "archive_task_card",
        "compensation_succeeded": compensation_succeeded,
    }
    if compensation_error:
        details["compensation_error"] = compensation_error
    if isinstance(error, WritingWorkbenchError):
        error.details = {**error.details, **details}
    else:
        try:
            setattr(error, "details", details)
        except Exception:
            pass
    error.add_note(
        f"Created coursework task {task_id} after initialization failed; "
        f"archive compensation {'succeeded' if compensation_succeeded else 'failed'}."
    )


def _concise_task_title(assignment_prompt: str, library_title: str) -> str:
    text = ""
    for line in assignment_prompt.splitlines():
        text = re.sub(r"\s+", " ", line).strip(" #\t")
        if text:
            break
    if not text:
        text = re.sub(r"\s+", " ", library_title).strip() or "Coursework writing"
    prefix = "Writing: "
    maximum = 80
    allowance = maximum - len(prefix)
    if len(text) > allowance:
        text = text[: allowance - 1].rstrip() + "…"
    return prefix + text


async def create_project_from_library(
    request: CreateFromLibraryRequest,
) -> CreateFromLibraryResponse:
    """Resolve a library in the caller scope, create its coursework card, and initialize storage."""

    normalized = _normalize_workspace_id(request.workspace_id)
    with _writing_workspace(normalized, mutation=True) as canonical:
        try:
            view = await resolve_library_access(request.library_id)
        except LibraryAmbiguousError as exc:
            raise _invalid(
                "library_ambiguous",
                "The library id is ambiguous; choose one of the candidate ids.",
                details={"candidates": list(exc.candidates)},
            ) from exc
        except LibraryIdError as exc:
            raise _invalid("invalid_library_id", str(exc)) from exc
        except LibraryNotFoundError as exc:
            raise _not_found(
                "library_not_found", "The library does not exist in this scope."
            ) from exc
        except LibraryAccessError as exc:
            raise _forbidden(
                "library_access_denied", "This account cannot read that library."
            ) from exc

        task_id = request.task_id
        if task_id is None:
            library = view.get("library") if isinstance(view, dict) else {}
            library_title = str((library or {}).get("title") or request.library_id)
            board = get_task_board_store().create(
                CreateCard(
                    title=_concise_task_title(request.assignment_prompt, library_title),
                    workspace_id=canonical,
                    kind="coursework",
                    artifact="",
                )
            )
            task_id = board.created_card_id

        created_orphan_task_id = task_id if request.task_id is None else None
        try:
            initialized = init_project(
                InitWritingProjectRequest(
                    task_id=task_id,
                    workspace_id=canonical,
                    library_id=request.library_id,
                    assignment_prompt=request.assignment_prompt,
                    target_pages=request.target_pages,
                    discipline_preset=request.discipline_preset,
                    layout=request.layout,
                    selected_sources=request.selected_sources,
                )
            )
        except Exception as exc:
            if created_orphan_task_id is not None:
                compensation_succeeded, compensation_error = _archive_orphaned_created_card(
                    created_orphan_task_id
                )
                _attach_orphan_compensation_details(
                    exc,
                    created_orphan_task_id,
                    compensation_succeeded,
                    compensation_error,
                )
            raise
        return CreateFromLibraryResponse(project=initialized.project, created=initialized.created)


def list_library_projects(request: ListLibraryProjectsRequest) -> ListLibraryProjectsResponse:
    """List valid projects for one library in one workspace, newest first."""

    normalized = _normalize_workspace_id(request.workspace_id)
    with _writing_workspace(normalized, mutation=False) as canonical:
        workspace_dir = _workspace_data_dir()
        root = _writing_root(workspace_dir)
        if not root.exists():
            return ListLibraryProjectsResponse(items=[], total=0)
        projects: list[WritingProject] = []
        for path in sorted(root.glob("*.json")):
            task_id = path.stem
            if not _SAFE_ID.fullmatch(task_id):
                continue
            project = _read_project_file(path, task_id=task_id, workspace_id=canonical)
            if project.library_id == request.library_id:
                projects.append(project)

        def sort_key(project: WritingProject) -> tuple[float, str]:
            timestamp = datetime.fromisoformat(project.updated_at).timestamp()
            return -timestamp, project.task_id

        projects.sort(key=sort_key)
        total = len(projects)
        selected = projects[request.offset : request.offset + request.limit]
        return ListLibraryProjectsResponse(
            items=[
                WritingProjectSummary(
                    task_id=project.task_id,
                    workspace_id=project.workspace_id,
                    library_id=project.library_id,
                    title=_concise_task_title(project.assignment_prompt, project.library_id or ""),
                    phase=project.phase,
                    discipline_preset=project.discipline_preset,
                    target_pages=project.target_pages,
                    gate1_state=project.gates[GateId.GATE1].state,
                    gate2_state=project.gates[GateId.GATE2].state,
                    gate3_state=project.gates[GateId.GATE3].state,
                    updated_at=project.updated_at,
                )
                for project in selected
            ],
            total=total,
        )


def _has_control_characters(value: str) -> bool:
    return any(
        ord(character) < 32
        or ord(character) == 127
        or unicodedata.category(character) in {"Cc", "Cf"}
        for character in value
    )


def _validate_sample_upload(
    classification: SampleClassification | str,
    original_filename: str,
    data: bytes,
    media_type: str,
) -> tuple[SampleClassification, str, str, str, bytes]:
    try:
        sample_class = (
            classification
            if isinstance(classification, SampleClassification)
            else SampleClassification(str(classification))
        )
    except ValueError as exc:
        raise _invalid(
            "invalid_sample_classification",
            "Samples are exactly class_a_handwritten or class_b_format_ref.",
        ) from exc

    if not isinstance(data, bytes):
        raise _invalid("invalid_sample_bytes", "Sample upload data must be bytes.")
    if not data:
        raise _invalid("empty_sample", "Empty sample files are not accepted.")
    if len(data) > MAX_SAMPLE_BYTES:
        raise _invalid(
            "sample_too_large",
            "Sample files must be at most 10 MiB.",
            details={"size_bytes": len(data), "max_bytes": MAX_SAMPLE_BYTES},
        )

    name = str(original_filename or "").strip()
    if (
        not name
        or len(name) > 500
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
        or _has_control_characters(name)
    ):
        raise _invalid(
            "invalid_original_filename",
            "Pass only the original file basename, without a path or control characters.",
        )
    extension = PurePosixPath(name).suffix.lower()
    if extension not in ALLOWED_SAMPLE_EXTENSIONS:
        raise _invalid(
            "unsupported_sample_extension",
            "Samples must use one of: .docx, .pdf, .md, .txt.",
            details={"extension": extension},
        )
    media = str(media_type or "").strip()
    if not media or len(media) > 200 or _has_control_characters(media):
        raise _invalid("invalid_media_type", "The sample media type is invalid.")
    return sample_class, name, extension, media, data


def _write_sample_bytes_exclusive(target: Path, data: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(target, flags, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        # The metadata transaction has not started, so removing the unreferenced
        # exclusive file cannot damage an earlier committed sample.
        target.unlink(missing_ok=True)
        raise


def _new_sample_id(existing: set[str]) -> str:
    for _attempt in range(20):
        sample_id = f"sample_{uuid4().hex}"
        if sample_id not in existing:
            return sample_id
    raise _failure("sample_id_collision", 409, "Could not allocate a unique sample id.")


def _read_sample_bytes_in_workspace(
    workspace_dir: Path,
    project: WritingProject,
    sample: WritingSample,
) -> bytes:
    if not 0 < sample.size_bytes <= MAX_SAMPLE_BYTES:
        raise _failure(
            "sample_integrity_error",
            500,
            "The stored sample size metadata is outside the accepted range.",
            details={"sample_id": sample.id},
        )
    target = _sample_path_in(workspace_dir, project.task_id, sample.stored_relative_filename)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(target, flags)
    except FileNotFoundError as exc:
        raise _failure(
            "sample_integrity_error",
            500,
            "The bytes referenced by the sample metadata are missing.",
            details={"sample_id": sample.id},
        ) from exc
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise _insecure("A writing sample file cannot be a symbolic link.") from exc
        raise
    with os.fdopen(descriptor, "rb") as handle:
        file_stat = os.fstat(handle.fileno())
        if not stat.S_ISREG(file_stat.st_mode):
            raise _failure(
                "sample_integrity_error",
                500,
                "The stored sample path is not a regular file.",
                details={"sample_id": sample.id},
            )
        if file_stat.st_size != sample.size_bytes:
            raise _failure(
                "sample_integrity_error",
                500,
                "The stored sample size does not match its metadata.",
                details={"sample_id": sample.id},
            )
        payload = handle.read(MAX_SAMPLE_BYTES + 1)
    if len(payload) != sample.size_bytes:
        raise _failure(
            "sample_integrity_error",
            500,
            "The stored sample size changed while it was being read.",
            details={"sample_id": sample.id},
        )
    if hashlib.sha256(payload).hexdigest() != sample.sha256:
        raise _failure(
            "sample_integrity_error",
            500,
            "The stored sample bytes do not match their SHA-256 metadata.",
            details={"sample_id": sample.id},
        )
    return payload


def _refresh_warning(warnings: list[str], warning: str, *, active: bool) -> list[str]:
    rows = [row for row in warnings if row != warning]
    if active:
        rows.append(warning)
    return rows[-50:]


def _sample_refresh_failure(
    sample: WritingSample, classification_label: str
) -> WritingWorkbenchError:
    return _invalid(
        "sample_derived_refresh_failed",
        (
            f"Class-{classification_label} sample {sample.id!r} could not be read honestly, "
            "so the sample change was not saved."
        ),
        details={"sample_id": sample.id},
    )


def _mark_polish_run_stale(candidate: WritingProject) -> None:
    polish_run = getattr(candidate, "polish_run", None)
    if polish_run is None:
        return
    candidate.polish_run = polish_run.model_copy(
        update={
            "stale": True,
            "stale_reason": "Class-A handwritten samples changed; rerun Phase 5 voice polish.",
        }
    )


def _refresh_class_a_derived_artifacts(candidate: WritingProject, workspace_dir: Path) -> None:
    _mark_polish_run_stale(candidate)
    if candidate.digest is None:
        return

    import deeptutor.services.writing_workbench.phase01_digest as phase01_digest

    sample_texts: list[tuple[str, str]] = []
    for sample in candidate.samples:
        if sample.classification != SampleClassification.CLASS_A_HANDWRITTEN:
            continue
        payload = _read_sample_bytes_in_workspace(workspace_dir, candidate, sample)
        try:
            text = phase01_digest.extract_sample_text(payload, filename=sample.original_filename)
        except Exception as exc:
            raise _sample_refresh_failure(sample, "A") from exc
        if not text.strip():
            raise _sample_refresh_failure(sample, "A")
        sample_texts.append((sample.id, text))

    if sample_texts:
        try:
            style_profile_a = phase01_digest.build_style_profile_a(sample_texts)
        except ValueError as exc:
            sample = next(
                item
                for item in candidate.samples
                if item.classification == SampleClassification.CLASS_A_HANDWRITTEN
            )
            raise _sample_refresh_failure(sample, "A") from exc
        missing_warning_active = False
    else:
        style_profile_a = None
        missing_warning_active = True

    warnings = _refresh_warning(
        list(candidate.digest.warnings),
        phase01_digest.MISSING_CLASS_A_SAMPLE_WARNING,
        active=missing_warning_active,
    )
    candidate.digest = candidate.digest.model_copy(
        update={"style_profile_a": style_profile_a, "warnings": warnings}
    )


def _refresh_class_b_derived_artifacts(candidate: WritingProject, workspace_dir: Path) -> None:
    if candidate.digest is None:
        return

    import deeptutor.services.writing_workbench.phase01_digest as phase01_digest

    format_specs = []
    for sample in candidate.samples:
        if sample.classification != SampleClassification.CLASS_B_FORMAT_REF:
            continue
        payload = _read_sample_bytes_in_workspace(workspace_dir, candidate, sample)
        try:
            format_specs.append(
                phase01_digest.extract_format_spec_b(payload, filename=sample.original_filename)
            )
        except Exception as exc:
            raise _sample_refresh_failure(sample, "B") from exc

    format_spec_b = phase01_digest.merge_format_specs(format_specs)
    gate1 = candidate.gates.get(GateId.GATE1)
    warning_active = gate1 is not None and gate1.state == GateState.LOCKED
    warnings = _refresh_warning(
        list(candidate.digest.warnings),
        phase01_digest.FORMAT_REFERENCE_CHANGED_WARNING,
        active=warning_active,
    )
    candidate.digest = candidate.digest.model_copy(
        update={"format_spec_b": format_spec_b, "warnings": warnings}
    )


def _refresh_sample_derived_artifacts(
    candidate: WritingProject,
    workspace_dir: Path,
    sample_class: SampleClassification,
) -> None:
    if sample_class == SampleClassification.CLASS_A_HANDWRITTEN:
        _refresh_class_a_derived_artifacts(candidate, workspace_dir)
    else:
        _refresh_class_b_derived_artifacts(candidate, workspace_dir)


def add_sample(
    task_id: str,
    workspace_id: str,
    classification: SampleClassification | str,
    original_filename: str,
    data: bytes,
    media_type: str = "application/octet-stream",
    expected_updated_at: str | None = None,
) -> WritingProject:
    """Add validated sample bytes and metadata in one project mutation boundary."""

    sample_class, original_name, extension, media, payload = _validate_sample_upload(
        classification, original_filename, data, media_type
    )
    normalized = _normalize_workspace_id(workspace_id)
    task_id = _normalize_safe_id(task_id, kind="task")
    expected_updated_at = _validate_expected_updated_at(expected_updated_at or "")
    with _writing_workspace(normalized, mutation=True) as canonical:
        _assert_coursework_task_in_scope(task_id, canonical)
        workspace_dir = _workspace_data_dir()
        with study_data_lock(workspace_dir):
            stored = _load_project_for_update(
                workspace_dir, task_id, canonical, expected_updated_at
            )
            if len(stored.samples) >= 20:
                raise _invalid(
                    "sample_limit_reached", "A writing project can hold at most 20 samples."
                )
            samples_dir = _ensure_sample_dirs(workspace_dir, task_id)
            sample_id = _new_sample_id({sample.id for sample in stored.samples})
            stored_name = f"{sample_id}{extension}"
            target = samples_dir / stored_name
            _assert_safe_storage_path(workspace_dir, target)
            _write_sample_bytes_exclusive(target, payload)

            sample = WritingSample(
                id=sample_id,
                classification=sample_class,
                original_filename=original_name,
                stored_relative_filename=stored_name,
                media_type=media,
                extension=extension,
                size_bytes=len(payload),
                sha256=hashlib.sha256(payload).hexdigest(),
                uploaded_at=utc_now_iso(),
            )
            candidate = stored.model_copy(deep=True)
            candidate.samples.append(sample)
            try:
                _refresh_sample_derived_artifacts(candidate, workspace_dir, sample_class)
                return _persist_project_mutation(workspace_dir, stored, candidate)
            except BaseException as exc:
                try:
                    target.unlink(missing_ok=True)
                except OSError as cleanup_error:
                    exc.add_note(
                        "Failed to remove uncommitted sample bytes after the project write failed: "
                        + str(cleanup_error)
                    )
                raise


def delete_sample(
    task_id: str,
    workspace_id: str,
    sample_id: str,
    expected_updated_at: str,
) -> WritingProject:
    """Remove sample metadata, then unlink only the validated file below samples/."""

    normalized = _normalize_workspace_id(workspace_id)
    task_id = _normalize_safe_id(task_id, kind="task")
    sample_id = _normalize_safe_id(sample_id, kind="sample")
    expected_updated_at = _validate_expected_updated_at(expected_updated_at)
    with _writing_workspace(normalized, mutation=True) as canonical:
        _assert_coursework_task_in_scope(task_id, canonical)
        workspace_dir = _workspace_data_dir()
        with study_data_lock(workspace_dir):
            stored = _load_project_for_update(
                workspace_dir, task_id, canonical, expected_updated_at
            )
            sample = next((item for item in stored.samples if item.id == sample_id), None)
            if sample is None:
                raise _not_found(
                    "sample_not_found",
                    "The writing sample does not exist.",
                    details={"sample_id": sample_id},
                )
            target = _sample_path_in(workspace_dir, task_id, sample.stored_relative_filename)
            if target.exists():
                if not target.is_file():
                    raise _failure(
                        "sample_integrity_error",
                        500,
                        "The stored sample path is not a regular file.",
                        details={"sample_id": sample_id},
                    )

            candidate = stored.model_copy(deep=True)
            candidate.samples = [item for item in candidate.samples if item.id != sample_id]
            _refresh_sample_derived_artifacts(candidate, workspace_dir, sample.classification)
            updated = _persist_project_mutation(workspace_dir, stored, candidate)
            if target.exists():
                target.unlink()
            return updated


def read_sample_bytes(
    project: WritingProject,
    sample_id: str,
    *,
    workspace_id: str | None = None,
) -> bytes:
    """Read sample bytes only after path, size, and SHA-256 integrity checks pass."""

    if not isinstance(project, WritingProject):
        raise _invalid("invalid_project", "read_sample_bytes requires a WritingProject.")
    requested_workspace = _normalize_workspace_id(
        project.workspace_id if workspace_id is None else workspace_id
    )
    sample_id = _normalize_safe_id(sample_id, kind="sample")
    with _writing_workspace(requested_workspace, mutation=False) as canonical:
        if project.workspace_id != canonical:
            raise _forbidden(
                "project_workspace_mismatch",
                "This writing project belongs to a different workspace.",
            )
        sample = next((item for item in project.samples if item.id == sample_id), None)
        if sample is None:
            raise _not_found(
                "sample_not_found",
                "The writing sample does not exist.",
                details={"sample_id": sample_id},
            )
        workspace_dir = _workspace_data_dir()
        return _read_sample_bytes_in_workspace(workspace_dir, project, sample)


def list_samples(task_id: str, workspace_id: str) -> list[WritingSample]:
    """List sample metadata from the persisted project; no separate index exists."""

    return list(load_project(task_id, workspace_id).samples)
