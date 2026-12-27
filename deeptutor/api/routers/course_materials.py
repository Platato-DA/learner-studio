"""Courseware endpoints: import, per-page status, knowledge points, evidence.

Every response here answers a question a student can check against the file they
uploaded: which pages were read, what each knowledge point said, and where in
the original it said it. Reading a quote is a second, server-side permission and
version check rather than a client trust exercise — the browser never supplies
the quoted text.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from pathlib import Path
import shutil
import tempfile

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import UUID4, BaseModel, Field, StrictBool, ValidationError, field_validator

from deeptutor.api.utils.http_headers import file_headers
from deeptutor.services.course_humanities import HumanitiesAnalysisRequest, analyze_source
from deeptutor.services.course_materials import (
    MAX_MATERIAL_BYTES,
    CourseMaterialError,
    CourseMaterialService,
    MaterialConfirmationRequiredError,
    MaterialConflictError,
    MaterialNotFoundError,
    MaterialRejectedError,
    get_course_material_service,
)
from deeptutor.services.course_materials.extract import (
    MaterialExtractionError,
    render_pdf_page_jpeg,
)
from deeptutor.services.course_source_spans import read_source_page, read_span_evidence
from deeptutor.services.courses import (
    CourseNameConflictError,
    CourseNotFoundError,
    get_course_service,
)
from deeptutor.services.learning_data import course_tombstoned
from deeptutor.services.llm.exceptions import LLMConfigError, LLMError
from deeptutor.services.study_backup.locking import study_data_lock

logger = logging.getLogger(__name__)

router = APIRouter()


class ConfirmPointRequest(BaseModel):
    """Record that the student checked one point against the original."""

    confirmed: bool = True
    #: The alignment version the student was looking at. A mismatch means the
    #: syllabus or the file changed under the open page.
    alignment_version: str = Field(default="", max_length=32)


class SearchRequest(BaseModel):
    """A question to answer from this course's own materials."""

    question: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=6, ge=1, le=6)


class RealignRequest(BaseModel):
    """Re-run syllabus matching, optionally against an explicit unit list."""

    units: list[dict[str, object]] | None = None


def _rejection_detail(exc: "MaterialRejectedError") -> dict[str, object]:
    """Machine-readable rejection: a stable code plus the English debug message."""
    detail: dict[str, object] = {"code": exc.code or "rejected", "message": str(exc)}
    detail.update(exc.params)
    return detail


#: Uploads cross the API boundary in bounded pieces. 25 MiB is small enough to
#: be practical on a student machine but large enough that `await file.read()`
#: would needlessly multiply the memory peak across concurrent uploads.
UPLOAD_CHUNK_BYTES = 1024 * 1024


async def _spool_upload(file: UploadFile) -> Path:
    """Write one multipart upload to a temporary file in bounded chunks.

    The final read asks for at most one byte beyond the remaining allowance,
    so an oversized body is rejected as soon as byte 26,214,401 is seen. The
    partial spool is unlinked before the structured ``file_too_large``
    rejection reaches the endpoint's error mapping.
    """
    handle = tempfile.NamedTemporaryFile(mode="wb", prefix="course-material-upload-", delete=False)
    temporary = Path(handle.name)
    total = 0
    try:
        with handle:
            while True:
                remaining = MAX_MATERIAL_BYTES - total
                chunk = await file.read(min(UPLOAD_CHUNK_BYTES, remaining + 1))
                if not chunk:
                    break
                if total + len(chunk) > MAX_MATERIAL_BYTES:
                    raise MaterialRejectedError(
                        f"File is larger than {MAX_MATERIAL_BYTES // (1024 * 1024)} MiB.",
                        code="file_too_large",
                        params={"max_bytes": MAX_MATERIAL_BYTES},
                    )
                handle.write(chunk)
                total += len(chunk)
    except BaseException:
        # A disconnected client cancels the endpoint task mid-read; the partial
        # spool must not outlive the upload either way.
        temporary.unlink(missing_ok=True)
        raise
    return temporary


