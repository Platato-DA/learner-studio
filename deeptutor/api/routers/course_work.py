"""Coursework draft routes: outline, working copy, gate, submission, export.

The service owns the rules; this module only translates its refusals onto HTTP.
A refused submission is a 400 that still carries the gate, so the client can show
why instead of a bare failure. A stale draft pointer is the task board's own 409.
"""

from __future__ import annotations

import logging
import re
from typing import Annotated
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from deeptutor.api.routers.auth import require_learning_surface
from deeptutor.api.utils.http_headers import FILE_SANDBOX_HEADERS
from deeptutor.services.course_humanities import DraftFeedbackRequest, request_draft_feedback
from deeptutor.services.course_work import (
    CourseWorkError,
    export_markdown,
    history,
    rebase_draft,
    save_draft,
    start_draft,
    state,
    submit,
    submit_ready,
)
from deeptutor.services.courses import CourseNotFoundError
from deeptutor.services.llm.exceptions import LLMConfigError, LLMError
from deeptutor.services.task_board import TaskBoardConflict

logger = logging.getLogger(__name__)

router = APIRouter()


def _unexpected_error(exc: Exception) -> HTTPException:
    """An opaque 500 the client can correlate with the server-side traceback."""

    trace_id = uuid4().hex
    logger.exception(
        "Unexpected coursework API failure trace_id=%s exception_type=%s",
        trace_id,
        type(exc).__name__,
    )
    return HTTPException(
        status_code=500,
        detail={"detail": "internal_error", "trace_id": trace_id},
    )


class DraftStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Section ids from the outline. Empty means "every section it produced".
    sections: list[str] = Field(default_factory=list, max_length=64)
    expected_updated_at: str | None = Field(default=None, min_length=1, max_length=100)


class DraftSave(BaseModel):
    model_config = ConfigDict(extra="forbid")
    artifact: Annotated[str, StringConstraints(max_length=80_000)]
    expected_updated_at: str | None = Field(default=None, min_length=1, max_length=100)


class DraftRebase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_updated_at: str | None = Field(default=None, min_length=1, max_length=100)


class SubmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_updated_at: str = Field(min_length=1, max_length=100)
    confirmed: bool = False


def _refusal(exc: CourseWorkError) -> HTTPException:
    detail: dict[str, object] = {"reason": exc.reason, "message": exc.reason}
    if exc.gate is not None:
        detail["gate"] = exc.gate
    return HTTPException(status_code=exc.status, detail=detail)


def _translate(exc: Exception) -> HTTPException:
    if isinstance(exc, CourseWorkError):
        return _refusal(exc)
    if isinstance(exc, TaskBoardConflict):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, CourseNotFoundError):
        return HTTPException(status_code=404, detail="course not found")
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail="task card not found")
    raise exc


@router.get("/course-work/{course_id}/{task_id}")
def get_course_work(
    course_id: str,
    task_id: str,
    _user=Depends(require_learning_surface),
) -> dict:
    try:
        return state(course_id, task_id)
    except (CourseWorkError, TaskBoardConflict, CourseNotFoundError, KeyError) as exc:
        raise _translate(exc) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise _unexpected_error(exc) from exc


@router.post("/course-work/{course_id}/{task_id}/draft")
def post_course_work_draft(
    course_id: str,
    task_id: str,
    payload: DraftStart,
    _user=Depends(require_learning_surface),
) -> dict:
    try:
        return start_draft(
            course_id,
            task_id,
            payload.sections,
            expected_updated_at=payload.expected_updated_at,
        )
    except (CourseWorkError, TaskBoardConflict, CourseNotFoundError, KeyError) as exc:
        raise _translate(exc) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise _unexpected_error(exc) from exc


@router.post("/course-work/{course_id}/{task_id}/rebase")
def post_course_work_rebase(
    course_id: str,
    task_id: str,
    payload: DraftRebase,
    _user=Depends(require_learning_surface),
) -> dict:
    try:
        return rebase_draft(
            course_id,
            task_id,
            expected_updated_at=payload.expected_updated_at,
        )
    except (CourseWorkError, TaskBoardConflict, CourseNotFoundError, KeyError) as exc:
        raise _translate(exc) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise _unexpected_error(exc) from exc


