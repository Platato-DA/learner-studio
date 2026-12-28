"""Durable, per-course courseware store.

One rule drives the whole module: **the file a student uploaded is the only
source of truth**. Everything derived from it (page statuses, chapters,
knowledge points, syllabus alignment) is written down with the version of the
original it came from, and is discarded the moment the original changes.

The store is workspace-scoped the same way ``CourseService`` is, so two accounts
on one machine never see each other's courseware. Parsing runs on a background
thread behind a job record, which is what lets a reload survive a refresh or a
restart: the job file says what was happening, and an interrupted run is
reported as interrupted rather than silently pretending to be finished.
"""

from __future__ import annotations

from collections import deque
from contextlib import contextmanager
from dataclasses import replace
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
from typing import TYPE_CHECKING, Callable, Iterable, Iterator
import uuid

if TYPE_CHECKING:
    from deeptutor.services.llm.config import LLMConfig

from deeptutor.services.file_io import atomic_write_json
from deeptutor.services.path_service import get_path_service
from deeptutor.services.study_backup.locking import study_data_lock

from .analyze import (
    SyllabusUnitView,
    align_syllabus,
    alignment_version,
    build_analysis,
    classify_pages,
    derive_knowledge_points,
    summarise_pages,
    verify_quote,
)
from .extract import (
    DEFAULT_TIME_BUDGET_SECONDS,
    LEGACY_TARGET,
    OCR_CONFIDENCE_MIN,
    PAGE_AVAILABLE_CHARS,
    SUPPORTED_SUFFIXES,
    MaterialExtractionError,
    extract_original,
    extract_pdf_page_with_vision,
    legacy_slide_body,
    ocr_available,
)
from .grounding import MAX_PASSAGES, Passage
from .types import (
    KP_CONFIRMED,
    MATERIAL_AWAITING_VISION,
    MATERIAL_FAILED,
    MATERIAL_INTERRUPTED,
    MATERIAL_PARSING,
    MATERIAL_PARTIAL,
    MATERIAL_QUEUED,
    MATERIAL_READY,
    MAX_PAGES,
    PAGE_AVAILABLE,
    PAGE_PARTIAL,
    PAGE_UNAVAILABLE,
    REASON_OCR_LOW_CONFIDENCE,
    REASON_VISUAL,
    CourseMaterial,
    KnowledgePoint,
    MaterialJob,
    PageRecord,
    sanitise_segment,
)

logger = logging.getLogger(__name__)

#: One uploaded source file may be up to 25 MiB. The router and store pass it
#: along in bounded chunks; this constant is a policy ceiling, not a reason to
#: hold the file in memory.
MAX_MATERIAL_BYTES = 25 * 1024 * 1024

#: Hash/copy reads are deliberately aligned with the router's upload chunks.
_STREAM_IO_CHUNK_BYTES = 1024 * 1024

_IN_FLIGHT = {MATERIAL_QUEUED, MATERIAL_PARSING}

# Materials this process is currently working on. Anything in flight in a stored
# record but missing here was interrupted by a restart.
_ACTIVE: set[str] = set()
_VISION_READS: set[tuple[Path, str, str, str, int]] = set()
_ACTIVE_LOCK = threading.Lock()

# Materials whose data was deleted. Held by store root as well as id, so a
# retirement in one workspace cannot hide a same-named material in another:
# tests build several stores from one process. The set only makes the decision
# fast; the tombstone on disk is what carries it across a restart.
_RETIRED: set[str] = set()
_RETIRED_LOCK = threading.Lock()

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()

#: How many originals this process may parse at once. Parsing a PDF is CPU and
#: memory heavy; unbounded threads turn a bulk upload into a stall. Jobs beyond
#: the cap stay ``queued`` with a visible position until a slot frees.
_PARSE_COND = threading.Condition()
_PARSE_RUNNING: set[str] = set()
_PARSE_WAITERS: deque[str] = deque()


def _parse_max_active() -> int:
    """Active-parse ceiling, adjustable per process for tests and small hosts."""
    try:
        return max(1, int(os.environ.get("DEEPTUTOR_MATERIAL_PARSE_MAX_ACTIVE", "2") or "2"))
    except ValueError:
        return 2


class CourseMaterialError(Exception):
    """Base error for courseware operations."""


class MaterialNotFoundError(CourseMaterialError):
    pass


class MaterialConflictError(CourseMaterialError):
    """The basis a caller edited against is no longer current."""

    def __init__(self, message: str, *, code: str = ""):
        super().__init__(message)
        self.code = code


def _confirmed_vision_config(vision_recipient: str) -> LLMConfig:
    from deeptutor.multi_user.learning_access import apply_learning_policy, assert_learning_surface
    from deeptutor.services.config.model_catalog import get_model_catalog_service
    from deeptutor.services.model_selection.runtime import vision_model_options

    try:
        assert_learning_surface("chat")
        apply_learning_policy({"capability": "chat"})
        choices, config = vision_model_options(get_model_catalog_service().load())
    except (PermissionError, ValueError) as exc:
        raise MaterialExtractionError("vision_model_required") from exc
    if not vision_recipient or not any(
        item.get("vision_recipient") == vision_recipient for item in choices["options"]
    ):
        raise MaterialConflictError(
            "Confirm the current vision model.", code="vision_recipient_changed"
        )
    if config is None:
        raise MaterialExtractionError("vision_model_required")
    return config


class MaterialRejectedError(CourseMaterialError):
    """The upload itself cannot be accepted.

    ``code`` is a stable machine token (``file_too_large``, ``empty_file``,
    ``unsupported_file_type``, ``legacy_file_type``, ``missing_filename``) so
    clients can localize the reason instead of scraping the English message.
    """

    def __init__(self, message: str, *, code: str = "", params: dict[str, object] | None = None):
        super().__init__(message)
        self.code = code
        self.params = dict(params or {})


class MaterialConfirmationRequiredError(CourseMaterialError):
    """Same bytes are already in this course, but replacing their receipt needs consent.

    The structured fields are part of the API contract: the client must be able
    to name the existing file and say how many student-confirmed knowledge
    points the re-parse will protect before the student chooses "replace".
    """

    code = "same_bytes_requires_confirmation"

    def __init__(
        self,
        *,
        existing_material_id: str,
        existing_filename: str,
        confirmed_count: int,
    ) -> None:
        super().__init__(
            "These exact bytes are already stored in this course. "
            "Confirm before replacing the existing upload receipt."
        )
        self.existing_material_id = existing_material_id
        self.existing_filename = existing_filename
        self.confirmed_count = max(0, int(confirmed_count))

    def detail(self) -> dict[str, object]:
        duplicate = {
            # Transitional key spellings for the same row; they are aliases,
            # not two materials or two decisions.
            "id": self.existing_material_id,
            "material_id": self.existing_material_id,
            "filename": self.existing_filename,
            "confirmed_count": self.confirmed_count,
        }
        return {
            "code": self.code,
            "message": str(self),
            # Keep the lane contract flat for interpolation, and mirror it in
            # the older nested shape some clients still read. Neither field is
            # a second decision: ``code`` remains the authoritative machine
            # token, and both shapes describe the same existing original.
            "needs_confirmation": True,
            "duplicate_material": duplicate,
            "existing_material_id": self.existing_material_id,
            "existing_filename": self.existing_filename,
            "confirmed_count": self.confirmed_count,
        }


def _lock_for(path: Path) -> threading.RLock:
    key = str(path)
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[key] = lock
        return lock


_FILENAME_EXTENSION = re.compile(r"(\.[A-Za-z0-9]{1,32})$")
MAX_FILENAME_CHARS = 180


