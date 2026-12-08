# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Study-course CRUD and session organization endpoints."""

from __future__ import annotations

import asyncio
import logging
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from deeptutor.services.courses import (
    AI_SYLLABUS_SOURCE,
    COURSE_COLORS,
    GOAL_DESCRIPTION_LIMIT,
    MAX_WEEKLY_MINUTES,
    CourseNameConflictError,
    CourseNotFoundError,
    CourseResourceNotFoundError,
    RoadmapConflictError,
    StudyCourse,
    UnknownResourceKindError,
    get_course_service,
)
from deeptutor.services.courses_state import (
    build_course_resource_candidates,
    build_course_state,
)
from deeptutor.services.goal_roadmap import RoadmapDraft, propose_goal_roadmap
from deeptutor.services.llm.exceptions import LLMConfigError, LLMError
from deeptutor.services.session import get_session_store
from deeptutor.services.session.organization import list_all_sessions_snapshot

logger = logging.getLogger(__name__)

router = APIRouter()


class StudyGoalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1, max_length=GOAL_DESCRIPTION_LIMIT)
    deadline: str | None = Field(default=None, max_length=10)
    weekly_minutes: StrictInt | None = Field(default=None, ge=1, le=MAX_WEEKLY_MINUTES)


class CreateCourseRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    description: str = Field(default="", max_length=300)
    color: str = ""
    instructions: str = Field(default="", max_length=4000)
    # A course declares the mode and persona its conversations open in. Settable
    # at creation as well as on edit, so a course made for one way of studying
    # does not have to be created and then immediately reopened to say so.
    default_capability: str = Field(default="", max_length=64)
    default_persona: str = Field(default="", max_length=80)
    kind: Literal["course", "goal"] = "course"
    subject_family: Literal["stem", "humanities", "general"] | None = None
    goal: StudyGoalRequest | None = None


class UpdateCourseRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    description: str | None = Field(default=None, max_length=300)
    color: str | None = None
    instructions: str | None = Field(default=None, max_length=4000)
    default_capability: str | None = None
    default_persona: str | None = None
    status: str | None = None
    kind: Literal["course", "goal"] | None = None
    subject_family: Literal["stem", "humanities", "general"] | None = None
    goal: StudyGoalRequest | None = None


class SyllabusUnitRequest(BaseModel):
    id: str | None = None
    title: str
    topics: list[str] = Field(default_factory=list)
    covered: bool = False
    #: Share of the exam this unit carries. `None` means the student has not
    #: said yet, which the planner keeps distinct from "equal weight".
    weight: float | None = None
    exam_date: str = Field(default="", max_length=10)
    #: Where the row came from: manual entry, an imported outline, or a template.
    source: str = Field(default="manual", max_length=16)


class SetSyllabusRequest(BaseModel):
    units: list[SyllabusUnitRequest]


class UpdateSyllabusUnitRequest(BaseModel):
    covered: bool


class AttachCourseResourceRequest(BaseModel):
    kind: str
    ref_id: str
    label: str = ""


class ProposeRoadmapRequest(BaseModel):
    language: Literal["zh", "en"] = "en"


class ConfirmRoadmapRequest(RoadmapDraft):
    confirmed: StrictBool
    revision: float = Field(gt=0, allow_inf_nan=False)


@router.get("")
async def list_courses() -> dict[str, object]:
    return {
        "courses": [course.to_dict() for course in get_course_service().list_courses()],
        "colors": list(COURSE_COLORS),
    }


@router.post("")
async def create_course(payload: CreateCourseRequest) -> dict[str, object]:
    try:
        course = get_course_service().create(**payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except CourseNameConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"course": course.to_dict()}


# Literal routes must remain above every /{course_id} route. FastAPI matches
# paths in declaration order, so otherwise "resource-candidates" can become a
# course id before this handler gets a chance to run.
@router.get("/resource-candidates")
async def list_resource_candidates() -> dict[str, object]:
    return {"candidates": await build_course_resource_candidates()}