@router.patch("/course-work/{course_id}/{task_id}/draft")
def patch_course_work_draft(
    course_id: str,
    task_id: str,
    payload: DraftSave,
    _user=Depends(require_learning_surface),
) -> dict:
    try:
        return save_draft(
            course_id,
            task_id,
            payload.artifact,
            expected_updated_at=payload.expected_updated_at,
        )
    except (CourseWorkError, TaskBoardConflict, CourseNotFoundError, KeyError) as exc:
        raise _translate(exc) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise _unexpected_error(exc) from exc


@router.post("/course-work/{course_id}/{task_id}/submit-check")
def post_course_work_submit_check(
    course_id: str,
    task_id: str,
    _user=Depends(require_learning_surface),
) -> dict:
    try:
        return submit_ready(course_id, task_id)
    except (CourseWorkError, TaskBoardConflict, CourseNotFoundError, KeyError) as exc:
        raise _translate(exc) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise _unexpected_error(exc) from exc


@router.post("/course-work/{course_id}/{task_id}/feedback")
async def post_course_work_feedback(
    course_id: str,
    task_id: str,
    payload: DraftFeedbackRequest,
    _user=Depends(require_learning_surface),
) -> dict[str, object]:
    try:
        return await request_draft_feedback(course_id, task_id, payload)
    except (CourseWorkError, TaskBoardConflict, CourseNotFoundError, KeyError) as exc:
        raise _translate(exc) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=403, detail="A study model is unavailable for this account."
        ) from exc
    except LLMConfigError as exc:
        raise HTTPException(
            status_code=503, detail="Set up a study model to review your draft."
        ) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="The study model timed out.") from exc
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail="The model response did not match the required feedback format. Try again.",
        ) from exc
    except LLMError as exc:
        raise HTTPException(
            status_code=502,
            detail="The study model could not complete the feedback. Try again.",
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise _unexpected_error(exc) from exc


@router.post("/course-work/{course_id}/{task_id}/submit")
def post_course_work_submit(
    course_id: str,
    task_id: str,
    payload: SubmitRequest,
    _user=Depends(require_learning_surface),
) -> dict:
    try:
        return submit(
            course_id,
            task_id,
            expected_updated_at=payload.expected_updated_at,
            confirmed=payload.confirmed,
        )
    except (CourseWorkError, TaskBoardConflict, CourseNotFoundError, KeyError) as exc:
        raise _translate(exc) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise _unexpected_error(exc) from exc


@router.get("/course-work/{course_id}/{task_id}/history")
def get_course_work_history(
    course_id: str,
    task_id: str,
    _user=Depends(require_learning_surface),
) -> dict:
    try:
        return history(course_id, task_id)
    except (CourseWorkError, TaskBoardConflict, CourseNotFoundError, KeyError) as exc:
        raise _translate(exc) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise _unexpected_error(exc) from exc


@router.get("/course-work/{course_id}/{task_id}/export")
def get_course_work_export(
    course_id: str,
    task_id: str,
    _user=Depends(require_learning_surface),
) -> Response:
    try:
        filename, markdown = export_markdown(course_id, task_id)
        # HTTP header values are latin-1; the real name travels in the RFC 5987 form.
        stem = re.sub(r"[^A-Za-z0-9._-]+", "-", filename.rsplit(".", 1)[0]).strip("-._")
        plain = f"{stem or 'coursework-draft'}.md"
        return Response(
            content=markdown,
            media_type="text/markdown; charset=utf-8",
            headers={
                **FILE_SANDBOX_HEADERS,
                "Content-Disposition": (
                    f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(filename)}"
                ),
                "Cache-Control": "no-store",
            },
        )
    except (CourseWorkError, TaskBoardConflict, CourseNotFoundError, KeyError) as exc:
        raise _translate(exc) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise _unexpected_error(exc) from exc