def _discard_spool(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not remove temporary course-material upload %s", path)


def _units_for(course_id: str) -> list[dict[str, object]]:
    """The course's current syllabus, in the shape the matcher expects."""
    try:
        course = get_course_service().get(course_id)
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Course not found") from exc
    return [unit.to_dict() for unit in course.syllabus]


def _material_payload(material) -> dict[str, object]:
    return material.to_dict()


def _job_payload(job) -> dict[str, object]:
    return job.to_dict()


def _import_new_course(spool: Path, filename: str, course_id: str, name: str, color: str) -> dict:
    def existing_receipt(version: str) -> dict | None:
        try:
            course = courses.get(course_id)
        except CourseNotFoundError:
            if course_tombstoned(course_id, workspace):
                raise HTTPException(status_code=409, detail={"code": "initial_import_deleted"})
            return None
        for material in materials.list_materials(course_id):
            if material.version == version:
                return {"course": course.to_dict(), "material": material.to_dict()}
        raise HTTPException(status_code=409, detail={"code": "initial_import_changed"})

    try:
        courses = get_course_service()
        materials = get_course_material_service()
        workspace = courses.root.parent
        with spool.open("rb") as original:
            version = hashlib.file_digest(original, "sha256").hexdigest()
        with study_data_lock(workspace):
            receipt = existing_receipt(version)
            if receipt is not None:
                return receipt
        with tempfile.TemporaryDirectory(prefix="course-material-preview-") as temporary:
            staged = CourseMaterialService(
                root=Path(temporary) / "course-materials", reconcile=False
            )
            material = staged.import_material_from_path(
                course_id, filename=filename, source_path=spool, background=False
            )
            # An image-only scan is still a valid original. Keep its existing
            # read status and guidance for extracting text, and accept partial reads.
            if (
                material.status not in {"ready", "partial", "awaiting_vision"}
                and material.reason != "image_only"
            ):
                return {"course": None, "material": material.to_dict()}
            with study_data_lock(workspace):
                receipt = existing_receipt(version)
                if receipt is not None:
                    return receipt
                target = materials.course_directory(course_id)
                target.mkdir(parents=True, exist_ok=False)
                try:
                    shutil.copytree(staged.course_directory(course_id), target, dirs_exist_ok=True)
                    course = courses.create(name=name, color=color, _initial_import_id=course_id)
                except Exception:
                    # The directory is ours and inaccessible via the course
                    # registry until its atomic write succeeds. Preserve it
                    # if that write committed but its receipt was interrupted.
                    try:
                        courses.get(course_id)
                    except CourseNotFoundError:
                        shutil.rmtree(target)
                    raise
            return {"course": course.to_dict(), "material": material.to_dict()}
    except CourseNameConflictError as exc:
        raise HTTPException(status_code=409, detail={"code": "course_name_conflict"}) from exc
    except MaterialRejectedError as exc:
        raise HTTPException(status_code=400, detail=_rejection_detail(exc)) from exc
    except (CourseMaterialError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        _discard_spool(spool)


@router.post("/import")
async def import_new_course(
    request_id: UUID4 = Form(...),
    name: str = Form(..., min_length=1, max_length=60),
    color: str = Form(default="", max_length=20),
    file: UploadFile = File(...),
) -> dict:
    """Read a first file before publishing its course to the workspace."""
    try:
        spool = await _spool_upload(file)
    except MaterialRejectedError as exc:
        raise HTTPException(status_code=400, detail=_rejection_detail(exc)) from exc
    finally:
        await file.close()
    return await asyncio.shield(
        asyncio.to_thread(
            _import_new_course, spool, file.filename or "", f"course_{request_id.hex}", name, color
        )
    )


@router.get("/{course_id}/materials")
async def list_course_materials(course_id: str) -> dict[str, object]:
    """Every original bound to this course, with what this machine can read."""
    try:
        get_course_service().get(course_id)
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Course not found") from exc
    service = get_course_material_service()
    materials = service.list_materials(course_id)
    return {
        "materials": [_material_payload(material) for material in materials],
        "capability": service.capability_report(),
    }


@router.post("/{course_id}/materials")
async def import_course_material(
    course_id: str,
    file: UploadFile = File(...),
    confirm_replace_form: bool = Form(default=False, alias="confirm_replace"),
    confirm_replace_query: bool = Query(default=False, alias="confirm_replace"),
) -> dict[str, object]:
    """Store one original and start reading it.

    The upload is accepted and answered immediately: parsing a 40-page PDF is a
    background job, and an import that blocks the request teaches the student
    that the page is broken.
    """
    units = _units_for(course_id)
    service = get_course_material_service()
    spool: Path | None = None
    try:
        spool = await _spool_upload(file)
        material = service.import_material_from_path(
            course_id,
            filename=file.filename or "",
            source_path=spool,
            units=units,
            confirm_replace=confirm_replace_form or confirm_replace_query,
        )
    except MaterialConfirmationRequiredError as exc:
        raise HTTPException(status_code=409, detail=exc.detail()) from exc
    except MaterialRejectedError as exc:
        raise HTTPException(status_code=400, detail=_rejection_detail(exc)) from exc
    except CourseMaterialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        if spool is not None:
            _discard_spool(spool)
        await file.close()
    job = service.get_job(course_id, material.id)
    return {"material": _material_payload(material), "job": _job_payload(job)}


@router.get("/{course_id}/materials/removed")
async def list_removed_course_materials(course_id: str) -> dict[str, object]:
    _units_for(course_id)
    items = get_course_material_service().list_removed_materials(course_id)
    return {"items": [_material_payload(item) for item in items]}


@router.get("/{course_id}/materials/{material_id}")
async def read_course_material(course_id: str, material_id: str) -> dict[str, object]:
    """One material: page tally, chapters, knowledge points and job state."""
    service = get_course_material_service()
    try:
        material, job = service.get_material_with_job(course_id, material_id)
    except MaterialNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Material not found") from exc
    return {"material": _material_payload(material), "job": _job_payload(job)}


@router.get("/{course_id}/materials/{material_id}/job")
async def read_material_job(course_id: str, material_id: str) -> dict[str, object]:
    """Progress for the parse, addressable by the task id the client kept."""
    try:
        job = get_course_material_service().get_job(course_id, material_id)
    except MaterialNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Material not found") from exc
    return {"job": _job_payload(job)}


@router.get("/{course_id}/materials/{material_id}/pages")
async def list_material_pages(course_id: str, material_id: str) -> dict[str, object]:
    """Which pages were read, and why the others were not."""
    try:
        return get_course_material_service().page_summaries(course_id, material_id)
    except MaterialNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Material not found") from exc


@router.get("/{course_id}/materials/{material_id}/pages/{page_number}")
async def read_material_page(
    course_id: str, material_id: str, page_number: int
) -> dict[str, object]:
    """The stored text of one page, plus how trustworthy reading it is."""
    try:
        return get_course_material_service().page_text(
            course_id, material_id, page_number, recover_slide_body=True
        )
    except MaterialNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Page not found") from exc


class PageVisionRequest(BaseModel):
    vision_recipient: str = Field(pattern=r"^[0-9a-f]{64}$")
    version: str = Field(pattern=r"^[0-9a-f]{64}$")
    #: Reading a page with a vision model sends that page's image to the
    #: configured provider, so the request is only meaningful when the student
    #: just confirmed the dialog that names the model. The field is required
    #: and must be JSON ``true``: a missing, false or merely truthy value is a
    #: client bug (or a caller who never showed the confirmation), not a
    #: consent, and fails validation before any byte leaves the machine.
    #: ``StrictBool`` because ``Literal[True]`` still accepts the integer 1.
    confirmed_by_user: StrictBool

    @field_validator("confirmed_by_user")
    @classmethod
    def _vision_read_must_be_confirmed(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("the vision read must be confirmed by the user")
        return value


@router.post("/{course_id}/materials/{material_id}/pages/{page_number}/vision-read")
def read_pdf_page_with_vision(
    course_id: str, material_id: str, page_number: int, body: PageVisionRequest
) -> dict[str, object]:
    try:
        get_course_service().get(course_id)
        material, page = get_course_material_service().read_page_with_vision(
            course_id,
            material_id,
            page_number,
            version=body.version,
            vision_recipient=body.vision_recipient,
        )
    except (CourseNotFoundError, MaterialNotFoundError) as exc:
        raise HTTPException(status_code=404, detail="PDF page not found") from exc
    except MaterialConflictError as exc:
        raise HTTPException(
            status_code=409, detail={"code": exc.code or "version_conflict"}
        ) from exc
    except MaterialExtractionError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.reason}) from exc
    return {"material": _material_payload(material), "page": page.to_dict()}


@router.get("/{course_id}/materials/{material_id}/pages/{page_number}/image")
def pdf_page_image(
    course_id: str,
    material_id: str,
    page_number: int,
    version: str = Query(pattern=r"^[0-9a-f]{64}$"),
) -> Response:
    try:
        get_course_service().get(course_id)
        filename, source = get_course_material_service().read_original(
            course_id, material_id, version=version
        )
        if not filename.lower().endswith(".pdf"):
            raise MaterialNotFoundError(material_id)
        jpeg = render_pdf_page_jpeg(source, page_number=page_number)
    except (CourseNotFoundError, MaterialNotFoundError) as exc:
        raise HTTPException(status_code=404, detail="PDF page not found") from exc
    except MaterialConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except MaterialExtractionError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.reason}) from exc
    return Response(
        jpeg,
        media_type="image/jpeg",
        headers={
            **file_headers(f"page-{page_number}.jpg", download=True),
            "Cache-Control": "no-store",
        },
    )