@router.patch("/{course_id}")
async def update_course(course_id: str, payload: UpdateCourseRequest) -> dict[str, object]:
    from deeptutor.services.courses import COURSE_STATUSES

    changes = payload.model_dump(exclude_unset=True)
    status = changes.pop("status", None)
    try:
        if status is not None:
            status = status.strip()
            if status not in COURSE_STATUSES:
                raise ValueError(f"Unknown course status {status!r}; expected active or archived.")
        service = get_course_service()
        if changes or status is None:
            course = service.update(course_id, **changes)
        else:
            course = service.get(course_id)
        if status is not None:
            course = service.set_status(course_id, status)
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Course not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except CourseNameConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"course": course.to_dict()}


@router.put("/{course_id}/syllabus")
async def set_course_syllabus(
    course_id: str,
    payload: SetSyllabusRequest,
) -> dict[str, object]:
    """Replace the syllabus, then re-align course materials against it.

    Merge contract for a unit whose ``id`` matches a stored one: ``covered`` is
    always carried forward — only the checkbox toggles it — while ``weight``,
    ``exam_date`` and ``source`` are carried forward when the request leaves
    them out, and honoured when it sends them. Sending ``weight: null`` or an
    empty ``exam_date`` therefore clears the field explicitly: absent means
    keep, present means set.
    """
    service = get_course_service()
    try:
        course = service.set_syllabus(
            course_id, [unit.model_dump(exclude_unset=True) for unit in payload.units]
        )
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Course not found") from exc
    _realign_materials(course)
    return {"course": course.to_dict()}


@router.post("/{course_id}/roadmap/proposal")
async def propose_roadmap(course_id: str, payload: ProposeRoadmapRequest) -> dict[str, object]:
    """Suggest a self-study route for review without replacing the syllabus."""
    try:
        course = await asyncio.to_thread(get_course_service().get, course_id)
        draft = await propose_goal_roadmap(course, payload.language)
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Learning space not found") from exc
    except RoadmapConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=403, detail="This learning account cannot propose a roadmap."
        ) from exc
    except LLMConfigError as exc:
        raise HTTPException(status_code=503, detail="Set up a model to propose a roadmap.") from exc
    except TimeoutError as exc:
        raise HTTPException(
            status_code=504, detail="The model took too long to suggest a roadmap."
        ) from exc
    except (LLMError, ValueError) as exc:
        raise HTTPException(
            status_code=502, detail="The model could not suggest a usable roadmap."
        ) from exc
    return {
        "revision": course.updated_at,
        "units": [{**unit.model_dump(), "source": AI_SYLLABUS_SOURCE} for unit in draft.units],
    }


@router.post("/{course_id}/roadmap/confirm")
async def confirm_roadmap(course_id: str, payload: ConfirmRoadmapRequest) -> dict[str, object]:
    """Apply the learner's reviewed draft to the existing syllabus."""
    if not payload.confirmed:
        raise HTTPException(status_code=422, detail="Confirm the roadmap before saving it.")
    try:
        course = await asyncio.to_thread(
            get_course_service().confirm_goal_roadmap,
            course_id,
            [unit.model_dump() for unit in payload.units],
            revision=payload.revision,
        )
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Learning space not found") from exc
    except RoadmapConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await asyncio.to_thread(_realign_materials, course)
    return {"course": course.to_dict()}


def _realign_materials(course: StudyCourse) -> None:
    """Re-run point↔unit matching after a syllabus rewrite.

    Realignment replays cached pages only — no re-parsing — and confirmed
    points keep their status. A material that has no readable pages yet simply
    skips; realigning it later works off the same stored pages.
    """
    try:
        from deeptutor.services.course_materials import (
            MaterialConflictError,
            MaterialNotFoundError,
            get_course_material_service,
        )
    except Exception:  # pragma: no cover - courseware stack unavailable
        return
    service = get_course_material_service()
    units = [unit.to_dict() for unit in course.syllabus]
    for material in service.list_materials(course.id):
        try:
            service.realign(course.id, material.id, units)
        except (MaterialConflictError, MaterialNotFoundError):
            continue
        except Exception:  # noqa: BLE001 - one bad material must not fail the save
            logger.warning("realign after syllabus save failed for %s", material.id, exc_info=True)


@router.patch("/{course_id}/syllabus/{unit_id}")
async def update_syllabus_unit(
    course_id: str,
    unit_id: str,
    payload: UpdateSyllabusUnitRequest,
) -> dict[str, object]:
    from deeptutor.services.courses import SyllabusUnitNotFoundError

    try:
        unit = get_course_service().set_unit_covered(course_id, unit_id, payload.covered)
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Course not found") from exc
    except SyllabusUnitNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Syllabus unit not found") from exc
    return {"unit": unit.to_dict()}


