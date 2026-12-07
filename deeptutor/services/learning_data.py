"""One honest delete for the learning data this product derived from a student.

Two promises drive the whole module, and both are about not lying:

*Before* the delete, the student sees what is stored — counted from the files
on disk, not inferred from a schema. A surface that holds nothing says so.
Everything the entry does *not* touch is named in ``excluded``, because a
button called "delete my learning data" that silently keeps half of it is
worse than one that says what it leaves behind.

*After* the delete, nothing comes back. The original file of every material is
removed, so a retry has nothing to reparse and fails as not-found; in-flight
parsers are parked and their keys retired, so no daemon thread writes a page
file into a directory that was just removed; and every deletion leaves a
tombstone — a small JSON record in ``<workspace>/learning-data`` — that the
course and courseware readers consult. A restore that copies old rows and
files back into the workspace therefore cannot resurrect them: the rows are
filtered out on read, and their ids stay retired.

Deleting twice is not an error. The second call finds nothing, says so, and
leaves the first tombstone alone.
"""

from __future__ import annotations

from contextlib import ExitStack
import json
import logging
import os
from pathlib import Path
import shutil
import threading
import time
from typing import Any, Callable, Iterable, Sequence
import uuid

from deeptutor.services.course_materials.types import (
    MATERIAL_PARSING,
    MATERIAL_QUEUED,
    PAGE_AVAILABLE,
    PAGE_PARTIAL,
    sanitise_segment,
)
from deeptutor.services.file_io import atomic_write_json
from deeptutor.services.path_service import get_path_service
from deeptutor.services.study_backup.locking import study_data_lock

logger = logging.getLogger(__name__)

#: The literal the student has to type. A click is too easy to make by
#: accident; four letters typed on purpose is the smallest honest gate.
CONFIRM_PHRASE = "delete"

SURFACE_COURSES = "courses"
SURFACE_MATERIALS = "course_materials"
SURFACE_POINTS = "knowledge_points"
SURFACE_PRACTICE = "practice_attempts"
SURFACE_MASTERY = "mastery_progress"
SURFACE_MEMORY = "memory"
SURFACE_PARSE_CACHE = "parse_cache"
SURFACE_DOUBTS = "learner_doubts"
SURFACE_STUDY_PAGES = "study_pages"
SURFACE_STUDY_METHODS = "study_methods"

from deeptutor.services.learning_records import (  # noqa: E402 - shared surface names
    RECORD_SURFACES,
    SURFACE_CONVERSATIONS,
    SURFACE_LEARNER_PROFILE,
    SURFACE_PRACTICE_REVIEW,
)

#: Every surface this entry can remove, in the order the UI lists them. Files
#: first (this module measures them), then the records the request deletes
#: through ``records`` (see :mod:`deeptutor.services.learning_records`).
DELETABLE_SURFACES: tuple[str, ...] = (
    (
        SURFACE_COURSES,
        SURFACE_MATERIALS,
        SURFACE_POINTS,
        SURFACE_PRACTICE,
        SURFACE_MASTERY,
        SURFACE_MEMORY,
        SURFACE_PARSE_CACHE,
        SURFACE_DOUBTS,
        SURFACE_STUDY_PAGES,
    )
    + RECORD_SURFACES
    + (SURFACE_STUDY_METHODS,)
)

#: Roots this module is allowed to remove, relative to the workspace. The
#: safety check compares *resolved* paths against exactly these names, so a
#: workspace-level symlink pointing somewhere else is refused rather than
#: followed. ``learning/`` is the mastery store (``mastery.sqlite3`` plus the
#: legacy JSON it migrated from), ``memory/`` is the tutor's L1–L3 memory, and
#: ``parse_cache/`` is the content-addressed document cache — a rebuild is
#: cheaper than keeping derived text past the point the student asked to remove.
_DELETABLE_ROOTS: dict[str, str] = {
    SURFACE_COURSES: "courses",
    SURFACE_MATERIALS: "course-materials",
    SURFACE_PRACTICE: "course-practice",
    SURFACE_MASTERY: "learning",
    SURFACE_MEMORY: "memory",
    SURFACE_PARSE_CACHE: "parse_cache",
    SURFACE_DOUBTS: "learner-doubts.json",
    SURFACE_STUDY_PAGES: "study-pages",
}

TOMBSTONE_DIR = "learning-data"
TOMBSTONE_PREFIX = "tombstone-"

_READABLE_PAGE_STATUSES = frozenset({PAGE_AVAILABLE, PAGE_PARTIAL})
_IN_FLIGHT_STATUSES = frozenset({MATERIAL_QUEUED, MATERIAL_PARSING})


class LearningDataError(Exception):
    """Base error for the learning-data entry."""

    code = "learning_data_error"


class ConfirmationRequired(LearningDataError):
    """The request did not repeat the literal confirmation word."""

    code = "confirmation_required"


class UnknownScope(LearningDataError):
    """The request named a surface this entry does not know how to delete."""

    code = "unknown_scope"


class UnsafeRoot(LearningDataError):
    """A path resolved outside the account's own learning-data roots."""

    code = "unsafe_root"


class DeletionIncomplete(LearningDataError):
    """Bytes this call promised to remove are still there."""

    code = "deletion_incomplete"


# -- small disk helpers ----------------------------------------------------


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None


