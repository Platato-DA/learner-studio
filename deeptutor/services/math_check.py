"""Run bounded mathematical checks in a disposable local Python process."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import BoundedSemaphore
import time
from typing import Annotated, Literal

import psutil
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

MathOperation = Literal[
    "simplify",
    "differentiate",
    "integrate",
    "solve",
    "substitute",
    "convert",
    "compare",
]
_Expression = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=192)]
_Unit = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
_Variable = Annotated[str, StringConstraints(pattern=r"^[a-df-zA-DF-Z]$")]
_WORKER = Path(__file__).with_name("math_check_worker.py")
_SLOTS = BoundedSemaphore(2)
_MEMORY_CAP = 256 * 1024 * 1024
_WALL_SECONDS = 4
_EXPLICIT_UNIT = re.compile(r"(\S(?:.*\S)?)\s+([A-Za-zµμ°\u3400-\u9fff][\wµμ°^²³*/·-]*)$")
_JOINED_UNIT = re.compile(r"(.+[0-9)]|[0-9])([A-Za-zµμ°\u3400-\u9fff][\wµμ°^²³*/·-]*)$")
_UNIT_ALIASES = {
    "米": "m",
    "厘米": "cm",
    "毫米": "mm",
    "千米": "km",
    "公里": "km",
    "千克": "kg",
    "公斤": "kg",
    "克": "g",
    "毫克": "mg",
    "秒": "s",
    "分钟": "min",
    "小时": "h",
    "升": "L",
    "毫升": "mL",
    "米/秒": "m/s",
    "千米/小时": "km/h",
    "公里/小时": "km/h",
}


class MathCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: MathOperation
    expression: _Expression
    variable: _Variable = "x"
    substitutions: dict[_Variable, _Expression] = Field(default_factory=dict, max_length=6)
    other: _Expression | None = None
    from_unit: _Unit | None = None
    to_unit: _Unit | None = None
    absolute_tolerance: _Expression | None = None
    relative_tolerance: _Expression | None = None
    numeric_only: bool = False

    @model_validator(mode="after")
    def operation_fields(self):
        if self.operation == "convert" and (not self.from_unit or not self.to_unit):
            raise ValueError("Conversion requires both units.")
        if self.operation == "compare" and (
            not self.other or bool(self.from_unit) != bool(self.to_unit)
        ):
            raise ValueError("Comparison requires a second expression and paired units when used.")
        if self.operation == "substitute" and not self.substitutions:
            raise ValueError("Substitution requires at least one value.")
        return self


class MathCheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: MathOperation | Literal["invalid"]
    status: Literal["verified", "unverified"]
    result: str | None = Field(default=None, max_length=3000)
    latex: str | None = Field(default=None, max_length=3000)
    reason: str | None = Field(default=None, max_length=80)
    unit: str | None = Field(default=None, max_length=40)
    scope: (
        Literal[
            "real_common_domain",
            "where_real_differentiable",
            "unit_conversion",
            "numeric_comparison",
            "antiderivative_on_common_domain",
            "real_polynomial_solutions",
        ]
        | None
    ) = None
    equivalent: bool | None = None


class _MathWorkerError(RuntimeError):
    pass


def _communicate_with_limits(process: subprocess.Popen, data: bytes) -> bytes:
    deadline = time.monotonic() + _WALL_SECONDS
    try:
        child = psutil.Process(process.pid)
    except psutil.NoSuchProcess:
        child = None
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise _MathWorkerError("time_limit")
        try:
            output, _ = process.communicate(data, timeout=min(remaining, 0.025))
            return output
        except subprocess.TimeoutExpired:
            # communicate retains partially transmitted stdin across polls.
            data = None
            if child is not None:
                try:
                    memory = child.memory_info().rss
                except psutil.NoSuchProcess:
                    child = None
                except psutil.AccessDenied as exc:
                    raise _MathWorkerError("worker_limits_unavailable") from exc
                else:
                    if memory > _MEMORY_CAP:
                        raise _MathWorkerError("memory_limit")


def run_math_check(request: MathCheckRequest | dict) -> MathCheckResult:
    """Calculate in fresh process state and settle it before returning a receipt."""
    try:
        checked = MathCheckRequest.model_validate(request)
    except ValidationError:
        return MathCheckResult(operation="invalid", status="unverified", reason="invalid_request")

    def unverified(reason: str) -> MathCheckResult:
        return MathCheckResult(operation=checked.operation, status="unverified", reason=reason)

    if not _SLOTS.acquire(blocking=False):
        return unverified("worker_busy")
    try:
        # -I ignores inherited Python settings and user import directories. The
        # script and interpreter paths are fixed by the installed application.
        environment = {
            key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ
        }
        try:
            with subprocess.Popen(  # nosec B603: fixed executable/script, restricted JSON stdin
                [sys.executable, "-I", "-B", str(_WORKER)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=environment,
            ) as child:
                try:
                    output = _communicate_with_limits(
                        child, checked.model_dump_json(exclude_none=True).encode("utf-8")
                    )
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.communicate()
            if child.returncode != 0 or len(output) > 16000:
                return unverified("worker_limit_or_failure")
        except _MathWorkerError as exc:
            return unverified(str(exc))
        except OSError:
            return unverified("worker_unavailable")
        try:
            data = json.loads(output)
            return MathCheckResult.model_validate({**data, "operation": checked.operation})
        except (ValidationError, ValueError, TypeError):
            return unverified("worker_result_invalid")
    finally:
        _SLOTS.release()


def grade_numeric_answer(
    answer: str,
    expected: str,
    *,
    unit: str | None = None,
    absolute_tolerance: str = "0",
    relative_tolerance: str = "0",
) -> MathCheckResult:
    """Grade a declared numeric exercise using exact expressions and trusted tolerances."""
    answer = answer.strip().replace("−", "-").replace("×", "*").replace("÷", "/")
    input_unit = None
    if unit:
        match = _EXPLICIT_UNIT.fullmatch(answer) or _JOINED_UNIT.fullmatch(answer)
        if match is None:
            return MathCheckResult(operation="compare", status="unverified", reason="unit_required")
        answer, input_unit = match.groups()
        input_unit = _UNIT_ALIASES.get(input_unit, input_unit)
    return run_math_check(
        {
            "operation": "compare",
            "expression": answer,
            "other": expected,
            "from_unit": input_unit,
            "to_unit": _UNIT_ALIASES.get(unit, unit) if unit else None,
            "absolute_tolerance": absolute_tolerance,
            "relative_tolerance": relative_tolerance,
            "numeric_only": True,
        }
    )


def is_stem_space(course_id: str) -> bool:
    """Resolve the subject family from a real, active space in the current workspace."""
    if not course_id:
        return False
    from deeptutor.services.courses import CourseNotFoundError, get_course_service

    try:
        course = get_course_service().get(course_id)
    except CourseNotFoundError:
        return False
    return course.status == "active" and course.subject_family == "stem"
