"""Verified mathematics for a STEM learning-space turn."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from deeptutor.core.tool_protocol import BaseTool, ToolDefinition, ToolParameter, ToolResult
from deeptutor.services.math_check import MathCheckResult, is_stem_space, run_math_check


class MathCheckTool(BaseTool):
    def get_definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="math_check",
            description=(
                "Check a specific mathematical step in this STEM space using the local symbolic "
                "engine. A verified result is limited to the operation and scope returned. "
                "Use it before describing a calculation or identity as checked. Use an explicit "
                "multiplication sign, ASCII single-letter variables, pi, sqrt, log, and parentheses. "
                "Solve accepts a single real polynomial equation with = or an expression equal to zero. "
                "Integrate returns an antiderivative; mention the arbitrary constant. Treat unverified "
                "results as uncertain and never use them as evidence for a claim from courseware."
            ),
            parameters=[
                ToolParameter(
                    "operation",
                    "string",
                    "The mathematical operation.",
                    enum=[
                        "simplify",
                        "differentiate",
                        "integrate",
                        "solve",
                        "substitute",
                        "convert",
                        "compare",
                    ],
                ),
                ToolParameter(
                    "expression", "string", "The expression or polynomial equation to check."
                ),
                ToolParameter(
                    "variable",
                    "string",
                    "Single-letter variable; defaults to x.",
                    required=False,
                    nullable=True,
                ),
                ToolParameter(
                    "other",
                    "string",
                    "The second expression for comparison.",
                    required=False,
                    nullable=True,
                ),
                ToolParameter(
                    "substitutions",
                    "object",
                    'Map variable names to values, for example {"x":"2"}.',
                    required=False,
                    nullable=True,
                ),
                ToolParameter(
                    "from_unit",
                    "string",
                    "Unit of the input value, e.g. km/h.",
                    required=False,
                    nullable=True,
                ),
                ToolParameter(
                    "to_unit",
                    "string",
                    "Target unit or unit of the other value, e.g. m/s.",
                    required=False,
                    nullable=True,
                ),
            ],
        )

    async def execute(self, **kwargs: Any) -> ToolResult:
        course_id = str(kwargs.pop("_course_id", "") or "")
        if not await asyncio.to_thread(is_stem_space, course_id):
            result = MathCheckResult(
                operation="invalid", status="unverified", reason="requires_stem_space"
            )
        else:
            fields = {parameter.name for parameter in self.get_definition().parameters}
            result = await asyncio.to_thread(
                run_math_check,
                {
                    key: value
                    for key, value in kwargs.items()
                    if key in fields and value is not None
                },
            )
        receipt = result.model_dump(exclude_none=True)
        return ToolResult(
            content=json.dumps(receipt, ensure_ascii=False),
            metadata={"math_check": receipt},
            success=result.status == "verified",
        )
