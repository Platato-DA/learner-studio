"""Built-in examples loaded through the normal local courseware path."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, StrictBool
from starlette.concurrency import run_in_threadpool

from deeptutor.api.routers.auth import require_learning_surface
from deeptutor.services.sample_course import (
    SampleSpaceError,
    create_sample_course,
    get_sample_space_service,
)
from deeptutor.services.sample_space_assets import SampleSpaceKey
from deeptutor.services.session import get_session_store
from deeptutor.services.session.organization import list_all_sessions_snapshot
from deeptutor.services.task_board import get_task_board_store
from deeptutor.services.workspace.activity import data_activity
from deeptutor.services.workspace.context import current_workspace_id
from deeptutor.services.workspace.data_migration import assert_no_pending_recovery
from deeptutor.services.workspace.models import WorkspaceError

router = APIRouter()


@router.post("/sample-course")
async def post_sample_course(_user=Depends(require_learning_surface)) -> dict:
    """Create the built-in sample course through the normal import path."""

    return create_sample_course()


class ClearSampleSpacesRequest(BaseModel):
    confirmed: StrictBool


@router.get("/sample-spaces")
def list_sample_spaces(_user=Depends(require_learning_surface)) -> dict[str, object]:
    """Describe the built-in examples and the current workspace's sample slots."""
    try:
        return {"samples": get_sample_space_service().catalog()}
    except SampleSpaceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/sample-spaces/clear")
async def clear_sample_spaces(
    payload: ClearSampleSpacesRequest,
    request: Request,
    _user=Depends(require_learning_surface),
) -> dict[str, list[str]]:
    """Clear generated examples after confirmation, preserving learner work."""
    if not payload.confirmed:
        raise HTTPException(status_code=400, detail="Confirm before clearing sample data.")

    # Upgrade the lease used by the authenticated request before checking for
    # learner work. A writer must not attach a new task or material between
    # this check and cleanup.
    handle = getattr(request.state, "workspace_activity", None)
    if handle is not None:
        handle.close()
        request.state.workspace_activity = None
    try:
        with data_activity(exclusive=True):
            assert_no_pending_recovery(reject_unreadable=True)
            sessions = await list_all_sessions_snapshot(get_session_store())
            linked = {
                str((session.get("preferences") or {}).get("course_id") or "")
                for session in sessions
            }
            workspace_id = current_workspace_id()
            linked.update(
                card.course_id
                for card in get_task_board_store(migrate_legacy=False).read().cards
                if card.course_id and (card.workspace_id or "") == workspace_id
            )
            return await run_in_threadpool(
                get_sample_space_service().clear, linked_course_ids=linked
            )
    except (SampleSpaceError, TimeoutError, WorkspaceError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/sample-spaces/{key}")
def open_sample_space(
    key: SampleSpaceKey, _user=Depends(require_learning_surface)
) -> dict[str, object]:
    """Open or create one sample through the offline import pipeline."""
    try:
        return get_sample_space_service().open(key)
    except (SampleSpaceError, TimeoutError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
