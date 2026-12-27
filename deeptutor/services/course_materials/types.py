"""Data shapes for course materials parsed into pages, chapters and points.

A course material is the *original* a student uploaded for a course, plus a
per-page account of what the parser could read from it. That account is what
makes an answer checkable: a knowledge point carries the page and character
range it came from, so a click can reopen the exact sentence instead of a
vague "the PDF says so".

Everything here is plain data with explicit dict round-trips. Stored files are
user-writable JSON, so every reader clamps and drops rows it cannot trust
rather than raising: a hand-edited row must not take a whole course down.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import re

#: Page states. A page is never silently omitted: a failed page stays in the
#: denominator of every coverage number the UI shows.
PAGE_AVAILABLE = "available"
PAGE_PARTIAL = "partial"
PAGE_UNAVAILABLE = "unavailable"
PAGE_STATUSES: tuple[str, ...] = (PAGE_AVAILABLE, PAGE_PARTIAL, PAGE_UNAVAILABLE)

#: Why a page is partial or unavailable. The code is stable; the sentence shown
#: to a student is built from it in the API layer so both languages can render
#: the same fact.
REASON_VISUAL = "visual_read"
REASON_TEXT_LAYER = "text_layer"
REASON_SPARSE_TEXT = "sparse_text"
REASON_NO_POINTS = "no_points"
REASON_IMAGE_ONLY = "image_only"
REASON_EMPTY_PAGE = "empty_page"
REASON_ENCRYPTED = "encrypted"
REASON_CORRUPT = "corrupt"
REASON_TIME_BUDGET = "time_budget"
REASON_UNSUPPORTED = "unsupported"
#: Past the per-file page cap: the page exists and the format is fine, the
#: automatic read simply stops there. Calling it "unsupported" sent the
#: student looking for a format conversion that would not help.
REASON_PAGE_LIMIT_EXCEEDED = "page_limit_exceeded"
REASON_OCR_LOW_CONFIDENCE = "ocr_low_confidence"
REASON_FORMULA_TEXT_INCOMPLETE = "formula_text_incomplete"

PAGE_REASONS: tuple[str, ...] = (
    REASON_TEXT_LAYER,
    REASON_VISUAL,
    REASON_SPARSE_TEXT,
    REASON_NO_POINTS,
    REASON_IMAGE_ONLY,
    REASON_EMPTY_PAGE,
    REASON_ENCRYPTED,
    REASON_CORRUPT,
    REASON_TIME_BUDGET,
    REASON_UNSUPPORTED,
    REASON_PAGE_LIMIT_EXCEEDED,
    REASON_OCR_LOW_CONFIDENCE,
    REASON_FORMULA_TEXT_INCOMPLETE,
)

#: Material lifecycle. ``partial`` is a first-class success: most real decks
#: parse with a few unreadable pages, and calling that a failure would hide the
#: pages that did work.
MATERIAL_QUEUED = "queued"
MATERIAL_PARSING = "parsing"
MATERIAL_READY = "ready"
MATERIAL_PARTIAL = "partial"
MATERIAL_AWAITING_VISION = "awaiting_vision"
MATERIAL_FAILED = "failed"
MATERIAL_INTERRUPTED = "interrupted"
MATERIAL_STATUSES: tuple[str, ...] = (
    MATERIAL_QUEUED,
    MATERIAL_PARSING,
    MATERIAL_READY,
    MATERIAL_PARTIAL,
    MATERIAL_FAILED,
    MATERIAL_INTERRUPTED,
    MATERIAL_AWAITING_VISION,
)

#: A knowledge point starts as a suggestion. Only the student's confirmation
#: turns it into course structure; ``stale`` marks one whose evidence no longer
#: matches the current original or syllabus.
KP_CANDIDATE = "candidate"
KP_CONFIRMED = "confirmed"
KP_STALE = "stale"
KP_STATUSES: tuple[str, ...] = (KP_CANDIDATE, KP_CONFIRMED, KP_STALE)

#: Bumped when extraction or derivation changes enough that old evidence should
#: be re-derived rather than trusted.
ANALYZER_VERSION = "course-material-v1"

MAX_PAGES = 400
MAX_CHARS_PER_PAGE = 6000
MAX_TITLE_CHARS = 120
MAX_SUMMARY_CHARS = 320
MAX_QUOTE_CHARS = 280
MAX_CHAPTERS = 24
MAX_POINTS_PER_CHAPTER = 8
MAX_EVIDENCE_PER_POINT = 3
MAX_SYLLABUS_CANDIDATES = 4


def normalise_text(value: object) -> str:
    """Collapse whitespace without destroying paragraph breaks worth reading."""
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [" ".join(line.split()) for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def quote_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def stable_id(prefix: str, *parts: str) -> str:
    """Deterministic id so re-parsing the same bytes keeps the same identity."""
    joined = "\x1f".join(str(part or "") for part in parts)
    return f"{prefix}_{hashlib.sha256(joined.encode('utf-8')).hexdigest()[:12]}"


def _clip(value: object, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _as_int(value: object, default: int = 0) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _as_bool(value: object) -> bool:
    return bool(value)


def _unit_rows(raw: object) -> list[dict[str, object]]:
    """Clamp stored syllabus-alignment rows back into the shape the UI reads."""
    allowed = {"unmatched", "candidate", "confirmed"}
    rows: list[dict[str, object]] = []
    for row in raw if isinstance(raw, list) else []:
        if not isinstance(row, dict):
            continue
        unit_id = str(row.get("unit_id") or "").strip()
        if not unit_id:
            continue
        weight_raw = row.get("weight")
        try:
            weight = None if weight_raw is None else max(0.0, min(100.0, float(weight_raw)))
        except (TypeError, ValueError):
            weight = None
        status = str(row.get("status") or "unmatched").strip()
        candidates: list[dict[str, object]] = []
        for candidate in row.get("candidates") if isinstance(row.get("candidates"), list) else []:
            if not isinstance(candidate, dict):
                continue
            point_id = str(candidate.get("point_id") or "").strip()
            if not point_id:
                continue
            try:
                score = max(0.0, min(1.0, float(candidate.get("score") or 0.0)))
            except (TypeError, ValueError):
                score = 0.0
            candidates.append(
                {
                    "point_id": point_id,
                    "title": _clip(candidate.get("title"), MAX_TITLE_CHARS),
                    "page": max(1, _as_int(candidate.get("page"), 1)),
                    "score": round(score, 3),
                    "status": str(candidate.get("status") or KP_CANDIDATE)[:16],
                }
            )
        rows.append(
            {
                "unit_id": unit_id[:64],
                "title": _clip(row.get("title"), MAX_TITLE_CHARS),
                "weight": weight,
                "exam_date": str(row.get("exam_date") or "").strip()[:10],
                "status": status if status in allowed else "unmatched",
                "candidates": candidates[:MAX_SYLLABUS_CANDIDATES],
            }
        )
    return rows[:64]


@dataclass(slots=True)
class PageSpan:
    """One detected heading run on a page, used to group chapters."""

    page: int
    text: str
    size: float

    def to_dict(self) -> dict[str, object]:
        return {"page": self.page, "text": self.text, "size": round(self.size, 2)}


@dataclass(slots=True)
class Evidence:
    """A sentence a claim points at, addressed inside one immutable version.

    The offsets are relative to the stored page text of *this* parse. A quote is
    never accepted from the client — the server copies it from the stored page
    and re-hashes it on read, so a changed file cannot inherit an old citation.
    """

    page: int
    start: int
    end: int
    quote: str
    quote_hash: str
    ocr: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "page": self.page,
            "start": self.start,
            "end": self.end,
            "quote": self.quote,
            "quote_hash": self.quote_hash,
            "ocr": self.ocr,
        }

    @classmethod
    def from_dict(cls, raw: object) -> "Evidence | None":
        if not isinstance(raw, dict):
            return None
        quote = _clip(raw.get("quote"), MAX_QUOTE_CHARS)
        if not quote:
            return None
        start = max(0, _as_int(raw.get("start")))
        end = max(start, _as_int(raw.get("end"), start + len(quote)))
        return cls(
            page=max(1, _as_int(raw.get("page"), 1)),
            start=start,
            end=end,
            quote=quote,
            quote_hash=str(raw.get("quote_hash") or quote_digest(quote))[:64],
            ocr=_as_bool(raw.get("ocr")),
        )


@dataclass(slots=True)
class SyllabusMatch:
    unit_id: str
    score: float
    basis: str

    def to_dict(self) -> dict[str, object]:
        return {"unit_id": self.unit_id, "score": round(self.score, 3), "basis": self.basis}

    @classmethod
    def from_dict(cls, raw: object) -> "SyllabusMatch | None":
        if not isinstance(raw, dict):
            return None
        unit_id = str(raw.get("unit_id") or "").strip()
        if not unit_id:
            return None
        try:
            score = float(raw.get("score") or 0.0)
        except (TypeError, ValueError):
            score = 0.0
        return cls(
            unit_id=unit_id, score=max(0.0, min(1.0, score)), basis=str(raw.get("basis") or "")[:32]
        )


@dataclass(slots=True)
class KnowledgePoint:
    id: str
    chapter_id: str
    title: str
    summary: str
    page: int
    evidence: list[Evidence] = field(default_factory=list)
    syllabus_matches: list[SyllabusMatch] = field(default_factory=list)
    status: str = KP_CANDIDATE
    confirmed_at: float = 0.0
    terms: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "chapter_id": self.chapter_id,
            "title": self.title,
            "summary": self.summary,
            "page": self.page,
            "evidence": [item.to_dict() for item in self.evidence],
            "syllabus_matches": [item.to_dict() for item in self.syllabus_matches],
            "status": self.status,
            "confirmed_at": self.confirmed_at,
            "terms": list(self.terms),
        }

    @classmethod
    def from_dict(cls, raw: object) -> "KnowledgePoint | None":
        if not isinstance(raw, dict):
            return None
        point_id = str(raw.get("id") or "").strip()
        title = _clip(raw.get("title"), MAX_TITLE_CHARS)
        if not point_id or not title:
            return None
        status = str(raw.get("status") or KP_CANDIDATE).strip()
        evidence_rows = raw.get("evidence")
        evidence = [
            item
            for item in (
                Evidence.from_dict(row)
                for row in (evidence_rows if isinstance(evidence_rows, list) else [])
            )
            if item is not None
        ][:MAX_EVIDENCE_PER_POINT]
        match_rows = raw.get("syllabus_matches")
        matches = [
            item
            for item in (
                SyllabusMatch.from_dict(row)
                for row in (match_rows if isinstance(match_rows, list) else [])
            )
            if item is not None
        ][:MAX_SYLLABUS_CANDIDATES]
        terms_rows = raw.get("terms")
        terms = [
            _clip(term, 60)
            for term in (terms_rows if isinstance(terms_rows, list) else [])
            if str(term).strip()
        ][:8]
        return cls(
            id=point_id,
            chapter_id=str(raw.get("chapter_id") or "").strip(),
            title=title,
            summary=_clip(raw.get("summary"), MAX_SUMMARY_CHARS),
            page=max(1, _as_int(raw.get("page"), 1)),
            evidence=evidence,
            syllabus_matches=matches,
            status=status if status in KP_STATUSES else KP_CANDIDATE,
            confirmed_at=float(raw.get("confirmed_at") or 0.0),
            terms=terms,
        )


@dataclass(slots=True)
class Chapter:
    id: str
    title: str
    start_page: int
    end_page: int
    pages: list[int] = field(default_factory=list)
    source: str = "heading"

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "title": self.title,
            "start_page": self.start_page,
            "end_page": self.end_page,
            "pages": list(self.pages),
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, raw: object) -> "Chapter | None":
        if not isinstance(raw, dict):
            return None
        chapter_id = str(raw.get("id") or "").strip()
        title = _clip(raw.get("title"), MAX_TITLE_CHARS)
        if not chapter_id or not title:
            return None
        pages_rows = raw.get("pages")
        pages = sorted(
            {
                max(1, _as_int(value))
                for value in (pages_rows if isinstance(pages_rows, list) else [])
            }
        )
        start = max(1, _as_int(raw.get("start_page"), pages[0] if pages else 1))
        end = max(start, _as_int(raw.get("end_page"), pages[-1] if pages else start))
        return cls(
            id=chapter_id,
            title=title,
            start_page=start,
            end_page=end,
            pages=pages,
            source=str(raw.get("source") or "heading")[:24],
        )


@dataclass(slots=True)
class PageRecord:
    """One page's stored text plus how trustworthy reading it is."""

    number: int
    status: str
    reason: str
    characters: int
    ocr: bool = False
    images: int = 0
    text: str = ""
    #: Mean word confidence reported by the OCR engine, 0-1. -1 means no OCR
    #: measurement was taken (text layer, or OCR never ran on this machine).
    ocr_confidence: float = -1.0

    visual_text: str = ""
    visual_read: bool = False
    #: Slides retain searchable notes after the visible text. Legacy rows
    #: have no trustworthy boundary and must not default to all-body.
    body_chars: int | None = None

    @property
    def notes_chars(self) -> int:
        if self.body_chars is None or self.body_chars == len(self.text):
            return 0
        return len(self.text) - self.body_chars - int(self.body_chars > 0)

    def effective_text(self) -> str:
        """Keep all original quote offsets stable across visual reads."""
        if self.text and self.visual_text:
            return f"{self.text}\n\n{self.visual_text}"
        return self.text or self.visual_text

    def summary(self) -> dict[str, object]:
        """Page row without the text: what the page strip needs to render."""
        row = {
            "number": self.number,
            "status": self.status,
            "reason": self.reason,
            "characters": self.characters,
            "ocr": self.ocr,
            "images": self.images,
            "visual_read": self.visual_read,
        }
        if self.ocr_confidence >= 0.0:
            row["ocr_confidence"] = round(min(1.0, self.ocr_confidence), 3)
        if self.body_chars is not None:
            row.update(body_chars=self.body_chars, notes_chars=self.notes_chars)
        return row

    def to_dict(self) -> dict[str, object]:
        return {**self.summary(), "text": self.text, "visual_text": self.visual_text}

    @classmethod
    def from_dict(cls, raw: object) -> "PageRecord | None":
        if not isinstance(raw, dict):
            return None
        number = _as_int(raw.get("number"))
        if number < 1:
            return None
        status = str(raw.get("status") or PAGE_UNAVAILABLE).strip()
        reason = str(raw.get("reason") or REASON_EMPTY_PAGE).strip()
        text = str(raw.get("text") or "")[:MAX_CHARS_PER_PAGE]
        body_chars = raw.get("body_chars")
        if (
            type(body_chars) is not int
            or not 0 <= body_chars <= len(text)
            or (0 < body_chars < len(text) and text[body_chars] != "\n")
        ):
            body_chars = None
        try:
            ocr_confidence = float(raw.get("ocr_confidence", -1.0))
        except (TypeError, ValueError):
            ocr_confidence = -1.0
        ocr_confidence = max(-1.0, min(1.0, ocr_confidence))
        return cls(
            number=number,
            status=status if status in PAGE_STATUSES else PAGE_UNAVAILABLE,
            reason=reason if reason in PAGE_REASONS else REASON_EMPTY_PAGE,
            characters=max(0, _as_int(raw.get("characters"), len(text))),
            ocr=_as_bool(raw.get("ocr")),
            images=max(0, _as_int(raw.get("images"))),
            text=text,
            ocr_confidence=ocr_confidence,
            visual_text=str(raw.get("visual_text") or "")[:MAX_CHARS_PER_PAGE],
            visual_read=_as_bool(raw.get("visual_read")),
            body_chars=body_chars,
        )


