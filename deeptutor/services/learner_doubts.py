"""Workspace-owned questions with advisory, version-checked local matches."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import time
from uuid import uuid4

from deeptutor.services.course_materials.analyze import token_set
from deeptutor.services.course_materials.service import (
    MaterialNotFoundError,
    get_course_material_service,
)
from deeptutor.services.course_materials.types import KP_STALE, MATERIAL_PARTIAL, MATERIAL_READY
from deeptutor.services.courses import CourseNotFoundError, CourseService, StudyCourse
from deeptutor.services.file_io import atomic_write_json, read_text
from deeptutor.services.path_service import get_path_service
from deeptutor.services.study_backup.locking import study_data_lock

DOUBTS_PATH = "learner-doubts.json"
MAX_DOUBT_LENGTH = 1200
MAX_MATCHES = 3
MAX_RELATED_QUESTIONS = 2


class DoubtNotFoundError(LookupError):
    pass


class DoubtConflictError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Doubt:
    id: str
    course_id: str
    text: str
    resolved: bool
    revision: int
    created_at: float
    updated_at: float


class DoubtStore:
    def __init__(self, workspace_dir: Path | None = None) -> None:
        self.workspace = workspace_dir or get_path_service().get_workspace_dir()
        self.path = self.workspace / DOUBTS_PATH
        self.courses = CourseService(self.workspace / "courses")

    def _load(self) -> list[Doubt]:
        if self.path.is_symlink():
            raise OSError("Doubt records must be stored inside the workspace.")
        try:
            raw = json.loads(read_text(self.path))
        except FileNotFoundError:
            return []
        except (json.JSONDecodeError, UnicodeError) as exc:
            raise OSError("Invalid doubt records.") from exc
        if (
            not isinstance(raw, dict)
            or raw.get("version") != 1
            or not isinstance(raw.get("items"), list)
        ):
            raise OSError("Invalid doubt records.")
        try:
            return [Doubt(**row) for row in raw["items"]]
        except TypeError as exc:
            raise OSError("Invalid doubt records.") from exc

    def _require_course(self, course_id: str) -> StudyCourse:
        try:
            course = self.courses.get(course_id)
        except CourseNotFoundError as exc:
            raise DoubtNotFoundError from exc
        if course.id != course_id:
            raise DoubtNotFoundError
        return course

    def _write(self, rows: list[Doubt]) -> None:
        atomic_write_json(self.path, {"version": 1, "items": [asdict(row) for row in rows]})

    def list(self, *, course_id: str | None = None) -> list[Doubt]:
        if course_id is None:
            visible = {course.id for course in self.courses.list_courses()}
        else:
            visible = {self._require_course(course_id).id}
        rows = [row for row in self._load() if row.course_id in visible]
        return sorted(rows, key=lambda row: (-row.updated_at, row.id))

    def get(self, doubt_id: str, *, course_id: str | None = None) -> Doubt:
        for row in self._load():
            if row.id == doubt_id and (course_id is None or course_id == row.course_id):
                self._require_course(row.course_id)
                return row
        raise DoubtNotFoundError

    def has_records(self, course_id: str) -> bool:
        return any(row.course_id == course_id for row in self._load())

    def create(self, *, course_id: str, text: str) -> Doubt:
        text = text.strip()
        if not text or len(text) > MAX_DOUBT_LENGTH:
            raise ValueError("Write a question within the allowed length.")
        with study_data_lock(self.workspace):
            if self._require_course(course_id).status == "archived":
                raise DoubtConflictError("Restore this space before adding a question.")
            rows = self._load()
            now = time.time()
            row = Doubt(uuid4().hex, course_id, text, False, 1, now, now)
            self._write([*rows, row])
        return row

    def set_resolved(
        self, doubt_id: str, *, resolved: bool, revision: int, course_id: str | None = None
    ) -> Doubt:
        with study_data_lock(self.workspace):
            rows = self._load()
            for index, row in enumerate(rows):
                if row.id != doubt_id or (course_id is not None and row.course_id != course_id):
                    continue
                self._require_course(row.course_id)
                if row.resolved == resolved:
                    return row
                if row.revision != revision:
                    raise DoubtConflictError("This question changed. Reload it and try again.")
                updated = replace(
                    row, resolved=resolved, revision=row.revision + 1, updated_at=time.time()
                )
                rows[index] = updated
                self._write(rows)
                return updated
        raise DoubtNotFoundError


def read_doubt(doubt_id: str, *, course_id: str | None = None) -> Doubt:
    """Look up a private question in the request's workspace."""
    return DoubtStore().get(doubt_id, course_id=course_id)


