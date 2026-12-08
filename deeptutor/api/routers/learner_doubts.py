"""Private questions kept inside the active learning workspace."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from deeptutor.api.routers.auth import require_learning_surface
from deeptutor.services.learner_doubts import (
    MAX_DOUBT_LENGTH,
    DoubtConflictError,
    DoubtNotFoundError,
    DoubtStore,
    doubt_views,
    read_doubt,
)

router = APIRouter(dependencies=[Depends(require_learning_surface)])


class CreateDoubtRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=MAX_DOUBT_LENGTH)


class UpdateDoubtRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolved: StrictBool
    expected_revision: StrictInt = Field(ge=1)


class DoubtMatch(BaseModel):
    point_id: str
    material_id: str
    title: str
    filename: str
    page: int
    page_kind: str
    version: str
    matched_by: Literal["title", "keyword"]


class RelatedQuestion(BaseModel):
    id: str
    text: str


class DoubtResponse(BaseModel):
    id: str
    course_id: str
    text: str
    resolved: bool
    revision: int
    created_at: float
    updated_at: float
    matches: list[DoubtMatch]
    related_questions: list[RelatedQuestion]


class DoubtList(BaseModel):
    items: list[DoubtResponse]


@contextmanager
def _doubt_errors():
    try:
        yield
    except DoubtNotFoundError as exc:
        raise HTTPException(
            status_code=404, detail="Question or learning space not found."
        ) from exc
    except DoubtConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=409, detail="Question records are being changed.") from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail="Check the question and its learning space."
        ) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=503, detail="Question records could not be read or saved."
        ) from exc


@router.get("/doubts", response_model=DoubtList)
def list_doubts(
    course_id: str | None = Query(default=None, max_length=64),
    status: Literal["open", "resolved"] | None = None,
):
    with _doubt_errors():
        resolved = None if status is None else status == "resolved"
        candidates = DoubtStore().list(course_id=course_id)
        rows = [row for row in candidates if resolved is None or row.resolved == resolved]
        return {"items": doubt_views(rows, candidates=candidates)}


@router.post("/doubts", response_model=DoubtResponse, status_code=201)
def create_doubt(body: CreateDoubtRequest):
    with _doubt_errors():
        return doubt_views([DoubtStore().create(course_id=body.course_id, text=body.text)])[0]


@router.get("/doubts/{doubt_id}", response_model=DoubtResponse)
def get_doubt(doubt_id: str, course_id: str | None = Query(default=None, max_length=64)):
    with _doubt_errors():
        return doubt_views([read_doubt(doubt_id, course_id=course_id)])[0]


@router.patch("/doubts/{doubt_id}", response_model=DoubtResponse)
def update_doubt(
    doubt_id: str,
    body: UpdateDoubtRequest,
    course_id: str | None = Query(default=None, max_length=64),
):
    with _doubt_errors():
        row = DoubtStore().set_resolved(
            doubt_id,
            resolved=body.resolved,
            revision=body.expected_revision,
            course_id=course_id,
        )
        return doubt_views([row])[0]