@dataclass(slots=True)
class MaterialJob:
    """Progress record for one parse attempt, durable across refreshes."""

    task_id: str
    state: str
    course_id: str = ""
    material_id: str = ""
    attempt: int = 1
    pages_done: int = 0
    pages_total: int = 0
    message: str = ""
    #: Position in the process-local parse queue: 0 when the job is running or
    #: already settled, N>0 when it is still waiting behind N-1 other parses.
    queue_position: int = 0
    started_at: float = 0.0
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "state": self.state,
            "course_id": self.course_id,
            "material_id": self.material_id,
            "attempt": self.attempt,
            "pages_done": self.pages_done,
            "pages_total": self.pages_total,
            "message": self.message,
            "queue_position": self.queue_position,
            "started_at": self.started_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, raw: object) -> "MaterialJob | None":
        if not isinstance(raw, dict):
            return None
        task_id = str(raw.get("task_id") or "").strip()
        if not task_id:
            return None
        return cls(
            task_id=task_id,
            state=str(raw.get("state") or MATERIAL_QUEUED)[:24],
            course_id=str(raw.get("course_id") or "").strip()[:64],
            material_id=str(raw.get("material_id") or "").strip()[:64],
            attempt=max(1, _as_int(raw.get("attempt"), 1)),
            pages_done=max(0, _as_int(raw.get("pages_done"))),
            pages_total=max(0, _as_int(raw.get("pages_total"))),
            message=_clip(raw.get("message"), 240),
            queue_position=max(0, _as_int(raw.get("queue_position"))),
            started_at=float(raw.get("started_at") or 0.0),
            updated_at=float(raw.get("updated_at") or 0.0),
        )