@router.get("/{course_id}/humanities/{material_id}/reading")
def read_humanities_page(
    course_id: str,
    material_id: str,
    version: str = Query(pattern=r"^[0-9a-f]{64}$"),
    page: int = Query(ge=1),
    offset: int = Query(default=0, ge=0),
) -> dict[str, object]:
    try:
        return read_source_page(course_id, material_id, version=version, page=page, offset=offset)
    except MaterialNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Page not found") from exc
    except MaterialConflictError as exc:
        raise HTTPException(status_code=409, detail="The original file has changed.") from exc


@router.post("/{course_id}/humanities/analysis")
async def analyze_humanities_source(
    course_id: str, body: HumanitiesAnalysisRequest
) -> dict[str, object]:
    try:
        return await analyze_source(course_id, body)
    except (MaterialNotFoundError, CourseNotFoundError) as exc:
        raise HTTPException(status_code=404, detail="Source not found") from exc
    except MaterialConflictError as exc:
        raise HTTPException(status_code=409, detail="The original file has changed.") from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=403, detail="A study model is unavailable for this account."
        ) from exc
    except LLMConfigError as exc:
        raise HTTPException(
            status_code=503, detail="Set up a study model to analyze this source."
        ) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="The study model timed out.") from exc
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail="The model response did not match the study-card format. Try again.",
        ) from exc
    except LLMError as exc:
        raise HTTPException(
            status_code=502,
            detail="The study model could not complete the analysis. Try again.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get(
    "/{course_id}/materials/{material_id}/original",
    response_class=Response,
    responses={
        200: {
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            }
        }
    },
)
def download_course_material(
    course_id: str,
    material_id: str,
    version: str = Query(pattern=r"^[0-9a-f]{64}$"),
) -> Response:
    """Download the exact, current original named by the source card."""
    try:
        get_course_service().get(course_id)
        filename, data = get_course_material_service().read_original(
            course_id, material_id, version=version
        )
    except (CourseNotFoundError, MaterialNotFoundError) as exc:
        raise HTTPException(status_code=404, detail="Original file not found") from exc
    except MaterialConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return Response(
        data,
        media_type="application/octet-stream",
        headers={
            **file_headers(filename, download=True),
            "Cache-Control": "no-store",
        },
    )


