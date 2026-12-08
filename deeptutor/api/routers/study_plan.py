"""One authenticated read: a review order proposal for one course.

The GET is a *proposal* — it computes and returns, and nothing is written.
The POST is the write the proposal explicitly asks for: the student saw a
plan, confirmed it, and the leading items become exam cards on their board.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from deeptutor.api.routers.auth import require_learning_surface
from deeptutor.services.courses import CourseNotFoundError, get_course_service
from deeptutor.services.study_plan import (
    DEFAULT_DAILY_MINUTES,
    MAX_DAILY_MINUTES,
    MIN_DAILY_MINUTES,
    build_plan,
    confirmed_plan_items,
    confirmed_tasks_ics,
)
from deeptutor.services.task_board import get_task_board_store
from deeptutor.services.workspace.context import current_workspace_id, workspace_context
from deeptutor.services.workspace.models import WorkspaceError

router = APIRouter()


class PlanDueOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material_id: str = Field(min_length=1, max_length=200)
    point_id: str = Field(min_length=1, max_length=200)
    due: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$", max_length=10)


class ConfirmPlanRequest(BaseModel):
    """What the client must echo back to prove it confirmed *this* plan."""

    expected_plan_version: str = Field(default="", max_length=64)
    limit: int = Field(default=3, ge=1, le=50)
    workspace_id: str = Field(default="", max_length=200)
    tz: str | None = Field(default=None, max_length=64)
    daily_minutes: int = Field(
        default=DEFAULT_DAILY_MINUTES, ge=MIN_DAILY_MINUTES, le=MAX_DAILY_MINUTES
    )
    due_overrides: list[PlanDueOverride] = Field(default_factory=list, max_length=50)


def _validate_workspace(workspace_id: str) -> str:
    """The confirmed cards can only land in a workspace this account may use.

    Same rule as the task board's assignment check: the scope resolves only for
    a live workspace of this account, and an archived one is read-only until it
    is restored.
    """

    with workspace_context(workspace_id or "") as scope:
        if scope.archived:
            raise WorkspaceError("Restore this workspace before assigning tasks.")
        return scope.workspace_id


@router.get("/study-plan/{course_id}")
async def get_study_plan(
    course_id: str,
    daily_minutes: int = Query(
        default=DEFAULT_DAILY_MINUTES, ge=MIN_DAILY_MINUTES, le=MAX_DAILY_MINUTES
    ),
    tz: str | None = Query(default=None, max_length=64),
    _user=Depends(require_learning_surface),
) -> dict:
    """Rank this course's knowledge points into a plan the student can check."""

    try:
        return build_plan(course_id, daily_minutes=daily_minutes, tz=tz)
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="course not found") from exc


@router.get("/study-plan/{course_id}/calendar.ics")
async def get_study_plan_calendar(
    course_id: str,
    daily_minutes: int = Query(
        default=DEFAULT_DAILY_MINUTES, ge=MIN_DAILY_MINUTES, le=MAX_DAILY_MINUTES
    ),
    tz: str | None = Query(default=None, max_length=64),
    _user=Depends(require_learning_surface),
) -> Response:
    """The confirmed task-board schedule as an iCalendar file.

    An empty calendar is still a valid ``200`` response: it means this course
    has no open confirmed tasks in the current workspace, not that the export
    failed or that an unconfirmed proposal should be substituted.
    """
    try:
        course = get_course_service().get(course_id)
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="course not found") from exc
    board = get_task_board_store().read()
    return Response(
        content=confirmed_tasks_ics(
            board.cards,
            course_id=course.id,
            course_name=course.name,
            workspace_id=current_workspace_id(),
            tz=tz,
        ),
        media_type="text/calendar",
        headers={"Content-Disposition": 'attachment; filename="study-plan.ics"'},
    )


@router.post("/study-plan/{course_id}/confirm")
async def confirm_study_plan(
    course_id: str,
    body: ConfirmPlanRequest,
    _user=Depends(require_learning_surface),
) -> dict:
    """Turn the top plan items into exam cards, once.

    The client sends the ``plan_version`` it saw; if the course changed since
    then the new plan wins and the call is refused, so nobody confirms a plan
    they never read. Card ids are deterministic, so a retried confirm returns
    the same cards instead of duplicating them.
    """

    try:
        plan = build_plan(course_id, daily_minutes=body.daily_minutes, tz=body.tz)
    except CourseNotFoundError as exc:
        raise HTTPException(status_code=404, detail="course not found") from exc
    if plan["plan_version"] != body.expected_plan_version:
        raise HTTPException(status_code=409, detail="plan_changed")
    try:
        items = confirmed_plan_items(
            plan,
            limit=body.limit,
            due_overrides=[entry.model_dump() for entry in body.due_overrides],
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        body.workspace_id = _validate_workspace(body.workspace_id)
    except WorkspaceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    result = get_task_board_store().create_plan_cards(
        course_id,
        workspace_id=body.workspace_id,
        items=items,
        tz_name=body.tz,
    )
    return {
        "board": result["board"].model_dump(mode="json"),
        "plan_version": plan["plan_version"],
        "created_card_ids": result["created_card_ids"],
        "existing_card_ids": result["existing_card_ids"],
        "updated_card_ids": result.get("updated_card_ids", []),
    }