@dataclass(slots=True)
class CourseMaterial:
    """One original bound to a course, with its derived structure."""

    id: str
    course_id: str
    filename: str
    version: str
    size_bytes: int
    page_count: int
    parser: str
    parser_signature: str
    status: str
    created_at: float
    updated_at: float
    task_id: str = ""
    reason: str = ""
    pages_available: int = 0
    pages_partial: int = 0
    pages_unavailable: int = 0
    ocr_pages: int = 0
    chapters: list[Chapter] = field(default_factory=list)
    knowledge_points: list[KnowledgePoint] = field(default_factory=list)
    #: One row per syllabus unit: id, title, weight, exam date, state and the
    #: knowledge points that plausibly map onto it. Stored next to the material
    #: because it belongs to the pairing of this file and this syllabus.
    units: list[dict[str, object]] = field(default_factory=list)
    alignment_version: str = ""
    alignment_source: str = "derived"
    alignment_updated_at: float = 0.0
    resource_id: str = ""
    #: What one numbered unit means for this file: a PDF page, a slide, a Word
    #: block. The UI labels the strip from this rather than calling everything a
    #: page.
    page_kind: str = "page"

    @property
    def has_retained_pages(self) -> bool:
        """A reread may retain a current snapshot; its bytes and pages still need checking."""
        return (
            self.page_count > 0
            and self.pages_available + self.pages_partial > 0
            and self.status != MATERIAL_AWAITING_VISION
            and self.reason not in {"vision_consent_required", "vision_model_required"}
        )

    @property
    def counts(self) -> dict[str, int]:
        return {
            "available": self.pages_available,
            "partial": self.pages_partial,
            "unavailable": self.pages_unavailable,
            "ocr": self.ocr_pages,
        }

    @counts.setter
    def counts(self, value: object) -> None:
        row = value if isinstance(value, dict) else {}
        self.pages_available = max(0, _as_int(row.get("available")))
        self.pages_partial = max(0, _as_int(row.get("partial")))
        self.pages_unavailable = max(0, _as_int(row.get("unavailable")))
        self.ocr_pages = max(0, _as_int(row.get("ocr")))

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "course_id": self.course_id,
            "filename": self.filename,
            "version": self.version,
            "size_bytes": self.size_bytes,
            "page_count": self.page_count,
            "parser": self.parser,
            "parser_signature": self.parser_signature,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "task_id": self.task_id,
            "reason": self.reason,
            "counts": self.counts,
            "chapters": [chapter.to_dict() for chapter in self.chapters],
            "knowledge_points": [point.to_dict() for point in self.knowledge_points],
            "units": list(self.units),
            "alignment_version": self.alignment_version,
            "alignment_source": self.alignment_source,
            "alignment_updated_at": self.alignment_updated_at,
            "resource_id": self.resource_id,
            "page_kind": self.page_kind,
        }

    @classmethod
    def from_dict(cls, raw: object) -> "CourseMaterial | None":
        if not isinstance(raw, dict):
            return None
        material_id = str(raw.get("id") or "").strip()
        course_id = str(raw.get("course_id") or "").strip()
        if not material_id or not course_id:
            return None
        counts = raw.get("counts") if isinstance(raw.get("counts"), dict) else {}
        chapter_rows = raw.get("chapters")
        chapters = [
            item
            for item in (
                Chapter.from_dict(row)
                for row in (chapter_rows if isinstance(chapter_rows, list) else [])
            )
            if item is not None
        ][:MAX_CHAPTERS]
        point_rows = raw.get("knowledge_points")
        points = [
            item
            for item in (
                KnowledgePoint.from_dict(row)
                for row in (point_rows if isinstance(point_rows, list) else [])
            )
            if item is not None
        ]
        status = str(raw.get("status") or MATERIAL_QUEUED).strip()
        if status == MATERIAL_FAILED and raw.get("reason") in {
            "vision_consent_required",
            "vision_model_required",
        }:
            status = MATERIAL_AWAITING_VISION
        return cls(
            id=material_id,
            course_id=course_id,
            filename=_clip(raw.get("filename"), 200) or material_id,
            version=str(raw.get("version") or "").strip()[:64],
            size_bytes=max(0, _as_int(raw.get("size_bytes"))),
            page_count=max(0, _as_int(raw.get("page_count"))),
            parser=str(raw.get("parser") or "pymupdf")[:32],
            parser_signature=str(raw.get("parser_signature") or "")[:120],
            status=status if status in MATERIAL_STATUSES else MATERIAL_FAILED,
            created_at=float(raw.get("created_at") or 0.0),
            updated_at=float(raw.get("updated_at") or 0.0),
            task_id=str(raw.get("task_id") or "").strip(),
            reason=_clip(raw.get("reason"), 120),
            pages_available=max(0, _as_int(counts.get("available"))),
            pages_partial=max(0, _as_int(counts.get("partial"))),
            pages_unavailable=max(0, _as_int(counts.get("unavailable"))),
            ocr_pages=max(0, _as_int(counts.get("ocr"))),
            chapters=chapters,
            knowledge_points=points,
            units=_unit_rows(raw.get("units")),
            alignment_version=str(raw.get("alignment_version") or "").strip()[:32],
            alignment_source=str(raw.get("alignment_source") or "derived")[:24],
            alignment_updated_at=float(raw.get("alignment_updated_at") or 0.0),
            resource_id=str(raw.get("resource_id") or "").strip(),
            page_kind=_page_kind(raw.get("page_kind")),
        )


def _page_kind(value: object) -> str:
    kind = str(value or "").strip().lower()
    return kind if kind in {"page", "slide", "block"} else "page"


def sanitise_segment(value: str, *, fallback: str = "material", limit: int = 80) -> str:
    """A filename segment that cannot escape the directory it is joined into."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "")).strip("-._")
    return cleaned[: max(1, limit)] or fallback
