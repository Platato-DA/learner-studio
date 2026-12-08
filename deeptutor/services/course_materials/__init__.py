"""Courseware ingestion: page statuses, knowledge points, syllabus alignment.

The public entry point is :func:`get_course_material_service`; everything else
here is the machinery behind it.
"""

from __future__ import annotations

from .service import (
    MAX_MATERIAL_BYTES,
    CourseMaterialError,
    CourseMaterialService,
    MaterialConfirmationRequiredError,
    MaterialConflictError,
    MaterialNotFoundError,
    MaterialRejectedError,
    get_course_material_service,
    list_materials_readonly,
    reset_course_material_service,
)
from .types import (
    ANALYZER_VERSION,
    KP_CANDIDATE,
    KP_CONFIRMED,
    KP_STALE,
    MATERIAL_FAILED,
    MATERIAL_INTERRUPTED,
    MATERIAL_PARSING,
    MATERIAL_PARTIAL,
    MATERIAL_QUEUED,
    MATERIAL_READY,
    PAGE_AVAILABLE,
    PAGE_PARTIAL,
    PAGE_UNAVAILABLE,
    Chapter,
    CourseMaterial,
    Evidence,
    KnowledgePoint,
    MaterialJob,
    PageRecord,
    SyllabusMatch,
)

__all__ = [
    "ANALYZER_VERSION",
    "Chapter",
    "CourseMaterial",
    "CourseMaterialError",
    "CourseMaterialService",
    "Evidence",
    "KP_CANDIDATE",
    "KP_CONFIRMED",
    "KP_STALE",
    "KnowledgePoint",
    "MATERIAL_FAILED",
    "MATERIAL_INTERRUPTED",
    "MATERIAL_PARSING",
    "MATERIAL_PARTIAL",
    "MATERIAL_QUEUED",
    "MATERIAL_READY",
    "MAX_MATERIAL_BYTES",
    "MaterialConfirmationRequiredError",
    "MaterialConflictError",
    "MaterialJob",
    "MaterialNotFoundError",
    "MaterialRejectedError",
    "PAGE_AVAILABLE",
    "PAGE_PARTIAL",
    "PAGE_UNAVAILABLE",
    "PageRecord",
    "SyllabusMatch",
    "get_course_material_service",
    "list_materials_readonly",
    "reset_course_material_service",
]
