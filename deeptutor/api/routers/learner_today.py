"""One authenticated read: what the student should move forward today."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Query

from deeptutor.api.routers.auth import require_learning_surface
from deeptutor.services.learner_agenda import build_agenda
from deeptutor.services.learner_today import build_today

router = APIRouter()


@router.get("/today")
async def get_today(
    tz: str | None = Query(default=None, max_length=64),
    _user=Depends(require_learning_surface),
) -> dict:
    """Courses, deadlines and review progress for the student's own day."""

    return build_today(tz)


@router.get("/agenda")
async def get_agenda(
    tz: str | None = Query(default=None, max_length=64),
    _user=Depends(require_learning_surface),
) -> dict:
    """Full actionable task set and independently available progress sources."""
    return await asyncio.to_thread(build_agenda, tz)