def _measure(path: Path) -> tuple[int, int]:
    """Bytes and file count under *path*, without following symlinks.

    A symlinked file is measured by its link target only if it is a file, and a
    symlinked directory is never walked into: the inventory must describe this
    account's own bytes, not whatever a link was pointed at.
    """
    try:
        if path.is_symlink():
            return (0, 0)
        if path.is_file():
            return (path.stat().st_size, 1)
    except OSError:
        return (0, 0)
    if not path.exists():
        return (0, 0)
    total = 0
    files = 0
    for root, _directories, names in os.walk(path, followlinks=False):
        for name in names:
            try:
                total += os.stat(os.path.join(root, name), follow_symlinks=False).st_size
                files += 1
            except OSError:
                continue
    return (total, files)


def _selection(course_ids: Sequence[str] | None) -> set[str] | None:
    if course_ids is None:
        return None
    return {str(item).strip() for item in course_ids if str(item).strip()}


def _pages_summary(directory: Path, version: str) -> tuple[int, int]:
    """Pages a reader would actually be served, and how many hold text.

    ``pages.json`` is only trusted when its version matches the material's; the
    same rule the material service applies, so the inventory cannot promise a
    page count the reader would refuse.
    """
    raw = _read_json(directory / "pages.json")
    if raw is None or str(raw.get("version") or "") != str(version or ""):
        return (0, 0)
    rows = raw.get("pages")
    pages = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    readable = sum(
        1 for row in pages if str(row.get("status") or "").strip() in _READABLE_PAGE_STATUSES
    )
    return (len(pages), readable)


# -- tombstones ------------------------------------------------------------


_TOMBSTONE_LOCK = threading.Lock()
#: ``str(dir) -> (fingerprint, course ids, material keys)``. The fingerprint is
#: (count, newest mtime) of the tombstone files, so a new file written by
#: another process is noticed without re-reading every record on each call.
_TOMBSTONE_CACHE: dict[str, tuple[tuple[int, int], frozenset[str], frozenset[str]]] = {}


def tombstone_dir(workspace_root: Path | str | None = None) -> Path:
    root = Path(workspace_root) if workspace_root is not None else None
    if root is None:
        root = Path(get_path_service().get_workspace_dir())
    return Path(root) / TOMBSTONE_DIR


def _tombstone_fingerprint(directory: Path) -> tuple[int, int]:
    try:
        stamps = sorted(
            int(path.stat().st_mtime_ns) for path in directory.glob(f"{TOMBSTONE_PREFIX}*.json")
        )
    except OSError:
        return (0, 0)
    return (len(stamps), stamps[-1] if stamps else 0)


def _tombstones(workspace_root: Path | str | None = None) -> tuple[frozenset[str], frozenset[str]]:
    """Course ids and ``course:material`` keys that were deleted for good."""
    directory = tombstone_dir(workspace_root).resolve()
    fingerprint = _tombstone_fingerprint(directory)
    cache_key = str(directory)
    with _TOMBSTONE_LOCK:
        cached = _TOMBSTONE_CACHE.get(cache_key)
    if cached is not None and cached[0] == fingerprint:
        return cached[1], cached[2]
    courses: set[str] = set()
    materials: set[str] = set()
    if fingerprint[0]:
        for path in sorted(directory.glob(f"{TOMBSTONE_PREFIX}*.json")):
            record = _read_json(path)
            if record is None:
                continue
            for value in record.get("course_ids") or []:
                text = str(value or "").strip()
                if text:
                    courses.add(text)
            scope = record.get("scope")
            if isinstance(scope, list) and SURFACE_MATERIALS not in scope:
                # Older receipts listed every current material even when the
                # student only erased a different surface, such as points.
                continue
            for value in record.get("material_keys") or []:
                text = str(value or "").strip()
                if text:
                    materials.add(text)
    course_ids = frozenset(courses)
    material_keys = frozenset(materials)
    with _TOMBSTONE_LOCK:
        _TOMBSTONE_CACHE[cache_key] = (fingerprint, course_ids, material_keys)
    return course_ids, material_keys


def invalidate_tombstones(workspace_root: Path | str | None = None) -> None:
    directory = str(tombstone_dir(workspace_root).resolve())
    with _TOMBSTONE_LOCK:
        _TOMBSTONE_CACHE.pop(directory, None)


def tombstoned_course_ids(workspace_root: Path | str | None = None) -> frozenset[str]:
    return _tombstones(workspace_root)[0]


def tombstoned_material_keys(workspace_root: Path | str | None = None) -> frozenset[str]:
    return _tombstones(workspace_root)[1]


def course_tombstoned(course_id: str, workspace_root: Path | str | None = None) -> bool:
    target = str(course_id or "").strip()
    return bool(target) and target in tombstoned_course_ids(workspace_root)


def material_tombstoned(
    course_id: str, material_id: str, workspace_root: Path | str | None = None
) -> bool:
    """Whether this material was deleted, or belongs to a deleted course."""
    target_course = str(course_id or "").strip()
    target_material = str(material_id or "").strip()
    if not target_material:
        return False
    courses, materials = _tombstones(workspace_root)
    return f"{target_course}:{target_material}" in materials or bool(
        target_course and target_course in courses
    )


# -- the excluded surfaces, named once -------------------------------------

