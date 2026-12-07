# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Independent account task board with workspace/conversation associations."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from deeptutor.api.routers.auth import require_auth, revalidate_request_session
from deeptutor.services.auth import TokenPayload
from deeptutor.services.task_board import (
    AmbiguousLegacyTask,
    CanvasPos,
    ConfirmedTaskSuggestion,
    CreateCard,
    CreatedTaskBoard,
    LinkStatus,
    LinkTasks,
    StatusColors,
    TaskArtifactVersions,
    TaskBoard,
    TaskBoardConflict,
    TaskCard,
    TaskSources,
    TaskSourcesUpdate,
    TaskSuggestions,
    UpdateCard,
    get_task_board_store,
)
from deeptutor.services.workspace.context import workspace_context
from deeptutor.services.workspace.models import WorkspaceError

router = APIRouter()


@router.get("", response_model=TaskBoard)
def get_board() -> Response:
    return Response(get_task_board_store().read_json(), media_type="application/json")


@router.get("/events")
async def board_events(request: Request, payload: TokenPayload | None = Depends(require_auth)):
    # Resolve once before streaming; each connection retains its account identity.
    store = await asyncio.to_thread(get_task_board_store)

    async def events():
        observed = None
        heartbeat = 0
        with store.revision_poll(track_replacement=True) as poll_revision:
            while not await request.is_disconnected():
                current = await asyncio.to_thread(poll_revision)
                if current != observed:
                    board = await asyncio.to_thread(store.read)
                    if not await revalidate_request_session(
                        request, payload, learning_surface="chat"
                    ):
                        return
                    # A restored file can legitimately repeat or rewind the integer revision.
                    replaced = (
                        observed is not None
                        and current[0] != observed[0]
                        and (observed[0] is not None or current[1] <= observed[1])
                    )
                    observed = current[0], board.revision
                    event_id = f"restored-{board.revision}" if replaced else str(board.revision)
                    yield f"id: {event_id}\ndata: {board.model_dump_json()}\n\n"
                else:
                    # Close idle sessions within a few polls, before the next heartbeat.
                    if heartbeat % 4 == 0 and not await revalidate_request_session(
                        request,
                        payload,
                        learning_surface="chat",
                    ):
                        return
                    if heartbeat % 30 == 0:
                        yield ": heartbeat\n\n"
                heartbeat += 1
                await asyncio.sleep(0.5)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            # Next's proxy must flush each event instead of gzip-buffering it.
            "Cache-Control": "no-cache, no-transform",
            "Content-Encoding": "identity",
            "X-Accel-Buffering": "no",
        },
    )


def _validate_assignment(workspace_id: str | None, course_id: str) -> str | None:
    if workspace_id is None and not course_id:
        return None
    from deeptutor.services.courses import get_course_service

    with workspace_context(workspace_id or "") as scope:
        if scope.archived:
            raise WorkspaceError("Restore this workspace before assigning tasks.")
        if course_id:
            get_course_service().get(course_id)
        return scope.workspace_id


@router.post("/cards", response_model=CreatedTaskBoard, status_code=201)
def create_card(payload: CreateCard) -> CreatedTaskBoard:
    from deeptutor.services.courses import CourseNotFoundError

    try:
        payload.workspace_id = _validate_assignment(payload.workspace_id, payload.course_id)
        return get_task_board_store().create(payload)
    except (WorkspaceError, CourseNotFoundError) as exc:
        raise HTTPException(status_code=404, detail="Course or workspace not found.") from exc


@router.get("/cards/{card_id}/resolve", response_model=TaskCard)
def resolve_task_card(card_id: str, workspace_id: str | None = None) -> TaskCard:
    try:
        return get_task_board_store().card(card_id, workspace_id=workspace_id)
    except AmbiguousLegacyTask as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "ambiguous_legacy_task", "message": str(exc)},
        ) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task card not found.") from exc


