"""Local, deterministic probability tutorial pilot endpoints.

Mounted under ``/api/learner/probability-pilot``.  The routes only translate a
request body into :class:`ProbabilityPilotStore` and map its stable refusal
codes to HTTP statuses; all grading, evidence lookup and state derivation
stay in the service so the same facts can be tested without HTTP.  The pilot is
off when ``LEARNER_STUDIO_PROBABILITY_PILOT`` is set to ``0``/``false``/``off``/
``no``: every route then answers 404 and the existing course page is untouched.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, Field

from deeptutor.api.routers.auth import require_learning_surface
from deeptutor.services.probability_pilot import (
    MAX_DRAFT_CHARS,
    PilotError,
    get_probability_pilot_store,
    pilot_enabled,
)

router = APIRouter()

_NOT_FOUND = frozenset(
    {"unknown_course", "unknown_material", "probability_pilot_not_eligible"}
)
_CONFLICT = frozenset(
    {
        "stale_version",
        "draft_conflict",
        "no_pending_question",
        "stale_item",
        "stale_round",
        "stale_state",
        "no_active_round",
        "retired_round",
        "already_answered",
        "idempotency_conflict",
        "delayed_locked",
        "dispute_closed",
        "attempt_revoked",
        "not_disputed",
        "unknown_attempt",
        "source_deleted",
        "material_not_readable",
        "no_readable_material",
        "state_unreadable",
    }
)


def _http_error(exc: PilotError) -> HTTPException:
    if exc.code in _NOT_FOUND:
        status_code = 404
    elif exc.code in _CONFLICT:
        status_code = 409
    else:
        status_code = 400
    detail: object = exc.code
    if exc.extra:
        detail = {"code": exc.code, **exc.extra}
    return HTTPException(status_code=status_code, detail=detail)


def _store():
    if not pilot_enabled():
        raise HTTPException(status_code=404, detail="probability_pilot_disabled")
    return get_probability_pilot_store()


class StartRequest(BaseModel):
    concept_id: str | None = Field(default=None, max_length=64)
    material_id: str | None = Field(default=None, max_length=64)
    new_round: bool = False
    version: str | None = Field(default=None, max_length=128)
    previous_round_id: str | None = Field(default=None, max_length=96)


class PositionRequest(BaseModel):
    presentation_id: str | None = Field(default=None, min_length=1, max_length=96)
    material_id: str | None = Field(default=None, max_length=64)
    version: str | None = Field(default=None, max_length=128)


class AnswerRequest(PositionRequest):
    option_id: str | None = Field(default=None, max_length=64)
    draft_revision: int | None = Field(default=None, ge=0)
    concept_id: str = Field(min_length=1, max_length=64)
    round_id: str = Field(min_length=1, max_length=96)
    item_id: str = Field(min_length=1, max_length=96)
    answer: str = Field(min_length=1, max_length=32)
    attempt_id: str = Field(default="", max_length=96)


class RevealRequest(PositionRequest):
    concept_id: str = Field(min_length=1, max_length=64)
    round_id: str = Field(min_length=1, max_length=96)
    item_id: str = Field(min_length=1, max_length=96)
    mode: str = Field(default="hint", max_length=16)


class DraftRequest(PositionRequest):
    concept_id: str = Field(min_length=1, max_length=64)
    round_id: str = Field(min_length=1, max_length=96)
    item_id: str = Field(min_length=1, max_length=96)
    draft: str = Field(default="", max_length=MAX_DRAFT_CHARS)
    selected_choice: str | None = Field(default=None, max_length=32)
    base_revision: int = Field(default=0, ge=0)
    writer_id: str | None = Field(default=None, min_length=1, max_length=96)
    sequence: int = Field(default=0, ge=0)


class AdvanceRequest(PositionRequest):
    concept_id: str = Field(min_length=1, max_length=64)
    round_id: str = Field(min_length=1, max_length=96)
    action: str = Field(min_length=1, max_length=32)


class DisputeRequest(BaseModel):
    concept_id: str = Field(min_length=1, max_length=64)
    round_id: str = Field(min_length=1, max_length=96)
    item_id: str = Field(min_length=1, max_length=96)
    attempt_id: str = Field(min_length=1, max_length=96)
    note: str = Field(default="", max_length=500)


class ResolveDisputeRequest(BaseModel):
    concept_id: str = Field(min_length=1, max_length=64)
    round_id: str = Field(min_length=1, max_length=96)
    item_id: str = Field(min_length=1, max_length=96)
    attempt_id: str = Field(min_length=1, max_length=96)
    action: str = Field(min_length=1, max_length=16)


class ClearRequest(BaseModel):
    concept_id: str | None = Field(default=None, max_length=64)
    confirm: bool = False


@router.get("/courses/{course_id}/probability-pilot/status")
def get_status(
    course_id: str = Path(min_length=1, max_length=64),
    material_id: str | None = Query(default=None, max_length=64),
    concept_id: str | None = Query(default=None, max_length=64),
    _user=Depends(require_learning_surface),
) -> dict:
    store = _store()
    try:
        return store.status(course_id, material_id=material_id, concept_id=concept_id)
    except PilotError as exc:
        raise _http_error(exc) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=409, detail="study_data_busy") from exc


@router.post("/courses/{course_id}/probability-pilot/start")
def post_start(
    body: StartRequest,
    course_id: str = Path(min_length=1, max_length=64),
    _user=Depends(require_learning_surface),
) -> dict:
    store = _store()
    try:
        return store.start(course_id, **body.model_dump())
    except PilotError as exc:
        raise _http_error(exc) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=409, detail="study_data_busy") from exc


@router.post("/courses/{course_id}/probability-pilot/answer")
def post_answer(
    body: AnswerRequest,
    course_id: str = Path(min_length=1, max_length=64),
    _user=Depends(require_learning_surface),
) -> dict:
    store = _store()
    try:
        return store.answer(course_id, **body.model_dump())
    except PilotError as exc:
        raise _http_error(exc) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=409, detail="study_data_busy") from exc


@router.post("/courses/{course_id}/probability-pilot/reveal")
def post_reveal(
    body: RevealRequest,
    course_id: str = Path(min_length=1, max_length=64),
    _user=Depends(require_learning_surface),
) -> dict:
    store = _store()
    try:
        return store.reveal(course_id, **body.model_dump())
    except PilotError as exc:
        raise _http_error(exc) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=409, detail="study_data_busy") from exc


@router.post("/courses/{course_id}/probability-pilot/draft")
def post_draft(
    body: DraftRequest,
    course_id: str = Path(min_length=1, max_length=64),
    _user=Depends(require_learning_surface),
) -> dict:
    store = _store()
    try:
        return store.draft(course_id, **body.model_dump())
    except PilotError as exc:
        raise _http_error(exc) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=409, detail="study_data_busy") from exc


@router.post("/courses/{course_id}/probability-pilot/advance")
def post_advance(
    body: AdvanceRequest,
    course_id: str = Path(min_length=1, max_length=64),
    _user=Depends(require_learning_surface),
) -> dict:
    store = _store()
    try:
        return store.advance(course_id, **body.model_dump())
    except PilotError as exc:
        raise _http_error(exc) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=409, detail="study_data_busy") from exc


@router.post("/courses/{course_id}/probability-pilot/dispute")
def post_dispute(
    body: DisputeRequest,
    course_id: str = Path(min_length=1, max_length=64),
    _user=Depends(require_learning_surface),
) -> dict:
    store = _store()
    try:
        return store.dispute(
            course_id,
            concept_id=body.concept_id,
            round_id=body.round_id,
            item_id=body.item_id,
            attempt_id=body.attempt_id,
            note=body.note,
        )
    except PilotError as exc:
        raise _http_error(exc) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=409, detail="study_data_busy") from exc


@router.post("/courses/{course_id}/probability-pilot/dispute/resolve")
def post_resolve_dispute(
    body: ResolveDisputeRequest,
    course_id: str = Path(min_length=1, max_length=64),
    _user=Depends(require_learning_surface),
) -> dict:
    store = _store()
    try:
        return store.resolve_dispute(
            course_id,
            concept_id=body.concept_id,
            round_id=body.round_id,
            item_id=body.item_id,
            attempt_id=body.attempt_id,
            action=body.action,
        )
    except PilotError as exc:
        raise _http_error(exc) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=409, detail="study_data_busy") from exc


@router.post("/courses/{course_id}/probability-pilot/clear")
def post_clear(
    body: ClearRequest,
    course_id: str = Path(min_length=1, max_length=64),
    _user=Depends(require_learning_surface),
) -> dict:
    store = _store()
    try:
        return store.clear(course_id, concept_id=body.concept_id, confirm=body.confirm)
    except PilotError as exc:
        raise _http_error(exc) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=409, detail="study_data_busy") from exc
