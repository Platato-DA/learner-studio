"""Shared staleness propagation for fixed Phase 6 layout artifacts."""

from __future__ import annotations

from deeptutor.services.writing_workbench.models import WritingProject

MAX_STALE_REASON_CHARS = 1000


def bounded_stale_reason(reason: str) -> str:
    """Return exact non-empty staleness text within the persisted contract bound."""

    if "\x00" in reason:
        raise ValueError("Artifact stale reasons cannot contain NUL characters.")
    bounded = reason.strip()[:MAX_STALE_REASON_CHARS]
    if not bounded:
        raise ValueError("Artifact stale reasons require text.")
    return bounded


def mark_layout_artifacts_stale(project: WritingProject, reason: str) -> None:
    """Mark every existing generated layout artifact record stale in-place.

    The fixed DOCX and measurement records are metadata for downstream physical
    artifacts. Content mutations keep those records and their history visible,
    but the newest mutation reason replaces the prior reason so learners know
    why a rebuild or remeasurement is required.
    """

    bounded = bounded_stale_reason(reason)
    if project.docx_export is not None:
        project.docx_export = project.docx_export.model_copy(
            update={"stale": True, "stale_reason": bounded}
        )
    if project.layout_measurement is not None:
        project.layout_measurement = project.layout_measurement.model_copy(
            update={"stale": True, "stale_reason": bounded}
        )


__all__ = [
    "MAX_STALE_REASON_CHARS",
    "bounded_stale_reason",
    "mark_layout_artifacts_stale",
]
