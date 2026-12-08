"""The learning-data entry: what is here, and one delete that really removes it.

Two calls, deliberately not one. ``GET`` says what is stored — counted from the
files, plus the list of what this entry does *not* touch — so the student can
decide before anything disappears. ``POST`` deletes exactly the named surfaces,
refuses unless the confirmation word is typed, and answers with what was
removed, what was detached, and where the tombstone was written.

Both handlers are plain ``def`` on purpose: the work is filesystem inspection
and removal, and FastAPI runs such handlers on its threadpool instead of
blocking the event loop for the length of a directory tree.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from deeptutor.api.routers.auth import require_auth, require_learning_surface
from deeptutor.multi_user.paths import get_account_path_service
from deeptutor.services.auth import TokenPayload
from deeptutor.services.learning_data import (
    SURFACE_CONVERSATIONS,
    SURFACE_LEARNER_PROFILE,
    SURFACE_PRACTICE_REVIEW,
    ConfirmationRequired,
    DeletionIncomplete,
    LearningDataError,
    UnknownScope,
    UnsafeRoot,
    delete_learning_data,
    inventory,
)
from deeptutor.services.learning_records import (
    delete_conversations,
    delete_practice_review,
    record_counts,
    running_turn_ids,
)
from deeptutor.services.path_service import get_path_service
from deeptutor.services.study_methods import STUDY_METHODS_SETTINGS
from deeptutor.services.workspace.context import current_workspace_id

router = APIRouter()


class DeleteLearningDataRequest(BaseModel):
    """The literal the student typed, and the surfaces they chose."""

    confirm: str = Field(default="", max_length=40)
    scope: list[str] = Field(default_factory=list, max_length=16)


def _account_name(current: TokenPayload | None) -> str:
    """The authenticated account, or an empty name when auth is not in play."""
    name = getattr(current, "username", "")
    return str(name or "")


def _history_db() -> Path:
    """The signed-in account's conversation database."""
    return Path(get_path_service().get_chat_history_db())


def _account_methods_file() -> Path | None:
    if current_workspace_id():
        return None
    return get_account_path_service().get_settings_file(STUDY_METHODS_SETTINGS)


def _record_inventory(username: str) -> dict[str, Any]:
    """Count conversation rows and the current learner's saved profile."""
    counts = record_counts(_history_db())
    return {"counts": counts, "profile": _profile_exists(username)}


def _profile_exists(username: str) -> bool:
    from deeptutor.multi_user.identity import get_learner_profile
    from deeptutor.multi_user.learner_profile import load_local_profile

    if username:
        return get_learner_profile(username, any_preset=True) is not None
    return load_local_profile() is not None


def _record_deleter(username: str):
    """A closer the service calls once the files are gone.

    Kept here rather than in the service: the service only knows the workspace,
    while these rows belong to one named account, which the request already
    authenticated.
    """
    from deeptutor.multi_user.identity import set_learner_profile
    from deeptutor.multi_user.learner_profile import save_local_profile

    db_path = _history_db()

    def close(keys: Sequence[str]) -> dict[str, dict[str, Any]]:
        # A surface that held nothing is left out of the receipt: "removed 0"
        # reads like work happened, and the caller uses this to decide whether
        # anything changed at all.
        removed: dict[str, dict[str, Any]] = {}
        if SURFACE_CONVERSATIONS in keys:
            rows = delete_conversations(db_path)
            if any(int(value or 0) for value in rows.values()):
                removed[SURFACE_CONVERSATIONS] = {
                    "count": int(rows.get("sessions") or 0),
                    "bytes": 0,
                    "rows": rows,
                }
        if SURFACE_PRACTICE_REVIEW in keys:
            rows = delete_practice_review(db_path)
            if any(int(value or 0) for value in rows.values()):
                removed[SURFACE_PRACTICE_REVIEW] = {
                    "count": int(rows.get("practice_review_state") or 0),
                    "bytes": 0,
                    "rows": rows,
                }
        if SURFACE_LEARNER_PROFILE in keys:
            had_profile = _profile_exists(username)
            if username:
                set_learner_profile(username, None, any_preset=True)
            else:
                save_local_profile(None)
            if had_profile:
                removed[SURFACE_LEARNER_PROFILE] = {"count": 1, "bytes": 0}
        return removed

    return close


@router.get("/learning-data")
def read_learning_data(
    course_ids: list[str] | None = Query(default=None, max_length=64),
    current: TokenPayload | None = Depends(require_auth),
    _user=Depends(require_learning_surface),
) -> dict:
    """Inventory of this account's learning data, with the excluded list."""

    return inventory(
        course_ids,
        records=_record_inventory(_account_name(current)),
        account_methods=_account_methods_file(),
    )


@router.post("/learning-data/delete")
def delete_learning_data_entry(
    payload: DeleteLearningDataRequest,
    current: TokenPayload | None = Depends(require_auth),
    _user=Depends(require_learning_surface),
) -> dict:
    """Delete the named surfaces and record a tombstone.

    The confirmation gate is a typed word, not a dialog flag: a client that
    sends anything else gets a 400 and no filesystem work happens. Everything
    the service refuses — an unknown surface, a path outside the account's own
    roots — is reported as a 400 with the reason it refused, because the student
    is entitled to know why nothing was removed.
    """

    wanted = [str(item or "").strip() for item in payload.scope if str(item or "").strip()]
    if SURFACE_CONVERSATIONS in wanted:
        # A running turn writes after this call returns, so it would put rows
        # back into a table we just emptied. Refuse before removing anything:
        # half a deletion is worse than none.
        running = running_turn_ids(_history_db())
        if running:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"{len(running)} conversation is still being answered. "
                    "Wait for it to finish, then delete again."
                ),
            )

    try:
        return delete_learning_data(
            confirm=payload.confirm,
            scope=payload.scope,
            records=_record_deleter(_account_name(current)),
            account_methods=_account_methods_file(),
        )
    except ConfirmationRequired as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except UnknownScope as exc:
        raise HTTPException(status_code=400, detail=f"unknown scope: {exc}") from exc
    except UnsafeRoot as exc:
        raise HTTPException(status_code=400, detail=f"refused: {exc}") from exc
    except DeletionIncomplete as exc:
        raise HTTPException(status_code=500, detail=f"deletion incomplete: {exc}") from exc
    except LearningDataError as exc:  # pragma: no cover - base class guard
        raise HTTPException(status_code=400, detail=str(exc)) from exc


__all__ = ["router"]
