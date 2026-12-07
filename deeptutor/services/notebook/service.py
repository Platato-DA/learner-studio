# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""
Shared notebook manager.

This module keeps the notebook storage format unchanged so Web and CLI
can operate on the same files under ``data/user``.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from enum import Enum
from functools import wraps
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import stat
import threading
import time
import uuid

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from deeptutor.services.file_io import atomic_write_json
from deeptutor.services.llm import clean_thinking_tags
from deeptutor.services.manual_study.models import StudyLinks
from deeptutor.services.path_service import get_path_service
from deeptutor.services.study_backup.locking import study_data_lock

logger = logging.getLogger(__name__)


class RecordType(str, Enum):
    """Notebook record type."""

    SOLVE = "solve"
    QUESTION = "question"
    RESEARCH = "research"
    CHAT = "chat"
    CO_WRITER = "co_writer"
    TUTORBOT = "tutorbot"
    READING = "reading"
    VIDEO_LEARNING = "video_learning"
    MANUAL = "manual"


class NotebookRecord(BaseModel):
    """Single record stored in a notebook."""

    id: str
    type: RecordType
    title: str
    summary: str = ""
    user_query: str
    output: str
    metadata: dict = {}
    created_at: float
    kb_name: str | None = None
    revision: int = 1


class NotebookWriteConflict(ValueError):
    """An idempotency key or optimistic revision belongs to different content."""


class NotebookTargetNotFound(LookupError):
    pass


class ManualRecordMetadata(StudyLinks):
    model_config = ConfigDict(extra="ignore")
    topic: str = Field(default="", max_length=200)
    contains_ai_content: StrictBool = False
    related_exercises: list[uuid.UUID] = Field(default_factory=list, max_length=30)
    #: Re-open identifiers of the study-library citations a saved answer
    #: carried — ``source_key``/``point_id``/``material_id``/``version``/
    #: ``record_id``/``file``/``digest``/``locator`` plus the status the
    #: server re-verified at save time. They let a reader re-check each
    #: citation against the live source instead of trusting the snapshot.
    library_citations: list[dict] = Field(default_factory=list, max_length=30)
    #: The pin a study-library answer save was written under —
    #: ``library_id``/``session_id``/``message_id``/``turn_id``/
    #: ``binding``/``notebook_id``. A retry of the same request id reads
    #: the stored record back when the pin matches, so a later turn or a
    #: drifted citation can never rebind the retry to different content.
    library_save: dict = Field(default_factory=dict)

    @field_validator("topic")
    @classmethod
    def plain_topic(cls, value):
        if "\x00" in value:
            raise ValueError("Topic cannot contain NUL characters.")
        return value