@router.post("/{course_id}/materials/{material_id}/retry")
async def retry_course_material(
    course_id: str,
    material_id: str,
    use_vision: bool = False,
    version: str | None = None,
    vision_recipient: str | None = Query(None, pattern=r"^[0-9a-f]{64}$"),
) -> dict[str, object]:
    """Read the stored original again — never a second upload of the same name."""
    units = _units_for(course_id)
    service = get_course_material_service()
    try:
        material = service.retry(
            course_id,
            material_id,
            units=units,
            use_vision=use_vision,
            version=version,
            vision_recipient=vision_recipient,
        )
        job = service.get_job(course_id, material_id)
    except MaterialNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Material not found") from exc
    except MaterialConflictError as exc:
        raise HTTPException(
            status_code=409, detail={"code": exc.code} if exc.code else str(exc)
        ) from exc
    except MaterialExtractionError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.reason}) from exc
    return {"material": _material_payload(material), "job": _job_payload(job)}


@router.put("/{course_id}/materials/{material_id}/original")
async def replace_course_material(
    course_id: str,
    material_id: str,
    file: UploadFile = File(...),
    expected_version: str | None = Query(default=None, pattern=r"^[0-9a-f]{64}$"),
) -> dict[str, object]:
    """Swap the file behind a material; everything derived from it is discarded."""
    units = _units_for(course_id)
    service = get_course_material_service()
    spool: Path | None = None
    try:
        spool = await _spool_upload(file)
        service.replace_original_from_path(
            course_id,
            material_id,
            filename=file.filename or "",
            source_path=spool,
            units=units,
            expected_version=expected_version,
        )
        material, job = service.get_material_with_job(course_id, material_id)
    except MaterialNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Material not found") from exc
    except MaterialRejectedError as exc:
        raise HTTPException(status_code=400, detail=_rejection_detail(exc)) from exc
    except MaterialConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    finally:
        if spool is not None:
            _discard_spool(spool)
        await file.close()
    return {"material": _material_payload(material), "job": _job_payload(job)}