@router.post("/{course_id}/resources")
async def attach_course_resource(
    course_id: str,
    payload: AttachCourseResourceRequest,
) -> dict[str, object]:
    try:
        resource = get_course_service().attach_resource(course_id, **payload.model_dump())
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Course not found") from exc
    except UnknownResourceKindError as exc:
        raise HTTPException(status_code=400, detail="Unknown resource kind") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"resource": resource.to_dict()}


@router.delete("/{course_id}/resources/{resource_id}")
async def detach_course_resource(course_id: str, resource_id: str) -> dict[str, object]:
    try:
        get_course_service().detach_resource(course_id, resource_id)
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Course not found") from exc
    except CourseResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Course resource not found") from exc
    return {"deleted": True}


@router.get("/{course_id}/state")
async def get_course_state(course_id: str) -> dict[str, object]:
    try:
        return await build_course_state(course_id)
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Course not found") from exc


@router.delete("/{course_id}")
async def delete_course(course_id: str, delete_materials: bool = False) -> dict[str, object]:
    """Delete a course.

    ``delete_materials`` defaults to ``False`` so pre-existing clients keep the
    historical behavior: uploaded courseware stays on disk under
    ``course-materials/<course_id>/``. Newer clients opt in explicitly, and the
    response reports which behavior ran plus the directory it concerned.
    """
    service = get_course_service()
    try:
        service.get(course_id)
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Course not found") from exc

    materials: dict[str, object] = {"action": "preserved", "count": 0, "path": ""}
    if delete_materials:
        try:
            from deeptutor.services.course_materials import (
                MaterialConflictError,
                get_course_material_service,
            )

            material_service = get_course_material_service()
            result = material_service.delete_course_materials(course_id)
            materials = {
                "action": "deleted",
                "count": int(result.get("deleted") or 0),
                "path": str(result.get("path") or ""),
            }
        except MaterialConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    else:
        try:
            from deeptutor.services.course_materials import get_course_material_service

            material_service = get_course_material_service()
            materials = {
                "action": "preserved",
                "count": len(material_service.list_materials(course_id))
                + len(material_service.list_removed_materials(course_id)),
                "path": str(material_service.course_directory(course_id)),
            }
        except Exception:  # pragma: no cover - courseware stack unavailable
            materials = {"action": "preserved", "count": None, "path": ""}

    # Conversations are not deleted with their course: they become unclassified.
    store = get_session_store()
    sessions = await list_all_sessions_snapshot(store)
    for session in sessions:
        preferences = session.get("preferences") or {}
        if str(preferences.get("course_id") or "") == course_id:
            await store.update_session_preferences(session["session_id"], {"course_id": ""})
    service.delete(course_id)
    return {"deleted": True, "course_id": course_id, "materials": materials}


# -- Course glossary -----------------------------------------------------------


class GlossaryTranslationRequest(BaseModel):
    """One student translation for a term; an empty translation removes it."""

    term: str = Field(min_length=1, max_length=160)
    translation: str = Field(default="", max_length=160)


def _glossary_materials(course_id: str) -> list[object]:
    """The course's materials, for deriving glossary terms."""
    try:
        from deeptutor.services.course_materials import get_course_material_service
    except Exception:  # pragma: no cover - courseware stack unavailable
        return []
    return get_course_material_service().list_materials(course_id)


@router.get("/{course_id}/glossary")
async def read_course_glossary(course_id: str) -> dict[str, object]:
    """Terms the courseware named, merged with the student's translations."""
    try:
        get_course_service().get(course_id)
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Course not found") from exc
    from deeptutor.services.course_glossary import get_course_glossary_service

    return get_course_glossary_service().glossary(course_id, _glossary_materials(course_id))


@router.put("/{course_id}/glossary")
async def update_course_glossary(
    course_id: str,
    payload: GlossaryTranslationRequest,
) -> dict[str, object]:
    """Attach, replace or remove one translation. Suggestions survive realign."""
    try:
        get_course_service().get(course_id)
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Course not found") from exc
    from deeptutor.services.course_glossary import get_course_glossary_service

    try:
        return get_course_glossary_service().set_translation(
            course_id,
            payload.term,
            payload.translation,
            _glossary_materials(course_id),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
