"""Human practice and the current workspace's native manual notes. No AI calls."""

from __future__ import annotations

import asyncio
import time
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query

from deeptutor.services.manual_study import (
    ManualStudyConflict,
    ManualStudyNotFound,
    get_manual_study_store,
)
from deeptutor.services.manual_study.models import (
    AttemptRequest,
    AttemptResult,
    Exercise,
    ExercisePatch,
    SourceCheckRequest,
    SourceResolveRequest,
    day_bounds,
    normalize_tags,
)
from deeptutor.services.manual_study.relations import relations, search
from deeptutor.services.manual_study.sources import check_sources, resolve_source
from deeptutor.services.notebook import get_notebook_manager
from deeptutor.services.study_backup.locking import study_data_lock

router = APIRouter()


def _summary(timezone: str):
    now = time.time()
    start, end = day_bounds(now, timezone)
    store = get_manual_study_store()
    manager = get_notebook_manager()
    with study_data_lock(store.path.parent.parent):
        result = store.summary(timezone, now=now)
        notes, errors = manager.manual_record_summaries()
    notes.sort(key=lambda row: (row.get("created_at", 0), row["id"]), reverse=True)
    known_today = result["stats"]["today_count"] + sum(
        start <= float(row.get("created_at", 0)) < end for row in notes
    )
    result["stats_known"] = {
        **result["stats"],
        "notes_count": len(notes),
        "today_count": known_today,
    }
    result["stats"]["notes_count"] = None if errors else len(notes)
    result["stats"]["today_count"] = None if errors else known_today
    result["counts_complete"] = {
        key: not errors if key in {"notes_count", "today_count"} else True
        for key in result["stats"]
    }
    result["errors"] = errors
    result["recent_attempts"] = [
        {key: value for key, value in row.items() if key not in {"answer", "reflection"}}
        for row in result["recent_attempts"]
    ]
    result["recent_notes"] = notes[:10]
    return result


@router.get("/summary")
async def summary(timezone: str = Query("America/New_York", min_length=1, max_length=100)):
    try:
        return await asyncio.to_thread(_summary, timezone)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _tags(tag: list[str] | None, tags: str) -> list[str]:
    return normalize_tags(
        (tag or []) + ([part.strip() for part in tags.split(",") if part.strip()] if tags else [])
    )


@router.get("/exercises")
async def exercise_list(
    q: str = Query("", max_length=200),
    topic: str = Query("", max_length=200),
    tag: list[str] | None = Query(None),
    tags: str = Query("", max_length=2000),
    status: Literal["active", "due", "paused", "archived", "all"] = "all",
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    try:
        selected_tags = _tags(tag, tags)
        return await asyncio.to_thread(
            lambda: get_manual_study_store().exercises(
                q=q, topic=topic, tags=selected_tags, status=status, limit=limit, offset=offset
            )
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.patch("/exercises/{exercise_id}")
async def update_exercise(exercise_id: UUID, request: ExercisePatch):
    try:
        return {
            "exercise": await asyncio.to_thread(
                lambda: get_manual_study_store().patch(str(exercise_id), request)
            )
        }
    except ManualStudyNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except ManualStudyConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/search")
async def local_search(
    q: str = Query("", max_length=200),
    kind: Literal["all", "note", "exercise"] = "all",
    tag: list[str] | None = Query(None),
    tags: str = Query("", max_length=2000),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    try:
        selected_tags = _tags(tag, tags)
        return await asyncio.to_thread(
            lambda: search(
                get_manual_study_store(),
                get_notebook_manager(),
                q=q,
                kind=kind,
                tags=selected_tags,
                limit=limit,
                offset=offset,
            )
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/relations")
async def related_items(
    kind: Literal["note", "exercise", "attempt"],
    id: str = Query(min_length=1, max_length=128),
    notebook_id: str = Query("", max_length=128),
):
    try:
        if kind == "note":
            from deeptutor.services.manual_study.models import NoteReference

            NoteReference(notebook_id=notebook_id, record_id=id)
        else:
            UUID(id)
        return await asyncio.to_thread(
            lambda: relations(
                get_manual_study_store(),
                get_notebook_manager(),
                kind=kind,
                entity_id=id,
                notebook_id=notebook_id,
            )
        )
    except ManualStudyNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/sources/resolve")
async def source_identity(request: SourceResolveRequest):
    try:
        return await asyncio.to_thread(resolve_source, request)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/sources/check")
async def source_versions(request: SourceCheckRequest):
    return await asyncio.to_thread(check_sources, request.sources)


@router.get("/attempts")
async def attempts(
    exercise_id: UUID | None = None,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    return await asyncio.to_thread(
        lambda: get_manual_study_store().attempts(
            str(exercise_id) if exercise_id else None, limit=limit, offset=offset
        )
    )


@router.get("/attempts/{attempt_id}")
async def attempt_detail(attempt_id: UUID):
    try:
        return await asyncio.to_thread(lambda: get_manual_study_store().attempt(str(attempt_id)))
    except ManualStudyNotFound as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/exercises/{exercise_id}", response_model=Exercise)
async def exercise(exercise_id: UUID):
    try:
        return await asyncio.to_thread(lambda: get_manual_study_store().exercise(str(exercise_id)))
    except ManualStudyNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/attempts", response_model=AttemptResult)
async def submit(request: AttemptRequest):
    try:
        return await asyncio.to_thread(lambda: get_manual_study_store().submit(request))
    except ManualStudyNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ManualStudyConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
