"""The turn-scoped gate a course answer has to pass before anyone reads it.

A course-bound turn reads passages through ``course_lookup``; those passages,
and only those, are what the answer may lean on. The gate keeps that list for
the turn, asks the material service for the version of each file *now* (so a
file replaced or removed while the answer was being written stops counting),
and hands the answer to :func:`review_answer`, which decides paragraph by
paragraph what may be shown.

Repeated renderings of a round share its decision. Final settlement reopens
the current evidence, since the learner can withdraw or replace a source
after a round was displayed.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping

from .grounding import GroundedAnswer, Passage, review_answer

__all__ = ["CourseAnswerGate"]


class CourseAnswerGate:
    """What one course-bound turn read, and what it is allowed to say."""

    def __init__(
        self,
        course_id: str,
        *,
        question: str = "",
        versions: Callable[[], Mapping[str, str]] | None = None,
        verify_passage: Callable[[Passage], bool] | None = None,
    ) -> None:
        self.course_id = course_id
        self.question = question
        self._versions = versions
        self._verify_passage = verify_passage
        self._passages: dict[str, Passage] = {}
        self._decisions: dict[str, GroundedAnswer] = {}

    @property
    def has_evidence(self) -> bool:
        """Whether this turn read any passage it could cite."""
        return bool(self._passages)

    @property
    def passages(self) -> dict[str, Passage]:
        return dict(self._passages)

    def record_sources(self, sources: Iterable[object] | None) -> None:
        """Add the passages a tool result handed back to the allow-list.

        Only the fields the server itself wrote are used; a source without a
        knowledge point, a material or a version is not citable and is skipped.
        """
        for source in sources or ():
            if not isinstance(source, dict):
                continue
            point_id = str(source.get("point_id") or "").strip()
            material_id = str(source.get("material_id") or "").strip()
            version = str(source.get("version") or "").strip()
            if not (point_id and material_id and version):
                continue
            if point_id in self._passages:
                continue
            self._passages[point_id] = Passage(
                point_id=point_id,
                material_id=material_id,
                filename=str(source.get("filename") or source.get("title") or ""),
                version=version,
                page=_as_page(source.get("page")),
                page_kind=str(source.get("page_kind") or "page"),
                title=str(source.get("title") or ""),
                quote=str(source.get("snippet") or ""),
                score=0.0,
            )

    def review(self, answer: str, *, final: bool = False) -> GroundedAnswer:
        """Recheck sources at settlement even if the same draft was already shown."""
        text = answer or ""
        cached = self._decisions.get(text)
        if cached is not None and not final:
            return cached
        decision = review_answer(
            text,
            dict(self._passages),
            question=self.question,
            current_versions=self._current_versions(),
            verify_passage=self._verify_passage,
        )
        self._decisions[text] = decision
        return decision

    def _current_versions(self) -> dict[str, str] | None:
        if self._versions is None:
            return None
        try:
            return dict(self._versions())
        except Exception:
            # A version that cannot be read is not evidence of the version that
            # was read: verification then compares against nothing and the
            # paragraph is refused rather than waved through.
            return {}


def _as_page(value: object) -> int:
    try:
        page = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0
    return page if page > 0 else 0