#: What this entry does not delete. Kept next to the deletion code so a reader
#: adding a new store notices this list instead of silently widening the claim.
EXCLUDED_SURFACES: tuple[dict[str, str], ...] = (
    {
        "key": "other_workspaces",
        "label": "Other workspaces",
        "reason": "This action removes workspace records only from the selected workspace.",
    },
    {
        "key": "task_board_cards",
        "label": "Task-board cards",
        "reason": "Kept on their own board because most cards are not tied to a course. Remove a card from the board.",
    },
    {
        "key": "task_board_artifact_versions",
        "label": "Task draft and artifact history",
        "reason": "Versioned draft copies inside the task board, including coursework drafts that may quote course material. They are each card's lineage; deleting a card removes them with it.",
    },
    {
        "key": "task_board_course_work_submissions",
        "label": "Coursework submission records",
        "reason": "The confirmed-submit records under task-board/course-work/, kept with the card they prove. Each holds a version number and content digest, not the draft text; removing the card's record removes them.",
    },
    {
        "key": "knowledge_bases",
        "label": "Knowledge bases and their documents",
        "reason": "Uploaded to a knowledge base rather than a course. Delete the space from the knowledge page.",
    },
    {
        "key": "workspace_artifacts",
        "label": "Generated files, uploads and caches outside the learning surfaces",
        "reason": "Chat exports, notebooks, knowledge-base documents and other workspace files belong to their own features and are removed there; course files go with their course.",
    },
    {
        "key": "study_backups",
        "label": "Study backups (export archives)",
        "reason": "Kept so a restore still works. There is no delete action for them yet; clearing them needs an operator.",
    },
    {
        "key": "manual_study",
        "label": "Manual study notes",
        "reason": "Written by hand into their own store, not derived from courseware. Delete the note in its own editor.",
    },
    {
        "key": "notebook",
        "label": "Notebook entries saved from answers",
        "reason": "Saved deliberately from a conversation into the notebook, so they outlive the conversation. Remove an entry from the notebook.",
    },
    {
        "key": "usage_records",
        "label": "Usage and metering records",
        "reason": "Kept as the billing record for this account; deleting them would make past spending unauditable.",
    },
    {
        "key": "account",
        "label": "The account itself",
        "reason": "Deleting the account is an administrator action; this page only clears the learning data inside it.",
    },
)


