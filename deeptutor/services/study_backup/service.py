"""Bounded, consistent, credential-free study packages and isolated restore."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import sqlite3
import stat
import tempfile
import time
from typing import Any
from uuid import UUID
import zipfile

from deeptutor.services.learner_doubts import DOUBTS_PATH
from deeptutor.services.study_backup.locking import study_data_lock

LEGACY_SCHEMA_VERSION = "deeptutor-study-package/1"
COURSE_TASK_SCHEMA_VERSION = "deeptutor-study-package/2"
LEARNING_SPACE_SCHEMA_VERSION = "deeptutor-study-package/3"
SAVED_QUESTION_SCHEMA_VERSION = "deeptutor-study-package/4"
SCHEMA_VERSION = "deeptutor-study-package/5"
MAX_PACKAGE_BYTES = 50 * 1024 * 1024
MAX_UNPACKED_BYTES = 64 * 1024 * 1024
MAX_JSON_BYTES = 4 * 1024 * 1024
MAX_SQLITE_BYTES = 32 * 1024 * 1024
MAX_FILES = 2000
PREVIEW_SECONDS = 900
LEGACY_COVERAGE = {
    "manual_practice": "included",
    "native_notebooks": "included",
    "request_intents": "included",
    "relations": "included_as_saved_references",
    "source_originals": "reference_only",
    "browser_drafts": "separate_export",
    "credentials": "excluded",
    "settings": "excluded",
}
COURSE_TASK_COVERAGE = {
    **LEGACY_COVERAGE,
    "personal_courses": "included",
    "learner_tasks": "included",
    "artifact_versions": "included",
    "task_sources": "included_as_saved_references",
    "conversation_links": "excluded",
    "pending_suggestions": "excluded",
    "institution_access_and_usage": "excluded",
}
SAVED_QUESTION_COVERAGE = {
    **COURSE_TASK_COVERAGE,
    "learner_doubts": "included",
    "study_pages": "excluded",
    "study_methods": "separate_export",
}
COVERAGE = {
    **SAVED_QUESTION_COVERAGE,
    "study_libraries": "included",
    "library_links": "included_as_saved_references",
}
COVERAGE_BY_VERSION = {
    LEGACY_SCHEMA_VERSION: LEGACY_COVERAGE,
    COURSE_TASK_SCHEMA_VERSION: COURSE_TASK_COVERAGE,
    LEARNING_SPACE_SCHEMA_VERSION: COURSE_TASK_COVERAGE,
    SAVED_QUESTION_SCHEMA_VERSION: SAVED_QUESTION_COVERAGE,
    SCHEMA_VERSION: COVERAGE,
}
WARNINGS = [
    "Source original files are not included; saved references preserve their original identity and may need relinking in the restored workspace.",
    "Browser drafts are not included; export and import drafts separately for the verified account and workspace.",
    "Credentials and settings are excluded. Restore creates a new registered workspace and keeps the source workspace.",
]
TASK_WARNING = (
    "Saved tasks and artifact history are included. Conversation links, pending suggestions, "
    "institution access and usage records are handled separately."
)
STUDIO_RECORD_WARNING = (
    "Study pages stay in their original workspace with their sources and conversations. "
    "Export study methods separately from Study Methods."
)
DB_PATH = "manual-study/manual-study.sqlite3"
COURSES_PATH = "courses/courses.json"
LIBRARIES_PATH = "study-libraries/libraries.json"
TASKS_PATH = "learner-tasks.json"
LEGACY_COUNT_KEYS = (
    "exercises",
    "attempts",
    "notebooks",
    "records",
    "manual_notes",
    "request_intents",
    "relations",
)
COURSE_TASK_COUNT_KEYS = (
    *LEGACY_COUNT_KEYS,
    "courses",
    "tasks",
    "artifact_versions",
    "task_sources",
)
COUNT_KEYS = (*COURSE_TASK_COUNT_KEYS, "learner_doubts")
LIBRARY_COUNT_KEYS = (*COUNT_KEYS, "study_libraries", "library_links")
OUTPUTS_COUNT_KEYS = (
    *LIBRARY_COUNT_KEYS,
    "study_outputs",
    "quiz_items",
    "quiz_attempts",
    "mindmap_nodes",
)
OUTPUTS_PREFIX = "study-libraries/outputs/"
V4_DOUBT_FIELDS = {"id", "course_id", "text", "resolved", "revision", "created_at", "updated_at"}
V4_DOUBT_TEXT_LIMIT = 1200
MAX_UTC_EPOCH = 253402300799  # 9999-12-31 23:59:59 UTC


class StudyBackupError(ValueError):
    status_code = 422


class StudyBackupForbidden(StudyBackupError):
    status_code = 403


class StudyBackupMissing(StudyBackupError):
    status_code = 404


class StudyBackupExpired(StudyBackupError):
    status_code = 410


class StudyBackupConflict(StudyBackupError):
    status_code = 409


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _body_bytes(data: bytes) -> bytes:
    """Canonical body form for digest checks — a previous layout wrote
    bodies in text mode, so Windows disks kept CRLF while ``version``
    digests UTF-8 text with ``\\n``. Normalize before comparing."""
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def _json(raw: bytes) -> Any:
    try:
        return json.loads(
            raw.decode("utf-8"),
            parse_constant=lambda _: (_ for _ in ()).throw(ValueError("Non-finite JSON")),
        )
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
        raise StudyBackupError("A study JSON file is unreadable or unsupported.") from exc


def _encoded(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode()


def _private_dir(path: Path) -> Path:
    for part in (path, *path.parents):
        if part.is_symlink():
            raise StudyBackupError("Study backup directories cannot be symbolic links.")
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def _write(path: Path, raw: bytes) -> None:
    _private_dir(path.parent)
    if path.is_symlink():
        raise StudyBackupError("Study backup files cannot be symbolic links.")
    temporary = path.with_name(path.name + ".tmp-" + secrets.token_hex(8))
    with temporary.open("xb") as handle:
        if hasattr(os, "fchmod"):
            os.fchmod(handle.fileno(), 0o600)
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)


def _body_member_names(link: dict) -> list[str]:
    """The member name(s) a ``body_file`` index row may point at.

    Bodies park per version — ``{id}-{version}.md`` — so the committed
    ``version`` is the pointer a package must collect; the legacy
    ``{id}.md`` name stays a fallback for rows the first sidecar layout
    wrote. The index, not the bodies directory, decides what enters a
    package: uncommitted files never travel.
    """
    link_id = str(link.get("id") or "")
    version = str(link.get("version") or "")
    names = [f"study-libraries/bodies/{link_id}-{version}.md"] if version else []
    names.append(f"study-libraries/bodies/{link_id}.md")
    return names


def _allowed(name: str) -> bool:
    if not name or "\\" in name or "\x00" in name or ":" in name:
        return False
    path = PurePosixPath(name)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in name.split("/")):
        return False
    if name in {
        DB_PATH,
        COURSES_PATH,
        LIBRARIES_PATH,
        TASKS_PATH,
        DOUBTS_PATH,
        "notebook/notebooks_index.json",
    }:
        return True
    parts = path.parts
    if len(parts) == 2 and parts[0] == "notebook":
        return re.fullmatch(r"[A-Za-z0-9_-]{1,128}\.json", parts[1]) is not None
    if len(parts) == 3 and parts[:2] == ("notebook", ".manual-record-requests"):
        return re.fullmatch(r"[a-fA-F0-9-]{36}\.json", parts[2]) is not None
    if len(parts) == 3 and parts[:2] == ("study-libraries", "bodies"):
        return re.fullmatch(r"[A-Za-z0-9_-]{1,64}\.md", parts[2]) is not None
    if len(parts) == 3 and parts[:2] == ("study-libraries", "outputs"):
        # Generated artifacts and their append-only attempts — the names
        # the outputs service assigns, never caller-chosen paths.
        return re.fullmatch(r"(lq|lqa|lm)_[a-f0-9]{12}\.json", parts[2]) is not None
    return False


def _read_source(root: Path, name: str) -> bytes:
    if not _allowed(name):
        raise StudyBackupError("Unsupported study file path.")
    path = root / name
    for part in (path, *path.parents):
        if part.is_symlink():
            raise StudyBackupError("Study source files cannot be symbolic links.")
        if part == root:
            break
    maximum = MAX_SQLITE_BYTES if name == DB_PATH else MAX_JSON_BYTES
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
    )
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > maximum:
            raise StudyBackupError("A study file exceeds the supported size or type.")
        raw = handle.read(maximum + 1)
    if len(raw) > maximum:
        raise StudyBackupError("A study file exceeds the supported size.")
    return raw


def _relations(metadata: Any) -> int:
    if isinstance(metadata, str):
        metadata = _json(metadata.encode())
    if not isinstance(metadata, dict):
        return 0
    return sum(
        len(metadata.get(key, []))
        for key in ("related_notes", "related_attempts", "related_exercises", "sources")
        if isinstance(metadata.get(key), list)
    )


def _validate_manual_rows(db: sqlite3.Connection) -> None:
    """Check readable native value/receipt shapes without rewriting the data.

    StudyLinks validates reference shape only, never source availability. An
    old file/KB reference can remain stale and is still preserved verbatim.
    """
    from deeptutor.services.manual_study.models import Attempt, Exercise, StudyLinks

    def object_value(value: Any) -> dict:
        parsed = _json(value.encode("utf-8")) if isinstance(value, str) else value
        if not isinstance(parsed, dict):
            raise StudyBackupError("Unsupported study JSON value shape.")
        return parsed

    def validate(model, data):
        if not isinstance(data, dict):
            raise StudyBackupError("Unsupported study record shape.")
        values = dict(data)
        if "metadata" in values:
            metadata = object_value(values.pop("metadata"))
            values.update(StudyLinks.model_validate(metadata).model_dump(mode="json"))
        projected = {name: value for name, value in values.items() if name in model.model_fields}
        checked = model.model_validate(projected)
        for name in ("created_at", "updated_at", "due_at"):
            if name in values and (
                not isinstance(values[name], (int, float)) or not math.isfinite(values[name])
            ):
                raise StudyBackupError("Unsupported study timestamp.")
        if type(values.get("revision")) is not int or values["revision"] < 1:
            raise StudyBackupError("Unsupported study revision.")
        if "attempt_count" in values and (
            type(values["attempt_count"]) is not int or values["attempt_count"] < 1
        ):
            raise StudyBackupError("Unsupported study attempt count.")
        return checked

    try:
        for table, model in (("exercises", Exercise), ("attempts", Attempt)):
            cursor = db.execute(f"SELECT * FROM {table}")
            names = [column[0] for column in cursor.description]
            for raw in cursor:
                row = dict(zip(names, raw))
                validate(model, row)
                if table == "attempts":
                    UUID(row["request_id"])
                    if not isinstance(row["payload_sha256"], str) or not re.fullmatch(
                        r"[a-f0-9]{64}", row["payload_sha256"]
                    ):
                        raise StudyBackupError("Unsupported study request fingerprint.")
                    saved = validate(Exercise, object_value(row["exercise_snapshot"]))
                    if (str(saved.id), str(saved.last_attempt_id), saved.revision) != (
                        row["exercise_id"],
                        row["id"],
                        row["revision"],
                    ):
                        raise StudyBackupError(
                            "The attempt snapshot identity does not match its receipt."
                        )
    except (ValueError, TypeError, AttributeError) as exc:
        if isinstance(exc, StudyBackupError):
            raise
        raise StudyBackupError("Unsupported manual-study record or reference values.") from exc


def _task_records(raw: bytes) -> list[dict]:
    from deeptutor.services.task_board import validate_workspace_tasks

    try:
        return validate_workspace_tasks(_json(raw))
    except ValueError as exc:
        raise StudyBackupError(
            "Invalid learning tasks, artifact history or source references."
        ) from exc


def _course_count(raw: bytes) -> int:
    from deeptutor.services.courses import _parse_resources, _parse_syllabus, validate_space_fields

    data = _json(raw)
    if not isinstance(data, dict) or not isinstance(data.get("courses"), list):
        raise StudyBackupError("Invalid personal course index.")
    identifiers: set[str] = set()
    for course in data["courses"]:
        if not isinstance(course, dict):
            raise StudyBackupError("Invalid personal course.")
        identifier = course.get("id")
        name = course.get("name")
        if (
            not isinstance(identifier, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", identifier)
            or identifier in identifiers
            or not isinstance(name, str)
            or not name.strip()
            or any(
                key in course
                and (type(course[key]) not in {int, float} or not math.isfinite(course[key]))
                for key in ("created_at", "updated_at", "archived_at")
            )
        ):
            raise StudyBackupError("Invalid personal course identity or dates.")
        try:
            _parse_resources(course.get("resources"))
            _parse_syllabus(course.get("syllabus"))
        except (ValueError, TypeError, OverflowError) as exc:
            raise StudyBackupError("Invalid course resource or syllabus values.") from exc
        try:
            validate_space_fields(
                course.get("kind", "course"),
                course.get("subject_family", "general"),
                course.get("goal"),
            )
        except ValueError as exc:
            raise StudyBackupError("Invalid learning space values.") from exc
        identifiers.add(identifier)
    return len(identifiers)


def _library_rows(raw: bytes) -> tuple[list[dict], list[dict]]:
    """Validate one study-libraries index and return ``(topics, links)``.

    Membership rows are references only — the check proves the file is a
    well-formed association store, never that what they point at still
    exists.
    """
    from deeptutor.services.study_membership import LINK_KINDS

    data = _json(raw)
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("topics"), list)
        or not isinstance(data.get("links"), list)
    ):
        raise StudyBackupError("Invalid study-library index.")
    identifiers: set[str] = set()
    for topic in data["topics"]:
        identifier = topic.get("id") if isinstance(topic, dict) else None
        name = topic.get("name") if isinstance(topic, dict) else None
        if (
            not isinstance(identifier, str)
            or not re.fullmatch(r"topic_[a-f0-9]{12}", identifier)
            or identifier in identifiers
            or not isinstance(name, str)
            or not name.strip()
        ):
            raise StudyBackupError("Invalid standalone library identity.")
        identifiers.add(identifier)
    link_ids: set[str] = set()
    bindings: set[tuple[str, str, str, str]] = set()
    for link in data["links"]:
        if not isinstance(link, dict):
            raise StudyBackupError("Invalid library source row.")
        identifier = link.get("id")
        # ``course_id`` is part of the binding identity — the same material
        # id from two owning courses is two different associations.
        binding = (
            link.get("library_id"),
            link.get("kind"),
            link.get("ref_id"),
            link.get("course_id") or "",
        )
        if (
            not isinstance(identifier, str)
            or not re.fullmatch(r"lnk_[a-f0-9]{12}", identifier)
            or identifier in link_ids
            or any(not isinstance(value, str) or not value for value in binding[:3])
            or not isinstance(binding[3], str)
            or binding[1] not in LINK_KINDS
            or binding in bindings
        ):
            raise StudyBackupError("Invalid library source binding.")
        link_ids.add(identifier)
        bindings.add(binding)
    return data["topics"], data["links"]


def _doubt_count(raw: bytes) -> int:
    data = _json(raw)
    if (
        not isinstance(data, dict)
        or set(data) != {"version", "items"}
        or type(data["version"]) is not int
        or data["version"] != 1
        or not isinstance(data["items"], list)
    ):
        raise StudyBackupError("Invalid saved question index.")
    identifiers: set[str] = set()
    for row in data["items"]:
        if not isinstance(row, dict) or set(row) != V4_DOUBT_FIELDS:
            raise StudyBackupError("Invalid saved question fields.")
        identifier = row["id"]
        if (
            not isinstance(identifier, str)
            or not re.fullmatch(r"[a-f0-9]{32}", identifier)
            or identifier in identifiers
            or not isinstance(row["course_id"], str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", row["course_id"])
            or not isinstance(row["text"], str)
            or not row["text"].strip()
            or len(row["text"]) > V4_DOUBT_TEXT_LIMIT
            or type(row["resolved"]) is not bool
            or type(row["revision"]) is not int
            or row["revision"] < 1
            or any(
                type(row[key]) not in {int, float} or not 0 < row[key] <= MAX_UTC_EPOCH
                for key in ("created_at", "updated_at")
            )
        ):
            raise StudyBackupError("Invalid saved question values.")
        identifiers.add(identifier)
    return len(identifiers)


def _inspect(
    files: dict[str, bytes], scratch: Path, *, schema_version: str = SCHEMA_VERSION
) -> dict[str, int]:
    count_keys = COURSE_TASK_COUNT_KEYS
    if schema_version == LEGACY_SCHEMA_VERSION:
        count_keys = LEGACY_COUNT_KEYS
    elif schema_version == SAVED_QUESTION_SCHEMA_VERSION:
        count_keys = COUNT_KEYS
    elif schema_version == SCHEMA_VERSION:
        # Output members widen the declared key set only when present — a
        # package written before outputs existed still verifies against
        # the earlier key set.
        count_keys = (
            OUTPUTS_COUNT_KEYS
            if any(name.startswith(OUTPUTS_PREFIX) for name in files)
            else LIBRARY_COUNT_KEYS
        )
    counts = dict.fromkeys(count_keys, 0)
    for name, raw in files.items():
        if name == DB_PATH:
            continue
        if name == COURSES_PATH:
            counts["courses"] = _course_count(raw)
            continue
        if name == LIBRARIES_PATH:
            topics, links = _library_rows(raw)
            counts["study_libraries"] = len(topics)
            counts["library_links"] = len(links)
            for link in links:
                if link.get("body_file") is True:
                    member = next(
                        (m for m in _body_member_names(link) if isinstance(files.get(m), bytes)),
                        None,
                    )
                    if member is None:
                        raise StudyBackupError(
                            "A saved page body is missing from the study package."
                        )
                    version = str(link.get("version") or "")
                    if version and _sha(_body_bytes(files[member]))[:16] != version:
                        # Bytes under the committed name must hash to the
                        # version the index claims — line-end normalized,
                        # so a text-mode writer's CRLF still verifies, but
                        # a stale or incomplete file never travels as the
                        # cited edition.
                        raise StudyBackupError(
                            "A saved page body does not match its committed version."
                        )
            continue
        if name.startswith("study-libraries/bodies/"):
            # Page bodies are opaque text members — validated against the
            # index rows that point at them, never parsed as JSON.
            continue
        if name.startswith(OUTPUTS_PREFIX):
            data = _json(raw)
            stem = Path(name).stem
            kind = next(
                (
                    value
                    for prefix, value in (
                        ("lqa_", "quiz_attempt"),
                        ("lq_", "quiz"),
                        ("lm_", "mindmap"),
                    )
                    if stem.startswith(prefix)
                ),
                None,
            )
            if (
                not isinstance(data, dict)
                or data.get("format") != 1
                or data.get("id") != stem
                or data.get("kind") != kind
            ):
                raise StudyBackupError("Invalid study output record.")
            counts["study_outputs"] += 1
            if kind == "quiz":
                counts["quiz_items"] += len(data.get("items") or [])
            elif kind == "quiz_attempt":
                counts["quiz_attempts"] += 1
            elif kind == "mindmap":

                def _nodes(node: dict) -> int:
                    return 1 + sum(_nodes(child) for child in node.get("children") or [])

                counts["mindmap_nodes"] += _nodes(data.get("tree") or {})
            continue
        if name == TASKS_PATH:
            tasks = _task_records(raw)
            counts["tasks"] = len(tasks)
            counts["artifact_versions"] = sum(len(row["artifact_versions"]) for row in tasks)
            counts["task_sources"] = sum(len(row["task"]["sources"]) for row in tasks)
            continue
        if name == DOUBTS_PATH:
            counts["learner_doubts"] = _doubt_count(raw)
            continue
        data = _json(raw)
        if not isinstance(data, dict):
            raise StudyBackupError("Invalid study JSON object.")
        if name == "notebook/notebooks_index.json":
            if not isinstance(data.get("notebooks"), list):
                raise StudyBackupError("Invalid notebook index.")
        elif "/.manual-record-requests/" in name:
            if (
                data.get("schema") != 1
                or data.get("request_id") != Path(name).stem
                or not isinstance(data.get("targets"), list)
            ):
                raise StudyBackupError("Unsupported manual note request intent.")
            counts["request_intents"] += 1
        else:
            if (
                data.get("id") != Path(name).stem
                or not isinstance(data.get("name"), str)
                or not isinstance(data.get("records"), list)
            ):
                raise StudyBackupError("Invalid notebook identity or records.")
            counts["notebooks"] += 1
            for record in data["records"]:
                if not isinstance(record, dict) or not isinstance(record.get("id"), str):
                    raise StudyBackupError("Invalid notebook record.")
                counts["records"] += 1
                counts["manual_notes"] += record.get("type") == "manual"
                counts["relations"] += _relations(record.get("metadata"))
    if DB_PATH in files:
        database = scratch / "inspect.sqlite3"
        database.write_bytes(files[DB_PATH])
        try:
            with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                definitions = db.execute(
                    "SELECT type,name,tbl_name,sql FROM sqlite_schema"
                ).fetchall()
                tables = {row[1] for row in definitions if row[0] == "table"}
                if tables != {"exercises", "attempts"} or any(
                    row[0] in {"view", "trigger"} or "VIRTUAL TABLE" in (row[3] or "").upper()
                    for row in definitions
                ):
                    raise StudyBackupError("Unsupported manual-study database schema.")
                if db.execute("PRAGMA user_version").fetchone()[0] not in {0, 1}:
                    raise StudyBackupError("Unsupported manual-study database version.")
                required = {
                    "exercises": {
                        "id",
                        "topic",
                        "question",
                        "revision",
                        "due_at",
                        "last_attempt_id",
                        "attempt_count",
                        "updated_at",
                    },
                    "attempts": {
                        "id",
                        "request_id",
                        "payload_sha256",
                        "exercise_id",
                        "revision",
                        "topic",
                        "question",
                        "answer",
                        "reflection",
                        "rating",
                        "created_at",
                        "due_at",
                        "source",
                        "exercise_snapshot",
                    },
                }
                integer = {"revision", "attempt_count"}
                real = {"due_at", "created_at", "updated_at"}
                for table in ("exercises", "attempts"):
                    column_rows = db.execute(f"PRAGMA table_info({table})").fetchall()
                    columns = {row[1] for row in column_rows}
                    if not required[table].issubset(columns):
                        raise StudyBackupError("Unsupported manual-study database columns.")
                    primary = [
                        row[1] for row in sorted(column_rows, key=lambda row: row[5]) if row[5]
                    ]
                    if primary != ["id"]:
                        raise StudyBackupError("Unsupported manual-study primary keys.")
                    for row in column_rows:
                        if row[1] in required[table]:
                            expected_type = (
                                "INTEGER"
                                if row[1] in integer
                                else ("REAL" if row[1] in real else "TEXT")
                            )
                            if row[2].upper() != expected_type or (row[1] == "id" and row[5] != 1):
                                raise StudyBackupError(
                                    "Unsupported manual-study column types or primary keys."
                                )
                    counts[table] = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                    if "metadata" in columns:
                        counts["relations"] += sum(
                            _relations(row[0])
                            for row in db.execute(f"SELECT metadata FROM {table}")
                        )
                unique_request = any(
                    row[2]
                    and not row[4]
                    and [
                        value[0]
                        for value in db.execute("SELECT name FROM pragma_index_info(?)", (row[1],))
                    ]
                    == ["request_id"]
                    for row in db.execute("PRAGMA index_list(attempts)").fetchall()
                )
                foreign_key = any(
                    row[2] == "exercises" and row[3] == "exercise_id" and row[4] == "id"
                    for row in db.execute("PRAGMA foreign_key_list(attempts)")
                )
                if not unique_request or not foreign_key:
                    raise StudyBackupError(
                        "Unsupported manual-study idempotency or relationship constraints."
                    )
                if (
                    db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                    or db.execute("PRAGMA foreign_key_check").fetchall()
                ):
                    raise StudyBackupError("Study database integrity checks failed.")
                if db.execute(
                    "SELECT count(*) FROM attempts WHERE source IS NULL OR source != 'self_assessment' OR rating NOT IN ('again','hard','good','easy') OR rating IS NULL"
                ).fetchone()[0]:
                    raise StudyBackupError("Unsupported attempt provenance or self-assessment.")
                if db.execute(
                    "SELECT count(*) FROM attempts a LEFT JOIN exercises e ON e.id=a.exercise_id WHERE e.id IS NULL"
                ).fetchone()[0]:
                    raise StudyBackupError("An attempt has a missing exercise.")
                _validate_manual_rows(db)
        except sqlite3.Error as exc:
            raise StudyBackupError("Study database is unreadable.") from exc
    return counts


def validate_package(raw: bytes, scratch: Path) -> tuple[dict, dict[str, bytes]]:
    if not raw or len(raw) > MAX_PACKAGE_BYTES:
        raise StudyBackupError("Choose a study ZIP package of at most 50 MiB.")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            infos = archive.infolist()
            names = [row.filename for row in infos]
            if (
                len(infos) > MAX_FILES
                or len(names) != len(set(names))
                or names.count("manifest.json") != 1
            ):
                raise StudyBackupError("Invalid or duplicate study package members.")
            total = 0
            files = {}
            for info in infos:
                mode = info.external_attr >> 16
                maximum = MAX_SQLITE_BYTES if info.filename == DB_PATH else MAX_JSON_BYTES
                if (
                    info.is_dir()
                    or stat.S_ISLNK(mode)
                    or info.flag_bits & 1
                    or info.file_size > maximum
                    or (info.filename != "manifest.json" and not _allowed(info.filename))
                ):
                    raise StudyBackupError("Unsupported, unsafe or oversized study package member.")
                total += info.file_size
                if total > MAX_UNPACKED_BYTES:
                    raise StudyBackupError("Unpacked study package exceeds 64 MiB.")
                with archive.open(info) as handle:
                    value = handle.read(maximum + 1)
                if len(value) != info.file_size or len(value) > maximum:
                    raise StudyBackupError("Incomplete or oversized study package member.")
                files[info.filename] = value
        manifest = _json(files.pop("manifest.json"))
        version = manifest.get("schema_version") if isinstance(manifest, dict) else None
        if not isinstance(version, str) or version not in COVERAGE_BY_VERSION:
            raise StudyBackupError("Unsupported study package version.")
        coverage = COVERAGE_BY_VERSION[version]
        if manifest.get("coverage") != coverage or not isinstance(manifest.get("files"), list):
            raise StudyBackupError("Unsupported study package coverage or manifest.")
        if version == LEGACY_SCHEMA_VERSION and set(files) & {COURSES_PATH, TASKS_PATH}:
            raise StudyBackupError("Unsupported files in a version 1 study package.")
        if version != SCHEMA_VERSION and any(
            name == LIBRARIES_PATH or name.startswith("study-libraries/") for name in files
        ):
            raise StudyBackupError("Unsupported study libraries in an earlier study package.")
        if (
            version
            in {LEGACY_SCHEMA_VERSION, COURSE_TASK_SCHEMA_VERSION, LEARNING_SPACE_SCHEMA_VERSION}
            and DOUBTS_PATH in files
        ):
            raise StudyBackupError("Unsupported saved questions in an earlier study package.")
        expected = {}
        for entry in manifest["files"]:
            if (
                not isinstance(entry, dict)
                or set(entry) != {"path", "bytes", "sha256"}
                or entry["path"] in expected
                or not _allowed(entry["path"])
            ):
                raise StudyBackupError("Invalid file manifest.")
            expected[entry["path"]] = entry
        if set(files) != set(expected) or any(
            len(raw_file) != expected[name]["bytes"] or _sha(raw_file) != expected[name]["sha256"]
            for name, raw_file in files.items()
        ):
            raise StudyBackupError("Study package file hashes do not match.")
        source = manifest.get("source")
        if (
            not isinstance(source, dict)
            or set(source) != {"workspace_id", "display_name", "exported_at"}
            or any(not isinstance(v, str) or len(v) > 200 for v in source.values())
        ):
            raise StudyBackupError("Invalid study package source.")
        counts = _inspect(files, scratch, schema_version=version)
        declared_counts = manifest.get("counts")
        if (
            not isinstance(declared_counts, dict)
            or set(declared_counts) != set(counts)
            or any(type(value) is not int or value < 0 for value in declared_counts.values())
            or declared_counts != counts
        ):
            raise StudyBackupError("Study package counts do not match its contents.")
        return manifest, files
    except StudyBackupError:
        raise
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        RuntimeError,
        KeyError,
        TypeError,
        OSError,
        EOFError,
        NotImplementedError,
    ) as exc:
        raise StudyBackupError("The study package is damaged or unsupported.") from exc


@dataclass(frozen=True)
class BackupScope:
    owner_id: str
    account_root: Path
    workspace_dir: Path
    workspace_id: str
    display_name: str

    def identity(self) -> dict:
        return {
            "owner_id": self.owner_id,
            "account_root": str(self.account_root.resolve()),
            "workspace_dir": str(self.workspace_dir.resolve()),
            "workspace_id": self.workspace_id,
        }


class StudyBackupService:
    def __init__(self, scope: BackupScope, account_paths, workspace_service):
        self.scope = scope
        self.account_paths = account_paths
        self.workspaces = workspace_service
        self.root = _private_dir(account_paths.get_runtime_state_dir() / "study-backup")

    def _task_store(self):
        from deeptutor.services.task_board import get_task_board_store

        return get_task_board_store(account_paths=self.account_paths)

    def export(self) -> bytes:
        with study_data_lock(self.scope.workspace_dir):
            with tempfile.TemporaryDirectory(prefix="snapshot-", dir=self.root) as temporary:
                scratch = Path(temporary)
                files = {}
                database = self.scope.workspace_dir / DB_PATH
                if database.exists():
                    _read_source(self.scope.workspace_dir, DB_PATH)
                    copied = scratch / "manual-study.sqlite3"
                    try:
                        with (
                            closing(
                                sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)
                            ) as source,
                            closing(sqlite3.connect(copied)) as target,
                        ):
                            source.backup(target)
                            if target.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                                raise StudyBackupError("Study database snapshot is inconsistent.")
                    except sqlite3.Error as exc:
                        raise StudyBackupError("Could not snapshot the study database.") from exc
                    files[DB_PATH] = copied.read_bytes()
                    if len(files[DB_PATH]) > MAX_SQLITE_BYTES:
                        raise StudyBackupError("Study database exceeds 32 MiB.")
                notebook = self.scope.workspace_dir / "notebook"
                if notebook.is_symlink():
                    raise StudyBackupError("Notebook storage cannot be a symbolic link.")
                if notebook.exists():
                    paths = list(notebook.glob("*.json"))
                    intents = notebook / ".manual-record-requests"
                    if intents.is_symlink():
                        raise StudyBackupError("Manual request storage cannot be a symbolic link.")
                    paths.extend(intents.glob("*.json"))
                    if len(paths) > MAX_FILES - 2:
                        raise StudyBackupError("Too many study files for one package.")
                    for path in sorted(paths):
                        name = path.relative_to(self.scope.workspace_dir).as_posix()
                        files[name] = _read_source(self.scope.workspace_dir, name)
                for name in (COURSES_PATH, LIBRARIES_PATH, DOUBTS_PATH):
                    source = self.scope.workspace_dir / name
                    if source.exists() or source.is_symlink():
                        files[name] = _read_source(self.scope.workspace_dir, name)
                # Saved page bodies park outside the index, one file per
                # committed version — the package collects exactly the
                # members the index points at, so a restored library reads
                # its pages back and uncommitted file content (a read that
                # failed mid-commit, an edition a refresh superseded)
                # never travels.
                bodies = self.scope.workspace_dir / "study-libraries" / "bodies"
                if bodies.is_symlink():
                    raise StudyBackupError("Library page-body storage cannot be a symbolic link.")
                index_raw = files.get(LIBRARIES_PATH)
                if index_raw is not None:
                    _topics, index_links = _library_rows(index_raw)
                    for link in index_links:
                        if link.get("body_file") is not True:
                            continue
                        # The same resolution order a reader uses: the
                        # committed version's file, else the legacy name —
                        # and the same digest check, so an old or partial
                        # file can never be packaged as the cited edition.
                        version = str(link.get("version") or "")
                        for member in _body_member_names(link):
                            path = self.scope.workspace_dir / member
                            if not path.exists():
                                continue
                            raw = _read_source(self.scope.workspace_dir, member)
                            if version and _sha(_body_bytes(raw))[:16] != version:
                                raise StudyBackupError(
                                    "A saved page body does not match its committed version."
                                )
                            files[member] = raw
                            break
                        if len(files) > MAX_FILES - 1:
                            raise StudyBackupError("Too many study files for one package.")
                outputs = self.scope.workspace_dir / "study-libraries" / "outputs"
                if outputs.is_symlink():
                    raise StudyBackupError("Library output storage cannot be a symbolic link.")
                if outputs.is_dir():
                    for path in sorted(outputs.glob("*.json")):
                        name = path.relative_to(self.scope.workspace_dir).as_posix()
                        if not _allowed(name):
                            continue
                        files[name] = _read_source(self.scope.workspace_dir, name)
                        if len(files) > MAX_FILES - 1:
                            raise StudyBackupError("Too many study files for one package.")
                tasks = self._task_store().export_workspace_tasks(self.scope.workspace_id)
                if tasks:
                    files[TASKS_PATH] = _encoded(tasks)
                if sum(len(v) for v in files.values()) > MAX_UNPACKED_BYTES:
                    raise StudyBackupError("Study files exceed the package limit.")
                counts = _inspect(files, scratch)
                exported_at = datetime.now(timezone.utc).isoformat()
                manifest = {
                    "schema_version": SCHEMA_VERSION,
                    "source": {
                        "workspace_id": self.scope.workspace_id,
                        "display_name": self.scope.display_name[:100],
                        "exported_at": exported_at,
                    },
                    "coverage": COVERAGE,
                    "counts": counts,
                    "files": [
                        {"path": name, "bytes": len(value), "sha256": _sha(value)}
                        for name, value in sorted(files.items())
                    ],
                }
                stream = io.BytesIO()
                with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                    archive.writestr("manifest.json", _encoded(manifest))
                    for name, value in sorted(files.items()):
                        archive.writestr(name, value)
                raw = stream.getvalue()
                validate_package(raw, scratch)
                return raw

    def preview(self, raw: bytes) -> dict:
        with tempfile.TemporaryDirectory(prefix="preview-validate-", dir=self.root) as temporary:
            manifest, _ = validate_package(raw, Path(temporary))
        token = secrets.token_urlsafe(32)
        expires = time.time() + PREVIEW_SECONDS
        folder = _private_dir(self.root / "previews" / token)
        _write(folder / "package.zip", raw)
        public = {
            "preview_token": token,
            "package_sha256": _sha(raw),
            "schema_version": manifest["schema_version"],
            "source": manifest["source"],
            "counts": manifest["counts"],
            "warnings": WARNINGS
            + ([TASK_WARNING] if manifest["schema_version"] != LEGACY_SCHEMA_VERSION else [])
            + ([STUDIO_RECORD_WARNING] if manifest["schema_version"] == SCHEMA_VERSION else []),
            "coverage": manifest["coverage"],
            "expires_at": expires,
        }
        _write(folder / "preview.json", _encoded({**public, "scope": self.scope.identity()}))
        return public

    def restore(self, token: str, *, confirmed: bool, workspace_name: str | None = None) -> dict:
        if confirmed is not True:
            raise StudyBackupError("Confirm the preview before restoring.")
        if not re.fullmatch(r"[A-Za-z0-9_-]{40,80}", token):
            raise StudyBackupMissing("Study backup preview not found.")
        folder = self.root / "previews" / token
        if folder.is_symlink() or not (folder / "preview.json").is_file():
            raise StudyBackupMissing("Study backup preview not found.")
        preview = _json((folder / "preview.json").read_bytes())
        if preview.get("scope") != self.scope.identity():
            raise StudyBackupForbidden("This preview belongs to another account or workspace.")
        if time.time() > preview["expires_at"]:
            raise StudyBackupExpired("The preview expired. Preview the package again.")
        raw = (folder / "package.zip").read_bytes()
        if len(raw) > MAX_PACKAGE_BYTES or _sha(raw) != preview["package_sha256"]:
            raise StudyBackupError("The previewed package changed.")
        with tempfile.TemporaryDirectory(prefix="restore-validate-", dir=self.root) as temporary:
            manifest, files = validate_package(raw, Path(temporary))
        digest = _sha(raw)
        name = (workspace_name or f"Restored {manifest['source']['display_name']}").strip()
        if not name or len(name) > 100:
            raise StudyBackupError("Choose a restored workspace name of 1 to 100 characters.")
        # Account-owned ledger serializes same-package restores across source
        # scopes and processes. A completed target is never rewritten on replay.
        with study_data_lock(self.root):
            restore_identity = _sha(
                _encoded([self.scope.owner_id, str(self.scope.account_root.resolve()), digest])
            )
            ledger = self.root / "restores" / (restore_identity + ".json")
            if ledger.exists():
                receipt = _json(ledger.read_bytes())
                if receipt.get("completed"):
                    try:
                        self.workspaces.binding_by_id(receipt["workspace_id"])
                    except ValueError as exc:
                        raise StudyBackupConflict(
                            "The earlier restored workspace is no longer available."
                        ) from exc
                    return {**receipt["result"], "replayed": True}
            root = self.workspaces._managed_root() / ("study-restore-" + restore_identity)
            marker = root / ".study-restore-operation.json"
            if root.exists():
                marker_data = (
                    _json(marker.read_bytes())
                    if marker.is_file() and not marker.is_symlink()
                    else {}
                )
                if (
                    root.is_symlink()
                    or marker_data.get("package_sha256") != digest
                    or marker_data.get("owner_id") != self.scope.owner_id
                ):
                    raise StudyBackupConflict("The reserved restore directory is unavailable.")
                if marker_data.get("completed"):
                    raise StudyBackupConflict("The completed restore receipt is unavailable.")
            else:
                _private_dir(root)
                _write(
                    marker,
                    _encoded(
                        {
                            "package_sha256": digest,
                            "owner_id": self.scope.owner_id,
                            "completed": False,
                        }
                    ),
                )
            row = self.workspaces.create_workspace(name, path=str(root))
            from deeptutor.services.workspace.context import WorkspacePathService, WorkspaceScope

            scope = WorkspaceScope(row["workspace_id"], self.account_paths.workspace_root, root)
            target_paths = WorkspacePathService(self.account_paths, scope)
            target = target_paths.get_workspace_dir()
            if target.resolve() == self.scope.workspace_dir.resolve():
                raise StudyBackupConflict("Restore cannot overwrite its source workspace.")
            with study_data_lock(target):
                for relative, value in files.items():
                    if relative == TASKS_PATH:
                        continue  # Tasks are stored in the account's transactional task store.
                    destination = target / relative
                    if destination.exists() and destination.read_bytes() != value:
                        raise StudyBackupConflict(
                            "The incomplete restore target was edited; its data was preserved."
                        )
                    _write(destination, value)
                with tempfile.TemporaryDirectory(
                    prefix="verify-restore-", dir=self.root
                ) as temporary:
                    restored = {
                        name: value if name == TASKS_PATH else _read_source(target, name)
                        for name, value in files.items()
                    }
                    if _inspect(
                        restored, Path(temporary), schema_version=manifest["schema_version"]
                    ) != manifest["counts"] or any(
                        restored[name] != value for name, value in files.items()
                    ):
                        raise StudyBackupError("Restored study data did not pass verification.")
                if TASKS_PATH in files:
                    from deeptutor.services.task_board import TaskBoardConflict

                    try:
                        self._task_store().restore_workspace_tasks(
                            row["workspace_id"], _task_records(files[TASKS_PATH])
                        )
                    except TaskBoardConflict as exc:
                        raise StudyBackupConflict(
                            "Restored tasks were edited; their data was preserved."
                        ) from exc
                result = {
                    "workspace_id": row["workspace_id"],
                    "display_name": row["display_name"],
                    "counts": manifest["counts"],
                    "coverage": manifest["coverage"],
                    "warnings": preview["warnings"],
                    "replayed": False,
                    "source_unchanged": True,
                    "source_context_unchanged": True,
                }
                _write(
                    ledger,
                    _encoded(
                        {"completed": True, "workspace_id": row["workspace_id"], "result": result}
                    ),
                )
                _write(
                    marker,
                    _encoded(
                        {
                            "package_sha256": digest,
                            "owner_id": self.scope.owner_id,
                            "completed": True,
                        }
                    ),
                )
                return result


def get_study_backup_service() -> StudyBackupService:
    from deeptutor.multi_user.context import get_current_user
    from deeptutor.multi_user.paths import get_account_path_service
    from deeptutor.services.path_service import get_path_service
    from deeptutor.services.workspace import get_content_workspace_service
    from deeptutor.services.workspace.context import current_workspace_id

    account = get_account_path_service()
    workspace_id = current_workspace_id()
    workspaces = get_content_workspace_service()
    name = (
        workspaces.binding_by_id(workspace_id).display_name if workspace_id else "General workspace"
    )
    return StudyBackupService(
        BackupScope(
            get_current_user().id,
            account.workspace_root,
            get_path_service().get_workspace_dir(),
            workspace_id,
            name,
        ),
        account,
        workspaces,
    )
