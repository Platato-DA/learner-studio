"""The sample course an empty workspace starts from.

The courseware is written here, not shipped as a binary: two short pages on the
same idea in both languages, so the first run exercises the real import path —
parse, per-page status, knowledge points, dialogue with citations — and the
student can delete it like any other course.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Sequence

from deeptutor.services.course_materials.service import (
    CourseMaterialService,
    MaterialNotFoundError,
    get_course_material_service,
)
from deeptutor.services.course_materials.types import CourseMaterial
from deeptutor.services.courses import (
    CourseNameConflictError,
    CourseNotFoundError,
    CourseService,
    StudyCourse,
    get_course_service,
)
from deeptutor.services.file_io import atomic_write_json
from deeptutor.services.learner_doubts import course_has_doubts
from deeptutor.services.sample_space_assets import SAMPLE_SPACES, SampleSpaceKey, SampleSpaceSource
from deeptutor.services.study_backup.locking import study_data_lock
from deeptutor.services.study_pages import StudyPageError, course_has_study_pages

SAMPLE_FILENAME = "sample-why-the-sky-is-blue.pdf"
SAMPLE_COURSE_NAME = "示例课程 · Why the sky is blue"
SAMPLE_DESCRIPTION = (
    "产品内置的原创示例，用来走一遍导入、知识点、提问与自测。学习记录与真实课程分开标识，"
    "随时可以删除。Original built-in sample courseware."
)

_EN_PAGE = (
    "Why the sky is blue",
    [
        "Sunlight arrives as a mixture of every visible wavelength.",
        "Air molecules scatter short wavelengths much more strongly than long ones.",
        "Blue light is scattered across the whole sky, which is why it reaches your eye from every direction.",
    ],
)

_ZH_PAGE = (
    "为什么天空是蓝色的",
    [
        "阳光是各种可见波长的混合。",
        "空气分子对短波的散射远强于长波。",
        "蓝光被散射到整个天空，所以从任何方向都能进入眼睛。",
    ],
)

_SYLLABUS = [
    {
        "id": "sample-scattering",
        "title": "散射与颜色 · Scattering and colour",
        "topics": ["瑞利散射", "波长与散射强度"],
        "weight": 60,
        "source": "template",
    },
    {
        "id": "sample-limits",
        "title": "适用范围 · Where the model stops",
        "topics": ["大颗粒", "日落与散射路径"],
        "weight": 40,
        "source": "template",
    },
]


def _page(doc, title: str, lines: Sequence[str], *, font: str = "") -> None:
    """One page of text; MuPDF carries built-in CJK fonts, the page does not."""

    page = doc.new_page()
    extra = {"fontname": font} if font else {}
    page.insert_text((72, 96), title, fontsize=18, **extra)
    y = 140.0
    for line in lines:
        page.insert_text((72, y), line, fontsize=11, **extra)
        y += 22.0


def _deterministic_pdf_bytes(doc: Any) -> bytes:
    """Serialize with a fixed trailer ID so equal documents are byte-identical.

    MuPDF otherwise mints a random ``/ID`` on save, serializing it as hex or
    as an escaped literal string depending on the random bytes, which changes
    both the trailer and the total length between otherwise identical
    documents. Presetting the trailer ID (xref -1) and saving with
    ``no_new_id`` keeps the existing ID instead of minting a new one.
    """

    doc.xref_set_key(
        -1,
        "ID",
        "[<00000000000000000000000000000000><00000000000000000000000000000000>]",
    )
    return doc.tobytes(no_new_id=True, deflate=True)


def build_sample_pdf() -> bytes:
    """Two pages, one per language, generated deterministically."""

    import fitz  # imported lazily: only the sample needs it

    with fitz.open() as doc:
        _page(doc, *_EN_PAGE)
        _page(doc, *_ZH_PAGE, font="china-ss")
        return _deterministic_pdf_bytes(doc)


def sample_syllabus() -> list[dict[str, object]]:
    return [dict(unit) for unit in _SYLLABUS]


def create_sample_course(*, courses=None, materials=None) -> dict[str, object]:
    """Create the sample course, its outline and its courseware in one call.

    Runs through the same services a student would use, so the result carries
    real per-page status and real knowledge points instead of canned ones.
    """

    if courses is None:
        courses = get_course_service()
    if materials is None:
        materials = get_course_material_service()

    name = SAMPLE_COURSE_NAME
    existing = {course.name for course in courses.list_courses()}
    suffix = 2
    while name in existing:
        name = f"{SAMPLE_COURSE_NAME} ({suffix})"
        suffix += 1

    course = courses.create(name=name, description=SAMPLE_DESCRIPTION)
    course = courses.set_syllabus(course.id, sample_syllabus())
    material = materials.import_material(
        course.id,
        filename=SAMPLE_FILENAME,
        data=build_sample_pdf(),
        units=[
            {
                "id": unit.id,
                "title": unit.title,
                "weight": unit.weight,
                "exam_date": unit.exam_date,
            }
            for unit in course.syllabus
        ],
        background=False,
    )
    if material.status in {"failed", "interrupted"}:
        materials.retry(course.id, material.id, background=False)
        material = materials.get_material(course.id, material.id)

    return _course_result(course, material)


def _course_result(course: StudyCourse, material: CourseMaterial) -> dict[str, object]:
    return {
        "course": {"id": course.id, "name": course.name, "description": course.description},
        "material": {
            "id": material.id,
            "filename": material.filename,
            "status": material.status,
            "page_count": material.page_count,
            "counts": material.counts,
            "knowledge_points": len(material.knowledge_points),
            "units": len(material.units),
        },
        "syllabus": [
            {"id": unit.id, "title": unit.title, "weight": unit.weight} for unit in course.syllabus
        ],
    }


class SampleSpaceError(Exception):
    """A sample operation cannot safely continue against its saved data."""


def _sample_pdf(source: SampleSpaceSource) -> bytes:
    import fitz

    with fitz.open() as doc:
        for language, title, lines in source.pages:
            _page(doc, title, lines, font="china-ss" if language == "zh" else "")
        doc.set_toc([[1, title, number] for number, (_, title, _) in enumerate(source.pages, 1)])
        doc.set_metadata({"title": source.title["en"], "author": "learner studio"})
        return _deterministic_pdf_bytes(doc)


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _fingerprint(value: dict[str, object]) -> str:
    return _sha(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8"))


def _course_identity(course: StudyCourse) -> str:
    return _fingerprint(
        {
            name: value
            for name, value in course.to_dict().items()
            if name not in {"updated_at", "syllabus"}
        }
    )


def _sample_units(source: SampleSpaceSource) -> list[dict[str, Any]]:
    return [
        {"id": unit_id, "title": title, "topics": list(topics), "source": "template"}
        for unit_id, title, topics in source.syllabus
    ]


def _uses_sample_units(course: StudyCourse, units: list[dict[str, Any]]) -> bool:
    return len(course.syllabus) == len(units) and all(
        {key: getattr(stored, key) for key in unit} == unit
        and not stored.covered
        and stored.weight is None
        and not stored.exam_date
        for stored, unit in zip(course.syllabus, units, strict=True)
    )


class SampleSpaceService:
    """Workspace-local, recoverable sample creation and exact cleanup.

    A server-only registry records ownership. Course names, a student-uploaded
    file with the same bytes and a copied workspace are never taken as proof
    that an entry can be cleared. If the learner builds on a sample it is kept
    as a regular course and the sample slot becomes available again.
    """

    def __init__(
        self, courses: CourseService, materials: CourseMaterialService, *, scope: str | None = None
    ) -> None:
        self.courses = courses
        self.materials = materials
        self.workspace = courses.root.parent
        self.registry = courses.root / "sample-spaces.json"
        self.scope = _sha(f"{scope or ''}:{self.workspace.resolve()}".encode("utf-8"))

    def _load(self) -> dict[str, dict[str, str]]:
        try:
            raw = json.loads(self.registry.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            raise SampleSpaceError("The sample registry could not be read safely.") from exc

        if (
            not isinstance(raw, dict)
            or raw.get("version") != 1
            or not isinstance(raw.get("samples"), dict)
        ):
            raise SampleSpaceError("The sample registry has an unsupported format.")
        if raw.get("scope") != self.scope:
            return {}
        for key, entry in raw["samples"].items():
            if (
                key not in SAMPLE_SPACES
                or not isinstance(entry, dict)
                or not all(isinstance(value, str) for value in entry.values())
                or not re.fullmatch(r"course_[a-f0-9]{12}", entry.get("course_id", ""))
                or not re.fullmatch(r"[a-f0-9]{64}", entry.get("identity", ""))
            ):
                raise SampleSpaceError("The sample registry has an invalid entry.")
        return raw["samples"]

    def _save(self, records: dict[str, dict[str, str]]) -> None:
        atomic_write_json(self.registry, {"version": 1, "scope": self.scope, "samples": records})

    def _get(self, record: dict[str, str] | None) -> StudyCourse | None:
        if record is None:
            return None
        try:
            return self.courses.get(record["course_id"])
        except CourseNotFoundError:
            return None

    def is_original_material(
        self, key: SampleSpaceKey, course_id: str, material: CourseMaterial
    ) -> bool:
        """Only the registered, unchanged handout can open a built-in example."""
        try:
            record = self._load().get(key)
        except SampleSpaceError:
            return False
        return bool(
            record
            and record.get("course_id") == course_id
            and record.get("material_id") == material.id
            and record.get("material_fingerprint") == _fingerprint(material.to_dict())
        )

    def catalog(self) -> list[dict[str, object]]:
        records = self._load()
        samples = []
        for key, source in SAMPLE_SPACES.items():
            course = self._get(records.get(key))
            samples.append(
                {
                    "key": key,
                    "subject_family": source.family,
                    "title": source.title,
                    "description": source.description,
                    "course_id": course.id if course else None,
                }
            )
        return samples

    def _new_course(self, source: SampleSpaceSource) -> StudyCourse:
        title = f"示例 · {source.title['zh']} / {source.title['en']}"
        taken = {course.name.casefold() for course in self.courses.list_courses()}
        for number in range(1, len(taken) + 2):
            name = title if number == 1 else f"{title} ({number})"
            if name.casefold() not in taken:
                return self.courses.create(
                    name=name,
                    description=f"{source.description['zh']} {source.description['en']}",
                    subject_family=source.family,
                )
        raise SampleSpaceError("Could not name the sample learning space.")

    def open(self, key: SampleSpaceKey) -> dict[str, object]:
        source = SAMPLE_SPACES[key]
        with study_data_lock(self.workspace):
            records = self._load()
            entry = records.get(key)
            course = self._get(entry)
            if course is not None and entry is not None and entry.get("material_id"):
                try:
                    material = self.materials.get_material(course.id, entry["material_id"])
                except MaterialNotFoundError as exc:
                    raise SampleSpaceError(
                        "This example's original was removed. Clear the sample slot to open a fresh copy."
                    ) from exc
                return {**_course_result(course, material), "key": key}

            data = _sample_pdf(source)
            if course is None:
                try:
                    course = self._new_course(source)
                except CourseNameConflictError as exc:
                    raise SampleSpaceError(
                        "A course was created at the same time. Please try again."
                    ) from exc
                entry = {"course_id": course.id, "identity": _course_identity(course)}
                records[key] = entry
                self._save(records)
            assert entry is not None
            if _course_identity(course) != entry["identity"]:
                raise SampleSpaceError(
                    "The unfinished example has been edited and can be kept as a regular course."
                )

            units = _sample_units(source)
            if not course.syllabus:
                course = self.courses.set_syllabus(course.id, units)
            elif not _uses_sample_units(course, units):
                raise SampleSpaceError("The example's outline was edited after setup began.")

            material = self._prepare_original(course, source, data)
            if material.status != "ready" or not material.knowledge_points:
                raise SampleSpaceError(
                    "The example could not be read locally. Please try opening it again."
                )
            entry.update(
                {
                    "material_id": material.id,
                    "course_fingerprint": _fingerprint(course.to_dict()),
                    "material_fingerprint": _fingerprint(material.to_dict()),
                }
            )
            self._save(records)
            return {**_course_result(course, material), "key": key}

    def _prepare_original(
        self, course: StudyCourse, source: SampleSpaceSource, data: bytes
    ) -> CourseMaterial:
        saved = self.materials.list_materials(course.id)
        units = [unit.to_dict() for unit in course.syllabus]
        if not saved:
            return self.materials.import_material(
                course.id, filename=source.filename, data=data, units=units, background=False
            )
        version = _sha(data)
        if len(saved) != 1 or saved[0].version != version or saved[0].filename != source.filename:
            raise SampleSpaceError("The unfinished example already has different course materials.")
        material = saved[0]
        if material.status in {"failed", "interrupted"}:
            return self.materials.retry(course.id, material.id, units=units, background=False)
        return material

    def _has_original_only(
        self,
        key: str,
        course: StudyCourse,
        material: CourseMaterial,
    ) -> bool:
        course_dir = self.materials.root / course.id
        material_dir = course_dir / material.id
        original = material_dir / "original.pdf"
        if any(
            path.is_symlink() for path in (self.materials.root, course_dir, material_dir, original)
        ):
            return False
        try:
            if {path.name for path in course_dir.iterdir()} != {"index.json", material.id}:
                return False
            if {path.name for path in material_dir.iterdir()} != {
                "original.pdf",
                "pages.json",
                "job.json",
            }:
                return False
            practice_dir = self.workspace / "course-practice" / course.id
            if practice_dir.exists() or practice_dir.is_symlink():
                return False
            return (
                material.filename == SAMPLE_SPACES[key].filename
                and _sha(original.read_bytes()) == material.version
            )
        except OSError:
            return False

    def clear(self, *, linked_course_ids: set[str]) -> dict[str, list[str]]:
        """Clear only unmodified examples. The API holds the exclusive activity lease."""
        removed: list[str] = []
        retained: list[str] = []
        with study_data_lock(self.workspace):
            records = self._load()
            for key, entry in records.items():
                course = self._get(entry)
                if course is None:
                    continue
                materials = self.materials.list_materials(course.id)
                try:
                    has_study_work = course_has_doubts(
                        course.id, workspace_dir=self.workspace
                    ) or course_has_study_pages(course.id, workspace_dir=self.workspace)
                except (OSError, StudyPageError) as exc:
                    raise SampleSpaceError(
                        "Unable to verify the study records for this space."
                    ) from exc
                if (
                    course.id in linked_course_ids
                    or has_study_work
                    or _fingerprint(course.to_dict()) != entry.get("course_fingerprint")
                    or len(materials) != 1
                    or materials[0].id != entry.get("material_id")
                    or _fingerprint(materials[0].to_dict()) != entry.get("material_fingerprint")
                    or not self._has_original_only(key, course, materials[0])
                ):
                    retained.append(course.id)
                    continue
                self.materials.delete_material(course.id, materials[0].id)
                self.courses.delete(course.id)
                removed.append(course.id)
            if records:
                self._save({})
        return {"removed": removed, "retained": retained}


def get_sample_space_service() -> SampleSpaceService:
    from deeptutor.multi_user.context import get_current_user
    from deeptutor.services.workspace.context import current_workspace_id

    scope = f"{get_current_user().id}:{current_workspace_id()}"
    return SampleSpaceService(get_course_service(), get_course_material_service(), scope=scope)