class LearningDataService:
    """Inventory and deletion for one account's study storage.

    The service is bound to a workspace root, which is also the fence: every
    path it removes is resolved and compared against the named roots in
    ``_DELETABLE_ROOTS`` inside that root, and anything else raises
    :class:`UnsafeRoot` instead of being guessed at.
    """

    def __init__(
        self,
        workspace_root: Path | str | None = None,
        *,
        courses_service: Any | None = None,
        materials_service: Any | None = None,
    ) -> None:
        # An explicit root binds the service to one account's storage, which is
        # what tests and one-off tools want. Left unset, the root follows the
        # account the request belongs to: this service lives in a process-wide
        # singleton, and pinning the first caller's workspace here would let a
        # second account read and delete the first one's files.
        self._bound_root = (
            None if workspace_root is None else Path(workspace_root).expanduser().resolve()
        )
        # Injectable so a caller can bind the entry to the same stores it reads
        # from. The defaults resolve at call time, because the live services
        # follow the active account rather than a constructor argument.
        self._courses_service = courses_service
        self._materials_service = materials_service

    @property
    def workspace_root(self) -> Path:
        if self._bound_root is not None:
            return self._bound_root
        return Path(get_path_service().get_workspace_dir()).expanduser().resolve()

    # -- paths ------------------------------------------------------------

    def surface_path(self, key: str) -> Path:
        name = _DELETABLE_ROOTS.get(key)
        if not name:
            raise UnknownScope(key)
        return self.workspace_root / name

    @property
    def courses_index_file(self) -> Path:
        return self.surface_path(SURFACE_COURSES) / "courses.json"

    @property
    def tombstone_path(self) -> Path:
        return self.workspace_root / TOMBSTONE_DIR

    # -- reading the store ------------------------------------------------

    def _read_courses(self) -> list[dict[str, Any]]:
        raw = _read_json(self.courses_index_file)
        rows = raw.get("courses") if raw else None
        if not isinstance(rows, list):
            return []
        return [row for row in rows if isinstance(row, dict)]

    def _material_indexes(self) -> list[dict[str, Any]]:
        """One entry per courseware directory: its course id and stored rows."""
        root = self.surface_path(SURFACE_MATERIALS)
        if not root.is_dir():
            return []
        indexes: list[dict[str, Any]] = []
        try:
            directories = sorted(path for path in root.iterdir() if path.is_dir())
        except OSError:
            return []
        for directory in directories:
            index = _read_json(directory / "index.json") or {}
            course_id = str(index.get("course_id") or "").strip() or directory.name
            live = index.get("materials")
            rows = (
                {str(row.get("id") or ""): row for row in live if isinstance(row, dict)}
                if isinstance(live, list)
                else {}
            )
            removed_ids = set()
            for record in self._recoverable_records(directory):
                removed = (_read_json(record) or {}).get("materials")
                if not isinstance(removed, list):
                    continue
                for row in removed:
                    if isinstance(row, dict) and row.get("id") == record.parent.name:
                        removed_ids.add(record.parent.name)
                        rows[record.parent.name] = row
            indexes.append(
                {
                    "course_id": course_id,
                    "directory": directory,
                    "rows": list(rows.values()),
                    "removed_ids": removed_ids,
                }
            )
        return indexes

    def _recoverable_records(self, directory: Path) -> list[Path]:
        # An account-wide erasure also covers originals the student can undo.
        return [
            record
            for record in directory.glob(".removed/*/recovery.json")
            if record.resolve() == directory.resolve() / record.relative_to(directory)
        ]

    def _practice_files(self) -> list[dict[str, Any]]:
        root = self.surface_path(SURFACE_PRACTICE)
        if not root.is_dir():
            return []
        files: list[dict[str, Any]] = []
        try:
            directories = sorted(path for path in root.iterdir() if path.is_dir())
        except OSError:
            return []
        for directory in directories:
            path = directory / "attempts.jsonl"
            files.append({"directory": directory, "path": path, "course_segment": directory.name})
        return files

    @staticmethod
    def _attempts_in(path: Path) -> tuple[int, int]:
        """Attempt rows and bytes for one practice log."""
        try:
            text = path.read_text(encoding="utf-8")
        except (FileNotFoundError, OSError):
            return (0, 0)
        rows = 0
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            try:
                value = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                rows += 1
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        return (rows, size)

    # -- inventory --------------------------------------------------------

    def inventory(
        self,
        course_ids: Sequence[str] | None = None,
        *,
        records: dict[str, Any] | None = None,
        account_methods: Path | None = None,
    ) -> dict[str, Any]:
        """What a delete would remove, counted where it is stored.

        ``course_ids`` narrows the report to those courses without changing
        what a delete does. Bytes are measured per surface; the course registry
        is one shared file, so when the report is narrowed its bytes are still
        the whole file and ``detail.shared_index`` says so.

        ``records`` carries the counts the caller read from the account's
        conversation database and profile (``{"counts": {...}, "profile":
        bool}``). This module does not open that database — the request already
        resolved whose data it is — so it reports what the caller counted and
        leaves the row itself out of the file paths it measures.
        """
        selected = _selection(course_ids)
        workspace = self.workspace_root
        retired_courses = tombstoned_course_ids(workspace)

        course_rows = [
            row
            for row in self._read_courses()
            if str(row.get("id") or "").strip() not in retired_courses
            and (selected is None or str(row.get("id") or "").strip() in selected)
        ]
        retired_rows = sum(
            1 for row in self._read_courses() if str(row.get("id") or "").strip() in retired_courses
        )

        # Courseware is counted from the directories on disk, not from the
        # tombstones: a course deleted on its own leaves its courseware behind,
        # and the student has to see those bytes if they are still there.
        material_rows: list[dict[str, Any]] = []
        material_directories: list[Path] = []
        for index in self._material_indexes():
            course_id = str(index["course_id"])
            if selected is not None and course_id not in selected:
                continue
            material_directories.append(Path(index["directory"]))
            for row in index["rows"]:
                material_id = str(row.get("id") or "").strip()
                if not material_id:
                    continue
                material_rows.append(
                    {
                        "course_id": course_id,
                        "material_id": material_id,
                        "directory": Path(index["directory"])
                        / (".removed" if material_id in index["removed_ids"] else "")
                        / sanitise_segment(material_id, limit=48),
                        "row": row,
                    }
                )

        pages = 0
        readable_pages = 0
        knowledge_points = 0
        materials_with_points = 0
        for row in material_rows:
            total, readable = _pages_summary(
                Path(row["directory"]), str(row["row"].get("version") or "")
            )
            pages += total
            readable_pages += readable
            points = row["row"].get("knowledge_points")
            count = len(points) if isinstance(points, list) else 0
            knowledge_points += count
            if count:
                materials_with_points += 1

        course_bytes, course_files = _measure(self.courses_index_file)
        material_bytes = 0
        material_files = 0
        for directory in material_directories:
            size, files = _measure(directory)
            material_bytes += size
            material_files += files

        attempts = 0
        practice_bytes = 0
        practice_files = 0
        for entry in self._practice_files():
            segment = str(entry["course_segment"])
            if selected is not None:
                wanted = {
                    sanitise_segment(course_id, fallback="course", limit=48)
                    for course_id in selected
                }
                if segment not in wanted:
                    continue
            rows, size = self._attempts_in(Path(entry["path"]))
            if size:
                practice_files += 1
            attempts += rows
            practice_bytes += size

        courses_present = self.courses_index_file.is_file()
        materials_present = bool(material_rows) or material_bytes > 0
        points_present = bool(material_rows)
        practice_present = practice_bytes > 0 or attempts > 0

        surfaces = [
            {
                "key": SURFACE_COURSES,
                "label": "Courses",
                "unit": "course",
                "count": len(course_rows),
                "bytes": course_bytes,
                "present": courses_present,
                "storage": "courses/courses.json",
                "note": "" if courses_present else "No course registry is stored for this account.",
                "detail": {
                    "files": course_files,
                    "shared_index": selected is not None,
                    "with_materials": len({row["course_id"] for row in material_rows}),
                    "retired_rows": retired_rows,
                },
            },
            {
                "key": SURFACE_MATERIALS,
                "label": "Course materials",
                "unit": "material",
                "count": len(material_rows),
                "bytes": material_bytes,
                "present": materials_present,
                "storage": "course-materials/<course>/<material>/",
                "note": ""
                if materials_present
                else "No courseware directory is stored for this account.",
                "detail": {
                    "files": material_files,
                    "pages": pages,
                    "readable_pages": readable_pages,
                    "courses": len(material_directories),
                },
            },
            {
                "key": SURFACE_POINTS,
                "label": "Knowledge points",
                "unit": "point",
                "count": knowledge_points,
                "bytes": 0,
                "present": points_present,
                "storage": "course-materials/<course>/index.json",
                "note": "Stored inside the course-material index, so their bytes are counted once under course materials."
                if points_present
                else "No knowledge points are stored; nothing to delete on this surface.",
                "detail": {"materials_with_points": materials_with_points},
            },
            {
                "key": SURFACE_PRACTICE,
                "label": "Practice attempts",
                "unit": "attempt",
                "count": attempts,
                "bytes": practice_bytes,
                "present": practice_present,
                "storage": "course-practice/<course>/attempts.jsonl",
                "note": "" if practice_present else "No practice log is stored for this account.",
                "detail": {"files": practice_files},
            },
        ]

        for key, label, storage, empty_note, unit in (
            (
                SURFACE_MASTERY,
                "Mastery progress",
                "learning/mastery.sqlite3 and lesson evidence",
                "No mastery progress is stored for this account.",
                "store",
            ),
            (
                SURFACE_MEMORY,
                "What the tutor remembers",
                "memory/ (L1–L3 layers, snapshots, trace)",
                "No tutor memory is stored for this account.",
                "store",
            ),
            (
                SURFACE_PARSE_CACHE,
                "Parsed-document cache",
                "parse_cache/ (content-addressed text cache)",
                "No parsed-document cache is stored for this account.",
                "store",
            ),
        ):
            path = self.surface_path(key)
            size, files = _measure(path)
            surfaces.append(
                {
                    "key": key,
                    "label": label,
                    "unit": unit,
                    "count": files,
                    "bytes": size,
                    "present": files > 0,
                    "storage": storage,
                    "note": "" if files else empty_note,
                    "detail": {"files": files},
                }
            )

        record_counts = dict((records or {}).get("counts") or {})
        doubts = self.surface_path(SURFACE_DOUBTS)
        doubt_bytes, doubt_files = _measure(doubts)
        doubt_rows = (_read_json(doubts) or {}).get("items") if doubt_files else None
        doubt_count = sum(
            1
            for row in (doubt_rows if isinstance(doubt_rows, list) else [])
            if isinstance(row, dict) and (selected is None or row.get("course_id") in selected)
        )
        pages_dir = self.surface_path(SURFACE_STUDY_PAGES)
        page_count = page_bytes = 0
        if selected is None:
            page_bytes, _ = _measure(pages_dir)
        if not pages_dir.is_symlink():
            for path in pages_dir.glob("sp_*.json"):
                if path.is_symlink() or not path.is_file():
                    continue
                if selected is not None:
                    if (_read_json(path) or {}).get("course_id") not in selected:
                        continue
                    page_bytes += _measure(path)[0]
                page_count += 1
        surfaces.extend(
            (
                {
                    "key": SURFACE_DOUBTS,
                    "label": "Saved questions",
                    "unit": "question",
                    "count": doubt_count,
                    "bytes": doubt_bytes,
                    "present": bool(doubt_files),
                    "storage": _DELETABLE_ROOTS[SURFACE_DOUBTS],
                    "note": "" if doubt_files else "No saved questions in this workspace.",
                    "detail": {"shared_index": selected is not None},
                },
                {
                    "key": SURFACE_STUDY_PAGES,
                    "label": "Study pages",
                    "unit": "page",
                    "count": page_count,
                    "bytes": page_bytes,
                    "present": bool(page_count or page_bytes),
                    "storage": _DELETABLE_ROOTS[SURFACE_STUDY_PAGES],
                    "note": "" if page_count else "No study pages in this workspace.",
                },
            )
        )
        profile_present = bool((records or {}).get("profile"))
        surfaces.extend(
            [
                {
                    "key": SURFACE_CONVERSATIONS,
                    "label": "Conversations",
                    "unit": "conversation",
                    "count": int(record_counts.get(SURFACE_CONVERSATIONS) or 0),
                    "bytes": 0,
                    "present": int(record_counts.get(SURFACE_CONVERSATIONS) or 0) > 0,
                    "storage": "chat_history.db (sessions, messages, turns, events)",
                    "note": "Messages, turns and the tool trace stored with them."
                    if int(record_counts.get(SURFACE_CONVERSATIONS) or 0)
                    else "No conversation is stored for this account.",
                    "detail": {"bytes_counted": False},
                },
                {
                    "key": SURFACE_PRACTICE_REVIEW,
                    "label": "Practice review schedule",
                    "unit": "review item",
                    "count": int(record_counts.get(SURFACE_PRACTICE_REVIEW) or 0),
                    "bytes": 0,
                    "present": int(record_counts.get(SURFACE_PRACTICE_REVIEW) or 0) > 0,
                    "storage": "chat_history.db (practice_review_state)",
                    "note": "What is left of a wrong answer after the attempt log: the schedule it created."
                    if int(record_counts.get(SURFACE_PRACTICE_REVIEW) or 0)
                    else "No review schedule is stored for this account.",
                    "detail": {"bytes_counted": False},
                },
                {
                    "key": SURFACE_LEARNER_PROFILE,
                    "label": "Learner profile",
                    "unit": "profile",
                    "count": 1 if profile_present else 0,
                    "bytes": 0,
                    "present": profile_present,
                    "storage": "Learner profile settings",
                    "note": "School, major, year, courses and goals you filled in."
                    if profile_present
                    else "No profile is stored for this account.",
                    "detail": {"bytes_counted": False},
                },
            ]
        )

        if account_methods is not None:
            methods_bytes, methods_files = (0, 0)
            if not account_methods.parent.is_symlink() and account_methods.is_file():
                methods_bytes, methods_files = _measure(account_methods)
            methods = (_read_json(account_methods) or {}) if methods_files else {}
            cards = methods.get("cards")
            methods_count = (len(cards) if isinstance(cards, list) else 0) + int(
                "teaching_style" in methods
            )
            surfaces.append(
                {
                    "key": SURFACE_STUDY_METHODS,
                    "label": "Study methods and teaching preference",
                    "unit": "preference",
                    "count": methods_count,
                    "bytes": methods_bytes,
                    "present": bool(methods_files),
                    "storage": "Account study preferences",
                    "note": "" if methods_files else "No study preferences saved for this account.",
                }
            )

        return {
            "workspace": str(workspace),
            "generated_at": time.time(),
            "course_ids": sorted(selected) if selected is not None else None,
            "deletable_scope": [surface["key"] for surface in surfaces],
            "surfaces": surfaces,
            "totals": {
                "bytes": sum(int(surface["bytes"]) for surface in surfaces),
                "surfaces_present": sum(1 for surface in surfaces if surface["present"]),
            },
            "excluded": [dict(item) for item in EXCLUDED_SURFACES],
        }

    # -- deletion ---------------------------------------------------------

    def delete_learning_data(
        self,
        *,
        confirm: str,
        scope: Sequence[str] | None,
        records: Callable[[Sequence[str]], dict[str, dict[str, Any]]] | None = None,
        account_methods: Path | None = None,
    ) -> dict[str, Any]:
        """Remove the selected surfaces, then record a tombstone.

        The order is deliberate: park in-flight parsers, detach the course
        references that would dangle, remove bytes, verify the bytes are gone,
        and only then write the tombstone. A crash before the tombstone leaves a
        half-deleted store that a second call finishes; a tombstone that claimed
        more than was removed would be the one unrecoverable lie.
        """
        if str(confirm or "") != CONFIRM_PHRASE:
            raise ConfirmationRequired(f'Type "{CONFIRM_PHRASE}" exactly to confirm the deletion.')

        requested = [str(item or "").strip() for item in (scope or []) if str(item or "").strip()]
        allowed = set(DELETABLE_SURFACES)
        if account_methods is None:
            allowed.discard(SURFACE_STUDY_METHODS)
        unknown = [item for item in requested if item not in allowed]
        if unknown:
            raise UnknownScope(", ".join(sorted(set(unknown))))
        wanted = [key for key in DELETABLE_SURFACES if key in set(requested)]
        if not wanted:
            raise UnknownScope("Choose at least one surface to delete.")

        try:
            with ExitStack() as locks:
                locks.enter_context(study_data_lock(self.workspace_root))
                if SURFACE_STUDY_METHODS in wanted and account_methods is not None:
                    if (
                        account_methods.parent.is_symlink()
                        or account_methods.is_symlink()
                        or (account_methods.exists() and not account_methods.is_file())
                    ):
                        raise UnsafeRoot("Invalid account study preferences file.")
                    locks.enter_context(study_data_lock(account_methods.parent))
                return self._delete_surfaces(wanted, records, account_methods)
        except TimeoutError as exc:
            raise DeletionIncomplete(str(exc)) from exc

    def _delete_surfaces(
        self,
        wanted: Sequence[str],
        records: Callable[[Sequence[str]], dict[str, dict[str, Any]]] | None,
        account_methods: Path | None,
    ) -> dict[str, Any]:
        targets = [(key, self.surface_path(key)) for key in wanted if key in _DELETABLE_ROOTS]
        resolved_targets = [(key, self._verified_target(key, path)) for key, path in targets]
        if SURFACE_STUDY_METHODS in wanted and account_methods is not None:
            resolved_targets.append((SURFACE_STUDY_METHODS, account_methods))

        before = self.inventory(account_methods=account_methods)
        course_ids = [
            str(row.get("id") or "").strip()
            for row in self._read_courses()
            if str(row.get("id") or "").strip()
        ]
        material_keys = [
            f"{row['course_id']}:{row['material_id']}" for row in self._material_rows_for_deletion()
        ]

        parked = self._park_in_flight(wanted, material_keys)

        detach_after = SURFACE_MATERIALS in wanted and SURFACE_COURSES not in wanted
        detached = self._detach_material_resources() if detach_after else 0

        removed: dict[str, dict[str, Any]] = {}
        for key, path in resolved_targets:
            surface = next(item for item in before["surfaces"] if item["key"] == key)
            existed = path.exists()
            if existed:
                self._remove_tree(path)
            if path.exists() or path.is_symlink():
                raise DeletionIncomplete(f"The {key} store is still present.")
            if existed:
                removed[key] = {
                    "count": int(surface["count"]),
                    "bytes": int(surface["bytes"]),
                }

        points_surface = next(
            (item for item in before["surfaces"] if item["key"] == SURFACE_POINTS), None
        )
        if SURFACE_POINTS in wanted and SURFACE_MATERIALS not in wanted:
            stripped = self._strip_knowledge_points()
            if stripped:
                removed[SURFACE_POINTS] = {"count": stripped, "bytes": 0}
        elif (
            SURFACE_POINTS in wanted
            and SURFACE_MATERIALS in wanted
            and points_surface is not None
            and int(points_surface["count"])
        ):
            # The points live inside the material index that just went away, so
            # they are gone — and their bytes were already counted there.
            removed[SURFACE_POINTS] = {
                "count": int(points_surface["count"]),
                "bytes": 0,
                "note": "Removed with the course material index.",
            }

        # Records come after the files: the tombstone below has to describe
        # everything this call removed, and a crash between the two leaves the
        # file store honest and the row store still countable by a retry.
        record_removed: dict[str, dict[str, Any]] = {}
        if records is not None:
            record_keys = [key for key in wanted if key in RECORD_SURFACES]
            if record_keys:
                try:
                    record_removed = dict(records(record_keys) or {})
                except Exception as exc:  # pragma: no cover - defensive
                    logger.warning("learning-data: record deletion failed: %s", exc)
                    raise
                removed.update(record_removed)

        changed = bool(removed or detached)
        tombstone = ""
        if changed:
            tombstone = str(
                self._write_tombstone(
                    scope=wanted,
                    before=before,
                    deleted_course_ids=course_ids if SURFACE_COURSES in wanted else [],
                    material_keys=material_keys if SURFACE_MATERIALS in wanted else [],
                    detached=detached,
                    parked=parked,
                )
            )
            invalidate_tombstones(self.workspace_root)

        return {
            "changed": changed,
            "deleted": removed,
            "detached_resources": detached,
            "parked_jobs": parked,
            "tombstone": tombstone,
            "before": before,
            "note": "Learning data deleted. A tombstone records what was removed."
            if changed
            else "Nothing was left to remove on the selected surfaces.",
        }

    # -- deletion steps ---------------------------------------------------

    def _verified_target(self, key: str, path: Path) -> Path:
        """Resolve one surface root and refuse anything but its exact location."""
        try:
            resolved = path.resolve()
        except OSError as exc:  # pragma: no cover - defensive
            raise UnsafeRoot(f"{path} could not be resolved: {exc}") from exc
        expected = self.workspace_root / _DELETABLE_ROOTS[key]
        if path.is_symlink() or resolved != expected:
            raise UnsafeRoot(f"{resolved} is not this account's {key} root")
        if resolved.parent != self.workspace_root:
            raise UnsafeRoot(f"{resolved} is outside {self.workspace_root}")
        if key == SURFACE_DOUBTS and path.exists() and not path.is_file():
            raise UnsafeRoot("Invalid saved questions file.")
        return resolved

    @staticmethod
    def _remove_tree(path: Path) -> None:
        if path.is_symlink() or path.is_file():
            path.unlink(missing_ok=True)
            return
        shutil.rmtree(path, ignore_errors=False)

    def _material_rows_for_deletion(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for index in self._material_indexes():
            for row in index["rows"]:
                material_id = str(row.get("id") or "").strip()
                if material_id:
                    rows.append({"course_id": str(index["course_id"]), "material_id": material_id})
        return rows

    def _park_in_flight(
        self, wanted: Sequence[str], material_keys: Sequence[str]
    ) -> list[dict[str, Any]]:
        """Stop the parser before its directory is removed.

        Two layers, because one is not enough: the stored record and job are
        marked interrupted (so a refresh shows a finished, interrupted job
        rather than one that will never move), and the material keys are
        retired (so a thread that is already past that check cannot write its
        page file back into the removed directory).
        """
        if not (set(wanted) & {SURFACE_COURSES, SURFACE_MATERIALS, SURFACE_POINTS}):
            return []
        service = self._materials_service or _material_service()
        if service is None:
            return []
        try:
            root = Path(service.root).resolve()
        except (OSError, TypeError):  # pragma: no cover - defensive
            return []
        if root != (self.workspace_root / "course-materials").resolve():
            return []

        parked: list[dict[str, Any]] = []
        in_flight: list[str] = []
        for index in self._material_indexes():
            course_id = str(index["course_id"])
            for row in index["rows"]:
                material_id = str(row.get("id") or "").strip()
                if not material_id:
                    continue
                status = str(row.get("status") or "").strip()
                if status in _IN_FLIGHT_STATUSES:
                    in_flight.append(f"{course_id}:{material_id}")
                    parked.append(
                        {"course_id": course_id, "material_id": material_id, "status": status}
                    )
                    try:
                        service.park_material(
                            course_id,
                            material_id,
                            reason="interrupted",
                        )
                    except Exception:  # pragma: no cover - a record we cannot park
                        logger.warning(
                            "could not park material %s of %s",
                            material_id,
                            course_id,
                            exc_info=True,
                        )

        if SURFACE_MATERIALS in wanted:
            service.retire_materials(material_keys)
        elif SURFACE_COURSES in wanted:
            service.retire_materials(in_flight)
        return parked

    def _detach_material_resources(self) -> int:
        """Drop ``course_material`` references so no course points at nothing."""
        service = self._courses_service or _course_service()
        if service is None:
            return 0
        try:
            root = Path(service.root).resolve()
        except (OSError, TypeError):  # pragma: no cover - defensive
            return 0
        if root != (self.workspace_root / "courses").resolve():
            return 0
        detached = 0
        for course in service.list_courses():
            for resource in list(course.resources):
                if str(getattr(resource, "kind", "")) != "course_material":
                    continue
                try:
                    service.detach_resource(course.id, resource.id)
                except Exception:  # pragma: no cover - another writer won the race
                    logger.debug("resource %s already detached", resource.id, exc_info=True)
                    continue
                detached += 1
        return detached

    def _strip_knowledge_points(self) -> int:
        """Remove points from every surviving material record."""
        stripped = 0
        live_indexes = sorted(self.surface_path(SURFACE_MATERIALS).glob("*/index.json"))
        records = [
            *live_indexes,
            *(path for index in live_indexes for path in self._recoverable_records(index.parent)),
        ]
        for course_dir in records:
            raw = _read_json(course_dir)
            if raw is None:
                continue
            rows = raw.get("materials")
            if not isinstance(rows, list):
                continue
            changed = False
            for row in rows:
                if not isinstance(row, dict):
                    continue
                points = row.get("knowledge_points")
                if isinstance(points, list) and points:
                    stripped += len(points)
                    row["knowledge_points"] = []
                    changed = True
            if changed:
                atomic_write_json(course_dir, raw)
        return stripped

    def _write_tombstone(
        self,
        *,
        scope: Sequence[str],
        before: dict[str, Any],
        deleted_course_ids: Sequence[str],
        material_keys: Sequence[str],
        detached: int,
        parked: Sequence[dict[str, Any]],
    ) -> Path:
        directory = self.tombstone_path
        directory.mkdir(parents=True, exist_ok=True)
        now = time.time()
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now))
        path = directory / f"{TOMBSTONE_PREFIX}{stamp}-{uuid.uuid4().hex[:6]}.json"
        counts = {
            str(surface["key"]): int(surface["count"])
            for surface in before.get("surfaces", [])
            if isinstance(surface, dict)
        }
        payload = {
            "kind": "learning-data-deletion",
            "version": 1,
            "deleted_at": now,
            "deleted_at_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
            "reason": "The account owner deleted their learning data.",
            "scope": list(scope),
            "counts": counts,
            "bytes": int(before.get("totals", {}).get("bytes") or 0),
            "course_ids": list(deleted_course_ids),
            "material_keys": list(material_keys),
            "detached_resources": detached,
            "parked_jobs": list(parked),
            "workspace": str(self.workspace_root),
        }
        atomic_write_json(path, payload)
        return path

    # -- compatibility with future callers ---------------------------------

    def tombstones(self) -> list[dict[str, Any]]:
        """Every tombstone written for this workspace, newest last."""
        directory = self.tombstone_path
        if not directory.is_dir():
            return []
        records: list[dict[str, Any]] = []
        for path in sorted(directory.glob(f"{TOMBSTONE_PREFIX}*.json")):
            record = _read_json(path)
            if record is not None:
                records.append(record)
        return records