def course_has_doubts(course_id: str, *, workspace_dir: Path | None = None) -> bool:
    return DoubtStore(workspace_dir).has_records(course_id)


def doubt_views(rows: list[Doubt], *, candidates: list[Doubt] | None = None) -> list[dict]:
    """Find related earlier questions and titles/keywords from originals that still verify.

    Matches are derived at read time so replacing an uploaded file cannot
    leave a saved question pointing to the old version. They are suggestions
    for where to look, not evidence about an answer or a mastery judgment.
    """
    if not rows:
        return []
    active_courses = {row.course_id for row in rows if not row.resolved}
    if not active_courses:
        return [{**asdict(row), "matches": [], "related_questions": []} for row in rows]
    older_by_course: dict[str, list[tuple[Doubt, set[str]]]] = {
        course_id: [] for course_id in active_courses
    }
    for candidate in candidates if candidates is not None else DoubtStore().list():
        if candidate.course_id in older_by_course:
            older_by_course[candidate.course_id].append((candidate, token_set(candidate.text)))
    materials = get_course_material_service()
    by_course = {course_id: materials.list_materials(course_id) for course_id in active_courses}
    checked: dict[tuple[str, str, str, str], bool] = {}
    result = []
    for row in rows:
        question = token_set(row.text)
        ranked = []
        for material in by_course.get(row.course_id, ()) if not row.resolved else ():
            if material.status not in {MATERIAL_READY, MATERIAL_PARTIAL}:
                continue
            for point in material.knowledge_points:
                if point.status == KP_STALE or not point.evidence:
                    continue
                title_hits = question & token_set(point.title)
                keyword_hits = question & token_set(" ".join(point.terms))
                if title_hits or keyword_hits:
                    score = 2 * len(title_hits) + len(keyword_hits)
                    ranked.append(
                        (
                            score,
                            material.id,
                            point.id,
                            material,
                            point,
                            "title" if title_hits else "keyword",
                        )
                    )
        matches = []
        for _, _, _, material, point, matched_by in sorted(
            ranked, key=lambda item: (-item[0], item[1], item[2])
        ):
            key = (row.course_id, material.id, material.version, point.id)
            if key not in checked:
                try:
                    probe = materials.read_evidence(
                        row.course_id, point.id, material_id=material.id, version=material.version
                    )
                    checked[key] = probe.get("stale") is False and probe.get("reason") == "ok"
                except MaterialNotFoundError:
                    checked[key] = False
            if not checked[key]:
                continue
            matches.append(
                {
                    "point_id": point.id,
                    "material_id": material.id,
                    "title": point.title,
                    "filename": material.filename,
                    "page": point.evidence[0].page,
                    "page_kind": material.page_kind,
                    "version": material.version,
                    "matched_by": matched_by,
                }
            )
            if len(matches) == MAX_MATCHES:
                break
        older = []
        if not row.resolved:
            for candidate, keywords in older_by_course[row.course_id]:
                if candidate.created_at >= row.created_at:
                    continue
                overlap = question & keywords
                if not overlap:
                    continue
                score = len(overlap) / len(question | keywords)
                if (len(overlap) >= 2 and score >= 0.14) or (
                    score >= 0.35 and any(len(word) >= 6 for word in overlap)
                ):
                    older.append((score, candidate))
        older.sort(key=lambda match: (-match[0], -match[1].created_at, match[1].id))
        result.append(
            {
                **asdict(row),
                "matches": matches,
                "related_questions": [
                    {"id": candidate.id, "text": candidate.text}
                    for _, candidate in older[:MAX_RELATED_QUESTIONS]
                ],
            }
        )
    return result
