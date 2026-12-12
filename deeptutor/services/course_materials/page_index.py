"""Versioned source-page anchors and bounded, workspace-local inverted indexes."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
import re
from typing import Iterable

from .analyze import token_set
from .grounding import READABLE, Passage
from .types import (
    MAX_QUOTE_CHARS,
    PAGE_UNAVAILABLE,
    REASON_OCR_LOW_CONFIDENCE,
    CourseMaterial,
    Evidence,
    KnowledgePoint,
    PageRecord,
    quote_digest,
    stable_id,
)

# A formula can be the only searchable text on a page. Keep its spelling,
# including the conditional bar, rather than matching every occurrence of P.
_FORMULA = re.compile(r"[a-zA-Z]{1,8}\s*\([^()\n]{1,48}\)")
_PAGE_NUMBER = re.compile(r"第\s*(\d{1,3})\s*[页頁张張]|(?:page|slide)\s+(\d{1,3})\b", re.I)
_OVERVIEW = re.compile(
    r"概览|概述|讲了什么|主要内容|总结|复习提纲|总结一下|summari[sz]e|overview|main points", re.I
)
_ANCHOR = re.compile(r"pg_(\d{1,3})_(\d{1,5})_([0-9a-f]{12})")
_STRIDE = MAX_QUOTE_CHARS - 40
_METHOD_HEADINGS = frozenset({"method", "methods", "methodology"})


def terms(text: str) -> set[str]:
    words = token_set(text)
    words.update(
        re.sub(r"\s", "", pair).casefold()
        for pair in re.findall(r"[a-zA-Zα-ωΑ-Ωµ]{1,24}\s*=\s*[-+]?\d+(?:\.\d+)?", text)
    )
    words.update(re.sub(r"\s", "", formula).casefold() for formula in _FORMULA.findall(text))
    words.update(re.findall(r"\b(?:ai|ph|ap|ml|vr|ar|ux|ui)\b", text.casefold()))
    return words


def page_points(material: CourseMaterial, pages: Iterable[PageRecord]):
    """Anchor exact, overlapping substrings, including unpunctuated slide text."""
    for page in pages:
        if page.status == PAGE_UNAVAILABLE or page.reason == REASON_OCR_LOW_CONFIDENCE:
            continue
        text = page.effective_text()
        # Keep even the last, short text-layer anchor stable when a figure is read.
        sections = [(0, len(page.text), False)]
        if page.visual_text:
            sections.append((len(text) - len(page.visual_text), len(text), True))
        for left, end, visual in sections:
            for start in range(left, end, _STRIDE):
                quote = text[start : min(start + MAX_QUOTE_CHARS, end)]
                if quote.strip():
                    digest = quote_digest(quote)
                    identity = stable_id(
                        "source",
                        material.id,
                        material.version,
                        str(page.number),
                        str(start),
                        digest,
                    ).split("_")[-1]
                    yield KnowledgePoint(
                        id=f"pg_{page.number}_{start}_{identity}",
                        chapter_id="",
                        title=quote.strip().splitlines()[0][:80],
                        summary=quote,
                        page=page.number,
                        evidence=[
                            Evidence(
                                page.number,
                                start,
                                start + len(quote),
                                quote,
                                digest,
                                page.ocr or visual,
                            )
                        ],
                    )
                if start + MAX_QUOTE_CHARS >= end:
                    break


def page_anchor(
    material: CourseMaterial, point_id: str, pages: Iterable[PageRecord]
) -> KnowledgePoint | None:
    match = _ANCHOR.fullmatch(point_id)
    if not match:
        return None
    number = int(match[1])
    return next(
        (
            p
            for p in page_points(material, (row for row in pages if row.number == number))
            if p.id == point_id
        ),
        None,
    )


def page_postings(points: Iterable[KnowledgePoint]) -> dict[str, list[tuple[int, float]]]:
    postings: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for offset, point in enumerate(points):
        title = terms(point.title)
        for word in title | terms(point.evidence[0].quote):
            postings[word].append((offset, 1.5 if word in title else 1.0))
    return dict(postings)


def valid_postings(postings: object, count: int) -> bool:
    # Malformed auxiliary data in a restored snapshot is rebuilt from its pages.
    if not isinstance(postings, dict):
        return False
    return all(
        isinstance(entries, list)
        and all(
            isinstance(pair, list)
            and len(pair) == 2
            and type(pair[0]) is int
            and 0 <= pair[0] < count
            and pair[1] in (1.0, 1.5)
            for pair in entries
        )
        for entries in postings.values()
    )


class CourseIndex:
    def __init__(self, materials, load_pages):
        self.materials = []
        self.originals = {}
        self.rows: list[Passage] = []
        self.postings: dict[str, list[tuple[int, float]]] = defaultdict(list)
        for material in materials:
            if material.status not in READABLE and not material.has_retained_pages:
                continue
            material_start = len(self.rows)
            chapters = {row.id: row.title for row in material.chapters}
            pages, stored = load_pages(material)
            readable_pages = {
                page.number: page.text
                for page in pages
                if page.status != PAGE_UNAVAILABLE and page.reason != REASON_OCR_LOW_CONFIDENCE
            }
            for point in material.knowledge_points:
                if point.status == "stale" or not point.evidence:
                    continue
                evidence = point.evidence[0]
                page_text = readable_pages.get(evidence.page, "")
                if not evidence.quote or page_text[evidence.start : evidence.end] != evidence.quote:
                    continue
                if quote_digest(evidence.quote) != evidence.quote_hash:
                    continue
                index = len(self.rows)
                self.rows.append(self.passage(material, point))
                title = terms(point.title)
                words = terms(
                    point.evidence[0].quote
                    + " "
                    + point.summary
                    + " "
                    + chapters.get(point.chapter_id, "")
                )
                for word in title | words:
                    self.postings[word].append((index, 1.5 if word in title else 1.0))

            originals = list(page_points(material, pages))
            self.originals[(material.id, material.version)] = originals
            start = len(self.rows)
            self.rows.extend(self.passage(material, point) for point in originals)
            # Older versions stored original pages without postings. They enter
            # the same in-memory index on first read without mutating a backup.
            raw = stored if valid_postings(stored, len(originals)) else page_postings(originals)
            for word, entries in raw.items():
                self.postings[word].extend((start + offset, weight) for offset, weight in entries)
            if len(self.rows) > material_start:
                self.materials.append((material.id, material.filename, material.version))

    @staticmethod
    def passage(material, point) -> Passage:
        evidence = point.evidence[0]
        return Passage(
            point.id,
            material.id,
            material.filename,
            material.version,
            evidence.page,
            material.page_kind,
            point.title,
            evidence.quote,
            0,
        )

    def search(
        self, question: str, *, limit: int, bindings: set[tuple[str, str]] | None = None
    ) -> list[Passage]:
        # A scoped library selection must match both the id and the edition.
        asked = terms(question)
        # A student often names a paper section in a different language from its heading.
        if "方法" in question and any(word in question for word in ("论文", "研究", "实验")):
            asked.update(_METHOD_HEADINGS)
        elif _METHOD_HEADINGS.intersection(asked):
            asked.add("方法")
        scores: dict[int, float] = defaultdict(float)
        for word in asked:
            for index, weight in self.postings.get(word, ()):
                scores[index] += weight
        page_match = _PAGE_NUMBER.search(question)
        number = int(page_match[1] or page_match[2]) if page_match else None
        overview = _OVERVIEW.search(question)
        if number or (overview and not scores):
            for index, row in enumerate(self.rows):
                if number and row.page == number or (not number and overview):
                    scores[index] += max(1, len(asked) + 1)
        literal = question.strip().casefold()
        ranked = []
        for index, score in scores.items():
            row = self.rows[index]
            if bindings is not None and (row.material_id, row.version) not in bindings:
                continue
            # Prefer the student's existing point when a page and its point
            # match the same vocabulary. Unmatched page content remains eligible.
            rank = score if row.point_id.startswith("pg_") else score + 0.6
            if literal and literal in row.quote.casefold():
                rank += 1.0
            ranked.append((-rank, row.material_id, row.page, index))
        ranked.sort()
        results = []
        for negative, _, _, index in ranked:
            row = self.rows[index]
            if any(
                row.material_id == other.material_id
                and row.page == other.page
                and (row.quote in other.quote or other.quote in row.quote)
                for other in results
            ):
                continue
            results.append(replace(row, score=-negative))
            if len(results) >= limit:
                break
        return results


@lru_cache(maxsize=8)
def index_for_generation(root: Path, course_id: str, generation: tuple) -> CourseIndex:
    from .service import CourseMaterialService

    service = CourseMaterialService(root=root, reconcile=False)
    return CourseIndex(
        service.list_materials(course_id), lambda m: service._indexed_pages(m, for_search=True)
    )
