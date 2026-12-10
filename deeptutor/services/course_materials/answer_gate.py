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

from .grounding import CITATION_PATTERN, GroundedAnswer, Passage, review_answer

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
        resolve_passage: Callable[[str], "Passage | None"] | None = None,
    ) -> None:
        self.course_id = course_id
        self.question = question
        self._versions = versions
        self._verify_passage = verify_passage
        self._resolve_passage = resolve_passage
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
        passages = self._passages_including_cited(text)
        decision = review_answer(
            text,
            passages,
            question=self.question,
            current_versions=self._current_versions(),
            verify_passage=self._verify_passage,
        )
        self._decisions[text] = decision
        return decision

    def _passages_including_cited(self, text: str) -> dict[str, Passage]:
        """The turn's readings plus any cited id that still resolves in the live store.

        A follow-up question reuses passages an earlier round of this conversation
        already read: the model can see them in its own history, so the marker it
        writes is a real citation, not a guess. What makes that honest rather than
        a blank cheque is that the passage is re-read from the course as it exists
        *now* — a file edited or removed since either fails to resolve at all or
        hands the checker the current wording, and ``current_versions`` with
        ``verify_passage`` still re-run on every passage at review time. An id the
        live store cannot resolve stays unknown and is refused exactly as before.
        """
        passages = dict(self._passages)
        if self._resolve_passage is None or not text:
            return passages
        resolved: dict[str, Passage | None] = {}
        for written in dict.fromkeys(CITATION_PATTERN.findall(text)):
            candidates = [written]
            if not written.startswith(("kp_", "span_", "pg_")):
                candidates.append(f"kp_{written}")
            if any(candidate in passages for candidate in candidates):
                continue
            for candidate in candidates:
                if candidate not in resolved:
                    try:
                        resolved[candidate] = self._resolve_passage(candidate)
                    except Exception:
                        # A store that cannot answer is not evidence: the marker
                        # is refused rather than waved through.
                        resolved[candidate] = None
                passage = resolved[candidate]
                if passage is not None and passage.point_id == candidate:
                    passages[candidate] = passage
                    self._passages.setdefault(candidate, passage)
                    break
        return passages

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
