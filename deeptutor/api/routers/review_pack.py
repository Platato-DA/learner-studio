"""Two reads: what a review pack would contain, and the pack itself.

The preview exists so the student sees the range before anything leaves the
account — the same materials, points and attempts the pack will carry, counted.
Nothing here writes.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from deeptutor.api.routers.auth import require_learning_surface
from deeptutor.api.utils.http_headers import content_disposition
from deeptutor.services.course_materials.service import CourseMaterialError
from deeptutor.services.courses import CourseNotFoundError
from deeptutor.services.review_pack import (
    FORMAT_CSV,
    FORMAT_MARKDOWN,
    FORMATS,
    build_pack,
    render_pack,
)

router = APIRouter()


@router.get("/review-pack/{course_id}")
async def preview_review_pack(
    course_id: str,
    _user=Depends(require_learning_surface),
) -> dict:
    """Count what the export would contain, without producing the file."""

    try:
        pack = build_pack(course_id)
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="course not found") from exc
    except CourseMaterialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "course_id": pack["course_id"],
        "course_name": pack["course_name"],
        "counts": pack["counts"],
        "materials": [
            {
                "filename": row["filename"],
                "page_count": row["page_count"],
                "coverage": row["coverage"],
            }
            for row in pack["materials"]
        ],
        # The preview is what the student reads before downloading; the sprint
        # belongs to that read, not only to the file.
        "sprint": pack["sprint"],
        "formats": list(FORMATS),
    }


@router.get("/review-pack/{course_id}/download")
async def download_review_pack(
    course_id: str,
    format: str = Query(default=FORMAT_MARKDOWN, max_length=8),
    _user=Depends(require_learning_surface),
):
    """The pack itself, in a format a student can open without this product."""

    if format not in (FORMAT_MARKDOWN, FORMAT_CSV):
        raise HTTPException(status_code=400, detail="unsupported format")
    try:
        pack = build_pack(course_id)
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="course not found") from exc
    except CourseMaterialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    content, media_type, filename = render_pack(pack, format)
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": content_disposition(filename, disposition="attachment")},
    )