@router.delete("/{course_id}/materials/{material_id}")
async def delete_course_material(course_id: str, material_id: str) -> dict[str, object]:
    try:
        get_course_material_service().delete_material(course_id, material_id)
    except MaterialNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Material not found") from exc
    except MaterialConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"deleted": material_id}


@router.post("/{course_id}/materials/{material_id}/restore")
async def restore_course_material(course_id: str, material_id: str) -> dict[str, object]:
    _units_for(course_id)
    try:
        material = get_course_material_service().restore_material(course_id, material_id)
    except MaterialNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Material not found") from exc
    except MaterialConflictError as exc:
        raise HTTPException(
            status_code=409, detail={"code": exc.code or "restore_conflict", "message": str(exc)}
        ) from exc
    return {"material": _material_payload(material)}


@router.post("/{course_id}/materials/{material_id}/realign")
async def realign_course_material(
    course_id: str, material_id: str, payload: RealignRequest | None = None
) -> dict[str, object]:
    """Re-match cached knowledge points after the syllabus changed."""
    units = payload.units if payload and payload.units is not None else _units_for(course_id)
    service = get_course_material_service()
    try:
        material = service.realign(course_id, material_id, units)
    except MaterialNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Material not found") from exc
    except MaterialConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"material": _material_payload(material)}


@router.post("/{course_id}/materials/{material_id}/points/{point_id}/confirm")
async def confirm_knowledge_point(
    course_id: str,
    material_id: str,
    point_id: str,
    payload: ConfirmPointRequest,
) -> dict[str, object]:
    """Mark one point as checked by the student, or take that back."""
    service = get_course_material_service()
    try:
        material = service.confirm_point(
            course_id,
            material_id,
            point_id,
            confirmed=payload.confirmed,
            expected_alignment_version=payload.alignment_version,
        )
    except MaterialNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Knowledge point not found") from exc
    except MaterialConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"material": _material_payload(material)}


@router.get("/{course_id}/points/{point_id}/evidence")
def read_point_evidence(
    course_id: str,
    point_id: str,
    version: str | None = Query(default=None, max_length=64),
) -> dict[str, object]:
    """Copy the cited quote out of the stored page and re-verify it."""
    try:
        if point_id.startswith("span_"):
            return read_span_evidence(course_id, point_id, version=version)
        return get_course_material_service().read_evidence(course_id, point_id, version=version)
    except MaterialNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Knowledge point not found") from exc


@router.post("/{course_id}/search")
def search_course_materials(course_id: str, body: SearchRequest) -> dict[str, object]:
    """Find the passages in this course that can answer a question.

    Empty passages are a first-class result: the study loop must be able to say
    "nothing in your materials covers this" instead of answering from nowhere.
    """
    service = get_course_material_service()
    try:
        return service.search(course_id, body.question, limit=body.limit)
    except CourseMaterialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