@router.patch("/cards/{card_id}", response_model=TaskBoard)
def update_card(payload: UpdateCard, card: TaskCard = Depends(resolve_task_card)) -> TaskBoard:
    from deeptutor.services.courses import CourseNotFoundError

    try:
        expected_updated_at = payload.expected_updated_at
        if payload.model_fields_set & {"workspace_id", "course_id"}:
            if expected_updated_at is not None and expected_updated_at != card.updated_at:
                raise TaskBoardConflict("This task changed. Read its latest version before saving.")
            expected_updated_at = card.updated_at
            workspace_id = (
                payload.workspace_id
                if "workspace_id" in payload.model_fields_set
                else card.workspace_id
            )
            course_id = (
                payload.course_id if "course_id" in payload.model_fields_set else card.course_id
            )
            payload.workspace_id = _validate_assignment(workspace_id, course_id or "")
        return get_task_board_store().update(
            card.id, payload, expected_updated_at=expected_updated_at
        )
    except TaskBoardConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (WorkspaceError, CourseNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task card not found.") from exc


@router.get(
    "/cards/{card_id}/sources", response_model=TaskSources, response_model_exclude_none=True
)
def card_sources(card: TaskCard = Depends(resolve_task_card)) -> TaskSources:
    try:
        return get_task_board_store().source_status(card.id)
    except (KeyError, WorkspaceError) as exc:
        raise HTTPException(status_code=404, detail="Task or workspace not found.") from exc


@router.put("/cards/{card_id}/sources", response_model=TaskBoard)
def update_card_sources(
    payload: TaskSourcesUpdate, card: TaskCard = Depends(resolve_task_card)
) -> TaskBoard:
    try:
        return get_task_board_store().set_sources(card.id, payload)
    except TaskBoardConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (KeyError, WorkspaceError) as exc:
        raise HTTPException(status_code=404, detail="Task or workspace not found.") from exc


@router.get("/cards/{card_id}/suggestions", response_model=TaskSuggestions)
def card_suggestions(
    card: TaskCard = Depends(resolve_task_card),
    limit: int = Query(20, ge=1, le=20),
    offset: int = Query(0, ge=0),
) -> TaskSuggestions:
    try:
        return get_task_board_store().suggestions(card.id, limit=limit, offset=offset)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task card not found.") from exc


@router.post(
    "/cards/{card_id}/suggestions/{suggestion_id}/confirm", response_model=ConfirmedTaskSuggestion
)
def confirm_card_suggestion(
    suggestion_id: str, card: TaskCard = Depends(resolve_task_card)
) -> ConfirmedTaskSuggestion:
    try:
        return get_task_board_store().confirm_suggestion(card.id, suggestion_id)
    except TaskBoardConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (KeyError, WorkspaceError) as exc:
        raise HTTPException(
            status_code=404, detail="Task, workspace or suggestion not found."
        ) from exc


@router.get("/cards/{card_id}/artifact-versions", response_model=TaskArtifactVersions)
def card_artifact_versions(
    card: TaskCard = Depends(resolve_task_card),
    limit: int = Query(10, ge=1, le=20),
    offset: int = Query(0, ge=0),
) -> TaskArtifactVersions:
    try:
        return get_task_board_store().artifact_versions(card.id, limit=limit, offset=offset)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task card not found.") from exc


@router.put("/colors", response_model=TaskBoard)
def update_colors(payload: StatusColors) -> TaskBoard:
    return get_task_board_store().set_colors(payload)


class CanvasPositionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pos: CanvasPos | None = None
    workspace_id: str = Field(default="", max_length=200)
    expected_pos: CanvasPos | None = None


@router.put("/canvas-positions/{ref}", response_model=TaskBoard)
def set_canvas_position(ref: str, payload: CanvasPositionUpdate) -> TaskBoard:
    if len(ref) > 200 or not ref or ref.startswith("workspace:"):
        raise HTTPException(status_code=422, detail="Invalid canvas reference.")
    try:
        scope = _validate_assignment(payload.workspace_id, "") or ""
        key = f"workspace:{scope}:{ref}" if scope else ref
        return get_task_board_store().set_canvas_position(
            key,
            payload.pos,
            expected=payload.expected_pos,
            check_expected="expected_pos" in payload.model_fields_set,
            legacy_ref=ref if scope and ref.startswith("doubt:") else None,
        )
    except TaskBoardConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except WorkspaceError as exc:
        raise HTTPException(status_code=404, detail="Workspace not found.") from exc


async def require_session(session_id: str, workspace_id: str) -> str:
    from deeptutor.services.session import get_session_store

    try:
        with workspace_context(workspace_id) as scope:
            if scope.archived:
                raise WorkspaceError("Restore this workspace before changing its conversations.")
            if await get_session_store().get_session(session_id) is None:
                raise HTTPException(status_code=404, detail="Conversation not found.")
            return scope.workspace_id
    except WorkspaceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/sessions/{session_id}", response_model=TaskBoard)
async def link_tasks(session_id: str, payload: LinkTasks) -> TaskBoard:
    payload.workspace_id = await require_session(session_id, payload.workspace_id)
    try:
        return await asyncio.to_thread(get_task_board_store().link_tasks, session_id, payload)
    except AmbiguousLegacyTask as exc:
        raise HTTPException(
            status_code=409, detail={"code": "ambiguous_legacy_task", "message": str(exc)}
        ) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task not found or archived.") from exc


@router.patch("/sessions/{session_id}/status", response_model=TaskBoard)
async def link_status(session_id: str, payload: LinkStatus) -> TaskBoard:
    payload.workspace_id = await require_session(session_id, payload.workspace_id)
    return await asyncio.to_thread(get_task_board_store().link_status, session_id, payload)