# -- service wiring --------------------------------------------------------


_SERVICE: LearningDataService | None = None
_SERVICE_LOCK = threading.Lock()


def get_learning_data_service() -> LearningDataService:
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is None:
            _SERVICE = LearningDataService()
        return _SERVICE


def reset_learning_data_service() -> None:
    global _SERVICE
    with _SERVICE_LOCK:
        _SERVICE = None


def _material_service():
    """The live courseware service, or ``None`` when it is not available.

    Imported lazily: the courseware and course services import this module for
    its tombstone helpers, so a module-level import here would be a cycle.
    """
    try:
        from deeptutor.services.course_materials.service import get_course_material_service
    except Exception:  # pragma: no cover - optional dependency at import time
        logger.debug("course material service unavailable", exc_info=True)
        return None
    return get_course_material_service()


def _course_service():
    try:
        from deeptutor.services.courses import get_course_service
    except Exception:  # pragma: no cover - optional dependency at import time
        logger.debug("course service unavailable", exc_info=True)
        return None
    return get_course_service()


def inventory(
    course_ids: Iterable[str] | None = None,
    *,
    records: dict[str, Any] | None = None,
    account_methods: Path | None = None,
) -> dict[str, Any]:
    """Module-level inventory, used by the router."""
    values = None if course_ids is None else list(course_ids)
    return get_learning_data_service().inventory(
        values, records=records, account_methods=account_methods
    )