def _safe_filename(name: object) -> str:
    """Keep the student's own filename (any script) but drop path structure.

    Long names are truncated in the stem, never through the extension. Losing
    ``.pdf``/``.pptx``/``.docx``/``.md``/``.txt``/``.markdown`` at exactly 180
    characters used to turn a readable file into the baffling rejection
    ``unsupported file type: none``.
    """
    raw = str(name or "").replace("\\", "/")
    base = raw.rsplit("/", 1)[-1]
    cleaned = "".join(char for char in base if char.isprintable()).strip().strip(".")
    if len(cleaned) <= MAX_FILENAME_CHARS:
        return cleaned
    match = _FILENAME_EXTENSION.search(cleaned)
    if match:
        extension = match.group(1)
        stem = cleaned[: -len(extension)]
        stem_length = MAX_FILENAME_CHARS - len(extension)
        if stem and stem_length > 0:
            return stem[:stem_length] + extension
    return cleaned[:MAX_FILENAME_CHARS]


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _digest_file(path: Path) -> str:
    """SHA-256 of a file, read in bounded chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(_STREAM_IO_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _copy_file_streaming(source: Path, target: Path) -> None:
    """Copy one original without materialising it as a bytes object."""
    with source.open("rb") as incoming, target.open("wb") as outgoing:
        shutil.copyfileobj(incoming, outgoing, length=_STREAM_IO_CHUNK_BYTES)


@contextmanager
def _staged_original(root: Path, write: Callable[[Path], None]) -> Iterator[Path]:
    """Copy before taking the workspace lock, on the same volume as the final rename."""
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=root, prefix=".upload-", delete=False) as handle:
        staged = Path(handle.name)
    try:
        write(staged)
        yield staged
    finally:
        staged.unlink(missing_ok=True)


def _files_equal_streaming(first: Path, second: Path) -> bool:
    """Compare two files chunk by chunk (replacement recovery must stay bounded)."""
    try:
        if first.stat().st_size != second.stat().st_size:
            return False
    except OSError:
        return False
    try:
        with first.open("rb") as left, second.open("rb") as right:
            while True:
                left_chunk = left.read(_STREAM_IO_CHUNK_BYTES)
                right_chunk = right.read(_STREAM_IO_CHUNK_BYTES)
                if left_chunk != right_chunk:
                    return False
                if not left_chunk:
                    return True
    except OSError:
        return False


def _validated_upload(filename: str, size_bytes: int, *, require_filename: bool) -> tuple[str, str]:
    """Validate one upload/replacement and return its clean name and suffix."""
    clean_name = _safe_filename(filename)
    if require_filename and not clean_name:
        raise MaterialRejectedError("A file name is required.", code="missing_filename")
    suffix = Path(clean_name).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        hint = LEGACY_TARGET.get(suffix)
        if hint:
            raise MaterialRejectedError(
                f"{suffix} files cannot be read directly. Save it as {hint} and add that file instead.",
                code="legacy_file_type",
                params={"suffix": suffix, "target": hint},
            )
        raise MaterialRejectedError(
            f"Unsupported file type: {suffix or 'none'}",
            code="unsupported_file_type",
            params={"suffix": suffix},
        )
    if size_bytes <= 0:
        raise MaterialRejectedError("The uploaded file is empty.", code="empty_file")
    if size_bytes > MAX_MATERIAL_BYTES:
        raise MaterialRejectedError(
            f"File is larger than {MAX_MATERIAL_BYTES // (1024 * 1024)} MiB.",
            code="file_too_large",
            params={"max_bytes": MAX_MATERIAL_BYTES},
        )
    return clean_name, suffix


def _path_size(path: Path) -> int:
    """Size of a regular file supplied to the internal path import APIs."""
    try:
        if not path.is_file():
            raise OSError("not a regular file")
        return path.stat().st_size
    except OSError as exc:
        raise MaterialRejectedError(
            "The uploaded file could not be read.", code="unreadable_file"
        ) from exc


def _now() -> float:
    return time.time()


def _retired_key(root: Path, course_id: str, material_id: str) -> str:
    return f"{Path(root).resolve()}::{course_id}:{material_id}"


def _removed_directory(root: Path, course_id: str, material_id: str) -> Path:
    return (
        root
        / sanitise_segment(course_id, limit=48)
        / ".removed"
        / sanitise_segment(material_id, limit=48)
    )


def _material_retired(
    root: Path, course_id: str, material_id: str, *, include_removed: bool = True
) -> bool:
    """Whether this material was deleted and must stay deleted.

    Two sources, cheapest first: the ids retired by a deletion in this process,
    then the tombstones on disk, which also cover a workspace restored from a
    backup after the deletion. A material reported here is treated as absent —
    reads raise not-found, and writes are dropped instead of recreating the
    directory that was removed.
    """
    if include_removed and _removed_directory(root, course_id, material_id).exists():
        return True
    key = _retired_key(root, course_id, material_id)
    with _RETIRED_LOCK:
        if key in _RETIRED:
            return True
    try:
        from deeptutor.services.learning_data import material_tombstoned
    except Exception:  # pragma: no cover - import cycle guard
        return False
    return material_tombstoned(course_id, material_id, Path(root).resolve().parent)


class CourseMaterialService:
    """Courseware for one account's workspace."""

    def __init__(self, root: Path | None = None, *, reconcile: bool = True) -> None:
        self.root = root or (get_path_service().get_workspace_dir() / "course-materials")
        self._lock = _lock_for(self.root)
        if reconcile:
            self._reconcile()

    # -- paths ------------------------------------------------------------

    def _course_dir(self, course_id: str) -> Path:
        return self.root / sanitise_segment(course_id, limit=48)

    def _index_file(self, course_id: str) -> Path:
        return self._course_dir(course_id) / "index.json"

    def _material_dir(self, course_id: str, material_id: str) -> Path:
        return self._course_dir(course_id) / sanitise_segment(material_id, limit=48)

    def _pages_file(self, course_id: str, material_id: str) -> Path:
        return self._material_dir(course_id, material_id) / "pages.json"

    def _job_file(self, course_id: str, material_id: str) -> Path:
        return self._material_dir(course_id, material_id) / "job.json"

    # -- persistence ------------------------------------------------------

    def _load(self, course_id: str, *, strict: bool = False) -> list[CourseMaterial]:
        path = self._index_file(course_id)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, json.JSONDecodeError):
            if strict:
                raise
            logger.warning("course material index unreadable at %s", path)
            return []
        rows = raw.get("materials", []) if isinstance(raw, dict) else []
        return self._active_materials(course_id, rows)

    def _active_materials(self, course_id: str, rows: object) -> list[CourseMaterial]:
        materials: list[CourseMaterial] = []
        for row in rows if isinstance(rows, list) else []:
            material = CourseMaterial.from_dict(row) if isinstance(row, dict) else None
            if material is None:
                continue
            if material.course_id and material.course_id != course_id:
                continue
            material.course_id = course_id
            if _material_retired(self.root, course_id, material.id):
                # Deleted data stays deleted even if a restore copied the row
                # (and its files) back into the workspace.
                continue
            materials.append(material)
        materials.sort(key=lambda item: item.created_at)
        return materials

    def _dump(self, course_id: str, materials: list[CourseMaterial]) -> None:
        directory = self._course_dir(course_id)
        directory.mkdir(parents=True, exist_ok=True)
        atomic_write_json(
            self._index_file(course_id),
            {"course_id": course_id, "materials": [item.to_dict() for item in materials]},
        )

    def _save(self, material: CourseMaterial) -> CourseMaterial:
        # The index is one file for the whole course. Serialize the entire
        # read/modify/replace, including writes to different material ids.
        with study_data_lock(self.root.parent), self._lock:
            if _material_retired(self.root, material.course_id, material.id):
                return material
            materials = self._load(material.course_id, strict=True)
            material.updated_at = _now()
            replaced = False
            for index, existing in enumerate(materials):
                if existing.id == material.id:
                    materials[index] = material
                    replaced = True
                    break
            if not replaced:
                materials.append(material)
            self._dump(material.course_id, materials)
        return material

    def _write_pages(self, material: CourseMaterial, pages: list[PageRecord]) -> None:
        with self._lock:
            if _material_retired(self.root, material.course_id, material.id):
                logger.debug("dropping pages of deleted material %s", material.id)
                return
            directory = self._material_dir(material.course_id, material.id)
            directory.mkdir(parents=True, exist_ok=True)
            from .page_index import page_points, page_postings

            atomic_write_json(
                self._pages_file(material.course_id, material.id),
                {
                    "material_id": material.id,
                    "version": material.version,
                    "pages": [page.to_dict() for page in pages],
                    "page_terms_v1": page_postings(page_points(material, pages)),
                },
            )

    def _indexed_pages(self, material: CourseMaterial, *, for_search: bool = False):
        if for_search and material.status not in {MATERIAL_READY, MATERIAL_PARTIAL}:
            if (
                not material.has_retained_pages
                or not self._verify_original(material)["original_intact"]
            ):
                return [], None
        try:
            raw = json.loads(
                self._pages_file(material.course_id, material.id).read_text(encoding="utf-8")
            )
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            return [], None
        if not isinstance(raw, dict) or str(raw.get("version") or "") != material.version:
            # Pages written from a different original must never be served.
            return [], None
        rows = raw.get("pages")
        pages: list[PageRecord] = []
        for row in rows if isinstance(rows, list) else []:
            page = PageRecord.from_dict(row) if isinstance(row, dict) else None
            if page is not None:
                pages.append(page)
        pages.sort(key=lambda page: page.number)
        return pages, raw.get("page_terms_v1")

    def _read_pages(self, material: CourseMaterial) -> list[PageRecord]:
        return self._indexed_pages(material)[0]

    def _write_job(self, job: MaterialJob) -> None:
        with self._lock:
            if _material_retired(self.root, job.course_id, job.material_id):
                logger.debug("dropping job of deleted material %s", job.material_id)
                return
            directory = self._material_dir(job.course_id, job.material_id)
            directory.mkdir(parents=True, exist_ok=True)
            atomic_write_json(self._job_file(job.course_id, job.material_id), job.to_dict())

    def _read_job(self, course_id: str, material_id: str) -> MaterialJob | None:
        try:
            raw = json.loads(self._job_file(course_id, material_id).read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            return None
        return MaterialJob.from_dict(raw) if isinstance(raw, dict) else None

    # -- parse scheduling and write-back safety ----------------------------

    def _find_by_version(self, course_id: str, version: str) -> CourseMaterial | None:
        """The material already holding these exact bytes, if one exists."""
        if not version:
            return None
        for material in self._load(course_id, strict=True):
            if material.version == version:
                return material
        return None

    def _require_current(self, material: CourseMaterial, *, status: str | None = None) -> None:
        """Reject a stale snapshot. Hold the workspace lock through any ensuing writes."""
        current = self.get_material(material.course_id, material.id)
        if (
            current.version != material.version
            or current.task_id != material.task_id
            or current.status != (status or material.status)
            or current.updated_at != material.updated_at
        ):
            raise MaterialConflictError("The original file or reading task has changed.")

    def _write_progress(self, job: MaterialJob) -> None:
        with study_data_lock(self.root.parent), self._lock:
            current = self._read_job(job.course_id, job.material_id)
            if current and current.task_id == job.task_id and current.state == job.state:
                self._write_job(job)

    def _publish_parse_status(self, material: CourseMaterial, job: MaterialJob) -> None:
        """Failures and encrypted files need the same ownership check as successful reads."""
        with study_data_lock(self.root.parent), self._lock:
            self._require_current(material, status=MATERIAL_PARSING)
            self._write_job(job)
            self._save(material)

    def _await_parse_slot(self, material: CourseMaterial, job: MaterialJob) -> str:
        """Wait for a parse slot and say what this attempt should do.

        Returns ``"run"`` when the slot is taken, ``"superseded"`` when a newer
        job (replace/retry/park/delete) made this attempt irrelevant, and
        ``"running_elsewhere"`` when another caller is already parsing this
        same material — a second parser for the same row only burns CPU.
        """
        key = f"{material.course_id}:{material.id}"
        last_position = -1

        def drop() -> None:
            try:
                _PARSE_WAITERS.remove(key)
            except ValueError:
                pass

        while True:
            with _PARSE_COND:
                try:
                    stored = self.get_material(material.course_id, material.id)
                except MaterialNotFoundError:
                    drop()
                    return "superseded"
                if stored.task_id != job.task_id or stored.status != MATERIAL_QUEUED:
                    drop()
                    if (
                        stored.task_id == job.task_id
                        and stored.status == MATERIAL_PARSING
                        and key in _PARSE_RUNNING
                    ):
                        return "running_elsewhere"
                    # Any other mismatch — a newer job, a park, a delete, or a
                    # row that says parsing with no live runner — ends this
                    # attempt without touching the current record.
                    return "superseded"
                position = (
                    len(_PARSE_WAITERS)
                    if key not in _PARSE_WAITERS
                    else list(_PARSE_WAITERS).index(key) + 1
                )
                can_take = (
                    position <= 1
                    and key not in _PARSE_RUNNING
                    and len(_PARSE_RUNNING) < _parse_max_active()
                )
                if can_take:
                    _PARSE_RUNNING.add(key)
                    if key in _PARSE_WAITERS:
                        _PARSE_WAITERS.remove(key)
                    return "run"
                if key not in _PARSE_WAITERS:
                    _PARSE_WAITERS.append(key)
                    position = len(_PARSE_WAITERS)
                if position == last_position:
                    _PARSE_COND.wait(timeout=0.25)
                    continue
                last_position = position
            # Restore acquires the workspace lock before the queue condition.
            # Never acquire the workspace lock while holding that condition.
            job.state = MATERIAL_QUEUED
            job.queue_position = position
            job.message = f"Queued for a parse slot ({position})"
            job.updated_at = _now()
            self._write_progress(job)

    def _release_parse_slot(self, key: str) -> None:
        with _PARSE_COND:
            _PARSE_RUNNING.discard(key)
            _PARSE_COND.notify_all()

    # -- restart recovery -------------------------------------------------

    def _reconcile(self) -> None:
        """Downgrade jobs that a previous process left in flight."""
        if not self.root.exists():
            return
        with study_data_lock(self.root.parent), self._lock:
            if not self.root.exists():
                return
            for course_dir in sorted(self.root.iterdir()):
                if not course_dir.is_dir():
                    continue
                materials = self._load(course_dir.name)
                changed = False
                for material in materials:
                    self._recover_replacement(material)
                    if material.status not in _IN_FLIGHT:
                        continue
                    if f"{material.course_id}:{material.id}" in _ACTIVE:
                        continue
                    material.status = MATERIAL_INTERRUPTED
                    material.reason = "interrupted"
                    changed = True
                    job = self._read_job(material.course_id, material.id)
                    if job is not None and job.task_id == material.task_id:
                        job.state = MATERIAL_INTERRUPTED
                        job.message = "Interrupted by a restart"
                        job.updated_at = _now()
                        self._write_job(job)
                if changed:
                    self._dump(course_dir.name, materials)

    # -- reads ------------------------------------------------------------

    def list_materials(self, course_id: str) -> list[CourseMaterial]:
        with self._lock:
            return self._load(course_id)

    def ready_inventory_revision(
        self, course_id: str, *, verify_originals: bool = False
    ) -> str | None:
        """Return a revision only for a nonempty inventory that finished reading."""
        index_file = self._index_file(course_id)
        try:
            with self._lock:
                raw = index_file.read_bytes()
                index = json.loads(raw.decode("utf-8"))
                if not isinstance(index, dict) or index.get("course_id") != course_id:
                    return None
                rows = index.get("materials")
                if not isinstance(rows, list) or not rows:
                    return None
                materials = self._active_materials(course_id, rows)
            if len(materials) != len(rows) or any(
                material.status != MATERIAL_READY for material in materials
            ):
                return None
            if verify_originals:
                for material in materials:
                    if not self._verify_original(material)["original_intact"]:
                        return None
                    pages = self._read_pages(material)
                    if (
                        not pages
                        or len(pages) != material.page_count
                        or any(
                            page.number != number
                            or page.status not in {PAGE_AVAILABLE, PAGE_PARTIAL}
                            or not page.effective_text().strip()
                            for number, page in enumerate(pages, 1)
                        )
                    ):
                        return None
                if index_file.read_bytes() != raw:
                    return None
        except (OSError, ValueError):
            return None
        return hashlib.sha256(raw).hexdigest()

    def has_empty_inventory(self, course_id: str) -> bool:
        """Distinguish an empty inventory from one that could not be read."""
        with self._lock:
            path = self._index_file(course_id)
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                # A directory without an index may still hold originals from
                # an interrupted write. Only a never-created directory is empty.
                try:
                    path.parent.stat()
                except FileNotFoundError:
                    return True
                except OSError:
                    return False
                return False
            except (OSError, ValueError):
                return False
            return (
                isinstance(raw, dict)
                and raw.get("course_id") == course_id
                and raw.get("materials") == []
            )

    def get_material(self, course_id: str, material_id: str) -> CourseMaterial:
        with self._lock:
            for material in self._load(course_id):
                if material.id == material_id:
                    return material
        raise MaterialNotFoundError(material_id)

    def get_job(self, course_id: str, material_id: str) -> MaterialJob:
        _, job = self.get_material_with_job(course_id, material_id)
        return job

    def get_material_with_job(
        self, course_id: str, material_id: str
    ) -> tuple[CourseMaterial, MaterialJob]:
        with self._lock:
            material = self.get_material(course_id, material_id)
            job = self._read_job(course_id, material_id)
            if job is None or job.task_id != material.task_id:
                job = MaterialJob(
                    task_id=material.task_id,
                    course_id=course_id,
                    material_id=material_id,
                    state=material.status,
                    message=material.reason,
                    pages_total=material.page_count,
                    pages_done=material.pages_available + material.pages_partial,
                )
            return material, job

    def get_pages(self, course_id: str, material_id: str) -> list[PageRecord]:
        material = self.get_material(course_id, material_id)
        return self._read_pages(material)

    def page_text(
        self,
        course_id: str,
        material_id: str,
        page_number: int,
        *,
        recover_slide_body: bool = False,
    ) -> dict[str, object]:
        material = self.get_material(course_id, material_id)
        pages = {page.number: page for page in self._read_pages(material)}
        page = pages.get(int(page_number))
        if page is None:
            raise MaterialNotFoundError(f"page {page_number}")
        if recover_slide_body and material.page_kind == "slide" and page.body_chars is None:
            # Older indexes combine body and notes. Keep the complete stored text
            # readable even when the original can no longer verify a quiz range.
            try:
                _, original = self.read_original(course_id, material_id, version=material.version)
            except (MaterialNotFoundError, MaterialConflictError):
                body = ""
            else:
                body = legacy_slide_body(original, page.number, page.text)
            page = replace(page, body_chars=len(body))
        return {
            "material_id": material.id,
            "filename": material.filename,
            "version": material.version,
            "page": page.to_dict(),
        }

    def page_summaries(self, course_id: str, material_id: str) -> dict[str, object]:
        """Per-page status without the text.

        The course page needs to show which of forty pages it could read; sending
        forty pages of text to draw forty buttons would be the wrong trade.
        """
        material = self.get_material(course_id, material_id)
        rows = [page.summary() for page in self._read_pages(material)]
        return {"material_id": material.id, "version": material.version, "pages": rows}

    def search_index(self, course_id: str):
        from .page_index import index_for_generation

        with self._lock:
            index = self._index_file(course_id)
            try:
                stat = index.stat()
                generation = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
            except FileNotFoundError:
                generation = ()
            try:
                generation += ((index.parent / ".removed").stat().st_mtime_ns,)
            except FileNotFoundError:
                pass
            from deeptutor.services.learning_data import (
                tombstone_dir,
                tombstoned_course_ids,
                tombstoned_material_keys,
            )

            workspace = self.root.parent
            if tombstone_dir(workspace).exists():
                generation += (
                    tombstoned_course_ids(workspace),
                    tombstoned_material_keys(workspace),
                )
            return index_for_generation(self.root.absolute(), course_id, generation)

    def search(
        self, course_id: str, question: str, *, limit: int = MAX_PASSAGES
    ) -> dict[str, object]:
        """Find the stored passages that can answer a question about this course.

        The result is deliberately shaped for the answering path rather than for a
        search box: bounded snippets with the ids an answer must cite, plus the
        contract it is judged against. An empty list is a real answer — it means the
        materials do not cover the question, and the reply has to say so.
        """
        from .grounding import answer_contract, build_context

        index = self.search_index(course_id)
        passages = index.search(question, limit=min(max(1, limit), MAX_PASSAGES))
        return {
            "course_id": course_id,
            "question": question,
            "passages": [passage.to_dict() for passage in passages],
            "context": build_context(passages),
            "contract": answer_contract(),
            "materials_searched": [
                {"id": material_id, "filename": filename, "version": version}
                for material_id, filename, version in index.materials
            ],
        }

    def citation_versions(self, course_id: str) -> dict[str, str]:
        """Current version of every material, for stale-citation checks."""
        return {material.id: material.version for material in self.list_materials(course_id)}

    def find_point(self, course_id: str, point_id: str) -> tuple[CourseMaterial, KnowledgePoint]:
        with self._lock:
            materials = self._load(course_id)
        for material in materials:
            for point in material.knowledge_points:
                if point.id == point_id:
                    return material, point
        if point_id.startswith("pg_"):
            from .page_index import page_anchor

            for material in materials:
                anchor = page_anchor(material, point_id, self._read_pages(material))
                if anchor:
                    return material, anchor
        raise MaterialNotFoundError(point_id)

    def read_evidence(
        self,
        course_id: str,
        point_id: str,
        *,
        material_id: str | None = None,
        version: str | None = None,
    ) -> dict[str, object]:
        """Copy a quote out of the stored page and re-check it is still valid.

        Three things can invalidate evidence and all are checked here: the
        caller's citation came from a different file version, the original file
        no longer matching the version the quote was taken from, and the quoted
        characters no longer matching the recorded digest. The version check is
        what keeps an answer from a replaced file from silently showing the
        replacement's wording under the old citation.
        """
        if material_id:
            material = self.get_material(course_id, material_id)
            point = next((item for item in material.knowledge_points if item.id == point_id), None)
            if point is None and point_id.startswith("pg_"):
                from .page_index import page_anchor

                point = page_anchor(material, point_id, self._read_pages(material))
            if point is None:
                raise MaterialNotFoundError(point_id)
        else:
            material, point = self.find_point(course_id, point_id)
        if not point.evidence:
            raise MaterialNotFoundError(point_id)
        evidence = point.evidence[0]
        version_mismatch = bool(version and version != material.version)

        checks = self._verify_original(material)
        page_text = ""
        if checks["original_intact"]:
            page_text = next(
                (
                    page.effective_text() if point_id.startswith("pg_") else page.text
                    for page in self._read_pages(material)
                    if page.number == evidence.page
                    and page.status != PAGE_UNAVAILABLE
                    and page.reason != REASON_OCR_LOW_CONFIDENCE
                ),
                "",
            )
        quote = verify_quote(
            page_text, start=evidence.start, end=evidence.end, expected_hash=evidence.quote_hash
        )
        intact = checks["original_intact"] and quote.ok and not version_mismatch
        return {
            "point_id": point.id,
            "title": point.title,
            "material_id": material.id,
            "filename": material.filename,
            "version": material.version,
            "status": point.status,
            "evidence": evidence.to_dict(),
            "quote": "" if version_mismatch else quote.quote,
            "stale": not intact,
            "reason": "ok" if intact else "stale_evidence",
            "page": evidence.page,
        }

    def verifies_passage(self, course_id: str, passage: Passage) -> bool:
        """Check each issued citation against the original before releasing course prose."""
        try:
            if passage.point_id.startswith("span_"):
                from deeptutor.services.course_source_spans import read_span_evidence

                row = read_span_evidence(
                    course_id, passage.point_id, version=passage.version, service=self
                )
            else:
                row = self.read_evidence(
                    course_id,
                    passage.point_id,
                    material_id=passage.material_id,
                    version=passage.version,
                )
        except (CourseMaterialError, OSError, ValueError):
            return False
        return (
            not row["stale"]
            and row["status"] != "stale"
            and row["material_id"] == passage.material_id
            and row["page"] == passage.page
            and bool(passage.quote)
            and row["quote"] == passage.quote
        )

    def passage_for_id(self, course_id: str, point_id: str) -> Passage | None:
        """Resolve one citation id against the course as it exists right now.

        Follow-up rounds of a course conversation cite passages an earlier round
        already read. The passage handed back here is built entirely from live
        storage — the current material version, the quote re-read and re-verified
        from the current original — so an answer leaning on it is checked against
        what the file says now: an edit either makes the point unresolvable or
        changes the wording it is verified against, and a deletion resolves to
        nothing at all. ``None`` means the id does not resolve live and the
        marker stays unknown.
        """
        try:
            if point_id.startswith("span_"):
                from deeptutor.services.course_source_spans import read_span_evidence

                row = read_span_evidence(course_id, point_id, service=self)
                page_kind = (
                    row.get("page_kind")
                    or self.get_material(course_id, row["material_id"]).page_kind
                )
            elif point_id.startswith(("kp_", "pg_")):
                row = self.read_evidence(course_id, point_id)
                page_kind = self.get_material(course_id, row["material_id"]).page_kind
            else:
                return None
        except (CourseMaterialError, OSError, ValueError, KeyError):
            return None
        if row["stale"] or row["status"] == "stale" or not row.get("quote"):
            return None
        return Passage(
            point_id=point_id,
            material_id=str(row["material_id"]),
            filename=str(row["filename"]),
            version=str(row["version"]),
            page=int(row["page"]),
            page_kind=str(page_kind or "page"),
            title=str(row.get("title") or row["filename"]),
            quote=str(row["quote"]),
            score=0.0,
        )

    def _verify_original(self, material: CourseMaterial) -> dict[str, object]:
        try:
            path = self._validated_original_file(material)
            intact = _digest_file(path) == material.version
        except OSError:
            return {"original_intact": False, "reason": "original_missing"}
        return {"original_intact": intact, "reason": "ok"}

    def _validated_original_file(self, material: CourseMaterial) -> Path:
        path = self._original_path(material.course_id, material.id, material.filename)
        try:
            resolved = path.resolve(strict=True)
            expected = self.root.resolve(strict=True) / path.relative_to(self.root)
        except RuntimeError as exc:  # symlink loops on Python 3.12 and earlier
            raise OSError("Invalid original file") from exc
        if resolved != expected or not resolved.is_file():
            raise OSError("Invalid original file")
        return resolved

    def _read_original_bytes(self, material: CourseMaterial) -> bytes:
        resolved = self._validated_original_file(material)
        with resolved.open("rb") as original:
            data = original.read(MAX_MATERIAL_BYTES + 1)
        if len(data) > MAX_MATERIAL_BYTES:
            raise OSError("Original exceeds the accepted file size")
        return data

    def read_original(self, course_id: str, material_id: str, *, version: str) -> tuple[str, bytes]:
        """Return the scoped original only at the version the learner opened."""
        with self._lock:
            material = self.get_material(course_id, material_id)
            if material.version != version:
                raise MaterialConflictError("The original file has changed.")
            try:
                data = self._read_original_bytes(material)
            except OSError as exc:
                raise MaterialNotFoundError(material_id) from exc
            if _digest(data) != version:
                raise MaterialConflictError("The original file has changed.")
            if self.get_material(course_id, material_id).version != version:
                raise MaterialConflictError("The original file has changed.")
            return _safe_filename(material.filename) or "course-material", data

    @staticmethod
    def _apply_visual_text(page: PageRecord, text: str) -> None:
        if page.reason == REASON_OCR_LOW_CONFIDENCE or (
            page.ocr and 0 <= page.ocr_confidence < OCR_CONFIDENCE_MIN
        ):
            # Retain the OCR score, but never make its rejected guesses citable.
            page.text = ""
        page.visual_text = text
        page.visual_read = True
        page.characters = len(page.effective_text())
        page.status = PAGE_AVAILABLE if page.characters >= PAGE_AVAILABLE_CHARS else PAGE_PARTIAL
        page.reason = REASON_VISUAL

    def _finish_read(
        self, material: CourseMaterial, pages: list[PageRecord], job: MaterialJob
    ) -> None:
        material.counts = summarise_pages(pages)
        self._write_pages(material, pages)

        readable = material.counts["available"] + material.counts["partial"]
        job.pages_total = len(pages)
        job.pages_done = readable
        if readable == 0:
            material.status = MATERIAL_FAILED
            material.reason = next(
                (page.reason for page in pages if page.status == "unavailable"),
                "empty_page",
            )
            job.state = MATERIAL_FAILED
            job.message = "No page could be read as text"
        elif material.counts["unavailable"]:
            material.status = MATERIAL_PARTIAL
            material.reason = ""
            job.state = MATERIAL_PARTIAL
            job.message = f"{readable} of {len(pages)} pages readable"
        else:
            material.status = MATERIAL_READY
            material.reason = ""
            job.state = MATERIAL_READY
            job.message = f"{readable} pages readable"
        self._write_job(job)
        self._save(material)

    def read_page_with_vision(
        self,
        course_id: str,
        material_id: str,
        page_number: int,
        *,
        version: str,
        vision_recipient: str,
    ) -> tuple[CourseMaterial, PageRecord]:
        """Bind consent to a snapshot. Never hold the workspace lock over model IO."""
        key = (self.root.resolve(), course_id, material_id, version, page_number)
        with self._lock:
            material = self.get_material(course_id, material_id)
            if material.version != version or material.status in _IN_FLIGHT:
                raise MaterialConflictError("Check the current original before reading.")
            if not material.filename.lower().endswith(".pdf") or not any(
                page.number == page_number for page in self._read_pages(material)
            ):
                raise MaterialNotFoundError("PDF page not found")
            _, source = self.read_original(course_id, material_id, version=version)
            with _ACTIVE_LOCK:
                if key in _VISION_READS:
                    raise MaterialConflictError(
                        "Page read in progress", code="vision_read_in_progress"
                    )
                _VISION_READS.add(key)
        try:
            config = _confirmed_vision_config(vision_recipient)
            text = extract_pdf_page_with_vision(source, page_number=page_number, config=config)
            with study_data_lock(self.root.parent), self._lock:
                current, job = self.get_material_with_job(course_id, material_id)
                if (
                    current.version != version
                    or current.task_id != material.task_id
                    or current.status in _IN_FLIGHT
                    or not self._verify_original(current)["original_intact"]
                ):
                    raise MaterialConflictError("The original file has changed.")
                pages = self._read_pages(current)
                page = next((p for p in pages if p.number == page_number), None)
                if page is None:
                    raise MaterialNotFoundError("PDF page not found")
                self._apply_visual_text(page, text)
                self._finish_read(current, pages, job)
                return current, page
        finally:
            with _ACTIVE_LOCK:
                _VISION_READS.discard(key)

    # -- writes -----------------------------------------------------------

    def _original_path(self, course_id: str, material_id: str, filename: str) -> Path:
        suffix = Path(filename).suffix.lower()
        return self._material_dir(course_id, material_id) / f"original{suffix}"

    def import_material(
        self,
        course_id: str,
        *,
        filename: str,
        data: bytes,
        units: list[dict[str, object]] | None = None,
        background: bool = True,
        time_budget: float | None = None,
        confirm_replace: bool = False,
    ) -> CourseMaterial:
        """Store an original supplied as bytes (the compatibility API)."""
        clean_name, suffix = _validated_upload(filename, len(data), require_filename=True)
        return self._import_material_prepared(
            course_id,
            clean_name=clean_name,
            suffix=suffix,
            size_bytes=len(data),
            version=_digest(data),
            units=units,
            background=background,
            time_budget=time_budget,
            confirm_replace=confirm_replace,
            install_original=lambda target: target.write_bytes(data),
        )

    def import_material_from_path(
        self,
        course_id: str,
        *,
        filename: str,
        source_path: str | Path,
        units: list[dict[str, object]] | None = None,
        background: bool = True,
        time_budget: float | None = None,
        confirm_replace: bool = False,
    ) -> CourseMaterial:
        """Store an original already spooled on disk, copying it in bounded chunks."""
        source = Path(source_path)
        size_bytes = _path_size(source)
        clean_name, suffix = _validated_upload(filename, size_bytes, require_filename=True)
        return self._import_material_prepared(
            course_id,
            clean_name=clean_name,
            suffix=suffix,
            size_bytes=size_bytes,
            version=_digest_file(source),
            units=units,
            background=background,
            time_budget=time_budget,
            confirm_replace=confirm_replace,
            install_original=lambda target: _copy_file_streaming(source, target),
        )

    def _import_material_prepared(
        self,
        course_id: str,
        *,
        clean_name: str,
        suffix: str,
        size_bytes: int,
        version: str,
        units: list[dict[str, object]] | None,
        background: bool,
        time_budget: float | None,
        confirm_replace: bool,
        install_original: Callable[[Path], None],
    ) -> CourseMaterial:
        """Shared import transaction for bytes and already-spooled files."""
        with (
            _staged_original(self.root, install_original) as incoming,
            study_data_lock(self.root.parent),
            self._lock,
        ):
            existing = self._find_by_version(course_id, version)
            if existing is not None:
                if existing.status in _IN_FLIGHT:
                    # Same course, same bytes: the earlier import already
                    # claimed this file, so a retried upload only needs to see
                    # the record, not mint a duplicate.
                    return existing
                confirmed_count = sum(
                    1 for point in existing.knowledge_points if point.status == KP_CONFIRMED
                )
                filename_changed = existing.filename != clean_name
                if (filename_changed or confirmed_count) and not confirm_replace:
                    raise MaterialConfirmationRequiredError(
                        existing_material_id=existing.id,
                        existing_filename=existing.filename,
                        confirmed_count=confirmed_count,
                    )
                # An upload that was already read — or already failed — goes
                # back through the parse rather than answering stale data. The
                # same name with no confirmed points keeps the historical retry
                # behaviour; a rename or confirmed knowledge requires the
                # explicit confirmation checked above.
                previous = self._original_path(course_id, existing.id, existing.filename)
                target = self._original_path(course_id, existing.id, clean_name)
                incoming.replace(target)
                existing.filename = clean_name
                existing.size_bytes = size_bytes
                self._queue(existing, "Waiting to retry")
                if previous != target:
                    try:
                        previous.unlink(missing_ok=True)
                    except OSError:
                        logger.warning("Could not remove superseded material original %s", previous)
                material = existing
            else:
                material_id = f"cm_{uuid.uuid4().hex[:12]}"
                material = CourseMaterial(
                    id=material_id,
                    course_id=course_id,
                    filename=clean_name,
                    version=version,
                    size_bytes=size_bytes,
                    page_count=0,
                    parser="",
                    parser_signature="",
                    status=MATERIAL_QUEUED,
                    created_at=_now(),
                    updated_at=_now(),
                    alignment_source="syllabus" if units else "chapters",
                )
                directory = self._material_dir(course_id, material_id)
                directory.mkdir(parents=True, exist_ok=False)
                try:
                    incoming.replace(directory / f"original{suffix}")
                    self._queue(material, "Waiting to parse")
                except Exception:
                    # Only this request created the directory. An exception
                    # after index publication must not remove a live original.
                    if not any(
                        item.id == material_id for item in self._load(course_id, strict=True)
                    ):
                        shutil.rmtree(directory)
                    raise
        return self._start_parse(material, units, background, time_budget)

    @staticmethod
    def _new_job(
        material: CourseMaterial, previous: MaterialJob | None, message: str
    ) -> MaterialJob:
        return MaterialJob(
            task_id=f"cmjob_{uuid.uuid4().hex[:12]}",
            course_id=material.course_id,
            material_id=material.id,
            state=MATERIAL_QUEUED,
            attempt=(previous.attempt if previous else 0) + 1,
            message=message,
            started_at=_now(),
            updated_at=_now(),
        )

    def _queue(self, material: CourseMaterial, message: str) -> MaterialJob:
        """Publish a single queued row and its job under the caller's write lock."""
        previous_id = material.task_id
        previous = self._read_job(material.course_id, material.id)
        job = self._new_job(material, previous, message)
        material.status = MATERIAL_QUEUED
        material.reason = ""
        material.task_id = job.task_id
        try:
            self._write_job(job)
            self._save(material)
        except Exception:
            # The index is the commit record. Never roll back an acknowledged
            # row when only the return from the write failed.
            if (
                previous_id
                and self.get_material(material.course_id, material.id).task_id == previous_id
            ):
                if previous is None:
                    self._job_file(material.course_id, material.id).unlink(missing_ok=True)
                else:
                    self._write_job(previous)
            raise
        return job

    def _start_parse(
        self,
        material: CourseMaterial,
        units: list[dict[str, object]] | None,
        background: bool,
        time_budget: float | None,
        vision: tuple[str, LLMConfig] | None = None,
    ) -> CourseMaterial:
        if background:
            self._spawn(material, units, time_budget, vision)
            current = self.get_material(material.course_id, material.id)
            if current.task_id != material.task_id:
                raise MaterialConflictError("The reading task has changed.")
            return current
        return self.process(
            material.course_id,
            material.id,
            units=units,
            time_budget=time_budget,
            vision=vision,
            task_id=material.task_id,
        )

    def process(
        self,
        course_id: str,
        material_id: str,
        *,
        units: list[dict[str, object]] | None = None,
        time_budget: float | None = None,
        vision: tuple[str, LLMConfig] | None = None,
        task_id: str | None = None,
    ) -> CourseMaterial:
        """Parse the stored original into pages, chapters and knowledge points."""
        with study_data_lock(self.root.parent), self._lock:
            material, job = self.get_material_with_job(course_id, material_id)
            if task_id is not None and (
                material.task_id != task_id or material.status != MATERIAL_QUEUED
            ):
                raise MaterialConflictError("The reading task has changed.")
            if vision and material.version != vision[0]:
                raise MaterialConflictError("The original file has changed.")
            if material.status not in _IN_FLIGHT or not material.task_id:
                job = self._queue(material, "Waiting to parse")
        previous_points = {point.id: point for point in material.knowledge_points}
        key = f"{course_id}:{material_id}"
        decision = self._await_parse_slot(material, job)
        if decision == "superseded":
            raise MaterialConflictError("The reading task has changed.")
        if decision == "running_elsewhere":
            return self.get_material(course_id, material_id)
        with _ACTIVE_LOCK:
            _ACTIVE.add(key)
        try:
            with study_data_lock(self.root.parent), self._lock:
                self._require_current(material, status=MATERIAL_QUEUED)
                job.state = MATERIAL_PARSING
                job.queue_position = 0
                job.message = "Reading the file"
                job.updated_at = _now()
                material.status = MATERIAL_PARSING
                self._save(material)
                self._write_job(job)

            def progress(done: int, total: int) -> None:
                job.pages_done = max(0, done)
                if total > 0:
                    job.pages_total = total
                job.state = MATERIAL_PARSING
                job.message = (
                    f"Reading {job.pages_done} of {total}"
                    if total > 0
                    else f"Read {job.pages_done} so far"
                )
                job.updated_at = _now()
                self._write_progress(job)

            try:
                path = self._validated_original_file(material)
                intact = _digest_file(path) == material.version
            except OSError as exc:
                raise MaterialExtractionError("corrupt") from exc
            if not intact:
                raise MaterialExtractionError("corrupt")
            extraction = extract_original(
                path,
                filename=material.filename,
                time_budget=DEFAULT_TIME_BUDGET_SECONDS if time_budget is None else time_budget,
                progress=progress,
                **({"vision_config": vision[1]} if vision else {}),
            )
            self._require_current(material, status=MATERIAL_PARSING)
            material.parser = extraction.parser
            material.parser_signature = extraction.parser_signature
            material.page_count = extraction.total_pages
            material.page_kind = extraction.page_kind
            if extraction.encrypted:
                job.state = MATERIAL_FAILED
                job.message = "This PDF is password protected"
                material.status = MATERIAL_FAILED
                material.reason = "encrypted"
                material.counts = {
                    "available": 0,
                    "partial": 0,
                    "unavailable": extraction.total_pages,
                    "ocr": 0,
                }
                self._publish_parse_status(material, job)
                return material

            pages, chapters, points, unit_views, version = build_analysis(
                material_id=material_id,
                material_version=material.version,
                extraction=extraction,
                units=units or [],
                previous_points=material.knowledge_points if extraction.parser == "pymupdf" else (),
            )
            # Re-reading the same bytes must never demote a knowledge point the
            # student already checked. Identity is deterministic for identical
            # input, so confirmations are inherited only when the re-derived
            # point is the same point id; anything genuinely new starts as a
            # candidate. ``confirmed_at`` is copied verbatim rather than reset.
            for point in points:
                previous = previous_points.get(point.id)
                if previous is not None and previous.status == KP_CONFIRMED:
                    point.status = KP_CONFIRMED
                    point.confirmed_at = previous.confirmed_at
            material.chapters = chapters
            material.knowledge_points = points
            material.units = [_recompute_unit_status(view.to_dict(), points) for view in unit_views]
            material.alignment_version = version
            material.alignment_source = "syllabus" if units else "chapters"
            # Account erasure and an older parser cannot interleave their final
            # check and writes, including when the student removes only points.
            with study_data_lock(self.root.parent), self._lock:
                self._require_current(material, status=MATERIAL_PARSING)
                # Re-parsing the same original need not spend vision quota again.
                if material.filename.lower().endswith(".pdf"):
                    previous_visual = {
                        p.number: p.visual_text for p in self._read_pages(material) if p.visual_text
                    }
                    for page in pages:
                        if page.number in previous_visual:
                            self._apply_visual_text(page, previous_visual[page.number])
                self._finish_read(material, pages, job)
                return material
        except (MaterialConflictError, MaterialNotFoundError):
            raise
        except MaterialExtractionError as exc:
            waiting = exc.reason in {"vision_consent_required", "vision_model_required"}
            material.status = MATERIAL_AWAITING_VISION if waiting else MATERIAL_FAILED
            material.reason = exc.reason
            if waiting:
                material.page_count = 1
                material.parser = "image"
            # An unsuccessful reread leaves a previous, same-version page snapshot
            # available. A photo waiting for consent must never use this path.
            retained, _ = self._indexed_pages(material, for_search=True)
            if not retained:
                material.counts = {
                    "available": 0,
                    "partial": 0,
                    "unavailable": 0 if waiting else material.page_count,
                    "ocr": 0,
                }
            job.state = material.status
            job.message = f"Could not read this file ({exc.reason})"
            self._publish_parse_status(material, job)
            return material
        except Exception as exc:  # noqa: BLE001 - a job must never vanish
            logger.exception("course material parse failed for %s", material_id)
            material.status = MATERIAL_FAILED
            material.reason = "corrupt"
            job.state = MATERIAL_FAILED
            job.message = f"Unexpected failure ({type(exc).__name__})"
            self._publish_parse_status(material, job)
            return material
        finally:
            with _ACTIVE_LOCK:
                _ACTIVE.discard(key)
            self._release_parse_slot(key)

    def _spawn(
        self,
        material: CourseMaterial,
        units: list[dict[str, object]] | None,
        time_budget: float | None,
        vision: tuple[str, LLMConfig] | None = None,
    ) -> None:
        from contextvars import copy_context

        def run() -> None:
            try:
                self.process(
                    material.course_id,
                    material.id,
                    units=units,
                    time_budget=time_budget,
                    vision=vision,
                    task_id=material.task_id,
                )
            except (MaterialConflictError, MaterialNotFoundError):
                # A replacement, newer job or deletion already owns the outcome.
                return

        thread = threading.Thread(
            target=copy_context().run,
            args=(run,),
            name=f"course-material-{material.id}",
            daemon=True,
        )
        thread.start()

    def retry(
        self,
        course_id: str,
        material_id: str,
        *,
        units: list[dict[str, object]] | None = None,
        background: bool = True,
        time_budget: float | None = None,
        use_vision: bool = False,
        vision_recipient: str | None = None,
        version: str | None = None,
    ) -> CourseMaterial:
        """Re-parse the same stored original.

        Retry never re-reads an upload: the bytes already received are the
        version under test, so a retry cannot silently become a different file.
        """
        material = self.get_material(course_id, material_id)
        if (version or use_vision) and material.version != version:
            raise MaterialConflictError("The original file has changed.")
        vision = None
        if use_vision:
            # The worker must use the same private configuration validated at
            # confirmation. It never enters the durable job or material data.
            vision = (material.version, _confirmed_vision_config(vision_recipient or ""))
        if material.status == MATERIAL_PARSING:
            raise MaterialConflictError("This file is still being parsed.")
        with study_data_lock(self.root.parent), self._lock:
            self._require_current(material)
            if not self._original_path(course_id, material_id, material.filename).exists():
                raise MaterialNotFoundError(material_id)
            self._queue(material, "Waiting to retry")
        return self._start_parse(material, units, background, time_budget, vision)

    def _editable_analysis(self, course_id: str, material_id: str) -> CourseMaterial:
        """Retained pages stay readable while the parser owns the analysis."""
        material = self.get_material(course_id, material_id)
        if material.status in _IN_FLIGHT:
            raise MaterialConflictError("Wait until the file is read before editing its analysis.")
        return material

    def realign(
        self,
        course_id: str,
        material_id: str,
        units: list[dict[str, object]],
    ) -> CourseMaterial:
        """Re-run syllabus matching against cached pages after a syllabus edit."""
        material = self._editable_analysis(course_id, material_id)
        pages = self._read_pages(material)
        if not pages:
            raise MaterialConflictError("This file has no readable pages yet.")
        previous = {point.id: point for point in material.knowledge_points}
        points = derive_knowledge_points(
            material_id,
            material.chapters,
            pages,
            page_kind=material.page_kind,
            previous_points=material.knowledge_points if material.parser == "pymupdf" else (),
        )
        for point in points:
            old = previous.get(point.id)
            if old is not None and old.status == "confirmed":
                point.status = "confirmed"
                point.confirmed_at = old.confirmed_at
        views = align_syllabus(points, units)
        material.knowledge_points = points
        material.units = [view.to_dict() for view in views]
        material.alignment_source = "syllabus" if units else "chapters"
        material.alignment_version = alignment_version(units, material.version)
        material.alignment_updated_at = _now()
        with study_data_lock(self.root.parent), self._lock:
            self._require_current(material)
            return self._save(material)

    def confirm_point(
        self,
        course_id: str,
        material_id: str,
        point_id: str,
        *,
        confirmed: bool = True,
        expected_alignment_version: str = "",
    ) -> CourseMaterial:
        """Record a student's confirmation of one knowledge point."""
        material = self._editable_analysis(course_id, material_id)
        if (
            expected_alignment_version
            and material.alignment_version
            and expected_alignment_version != material.alignment_version
        ):
            raise MaterialConflictError("The syllabus or file changed since this page was opened.")
        target = next((point for point in material.knowledge_points if point.id == point_id), None)
        if target is None:
            raise MaterialNotFoundError(point_id)
        target.status = "confirmed" if confirmed else "candidate"
        target.confirmed_at = _now() if confirmed else 0.0
        material.knowledge_points = [
            target if point.id == point_id else point for point in material.knowledge_points
        ]
        material.units = [
            _recompute_unit_status(view, material.knowledge_points) for view in material.units
        ]
        with study_data_lock(self.root.parent), self._lock:
            self._require_current(material)
            return self._save(material)

    def _recover_replacement(self, material: CourseMaterial) -> None:
        """Use the material index as the commit record for a staged replacement."""
        directory = self._material_dir(material.course_id, material.id)
        staging = directory / ".replacement"
        if not staging.exists():
            return
        journal = staging / "transaction.json"
        if journal.exists():
            plan = json.loads(journal.read_text(encoding="utf-8"))
            suffix = plan["suffix"]
            if suffix not in SUPPORTED_SUFFIXES:
                raise OSError("Invalid course material replacement journal")
            original = directory / f"original{suffix}"
            if material.task_id == plan["task_id"]:
                stale_paths = list(directory.glob("original.*"))
                if material.status == MATERIAL_QUEUED:
                    stale_paths.append(self._pages_file(material.course_id, material.id))
                for stale in stale_paths:
                    if stale != original:
                        try:
                            stale.unlink(missing_ok=True)
                        except OSError:
                            logger.warning("Could not remove superseded material file %s", stale)
            elif material.task_id == plan["previous_task_id"]:
                # A later parse can take ownership after a failed journal cleanup.
                # Restoring the backup is safe only while the old task still owns the index.
                for label, target in (
                    ("original", original),
                    ("job", self._job_file(material.course_id, material.id)),
                ):
                    backup = staging / f"previous-{label}"
                    if backup.exists() or backup.is_symlink():
                        # A failed atomic write may have left the target intact.
                        if target.is_file() and not target.is_symlink() and not backup.is_symlink():
                            if _files_equal_streaming(target, backup):
                                continue
                        backup.replace(target)
                    elif not plan[f"had_{label}"]:
                        target.unlink(missing_ok=True)
        # A cleanup failure cannot undo the original, index and job decision.
        try:
            journal.unlink(missing_ok=True)
            shutil.rmtree(staging)
        except OSError:
            logger.warning("Could not clean replacement staging %s", staging)

    def replace_original(
        self,
        course_id: str,
        material_id: str,
        *,
        filename: str,
        data: bytes,
        units: list[dict[str, object]] | None = None,
        background: bool = True,
        time_budget: float | None = None,
        expected_version: str | None = None,
    ) -> CourseMaterial:
        """Swap the file behind a material, supplied as bytes (compatibility API)."""
        clean_name, suffix = _validated_upload(filename, len(data), require_filename=False)
        return self._replace_original_prepared(
            course_id,
            material_id,
            clean_name=clean_name,
            suffix=suffix,
            size_bytes=len(data),
            version=_digest(data),
            units=units,
            background=background,
            time_budget=time_budget,
            expected_version=expected_version,
            install_original=lambda target: target.write_bytes(data),
        )

    def replace_original_from_path(
        self,
        course_id: str,
        material_id: str,
        *,
        filename: str,
        source_path: str | Path,
        units: list[dict[str, object]] | None = None,
        background: bool = True,
        time_budget: float | None = None,
        expected_version: str | None = None,
    ) -> CourseMaterial:
        """Swap the file behind a material from an already-spooled source."""
        source = Path(source_path)
        size_bytes = _path_size(source)
        clean_name, suffix = _validated_upload(filename, size_bytes, require_filename=False)
        return self._replace_original_prepared(
            course_id,
            material_id,
            clean_name=clean_name,
            suffix=suffix,
            size_bytes=size_bytes,
            version=_digest_file(source),
            units=units,
            background=background,
            time_budget=time_budget,
            expected_version=expected_version,
            install_original=lambda target: _copy_file_streaming(source, target),
        )

    def _replace_original_prepared(
        self,
        course_id: str,
        material_id: str,
        *,
        clean_name: str,
        suffix: str,
        size_bytes: int,
        version: str,
        units: list[dict[str, object]] | None,
        background: bool,
        time_budget: float | None,
        expected_version: str | None,
        install_original: Callable[[Path], None],
    ) -> CourseMaterial:
        """The staged replacement transaction, independent of the upload encoding."""
        with (
            _staged_original(self.root, install_original) as incoming,
            study_data_lock(self.root.parent),
            self._lock,
        ):
            previous = self.get_material(course_id, material_id)
            self._recover_replacement(previous)
            if expected_version is not None:
                if previous.version != expected_version:
                    raise MaterialConflictError(
                        "The original file has changed. Check the current file before replacing it."
                    )
                if previous.status in _IN_FLIGHT:
                    raise MaterialConflictError(
                        "This file is still being parsed. Wait before replacing it."
                    )
            job = self._new_job(
                previous, self._read_job(course_id, material_id), "Waiting to parse the new file"
            )
            material = replace(
                previous,
                filename=clean_name,
                version=version,
                size_bytes=size_bytes,
                page_count=0,
                page_kind="page",
                chapters=[],
                knowledge_points=[],
                units=[],
                alignment_version="",
                pages_available=0,
                pages_partial=0,
                pages_unavailable=0,
                ocr_pages=0,
                status=MATERIAL_QUEUED,
                reason="",
                task_id=job.task_id,
            )
            directory = self._material_dir(course_id, material_id)
            original_path = directory / f"original{suffix}"
            staging = directory / ".replacement"
            staging.mkdir()
            try:
                plan: dict[str, object] = {
                    "suffix": suffix,
                    "task_id": job.task_id,
                    "previous_task_id": previous.task_id,
                }
                for label, target in (
                    ("original", original_path),
                    ("job", self._job_file(course_id, material_id)),
                ):
                    exists = target.exists() or target.is_symlink()
                    plan[f"had_{label}"] = exists
                    if exists:
                        shutil.copyfile(
                            target, staging / f"previous-{label}", follow_symlinks=False
                        )
                atomic_write_json(staging / "transaction.json", plan)
                self._write_job(job)
                incoming.replace(original_path)
                self._save(material)
            finally:
                self._recover_replacement(self.get_material(course_id, material_id))
        return self._start_parse(material, units, background, time_budget)

    def park_material(
        self, course_id: str, material_id: str, *, reason: str = "interrupted"
    ) -> CourseMaterial | None:
        """End a material's parse job without touching its stored files.

        Deleting the account's learning data needs the parser to stop before the
        directory it writes into disappears. Marking the record and its job
        interrupted means a refresh shows a job that ended, rather than one that
        will never move; retiring the id afterwards keeps a thread that is
        already past its not-found check from writing a page file back.
        """
        with study_data_lock(self.root.parent), self._lock:
            materials = self._load(course_id)
            target = next((item for item in materials if item.id == material_id), None)
            if target is None:
                return None
            target.status = MATERIAL_INTERRUPTED
            target.reason = reason
            target.updated_at = _now()
            self._dump(course_id, materials)
            with _ACTIVE_LOCK:
                _ACTIVE.discard(f"{course_id}:{material_id}")
            job = self._read_job(course_id, material_id)
            if job is not None:
                job.state = MATERIAL_INTERRUPTED
                job.message = "Interrupted: this data was deleted."
                job.updated_at = _now()
                self._write_job(job)
        return target

    def retire_materials(self, keys: Iterable[str]) -> list[str]:
        """Forget these ``course:material`` ids in this process, for good.

        The files are already gone; this keeps the ids gone. Reads report them
        as absent, writes are dropped, and no daemon thread keeps a claim on a
        directory the student deleted. The tombstone on disk carries the same
        decision into the next process.
        """
        retired: list[str] = []
        for raw in keys:
            text = str(raw or "").strip()
            if ":" not in text:
                continue
            course_id, material_id = text.split(":", 1)
            if not course_id or not material_id:
                continue
            with _RETIRED_LOCK:
                _RETIRED.add(_retired_key(self.root, course_id, material_id))
            with _ACTIVE_LOCK:
                _ACTIVE.discard(text)
            retired.append(text)
        if retired:
            from .page_index import index_for_generation

            index_for_generation.cache_clear()
        return sorted(retired)

    def course_directory(self, course_id: str) -> Path:
        """The on-disk directory owned by exactly this course's materials."""
        return self._course_dir(course_id)

    def delete_course_materials(self, course_id: str) -> dict[str, object]:
        """Delete every material file and derived blob owned by one course.

        The scope is deliberately the course directory itself: sibling course
        directories are never enumerated or touched. Rows are retired before
        bytes disappear so an in-flight parser cannot recreate the store, and
        a filesystem failure raises to the caller instead of being hidden.
        """
        directory = self._course_dir(course_id)
        with study_data_lock(self.root.parent), self._lock:
            materials = self._load(course_id) + self.list_removed_materials(course_id)
            keys = [f"{course_id}:{material.id}" for material in materials]
            self.retire_materials(keys)
            if directory.exists() or directory.is_symlink():
                if directory.is_symlink() or not directory.is_dir():
                    raise MaterialConflictError("Invalid course materials directory.")
                shutil.rmtree(directory)
        return {
            "deleted": len(materials),
            "path": str(directory),
        }

    def _removed_record(self, course_id: str, material_id: str) -> CourseMaterial:
        directory = _removed_directory(self.root, course_id, material_id)
        if directory.resolve() != self.root.resolve() / directory.relative_to(
            self.root
        ) or _material_retired(self.root, course_id, material_id, include_removed=False):
            raise MaterialNotFoundError(material_id)
        try:
            record = directory / "recovery.json"
            if record.is_symlink():
                raise MaterialNotFoundError(material_id)
            metadata = json.loads(record.read_text(encoding="utf-8"))
            material = CourseMaterial.from_dict(metadata["materials"][0])
        except (FileNotFoundError, ValueError, KeyError, TypeError, IndexError) as exc:
            raise MaterialNotFoundError(material_id) from exc
        if material is None or material.course_id != course_id or material.id != material_id:
            raise MaterialNotFoundError(material_id)
        return material

    def list_removed_materials(self, course_id: str) -> list[CourseMaterial]:
        directory = self._course_dir(course_id) / ".removed"
        if not directory.is_dir() or directory.is_symlink():
            return []
        materials = []
        for entry in directory.iterdir():
            try:
                materials.append(self._removed_record(course_id, entry.name))
            except MaterialNotFoundError:
                continue
        return sorted(materials, key=lambda row: row.updated_at, reverse=True)

    def delete_material(self, course_id: str, material_id: str) -> None:
        with study_data_lock(self.root.parent), self._lock:
            try:
                target = self.get_material(course_id, material_id)
            except MaterialNotFoundError:
                self._removed_record(course_id, material_id)
                self._dump(course_id, self._load(course_id))
                return
            live = self._material_dir(course_id, material_id)
            removed = _removed_directory(self.root, course_id, material_id)
            for path in (live, removed):
                if path.resolve() != self.root.resolve() / path.relative_to(self.root):
                    raise MaterialConflictError("Invalid material directory.")
            removed.parent.mkdir(exist_ok=True)
            atomic_write_json(live / "recovery.json", {"materials": [target.to_dict()]})
            live.rename(removed)
            # The move hides the row before the active index is rewritten.
            self._dump(course_id, self._load(course_id))

    def restore_material(self, course_id: str, material_id: str) -> CourseMaterial:
        with study_data_lock(self.root.parent), _PARSE_COND, self._lock:
            try:
                active = self.get_material(course_id, material_id)
            except MaterialNotFoundError:
                material = self._removed_record(course_id, material_id)
            else:
                live = self._material_dir(course_id, material_id)
                if live.resolve() == self.root.resolve() / live.relative_to(self.root):
                    (live / "recovery.json").unlink(missing_ok=True)
                return active
            key = f"{course_id}:{material_id}"
            if key in _PARSE_RUNNING:
                raise MaterialConflictError(
                    "The previous read is stopping. Try restoring again.",
                    code="restore_read_stopping",
                )
            if self._find_by_version(course_id, material.version) is not None:
                raise MaterialConflictError(
                    "Another material in this course already has this original.",
                    code="restore_duplicate_original",
                )
            live = self._material_dir(course_id, material_id)
            removed = _removed_directory(self.root, course_id, material_id)
            if live.exists() or live.is_symlink():
                raise MaterialConflictError("The material directory is already in use.")
            if material.status in _IN_FLIGHT:
                material.status = MATERIAL_INTERRUPTED
                material.reason = "interrupted"
                material.task_id = uuid.uuid4().hex
            # The row stays hidden until its original, pages and job move together.
            self._dump(course_id, [*self._load(course_id), material])
            removed.rename(live)
            (live / "recovery.json").unlink(missing_ok=True)
            return material

    def capability_report(self) -> dict[str, object]:
        """What this machine can actually do with a courseware file today."""
        return {
            "formats": sorted(SUPPORTED_SUFFIXES),
            "max_pages": MAX_PAGES,
            "max_bytes": MAX_MATERIAL_BYTES,
            "ocr": ocr_available(),
            "page_kinds": {
                "pdf": "page",
                "txt": "page",
                "md": "page",
                "pptx": "slide",
                "docx": "block",
            },
        }


def _recompute_unit_status(
    view: dict[str, object], points: list[KnowledgePoint]
) -> dict[str, object]:
    """Same rule ``align_syllabus`` uses: a unit is confirmed only when its
    top-scoring candidate row is a confirmed point — a lower-ranked row keeps
    the unit a suggestion instead of letting it borrow a weight the student
    did not endorse.
    """
    status_by_id = {point.id: point.status for point in points}
    candidates = view.get("candidates")
    rows = [
        row
        for row in (candidates if isinstance(candidates, list) else [])
        if isinstance(row, dict) and str(row.get("point_id") or "")
    ]
    rows = sorted(rows, key=lambda row: _as_score(row.get("score")), reverse=True)
    updated = dict(view)
    updated["candidates"] = [
        {**row, "status": status_by_id.get(str(row.get("point_id") or ""), row.get("status"))}
        for row in rows
    ]
    confirmed = bool(rows) and status_by_id.get(str(rows[0].get("point_id") or "")) == "confirmed"
    if confirmed:
        updated["status"] = "confirmed"
    elif rows:
        updated["status"] = "candidate"
    else:
        updated["status"] = "unmatched"
    return updated


def _as_score(value: object) -> float:
    try:
        return float(value or 0.0)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


#: One service per workspace root. A single process serves several accounts, so
#: caching by "the first caller's root" would let a later account read and write
#: the earlier one's courseware. The root is resolved per call, and the cached
#: service is keyed by it.
_SERVICES: dict[str, CourseMaterialService] = {}
_SERVICE_LOCK = threading.Lock()


def get_course_material_service() -> CourseMaterialService:
    root = get_path_service().get_workspace_dir() / "course-materials"
    key = str(root)
    with _SERVICE_LOCK:
        service = _SERVICES.get(key)
        if service is not None:
            return service
    # Recovery writes the index. A deletion may already own the workspace
    # lock when requesting this service, so never wait for it under the cache lock.
    with study_data_lock(root.parent), _SERVICE_LOCK:
        service = _SERVICES.get(key)
        if service is None:
            service = CourseMaterialService(root=root)
            _SERVICES[key] = service
        return service


def reset_course_material_service() -> None:
    """Drop every cached service (tests and workspace switches use this)."""
    with _SERVICE_LOCK:
        _SERVICES.clear()


def list_materials_readonly(course_id: str) -> list[CourseMaterial]:
    """Status-only listing for read views that must not trigger job recovery.

    Uses the same ``_load`` rules as :meth:`CourseMaterialService.list_materials`
    but constructs an uncached service that skips ``_reconcile``, so a cold
    view cannot downgrade jobs a live importer or a pending resume still owns.
    It also never enters the shared ``_SERVICES`` cache, which would otherwise
    let this instance shadow the reconciled service writers rely on.
    """
    return CourseMaterialService(reconcile=False).list_materials(course_id)


__all__ = [
    "CourseMaterialError",
    "CourseMaterialService",
    "MAX_MATERIAL_BYTES",
    "MaterialConflictError",
    "MaterialNotFoundError",
    "MaterialRejectedError",
    "SyllabusUnitView",
    "get_course_material_service",
    "list_materials_readonly",
    "reset_course_material_service",
    "classify_pages",
    "replace",
]
