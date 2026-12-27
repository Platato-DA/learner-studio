"""The model can request one preparation, never a source, answer or reveal."""

from __future__ import annotations

import asyncio
from threading import Lock
from typing import Any, Literal, get_args
from uuid import uuid4

from deeptutor.core.tool_protocol import (
    TOOL_EVENT_PROJECTION,
    BaseTool,
    ToolDefinition,
    ToolParameter,
    ToolResult,
)
from deeptutor.services.courses import CourseNotFoundError
from deeptutor.services.reasoning_labs.binding import (
    active_scope,
    check_course,
    course_labs_enabled,
)
from deeptutor.services.reasoning_labs.preview import preview_reasoning_lab
from deeptutor.services.reasoning_labs.registry import BUILTINS

Relation = Literal["auto", "rate", "count", "necessity"]
_RELATIONS = {"ride.home": "rate", "books.blue": "count", "logic.badge": "necessity"}


class LabTurn:
    """Private single-use slot shared by every dispatch in one UnifiedContext."""

    def __init__(self, binding: dict):
        self.binding = binding
        self.claim = Lock()
        self.artifact: dict | None = None

    def check_access(self) -> None:
        bound = self.binding
        if not course_labs_enabled() or active_scope() != (bound["owner"], bound["workspace"]):
            raise PermissionError
        check_course(bound["course_id"])
        origin = bound["selection"]["origin"]
        reviewed = BUILTINS[origin["id"]]
        if (origin["rev"], bound["digest"]) != (reviewed.rev, reviewed.digest):
            raise PermissionError

    def prepare(self) -> dict:
        self.check_access()
        return preview_reasoning_lab(
            request_id=uuid4().hex,
            run_id=uuid4().hex,
            rev=1,
            op="prepare",
            **self.binding["selection"],
        )

    def action(self) -> dict | None:
        try:
            self.check_access()
        except (PermissionError, CourseNotFoundError, ValueError, OSError):
            return None
        artifact = self.artifact
        assert artifact is not None
        return {
            "v": 1,
            "run_id": artifact["run_id"],
            "rev": artifact["rev"],
            "step": "await_prediction",
            "sensitivity": "teaching",
            "ref": {
                "origin": artifact["origin"],
                "change": artifact["change"],
                "rule": artifact["rule_ref"],
            },
            "summary": {"checked": 2, "comparable": 2},
            "decision": {
                "id": uuid4().hex,
                "kind": "predict",
                "actions": artifact["allowed"],
            },
        }


def _status(state: str, candidate: LabTurn | None = None) -> ToolResult:
    return ToolResult(
        success=candidate is not None,
        content=state,
        metadata={"_lab_candidate": candidate} if candidate else {},
        public_result={"content": state, "metadata": {"state": state}},
    )


class RunReasoningLabTool(BaseTool):
    def get_definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="run_reasoning_lab",
            description=(
                "Prepare the one experiment selected by the learner. Call once with auto "
                "before giving any answer or explanation. Wait for the learner's prediction."
            ),
            parameters=[
                ToolParameter(
                    "relation", "string", "Selected relation", enum=list(get_args(Relation))
                )
            ],
        )

    async def execute(self, **kwargs: Any) -> ToolResult:
        slot = kwargs.pop("_lab_turn", None)
        kwargs.pop(TOOL_EVENT_PROJECTION, None)
        kwargs.pop("event_sink", None)
        relation = kwargs.pop("relation", None)
        if not isinstance(slot, LabTurn) or kwargs or relation not in get_args(Relation):
            return _status("needs_binding")
        selected = slot.binding["selection"]["origin"]["id"]
        if relation not in ("auto", _RELATIONS[selected]):
            return _status("needs_binding")
        # Claim before yielding. Failures and cancellation cannot reopen a spent slot.
        if not slot.claim.acquire(blocking=False):
            return _status("already_requested")
        try:
            artifact = await asyncio.to_thread(slot.prepare)
        except (PermissionError, CourseNotFoundError):
            return _status("needs_binding")
        except (OSError, ValueError):
            return _status("failed")
        if artifact["state"] != "await_prediction":
            return _status(artifact["state"])
        slot.artifact = artifact
        return _status("await_prediction", slot)