class ManualRecordFields(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str = Field(min_length=1, max_length=200)
    output: str = Field(min_length=1, max_length=80000)
    user_query: str = Field(default="", max_length=12000)
    summary: str = Field(default="", max_length=2000)
    metadata: ManualRecordMetadata = Field(default_factory=ManualRecordMetadata)

    @field_validator("title", "output")
    @classmethod
    def required_text(cls, value):
        if not value.strip():
            raise ValueError("Manual notes require a title and content.")
        return value

    @field_validator("title", "output", "user_query", "summary")
    @classmethod
    def no_nul(cls, value):
        if "\x00" in value:
            raise ValueError("Manual notes cannot contain NUL characters.")
        return value


def manual_record_fields(**values) -> dict:
    payload = ManualRecordFields.model_validate(values).model_dump(mode="json", exclude_none=True)
    payload["summary"] = (
        payload["summary"] if payload["summary"].strip() else payload["title"][:200]
    )
    payload["metadata"]["authorship"] = (
        "mixed" if payload["metadata"]["contains_ai_content"] else "human"
    )
    # Do not change legacy manual-note creation hashes with new empty keys.
    for key in (*StudyLinks.model_fields, "related_exercises", "library_citations", "library_save"):
        if not payload["metadata"].get(key):
            payload["metadata"].pop(key, None)
    return payload


class Notebook(BaseModel):
    """Notebook model."""

    id: str
    name: str
    description: str = ""
    created_at: float
    updated_at: float
    records: list[NotebookRecord] = []
    color: str = "#3B82F6"
    icon: str = "book"


_UNSET = object()
_MANUAL_SCOPE_LOCKS: dict[str, threading.RLock] = {}
_MANUAL_SCOPE_LOCKS_GUARD = threading.Lock()


def _study_locked(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with study_data_lock(self.base_dir.parent):
            return method(self, *args, **kwargs)

    return wrapped


class NotebookCorruptedError(RuntimeError):
    """A notebook file exists on disk but its JSON could not be parsed.

    Raised instead of silently reporting "no such notebook" so a damaged
    file surfaces as a real error the caller can show, rather than as a
    notebook that appears to have vanished while its data is still there.
    """

    def __init__(self, notebook_id: str, path: Path, cause: Exception) -> None:
        super().__init__(f"Notebook {notebook_id!r} is unreadable ({path}): {cause}")
        self.notebook_id = notebook_id
        self.path = path
        self.cause = cause


def _clean_record_summary(summary: str) -> str:
    """Remove private model scratchpads before notebook summaries are persisted."""
    return clean_thinking_tags(str(summary or "")).strip()


class NotebookManager:
    """Manage notebook files stored under ``data/user/workspace/notebook``."""

    def __init__(self, base_dir: str | None = None):
        if base_dir is None:
            path_service = get_path_service()
            base_dir_path = path_service.get_notebook_dir()
        else:
            base_dir_path = Path(base_dir)

        self.base_dir = base_dir_path
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.index_file = self.base_dir / "notebooks_index.json"
        # One re-entrant lock per notebook, plus one for the shared index.
        # Every read-modify-write cycle below runs under the matching lock so
        # two concurrent saves cannot both load the same revision and clobber
        # one another. Writes themselves go through ``atomic_write_json``, so
        # a reader never observes a half-written file even across processes;
        # the locks close the remaining same-process lost-update window.
        # Lock order is always notebook-then-index, never the reverse.
        self._locks_guard = threading.Lock()
        self._notebook_locks: dict[str, threading.RLock] = {}
        self._index_lock = threading.RLock()
        with study_data_lock(self.base_dir.parent):
            self._ensure_index()

    @contextmanager
    def _locked(self, notebook_id: str) -> Iterator[None]:
        """Hold the per-notebook lock for one read-modify-write cycle."""
        with self._locks_guard:
            lock = self._notebook_locks.get(notebook_id)
            if lock is None:
                lock = threading.RLock()
                self._notebook_locks[notebook_id] = lock
        with lock:
            yield

    def _ensure_index(self) -> None:
        if not self.index_file.exists():
            atomic_write_json(self.index_file, {"notebooks": []})

    def _load_index(self) -> dict:
        try:
            with open(self.index_file, encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return {"notebooks": []}
        except Exception as exc:
            # The index is a derived cache: every entry can be rebuilt from the
            # notebook files themselves, so recovering here loses nothing.
            logger.warning("notebook index unreadable (%s); rebuilding", exc)
            return {"notebooks": self._rebuild_index_entries()}

    def _rebuild_index_entries(self) -> list[dict]:
        """Reconstruct index rows by scanning the notebook files on disk."""
        entries: list[dict] = []
        for path in sorted(self.base_dir.glob("*.json")):
            if path == self.index_file:
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    notebook = json.load(f)
            except Exception as exc:
                # The file is left untouched on disk, so the damage stays
                # visible and repairable: list_notebooks() re-adopts it as an
                # ``unreadable`` entry instead of the notebook quietly vanishing.
                logger.warning(
                    "notebook file %s is unreadable (%s); excluded from the rebuilt index",
                    path,
                    exc,
                )
                continue
            entries.append(self._index_row(notebook))
        return entries

    @staticmethod
    def _index_row(notebook: dict) -> dict:
        """Project a full notebook down to the fields the index carries."""
        return {
            "id": notebook["id"],
            "name": notebook.get("name", ""),
            "description": notebook.get("description", ""),
            "created_at": notebook.get("created_at", 0.0),
            "updated_at": notebook.get("updated_at", 0.0),
            "record_count": len(notebook.get("records", [])),
            "color": notebook.get("color", "#3B82F6"),
            "icon": notebook.get("icon", "book"),
            # A library's dedicated saved-answers notebook is found by this
            # stamp on the listing itself — older notebooks read "" here.
            "library_id": notebook.get("library_id", ""),
            "_manual_summaries": NotebookManager._manual_summaries(notebook),
            "_manual_summary_version": 1,
        }

    @staticmethod
    def _manual_summaries(notebook: dict) -> list[dict]:
        if not isinstance(notebook.get("records"), list):
            raise ValueError("Invalid notebook records.")
        result = []
        for record in notebook["records"]:
            if not isinstance(record, dict):
                raise ValueError("Invalid notebook record.")
            if record.get("type") != "manual":
                continue
            created = record.get("created_at", 0)
            if type(created) not in {float, int} or not math.isfinite(created):
                raise ValueError("Invalid manual note timestamp.")
            metadata = record.get("metadata") or {}
            if not isinstance(metadata, dict) or not record.get("id"):
                raise ValueError("Invalid manual note metadata.")
            result.append(
                {
                    key: value
                    for key, value in record.items()
                    if not key.startswith("_") and key not in {"output", "user_query"}
                }
            )
        return result

    @staticmethod
    def _summary_stamp(path: Path) -> list[int]:
        info = path.stat(follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Notebook is not a regular file.")
        return [info.st_ino, info.st_size, info.st_mtime_ns]

    @_study_locked
    def manual_record_summaries(self) -> tuple[list[dict], list[dict]]:
        """Use the native derived index; only parse changed or legacy books.

        Cached summaries never contain note bodies or creation receipts. A
        changed/deleted/damaged source file cannot silently reuse old counts.
        """
        try:
            index = self._load_index()
            rows = {
                str(row["id"]): row
                for row in index.get("notebooks", [])
                if isinstance(row, dict) and row.get("id")
            }
        except (ValueError, KeyError, AttributeError, TypeError):
            rows = {}
        result, errors = [], []
        changed = False
        live = set()
        for path in sorted(self.base_dir.glob("*.json")):
            if path == self.index_file:
                continue
            notebook_id = path.stem
            live.add(notebook_id)
            try:
                stamp = self._summary_stamp(path)
                row = rows.get(notebook_id, {})
                cached = row.get("_manual_summaries")
                valid_cache = isinstance(cached, list) and all(
                    isinstance(record, dict) and record.get("type") == "manual" for record in cached
                )
                if valid_cache:
                    try:
                        cached = self._manual_summaries({"records": cached})
                    except (ValueError, TypeError):
                        valid_cache = False
                if (
                    row.get("_summary_file_stamp") != stamp
                    or row.get("_manual_summary_version") != 1
                    or not valid_cache
                ):
                    notebook = self._load_notebook(notebook_id)
                    if not isinstance(notebook, dict) or notebook.get("id") != notebook_id:
                        raise ValueError("Invalid notebook identity.")
                    row = {
                        **self._index_row(notebook),
                        "_summary_file_stamp": self._summary_stamp(path),
                    }
                    rows[notebook_id] = row
                    changed = True
                    cached = row["_manual_summaries"]
                for record in cached:
                    result.append(
                        {
                            **record,
                            "notebook_id": notebook_id,
                            "notebook_name": row.get("name", notebook_id),
                        }
                    )
            except (OSError, ValueError, RuntimeError, TypeError, AttributeError):
                errors.append(
                    {
                        "kind": "notebook",
                        "id": notebook_id,
                        "code": "unreadable",
                        "message": "This notebook could not be read. Other saved data remains available.",
                    }
                )
        if set(rows) - live:
            rows = {key: value for key, value in rows.items() if key in live}
            changed = True
        if changed:
            self._save_index({"notebooks": list(rows.values())})
        return result, errors

    def _save_index(self, index: dict) -> None:
        atomic_write_json(self.index_file, index)

    def _get_notebook_file(self, notebook_id: str) -> Path:
        base = self.base_dir.resolve()
        target = (base / f"{notebook_id}.json").resolve()
        if not target.is_relative_to(base):
            raise ValueError(f"notebook id escapes base directory: {notebook_id!r}")
        return target

    def _load_notebook(self, notebook_id: str) -> dict | None:
        """Return the notebook, or ``None`` when no such file exists.

        A file that exists but cannot be parsed raises
        :class:`NotebookCorruptedError` rather than returning ``None`` —
        conflating the two is what made damaged notebooks look deleted.
        """
        filepath = self._get_notebook_file(notebook_id)
        if not filepath.exists():
            return None
        try:
            with open(filepath, encoding="utf-8") as f:
                notebook = json.load(f)
        except FileNotFoundError:
            return None
        except Exception as exc:
            logger.error("notebook %s failed to load from %s: %s", notebook_id, filepath, exc)
            raise NotebookCorruptedError(notebook_id, filepath, exc) from exc
        if self._sanitize_loaded_notebook(notebook):
            try:
                self._save_notebook(notebook_id, notebook)
            except Exception:
                logger.warning("could not persist sanitized notebook %s", notebook_id)
        return notebook

    def _sanitize_loaded_notebook(self, notebook: dict) -> bool:
        changed = False
        records = notebook.get("records", [])
        if not isinstance(records, list):
            return False
        for record in records:
            if not isinstance(record, dict):
                continue
            if record.get("type") == "manual":
                continue  # Human text is not model scratchpad output.
            raw_summary = record.get("summary", "")
            cleaned = _clean_record_summary(raw_summary)
            if cleaned != raw_summary:
                record["summary"] = cleaned
                changed = True
        return changed

    def _save_notebook(self, notebook_id: str, notebook: dict) -> None:
        atomic_write_json(self._get_notebook_file(notebook_id), notebook)

    def _touch_index_entry(self, notebook_id: str, notebook: dict) -> None:
        """Refresh this notebook's index row, re-adding it if it went missing."""
        with self._index_lock:
            index = self._load_index()
            rows = index.setdefault("notebooks", [])
            row = self._index_row(notebook)
            row["_summary_file_stamp"] = self._summary_stamp(self._get_notebook_file(notebook_id))
            for position, nb_info in enumerate(rows):
                if nb_info.get("id") == notebook_id:
                    # Keep created_at from the index when the file lacks it.
                    row["created_at"] = notebook.get("created_at", nb_info.get("created_at", 0.0))
                    rows[position] = row
                    break
            else:
                rows.append(row)
            self._save_index(index)

    # === Notebook Operations ===

    @_study_locked
    def create_notebook(
        self,
        name: str,
        description: str = "",
        color: str = "#3B82F6",
        icon: str = "book",
        library_id: str = "",
    ) -> dict:
        notebook_id = str(uuid.uuid4())[:8]
        now = time.time()

        notebook = {
            "id": notebook_id,
            "name": name,
            "description": description,
            "created_at": now,
            "updated_at": now,
            "records": [],
            "color": color,
            "icon": icon,
        }
        # A library's dedicated saved-answers notebook is stamped with the
        # library id it serves — the binding is found by this stable field,
        # never by matching names. Older notebooks carry no key at all.
        if library_id:
            notebook["library_id"] = library_id

        with self._locked(notebook_id):
            self._save_notebook(notebook_id, notebook)
            self._touch_index_entry(notebook_id, notebook)
        return notebook

    @_study_locked
    def get_or_create_notebook(
        self, name: str, description: str = "", color: str = "#3B82F6", icon: str = "book"
    ) -> dict:
        """Return an existing notebook with this exact name, or create one."""
        with self._index_lock:
            for row in self._load_index().get("notebooks", []):
                if row.get("name") != name:
                    continue
                notebook_id = str(row.get("id") or "")
                notebook = self._load_notebook(notebook_id) if notebook_id else None
                if notebook:
                    return notebook
            return self.create_notebook(name=name, description=description, color=color, icon=icon)

    @_study_locked
    def list_notebooks(self) -> list[dict]:
        """List every notebook on disk, newest first.

        Rows come from the index rather than from parsing each notebook in
        full, and the index is reconciled against the directory first, so a
        notebook whose index row was lost still shows up. A notebook whose
        file is damaged is reported with ``unreadable`` set instead of being
        dropped — silently omitting it is what made data look deleted.
        """
        damaged: list[dict] = []
        with self._index_lock:
            index = self._load_index()
            rows = {str(row.get("id")): row for row in index.get("notebooks", []) if row.get("id")}

            on_disk = {
                path.stem for path in self.base_dir.glob("*.json") if path != self.index_file
            }
            # Drop rows whose file is gone; adopt files the index never learned
            # about. Only the unknown files are parsed — indexed ones are taken
            # at their word, which keeps listing O(index) rather than O(content).
            changed = False
            for notebook_id in list(rows):
                if notebook_id not in on_disk:
                    rows.pop(notebook_id)
                    changed = True
            for notebook_id in sorted(on_disk - rows.keys()):
                try:
                    notebook = self._load_notebook(notebook_id)
                except NotebookCorruptedError:
                    # Surface it as a placeholder instead of dropping it: the
                    # file is still on disk and the user needs to know that.
                    damaged.append({"id": notebook_id, "unreadable": True})
                    continue
                if notebook:
                    rows[notebook_id] = self._index_row(notebook)
                    changed = True
            if changed:
                self._save_index({"notebooks": list(rows.values())})

        notebooks: list[dict] = [
            {
                "id": notebook_id,
                "name": row.get("name", ""),
                "description": row.get("description", ""),
                "created_at": row.get("created_at", 0.0),
                "updated_at": row.get("updated_at", 0.0),
                "record_count": row.get("record_count", 0),
                "color": row.get("color", "#3B82F6"),
                "icon": row.get("icon", "book"),
                "library_id": row.get("library_id", ""),
            }
            for notebook_id, row in rows.items()
        ]
        notebooks.sort(key=lambda x: x["updated_at"], reverse=True)

        # Damaged notebooks have no trustworthy metadata to sort by, so they
        # ride at the end with just enough for the UI to flag them.
        for entry in damaged:
            notebooks.append(
                {
                    "id": entry["id"],
                    "name": entry["id"],
                    "description": "",
                    "created_at": 0.0,
                    "updated_at": 0.0,
                    "record_count": 0,
                    "color": "#3B82F6",
                    "icon": "book",
                    "unreadable": True,
                }
            )
        return notebooks

    @_study_locked
    def get_notebook(self, notebook_id: str) -> dict | None:
        return self._load_notebook(notebook_id)

    @_study_locked
    def update_notebook(
        self,
        notebook_id: str,
        name: str | None = None,
        description: str | None = None,
        color: str | None = None,
        icon: str | None = None,
    ) -> dict | None:
        with self._locked(notebook_id):
            notebook = self._load_notebook(notebook_id)
            if not notebook:
                return None

            if name is not None:
                notebook["name"] = name
            if description is not None:
                notebook["description"] = description
            if color is not None:
                notebook["color"] = color
            if icon is not None:
                notebook["icon"] = icon

            notebook["updated_at"] = time.time()
            self._save_notebook(notebook_id, notebook)
            self._touch_index_entry(notebook_id, notebook)
            return notebook

    @_study_locked
    def delete_notebook(self, notebook_id: str) -> bool:
        with self._locked(notebook_id):
            filepath = self._get_notebook_file(notebook_id)
            if not filepath.exists():
                return False

            filepath.unlink()
            with self._index_lock:
                index = self._load_index()
                index["notebooks"] = [
                    nb for nb in index.get("notebooks", []) if nb.get("id") != notebook_id
                ]
                self._save_index(index)
            return True

    # === Record Operations ===

    @_study_locked
    def add_record(
        self,
        notebook_ids: list[str],
        record_type: RecordType | str,
        title: str,
        user_query: str,
        output: str,
        summary: str = "",
        metadata: dict | None = None,
        kb_name: str | None = None,
        client_request_id: str | None = None,
    ) -> dict:
        if record_type == RecordType.MANUAL:
            return self._add_manual_record(
                notebook_ids,
                client_request_id,
                title=title,
                user_query=user_query,
                output=output,
                summary=summary,
                metadata=metadata or {},
                kb_name=kb_name,
            )
        record_id = (
            str(
                uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    "deeptutor/notebook-save/" + str(uuid.UUID(client_request_id)),
                )
            )
            if client_request_id
            else str(uuid.uuid4())[:8]
        )
        now = time.time()
        # Accept both enum instances and plain string values from callers.
        resolved_type = (
            record_type if isinstance(record_type, RecordType) else RecordType(str(record_type))
        )

        record = {
            "id": record_id,
            "type": resolved_type,
            "title": title,
            "summary": _clean_record_summary(summary),
            "user_query": user_query,
            "output": output,
            "metadata": metadata or {},
            "created_at": now,
            "kb_name": kb_name,
            "revision": 1,
        }

        if client_request_id:
            targets = sorted(set(notebook_ids))
            digest = hashlib.sha256(
                json.dumps(
                    [targets, resolved_type, title, user_query, output, metadata or {}, kb_name],
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode()
            ).hexdigest()
            record["_add_record_sha256"] = digest
            return self._save_record_retryably(targets, record)

        added_to: list[str] = []
        for notebook_id in notebook_ids:
            # One lock per notebook rather than one around the whole loop:
            # the notebooks are independent files and nothing here reads two
            # of them at once, so a single wide lock would only add contention.
            with self._locked(notebook_id):
                try:
                    notebook = self._load_notebook(notebook_id)
                except NotebookCorruptedError:
                    logger.warning("skipping unreadable notebook %s while saving", notebook_id)
                    continue
                if not notebook:
                    continue
                # Each notebook stores its own copy. They share a record id so
                # the save is traceable, but editing one does not touch the
                # others — use ``copy_record`` for an explicit independent copy.
                notebook.setdefault("records", []).append(dict(record))
                notebook["updated_at"] = now
                self._save_notebook(notebook_id, notebook)
                self._touch_index_entry(notebook_id, notebook)
                added_to.append(notebook_id)

        return {"record": record, "added_to_notebooks": added_to}

    def _save_record_retryably(self, targets: list[str], record: dict) -> dict:
        """A repeated save repairs missing copies and returns the first saved record."""
        added_to = []
        with ExitStack() as locks:
            for notebook_id in targets:
                locks.enter_context(self._locked(notebook_id))
            loaded = []
            saved = None
            for notebook_id in targets:
                try:
                    notebook = self._load_notebook(notebook_id)
                except NotebookCorruptedError:
                    logger.warning("skipping unreadable notebook %s while saving", notebook_id)
                    continue
                if not notebook:
                    continue
                prior = next(
                    (row for row in notebook.get("records", []) if row.get("id") == record["id"]),
                    None,
                )
                if prior is not None:
                    if prior.get("_add_record_sha256") != record["_add_record_sha256"]:
                        raise NotebookWriteConflict(
                            "This save request already belongs to different content or notebooks."
                        )
                    if saved is None:
                        saved = prior
                loaded.append((notebook_id, notebook, prior))
            if saved is not None:
                record = saved
            for notebook_id, notebook, prior in loaded:
                if prior is None:
                    notebook.setdefault("records", []).append(dict(record))
                    notebook["updated_at"] = time.time()
                    self._save_notebook(notebook_id, notebook)
                self._touch_index_entry(notebook_id, notebook)
                added_to.append(notebook_id)
        return {"record": record, "added_to_notebooks": added_to}

    def _add_manual_record(self, notebook_ids, client_request_id, **values):
        # Request IDs belong to the whole notebook workspace, including when
        # two simultaneous requests select disjoint notebook sets.
        with _MANUAL_SCOPE_LOCKS_GUARD:
            scope_lock = _MANUAL_SCOPE_LOCKS.setdefault(
                str(self.base_dir.resolve()), threading.RLock()
            )
        with scope_lock, (self.base_dir / ".manual-record-requests.lock").open("a+b") as lock_file:
            if os.name == "nt":
                import msvcrt

                if lock_file.seek(0, os.SEEK_END) == 0:
                    lock_file.write(b"0")
                    lock_file.flush()
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                return self._add_manual_record_locked(notebook_ids, client_request_id, **values)
            finally:
                if os.name == "nt":
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def _add_manual_record_locked(self, notebook_ids, client_request_id, **values):
        if not isinstance(notebook_ids, list) or not 1 <= len(notebook_ids) <= 20:
            raise ValueError("Choose between one and twenty target notebooks.")
        if any(
            not isinstance(value, str) or not value.strip() or len(value) > 128 or "\x00" in value
            for value in notebook_ids
        ):
            raise ValueError("Choose valid target notebooks.")
        targets = sorted(set(notebook_ids))
        request_id = str(uuid.UUID(str(client_request_id)))
        if values.get("kb_name") is not None and (
            not isinstance(values["kb_name"], str)
            or len(values["kb_name"]) > 300
            or "\x00" in values["kb_name"]
        ):
            raise ValueError("Invalid knowledge-base label.")
        payload = manual_record_fields(**values)
        payload["kb_name"] = values.get("kb_name")
        digest = hashlib.sha256(
            json.dumps(
                {"notebook_ids": targets, **payload},
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        record_id = str(uuid.uuid5(uuid.NAMESPACE_URL, "deeptutor/manual-note/" + request_id))
        intent_path = self.base_dir / ".manual-record-requests" / (request_id + ".json")
        intent = None
        if intent_path.exists():
            try:
                intent = json.loads(intent_path.read_text(encoding="utf-8"))
                if (
                    intent.get("schema") != 1
                    or intent.get("request_id") != request_id
                    or intent.get("record_id") != record_id
                    or intent.get("digest") != digest
                    or intent.get("targets") != targets
                    or type(intent.get("completed")) is not bool
                    or type(intent.get("created_at")) not in {int, float}
                    or not math.isfinite(intent["created_at"])
                ):
                    raise ValueError("Request intent differs or is unreadable.")
            except (OSError, ValueError, TypeError, AttributeError) as exc:
                raise NotebookWriteConflict(
                    "This workspace request ID is bound to different content or targets."
                ) from exc
        else:
            # Adopt existing manual receipts written before the scope intent
            # was introduced. A disjoint target must not evade those receipts.
            for path in self.base_dir.glob("*.json"):
                if path == self.index_file:
                    continue
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    for prior in data.get("records", []):
                        if prior.get("id") != record_id:
                            continue
                        if prior.get("_manual_create_sha256") != digest:
                            raise NotebookWriteConflict(
                                "This workspace request ID already belongs to other targets or content."
                            )
                except (OSError, ValueError, TypeError, AttributeError) as exc:
                    if isinstance(exc, NotebookWriteConflict):
                        raise
                    raise NotebookCorruptedError(path.stem, path, exc) from exc
        now = time.time()
        record = {
            "id": record_id,
            "type": "manual",
            **payload,
            "created_at": intent["created_at"] if intent else now,
            "revision": 1,
            "client_request_id": request_id,
            "_manual_create_sha256": digest,
            "origin": "manual",
        }
        added_to, copies = [], []
        with ExitStack() as locks:
            for notebook_id in targets:
                locks.enter_context(self._locked(notebook_id))
            loaded = []
            # Validate every target and receipt before mutating any notebook.
            for notebook_id in targets:
                try:
                    notebook = self._load_notebook(notebook_id)
                    if notebook is not None and (
                        not isinstance(notebook, dict)
                        or notebook.get("id") != notebook_id
                        or not isinstance(notebook.get("records"), list)
                        or any(not isinstance(row, dict) for row in notebook["records"])
                    ):
                        raise ValueError("Invalid notebook structure.")
                except (ValueError, AttributeError, TypeError) as exc:
                    raise NotebookCorruptedError(
                        notebook_id, self._get_notebook_file(notebook_id), exc
                    ) from exc
                if notebook is None:
                    raise NotebookTargetNotFound("Target notebook not found.")
                prior = next(
                    (row for row in notebook["records"] if row.get("id") == record_id), None
                )
                if prior is not None and prior.get("_manual_create_sha256") != digest:
                    raise NotebookWriteConflict(
                        "This manual note request ID belongs to different content."
                    )
                if prior is not None and not isinstance(prior.get("_manual_create_receipt"), dict):
                    raise NotebookWriteConflict(
                        "The original manual creation receipt is unavailable."
                    )
                loaded.append((notebook_id, notebook, prior))
            existing_receipts = [prior["_manual_create_receipt"] for _, _, prior in loaded if prior]
            if intent and intent["completed"] and len(existing_receipts) != len(targets):
                raise NotebookWriteConflict(
                    "A previously saved note was removed; do not recreate it on retry."
                )
            if existing_receipts:
                record = deepcopy(existing_receipts[0])
                if any(receipt != record for receipt in existing_receipts[1:]):
                    raise NotebookWriteConflict("Manual note creation receipts disagree.")
                if intent and record["created_at"] != intent["created_at"]:
                    raise NotebookWriteConflict(
                        "Manual note creation time disagrees with its request receipt."
                    )
            if not existing_receipts and intent is None:
                from deeptutor.services.manual_study.relations import validate_links

                try:
                    validate_links(payload["metadata"], manager=self)
                except LookupError as exc:
                    raise NotebookTargetNotFound(str(exc)) from exc
            if intent is None:
                intent = {
                    "schema": 1,
                    "request_id": request_id,
                    "record_id": record_id,
                    "digest": digest,
                    "targets": targets,
                    "created_at": record["created_at"],
                    "completed": False,
                }
                intent_path.parent.mkdir(parents=True, exist_ok=True)
                atomic_write_json(intent_path, intent)
            for notebook_id, notebook, prior in loaded:
                if prior is None:
                    notebook["records"].append(
                        {
                            **deepcopy(record),
                            "_manual_create_receipt": deepcopy(record),
                        }
                    )
                    notebook["updated_at"] = now
                    self._save_notebook(notebook_id, notebook)
                # A retry also repairs an index write interrupted after save.
                self._touch_index_entry(notebook_id, notebook)
                added_to.append(notebook_id)
                copies.append(deepcopy(record))
            if not intent["completed"]:
                atomic_write_json(intent_path, {**intent, "completed": True})
        return {
            "record": copies[0],
            "added_to_notebooks": added_to,
            "replayed": all(prior is not None for _, _, prior in loaded),
        }

    @_study_locked
    def get_records(self, notebook_id: str, record_ids: list[str] | None = None) -> list[dict]:
        notebook = self._load_notebook(notebook_id)
        if not notebook:
            return []

        records = list(notebook.get("records", []))
        if not record_ids:
            return records

        wanted = set(record_ids)
        return [record for record in records if str(record.get("id", "")) in wanted]

    @_study_locked
    def get_record(self, notebook_id: str, record_id: str) -> dict | None:
        records = self.get_records(notebook_id, [record_id])
        return records[0] if records else None

    @_study_locked
    def update_record(
        self,
        notebook_id: str,
        record_id: str,
        *,
        title: str | None = None,
        summary: str | None = None,
        user_query: str | None = None,
        output: str | None = None,
        metadata: dict | None = None,
        kb_name: str | None | object = _UNSET,
        expected_revision: int | None = None,
    ) -> dict | None:
        """Edit one record in place. Only this notebook's copy is affected.

        Every parameter defaults to "leave alone". ``kb_name`` additionally
        distinguishes *omitted* from an explicit ``None``, so a caller that
        only renames a record cannot accidentally drop its knowledge-base
        link — pass ``kb_name=None`` when clearing it is what you mean.
        """
        with self._locked(notebook_id):
            notebook = self._load_notebook(notebook_id)
            if not notebook:
                return None

            updated_record: dict | None = None
            for record in notebook.get("records", []):
                if str(record.get("id", "")) != str(record_id):
                    continue
                current_revision = record.get("revision", 1)
                if record.get("type") == "manual" and expected_revision is None:
                    raise NotebookWriteConflict("expected_revision is required for a manual note.")
                if expected_revision is not None and (
                    type(expected_revision) is not int or expected_revision != current_revision
                ):
                    raise NotebookWriteConflict("The note changed. Reload it before saving.")
                if record.get("type") == "manual":
                    values = {
                        "title": record["title"] if title is None else title,
                        "summary": record.get("summary", "") if summary is None else summary,
                        "user_query": record.get("user_query", "")
                        if user_query is None
                        else user_query,
                        "output": record["output"] if output is None else output,
                        "metadata": {**(record.get("metadata") or {}), **(metadata or {})},
                    }
                    normalized = manual_record_fields(**values)
                    if metadata:
                        from deeptutor.services.manual_study.relations import validate_links

                        try:
                            # Existing stale links remain meaningful history.
                            # Validate only explicit additions/replacements.
                            previous_meta = record.get("metadata") or {}
                            changed_links = {
                                key: normalized["metadata"].get(key, [])
                                for key in (*StudyLinks.model_fields, "related_exercises")
                                if key in metadata
                                and normalized["metadata"].get(key, [])
                                != previous_meta.get(key, [])
                            }
                            validate_links(changed_links, manager=self)
                        except LookupError as exc:
                            raise NotebookTargetNotFound(str(exc)) from exc
                    if (
                        kb_name is not _UNSET
                        and kb_name is not None
                        and (
                            not isinstance(kb_name, str) or len(kb_name) > 300 or "\x00" in kb_name
                        )
                    ):
                        raise ValueError("Invalid knowledge-base label.")
                    record.update(normalized)
                    if kb_name is not _UNSET:
                        record["kb_name"] = kb_name
                    record["revision"] = current_revision + 1
                    record["updated_at"] = time.time()
                    updated_record = record
                    break
                if title is not None:
                    record["title"] = title
                if summary is not None:
                    record["summary"] = _clean_record_summary(summary)
                if user_query is not None:
                    record["user_query"] = user_query
                if output is not None:
                    record["output"] = output
                if metadata is not None:
                    current_metadata = record.get("metadata", {}) or {}
                    record["metadata"] = {**current_metadata, **metadata}
                if kb_name is not _UNSET:
                    record["kb_name"] = kb_name
                # Legacy answer records can also be quoted by a study
                # library. A later edit must invalidate a saved pin.
                record["revision"] = current_revision + 1
                updated_record = record
                break

            if updated_record is None:
                return None

            notebook["updated_at"] = time.time()
            self._save_notebook(notebook_id, notebook)
            self._touch_index_entry(notebook_id, notebook)
            return updated_record

    @_study_locked
    def get_records_by_references(self, notebook_references: list[dict]) -> list[dict]:
        resolved: list[dict] = []

        for ref in notebook_references:
            notebook_id = str(ref.get("notebook_id", "") or "").strip()
            if not notebook_id:
                continue
            record_ids = [
                str(record_id).strip()
                for record_id in (ref.get("record_ids") or [])
                if str(record_id).strip()
            ]
            try:
                notebook = self._load_notebook(notebook_id)
            except NotebookCorruptedError:
                # Resolving references feeds a chat turn; one damaged notebook
                # must not take the whole turn down with it.
                logger.warning("skipping unreadable notebook %s while resolving refs", notebook_id)
                continue
            if not notebook:
                continue

            notebook_name = str(notebook.get("name", "") or notebook_id)
            for record in self.get_records(notebook_id, record_ids):
                resolved.append(
                    {
                        **record,
                        "notebook_id": notebook_id,
                        "notebook_name": notebook_name,
                    }
                )

        return resolved

    @_study_locked
    def remove_record(self, notebook_id: str, record_id: str) -> bool:
        with self._locked(notebook_id):
            notebook = self._load_notebook(notebook_id)
            if not notebook:
                return False

            records = notebook.get("records", [])
            original_count = len(records)
            notebook["records"] = [r for r in records if str(r.get("id")) != str(record_id)]

            if len(notebook["records"]) == original_count:
                return False

            notebook["updated_at"] = time.time()
            self._save_notebook(notebook_id, notebook)
            self._touch_index_entry(notebook_id, notebook)
            return True

    @_study_locked
    def copy_record(
        self, source_notebook_id: str, record_id: str, target_notebook_id: str
    ) -> dict | None:
        """Duplicate a record into another notebook under a fresh id.

        The copy is independent from the moment it lands: editing either side
        leaves the other untouched. Returns ``None`` when the source record or
        the target notebook does not exist.
        """
        if source_notebook_id == target_notebook_id:
            return None

        source_record = self.get_record(source_notebook_id, record_id)
        if source_record is None:
            return None

        copied = dict(source_record)
        copied["id"] = str(uuid.uuid4())[:8]
        copied["metadata"] = {
            **(source_record.get("metadata") or {}),
            "copied_from": {"notebook_id": source_notebook_id, "record_id": record_id},
        }

        with self._locked(target_notebook_id):
            target = self._load_notebook(target_notebook_id)
            if not target:
                return None
            target.setdefault("records", []).append(copied)
            target["updated_at"] = time.time()
            self._save_notebook(target_notebook_id, target)
            self._touch_index_entry(target_notebook_id, target)
        return copied

    @_study_locked
    def move_record(
        self, source_notebook_id: str, record_id: str, target_notebook_id: str
    ) -> dict | None:
        """Move a record between notebooks.

        Writes the copy first and only then removes the original, so an
        interruption leaves the record duplicated rather than destroyed.
        """
        copied = self.copy_record(source_notebook_id, record_id, target_notebook_id)
        if copied is None:
            return None
        if not self.remove_record(source_notebook_id, record_id):
            # The copy already landed; report it rather than failing outright.
            logger.warning(
                "moved record %s into %s but could not remove the original from %s",
                record_id,
                target_notebook_id,
                source_notebook_id,
            )
        return copied

    @_study_locked
    def export_markdown(self, notebook_id: str) -> str | None:
        """Render a whole notebook as one Markdown document."""
        notebook = self._load_notebook(notebook_id)
        if not notebook:
            return None

        lines: list[str] = [f"# {notebook.get('name', notebook_id)}"]
        description = str(notebook.get("description") or "").strip()
        if description:
            lines.append("")
            lines.append(f"> {description}")

        for record in notebook.get("records", []):
            lines.append("")
            lines.append("---")
            lines.append("")
            lines.append(f"## {record.get('title') or '(untitled)'}")

            created_at = record.get("created_at")
            stamp = (
                time.strftime("%Y-%m-%d %H:%M", time.localtime(created_at)) if created_at else ""
            )
            meta_bits = [bit for bit in (str(record.get("type") or ""), stamp) if bit]
            if meta_bits:
                lines.append("")
                lines.append(f"*{' · '.join(meta_bits)}*")

            summary = str(record.get("summary") or "").strip()
            if summary:
                lines.append("")
                lines.append(f"> {summary}")

            output = str(record.get("output") or "").strip()
            if output:
                lines.append("")
                lines.append(output)

        return "\n".join(lines) + "\n"

    @_study_locked
    def get_statistics(self) -> dict:
        notebooks = self.list_notebooks()

        total_records = 0
        # Derived from the enum so a newly added record type is counted the
        # day it is introduced, instead of silently missing from the totals.
        type_counts = {member.value: 0 for member in RecordType}

        for nb_info in notebooks:
            try:
                notebook = self._load_notebook(nb_info["id"])
            except NotebookCorruptedError:
                continue
            if notebook:
                for record in notebook.get("records", []):
                    total_records += 1
                    record_type = record.get("type", "")
                    if record_type in type_counts:
                        type_counts[record_type] += 1

        return {
            "total_notebooks": len(notebooks),
            "total_records": total_records,
            "records_by_type": type_counts,
            "recent_notebooks": notebooks[:5],
        }


_instances: dict[str, NotebookManager] = {}


def get_notebook_manager() -> NotebookManager:
    base_dir = get_path_service().get_notebook_dir().resolve()
    key = str(base_dir)
    if key not in _instances:
        _instances[key] = NotebookManager(base_dir=str(base_dir))
    return _instances[key]


class _NotebookManagerProxy:
    def __getattr__(self, name: str):
        return getattr(get_notebook_manager(), name)


notebook_manager = _NotebookManagerProxy()
