"""Practice endpoints: cards for one knowledge point, and the grading of them.

The routes are deliberately thin. Card generation, grading and attempt storage
live in ``deeptutor.services.course_practice``; this layer only translates an
HTTP body into that service and its typed refusal into a status code.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, Field

from deeptutor.api.routers.auth import require_learning_surface
from deeptutor.services.course_practice import (
    MAX_ATTEMPT_ANSWER_CHARS,
    PracticeError,
    build_practice_set,
    list_attempts,
    record_attempt,
    record_review,
    reveal_item,
)

router = APIRouter()

#: ``unknown_point`` means the URL names something the course does not hold;
#: ``unknown_attempt`` means the review names a submission that was never made.
#: every other practice refusal is a bad request about a card that was never
#: issued (or whose evidence changed underneath it).
#: ``retired_course`` is a 404 too: the course is gone, not the card.
#: ``stale_item`` is a 409: the card exists, but the file it was cut from was
#: replaced after it was issued, so the student must refresh the cards.
_NOT_FOUND = frozenset({"unknown_point", "retired_course", "unknown_attempt"})
_STALE = frozenset({"stale_item"})


class AttemptRequest(BaseModel):
    item_id: str = Field(min_length=1, max_length=128)
    answer: str = Field(default="", max_length=MAX_ATTEMPT_ANSWER_CHARS)
    #: The card is graded against the version it was issued from. Omitting
    #: either field is a stale submission, not an unversioned one.
    material_id: str = Field(default="", max_length=64)
    version: str = Field(default="", max_length=128)
    #: Optional client key: a retried request replays its first receipt.
    attempt_id: str = Field(default="", max_length=128)
    retry_of: str = Field(default="", max_length=128)


class RevealRequest(BaseModel):
    item_id: str = Field(min_length=1, max_length=128)
    material_id: str = Field(default="", max_length=64)
    version: str = Field(default="", max_length=128)
    #: ``answer`` returns the term/passage; ``hint`` returns its first
    #: character and length. Both are recorded before the response leaves.
    mode: str = Field(default="answer", max_length=16)


class ReviewRequest(BaseModel):
    #: The verdict a needs_review card is resolved to. Anything else is a
    #: 400: "review" is the resolution of a queued answer, not a new grading
    #: vocabulary.
    verdict: str = Field(min_length=1, max_length=16)
    #: Optional client key: a retried request replays its first receipt.
    review_id: str = Field(default="", max_length=128)


def _http_error(exc: PracticeError) -> HTTPException:
    if exc.code in _NOT_FOUND:
        status_code = 404
    elif exc.code in _STALE:
        status_code = 409
    else:
        status_code = 400
    return HTTPException(status_code=status_code, detail=exc.code)


@router.get("/courses/{course_id}/practice/{point_id}")
async def get_practice(
    course_id: str = Path(min_length=1, max_length=64),
    point_id: str = Path(min_length=1, max_length=64),
    material_id: str | None = Query(default=None, max_length=64),
    _user=Depends(require_learning_surface),
) -> dict:
    """Practice cards for one point, copied from the evidence already stored."""

    try:
        return build_practice_set(course_id, point_id, material_id=material_id)
    except PracticeError as exc:
        raise _http_error(exc) from exc


@router.post("/courses/{course_id}/practice/{point_id}/attempts")
async def post_attempt(
    body: AttemptRequest,
    course_id: str = Path(min_length=1, max_length=64),
    point_id: str = Path(min_length=1, max_length=64),
    _user=Depends(require_learning_surface),
) -> dict:
    """Grade one answer server-side and append it to the attempt log."""

    payload = body.model_dump()
    # An omitted card version stays omitted: the service treats "missing" as a
    # stale card, which is different from an empty string it must echo back.
    for key in ("material_id", "version", "attempt_id", "retry_of"):
        if not payload.get(key):
            payload.pop(key, None)
    try:
        return await asyncio.to_thread(record_attempt, course_id, point_id, payload)
    except PracticeError as exc:
        raise _http_error(exc) from exc


@router.post("/courses/{course_id}/practice/{point_id}/reveal")
async def post_reveal(
    body: RevealRequest,
    course_id: str = Path(min_length=1, max_length=64),
    point_id: str = Path(min_length=1, max_length=64),
    _user=Depends(require_learning_surface),
) -> dict:
    """Record an explicit reveal, then return the answer or a hint."""

    payload = body.model_dump()
    for key in ("material_id", "version"):
        if not payload.get(key):
            payload.pop(key, None)
    try:
        return reveal_item(course_id, point_id, payload)
    except PracticeError as exc:
        raise _http_error(exc) from exc


@router.post("/courses/{course_id}/practice/{point_id}/attempts/{item_id}/review")
async def post_review(
    body: ReviewRequest,
    course_id: str = Path(min_length=1, max_length=64),
    point_id: str = Path(min_length=1, max_length=64),
    item_id: str = Path(min_length=1, max_length=128),
    _user=Depends(require_learning_surface),
) -> dict:
    """Resolve one needs_review submission with a definitive verdict."""

    payload = {**body.model_dump(), "item_id": item_id}
    if not payload.get("review_id"):
        payload.pop("review_id", None)
    try:
        return record_review(course_id, point_id, payload)
    except PracticeError as exc:
        raise _http_error(exc) from exc


@router.get("/courses/{course_id}/practice/{point_id}/attempts")
async def get_attempts(
    course_id: str = Path(min_length=1, max_length=64),
    point_id: str = Path(min_length=1, max_length=64),
    _user=Depends(require_learning_surface),
) -> dict:
    """Attempts recorded for this point, oldest first."""

    return {"attempts": list_attempts(course_id, point_id)}


__all__ = ["router"]