def delete_learning_data(
    *,
    confirm: str,
    scope: Sequence[str] | None,
    records: Callable[[Sequence[str]], dict[str, dict[str, Any]]] | None = None,
    account_methods: Path | None = None,
) -> dict[str, Any]:
    """Module-level deletion, used by the router."""
    return get_learning_data_service().delete_learning_data(
        confirm=confirm, scope=scope, records=records, account_methods=account_methods
    )


__all__ = [
    "CONFIRM_PHRASE",
    "ConfirmationRequired",
    "DELETABLE_SURFACES",
    "DeletionIncomplete",
    "EXCLUDED_SURFACES",
    "LearningDataError",
    "LearningDataService",
    "SURFACE_COURSES",
    "SURFACE_MATERIALS",
    "SURFACE_MEMORY",
    "SURFACE_MASTERY",
    "SURFACE_PARSE_CACHE",
    "SURFACE_POINTS",
    "SURFACE_PRACTICE",
    "TOMBSTONE_DIR",
    "UnknownScope",
    "UnsafeRoot",
    "course_tombstoned",
    "delete_learning_data",
    "get_learning_data_service",
    "invalidate_tombstones",
    "inventory",
    "material_tombstoned",
    "reset_learning_data_service",
    "tombstone_dir",
    "tombstoned_course_ids",
    "tombstoned_material_keys",
]
