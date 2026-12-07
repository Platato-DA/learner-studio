"""Grounded study help for a conversation bound to one course.

The chat that opens inside a course already knows which course the learner is
working on. This tool is the only way that conversation can reach the course's
imported courseware, and it is deliberately read-only and course-scoped: the
model cannot name a course id, so it cannot quote material from another course
or another account even if it tries.

Every passage it returns carries the knowledge point id, the file, its version,
the unit (page / slide / part) and the exact quote. The answer contract in the
result is what makes ``[[kp:ID]]`` verifiable afterwards: the server checks each
marker against the passages it actually handed over, so an invented citation
is reported rather than rendered as a source.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from deeptutor.core.tool_protocol import BaseTool, ToolDefinition, ToolParameter, ToolResult
from deeptutor.services.course_materials.service import (
    MaterialConflictError,
    MaterialNotFoundError,
    get_course_material_service,
)
from deeptutor.services.course_source_spans import read_focused_passages

#: Passages per answer. Enough to cover a realistic question without handing the
#: model enough of the file to summarise it wholesale.
DEFAULT_PASSAGES = 4
MAX_PASSAGES = 6


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


class CourseLookupTool(BaseTool):
    """Search the course's courseware and return citable passages."""

    def get_definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="course_lookup",
            description=(
                "Search the courseware imported into this course and return the exact "
                "passages that bear on a question. Use it before making any claim that "
                "comes from the course, and reuse the ids it returns as citations. A "
                "claim taken from the course must end with [[kp:ID]] using one of the "
                "returned ids; anything that comes from your own knowledge instead must "
                "be marked as supplementary. When it returns no passage, say which topic "
                "or page the course does not cover yet and offer to work from what the "
                "learner can add — do not answer from general knowledge and present it as "
                "course content. For a chapter, section, or exact page use action=contents first "
                "to obtain source ids, then action=read with its file version and locator. "
                "Follow next.page and next.offset when the focused read has more original text. "
                "Use this course's passages only; external literature is unverified."
            ),
            parameters=[
                ToolParameter(
                    name="question",
                    type="string",
                    description=(
                        "Required for search (the default action). Pass the learner's "
                        "question or topic in their own words. Omit for contents and read."
                    ),
                    required=False,
                    nullable=True,
                ),
                ToolParameter(
                    "action",
                    "string",
                    "Search by topic, list the contents, or read a focused range.",
                    required=False,
                    nullable=True,
                    enum=["search", "contents", "read"],
                ),
                ToolParameter(
                    "material_id",
                    "string",
                    "Source id returned by contents; required to read.",
                    required=False,
                    nullable=True,
                ),
                ToolParameter(
                    "version",
                    "string",
                    "Original version returned by contents; required to read.",
                    required=False,
                    nullable=True,
                ),
                ToolParameter(
                    "chapter_id",
                    "string",
                    "Exact chapter or section id from the contents.",
                    required=False,
                    nullable=True,
                ),
                ToolParameter(
                    "page",
                    "integer",
                    "Read this page, or start here inside the selected chapter.",
                    required=False,
                    nullable=True,
                    minimum=1,
                ),
                ToolParameter(
                    "offset",
                    "integer",
                    "Advance within the page using the previous response's next offset.",
                    required=False,
                    nullable=True,
                    minimum=0,
                ),
            ],
        )

    async def execute(self, **kwargs: Any) -> ToolResult:
        course_id = _text(kwargs.get("_course_id"))
        question = _text(kwargs.get("question"))
        if not course_id:
            return ToolResult(
                content=(
                    "This conversation is not attached to a course, so there is no "
                    "courseware to search. Answer from general knowledge and label it as "
                    "supplementary."
                ),
                success=False,
            )
        action = _text(kwargs.get("action")) or "search"
        service = get_course_material_service()
        if action == "contents":
            rows = await asyncio.to_thread(service.list_materials, course_id)
            return ToolResult(
                content=json.dumps(
                    {
                        "materials": [
                            {
                                "id": row.id,
                                "filename": row.filename,
                                "version": row.version,
                                "page_kind": row.page_kind,
                                "page_count": row.page_count,
                                "chapters": [
                                    {
                                        "id": chapter.id,
                                        "title": chapter.title,
                                        "first": chapter.start_page,
                                        "last": chapter.end_page,
                                    }
                                    for chapter in row.chapters
                                ],
                            }
                            for row in rows[:20]
                        ],
                        "has_more_materials": len(rows) > 20,
                    },
                    ensure_ascii=False,
                )
            )
        if action == "read":
            return await self._read(service, course_id, kwargs)
        if action != "search" or not question:
            return ToolResult(
                content="question is required: pass what the learner asked or the topic to ground.",
                success=False,
            )

        payload = await asyncio.to_thread(service.search, course_id, question)
        passages = payload.get("passages") or []
        if not passages:
            return ToolResult(
                content=json.dumps(
                    {
                        "passages": [],
                        "reason": "no_evidence",
                        "searched": payload.get("materials_searched") or [],
                        "guidance": (
                            "No imported page or slide covers this. Name the gap concretely "
                            "— which topic, which page, or that the material was never "
                            "readable — and ask for the missing handout. Do not answer as "
                            "if the course said it."
                        ),
                    },
                    ensure_ascii=False,
                ),
                metadata={"course_grounding": payload},
            )

        return self._sourced(
            payload,
            {
                "passages": passages,
                "citations": payload.get("context", ""),
                "contract": payload.get("contract", ""),
            },
        )

    async def _read(self, service, course_id: str, kwargs: dict[str, Any]) -> ToolResult:
        material_id = _text(kwargs.get("material_id"))
        version = _text(kwargs.get("version"))
        page, offset = kwargs.get("page"), kwargs.get("offset")
        chapter = _text(kwargs.get("chapter_id")) or None
        if (
            not material_id
            or len(version) != 64
            or (page is None and chapter is None)
            or (page is not None and type(page) is not int)
            or (offset is not None and type(offset) is not int)
        ):
            return ToolResult(
                content="Read needs the material id, current version, and a page or contents entry.",
                success=False,
            )
        try:
            payload = await asyncio.to_thread(
                read_focused_passages,
                course_id,
                material_id,
                version=version,
                page=page,
                chapter_id=chapter,
                offset=offset or 0,
                limit=MAX_PASSAGES,
                service=service,
            )
        except (MaterialConflictError, MaterialNotFoundError):
            return ToolResult(
                content="The requested original version or location is unavailable. Check contents again.",
                success=False,
            )
        return self._sourced(
            payload,
            {
                **payload,
                "contract": "Cite these exact passages with [[kp:ID]]. Follow next to read the rest of this location. Do not invent a source or claim that an unread page was read.",
            },
        )

    @staticmethod
    def _sourced(payload: dict[str, Any], body: dict[str, Any]) -> ToolResult:
        return ToolResult(
            content=json.dumps(body, ensure_ascii=False),
            sources=[
                {
                    "title": passage.get("title") or passage.get("filename"),
                    "filename": passage.get("filename"),
                    "snippet": passage.get("quote"),
                    "page": passage.get("page"),
                    "material_id": passage.get("material_id"),
                    "version": passage.get("version"),
                    "page_kind": passage.get("page_kind"),
                    "point_id": passage.get("point_id"),
                }
                for passage in payload["passages"]
            ],
            metadata={"course_grounding": payload},
        )
