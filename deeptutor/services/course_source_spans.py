"""Focused reads of the exact original version stored for a learning space."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
import hashlib
import re
from typing import Any

from deeptutor.services.course_materials.extract import iter_text_blocks
from deeptutor.services.course_materials.service import (
    CourseMaterialService,
    MaterialConflictError,
    MaterialNotFoundError,
    get_course_material_service,
)
from deeptutor.services.course_materials.types import (
    MAX_CHARS_PER_PAGE,
    MAX_QUOTE_CHARS,
    CourseMaterial,
    Evidence,
    PageRecord,
    normalise_text,
    quote_digest,
)

READ_SIZE = 4500
MAX_FOCUSED_SPANS = 24
#: Hex characters of the sha256 fingerprint carried in a freshly issued span id.
#: Twelve matches the ``pg_`` anchor convention (``page_index._ANCHOR``) and keeps
#: the whole id short enough for a model to copy verbatim — the 96-character form
#: was predictably abbreviated in practice, which made every such citation
#: unresolvable. Verification recomputes the fingerprint over the original file
#: and prefix-compares, so a shorter digest never weakens the check: the text at
#: the cited offsets either is the fingerprinted quote or it is not, and the
#: writer of the id does not control what the original contains. Longer ids
#: issued before this change still parse and verify exactly.
POINT_DIGEST_CHARS = 12
_SPAN = re.compile(r"span_(cm_[a-z0-9]{1,32})_(\d{1,8})_(\d{1,8})_(\d{1,8})_([0-9a-f]{12,64})")


@contextmanager
def _verified_reader(
    service: CourseMaterialService,
    course_id: str,
    material_id: str,
    version: str,
) -> Iterator[tuple[CourseMaterial, Callable[[int], tuple[str, bool, int | None]]]]:
    material = service.get_material(course_id, material_id)
    filename, original = service.read_original(course_id, material_id, version=version)
    cached = None

    def stored_page(number: int) -> PageRecord | None:
        nonlocal cached
        if cached is None:
            cached = {page.number: page for page in service.get_pages(course_id, material_id)}
        return cached.get(number)

    def parsed(number: int) -> tuple[str, bool, int | None]:
        page = stored_page(number)
        if page is None or page.status == "unavailable" or page.reason == "ocr_low_confidence":
            return "", False, None
        text = page.effective_text()
        limited = max(len(page.text), len(page.visual_text)) >= MAX_CHARS_PER_PAGE
        return text, limited, len(text) - len(page.visual_text) if page.visual_text else None

    if filename.lower().endswith(".pdf"):
        import fitz

        try:
            document = fitz.open(stream=original, filetype="pdf")
        except fitz.FileDataError:
            document = None
        if document is None:
            yield material, parsed
        else:

            def read_pdf(number: int) -> tuple[str, bool, int | None]:
                if not 1 <= number <= len(document):
                    raise MaterialNotFoundError(f"page {number}")
                if document.needs_pass:
                    return parsed(number)
                text = normalise_text(document[number - 1].get_text("text", sort=True))
                # A scanned page may have a trusted OCR transcription from the
                # import. Never upgrade a low-confidence OCR page here.
                if not text:
                    return parsed(number)
                page = stored_page(number)
                if page and page.visual_text:
                    limited = len(page.visual_text) >= MAX_CHARS_PER_PAGE
                    return f"{text}\n\n{page.visual_text}", limited, len(text) + 2
                return text, False, None

            with document:
                yield material, read_pdf
    elif material.parser == "text":
        blocks = list(iter_text_blocks(original))

        def read_text_block(number: int) -> tuple[str, bool, int | None]:
            if not 1 <= number <= len(blocks):
                raise MaterialNotFoundError(f"block {number}")
            return normalise_text("\n".join(blocks[number - 1])), False, None

        yield material, read_text_block
    else:
        yield material, parsed

    if service.get_material(course_id, material_id).version != version:
        raise MaterialConflictError("The original file has changed.")


def read_source_page(
    course_id: str,
    material_id: str,
    *,
    version: str,
    page: int,
    offset: int = 0,
    service: CourseMaterialService | None = None,
) -> dict[str, Any]:
    """Read the selected page in bounded slices, returning a continuation."""
    service = service or get_course_material_service()
    with _verified_reader(service, course_id, material_id, version) as (material, read):
        if page < 1 or page > material.page_count:
            raise MaterialNotFoundError(f"page {page}")
        text, parsed_limit, _ = read(page)
        if offset < 0 or offset > len(text):
            raise MaterialNotFoundError("source offset")
        end = min(len(text), offset + READ_SIZE)
        return {
            "material_id": material.id,
            "filename": material.filename,
            "version": material.version,
            "page": page,
            "page_kind": material.page_kind,
            "text": text[offset:end],
            "offset": offset,
            "characters": len(text),
            "next_offset": end if end < len(text) else None,
            "status": "available" if text else "unavailable",
            "parsed_limit": parsed_limit,
        }


def _fingerprint(version: str, quote: str) -> str:
    return hashlib.sha256(f"{version}\0{quote}".encode()).hexdigest()


def _passage(
    material: CourseMaterial,
    page: int,
    start: int,
    end: int,
    quote: str,
) -> dict[str, Any]:
    digest = _fingerprint(material.version, quote)[:POINT_DIGEST_CHARS]
    return {
        "point_id": f"span_{material.id}_{page}_{start}_{end}_{digest}",
        "material_id": material.id,
        "filename": material.filename,
        "version": material.version,
        "page": page,
        "page_kind": material.page_kind,
        "title": material.filename,
        "quote": quote,
        "score": 1.0,
    }


def read_focused_passages(
    course_id: str,
    material_id: str,
    *,
    version: str,
    page: int | None = None,
    chapter_id: str | None = None,
    offset: int = 0,
    limit: int = 6,
    within_preview: bool = False,
    service: CourseMaterialService | None = None,
) -> dict[str, Any]:
    """Use a page or contents entry, with continuation across long sections."""
    service = service or get_course_material_service()
    with _verified_reader(service, course_id, material_id, version) as (material, read):
        if chapter_id:
            chapter = next((item for item in material.chapters if item.id == chapter_id), None)
            if chapter is None:
                raise MaterialNotFoundError(chapter_id)
            first, last = chapter.start_page, chapter.end_page
        else:
            first = last = page or 1
        current_page = page if page is not None else first
        if not 1 <= first <= current_page <= last <= material.page_count or offset < 0:
            raise MaterialNotFoundError("source range")

        passages = []
        unavailable = []
        limited = []
        maximum = min(max(1, limit), MAX_FOCUSED_SPANS)
        # Keep empty/scanned runs bounded too. The cursor advances through them
        # with an explicit list of pages that could not be read.
        stop = min(last, current_page + 7)
        for number in range(current_page, stop + 1):
            text, parsed_limit, _ = read(number)
            if parsed_limit:
                limited.append(number)
            if not text:
                unavailable.append(number)
            start = offset if number == current_page else 0
            if start > len(text):
                raise MaterialNotFoundError("source offset")
            end_of_read = min(len(text), start + READ_SIZE) if within_preview else len(text)
            while start < end_of_read:
                if len(passages) >= maximum:
                    return _focused_result(
                        passages,
                        unavailable,
                        limited,
                        first,
                        last,
                        next_locator={"page": number, "offset": start},
                    )
                end = min(start + MAX_QUOTE_CHARS, end_of_read)
                if end < end_of_read:
                    # Prefer the last sentence or word boundary inside the
                    # window. Offsets keep the quote equal to original text.
                    tail = text[start:end]
                    cut = max(tail.rfind(mark) for mark in ("。", "！", "？", ". ", "\n", " "))
                    if cut >= MAX_QUOTE_CHARS // 2:
                        end = start + cut + 1
                quote = text[start:end]
                if quote.strip():
                    passages.append(_passage(material, number, start, end, quote))
                start = end
            if end_of_read < len(text):
                return _focused_result(
                    passages,
                    unavailable,
                    limited,
                    first,
                    last,
                    next_locator={"page": number, "offset": end_of_read},
                )
        next_locator = {"page": stop + 1, "offset": 0} if stop < last else None
        return _focused_result(
            passages, unavailable, limited, first, last, next_locator=next_locator
        )


def _focused_result(passages, unavailable, limited, first, last, *, next_locator):
    return {
        "passages": passages,
        "reason": "ok" if passages else "no_evidence",
        "range": {"first": first, "last": last},
        "next": next_locator,
        "unavailable_pages": unavailable,
        "parsed_limit_pages": limited,
    }


def read_span_evidence(
    course_id: str,
    point_id: str,
    *,
    version: str | None = None,
    service: CourseMaterialService | None = None,
) -> dict[str, Any]:
    """Re-read a tutor's exact stored-version span without persisting it."""
    matched = _SPAN.fullmatch(point_id)
    if matched is None:
        raise MaterialNotFoundError(point_id)
    material_id, page, start, end, digest = matched.groups()
    number, left, right = int(page), int(start), int(end)
    if number < 1 or not left < right <= left + MAX_QUOTE_CHARS:
        raise MaterialNotFoundError(point_id)
    service = service or get_course_material_service()
    current = service.get_material(course_id, material_id)
    result = {
        **_passage(current, number, left, right, ""),
        "point_id": point_id,
        "status": "candidate",
        "evidence": [],
        "stale": True,
        "reason": "stale_evidence",
    }
    if version and version != current.version:
        return result
    try:
        with _verified_reader(service, course_id, material_id, current.version) as (_, read):
            text, _limited, visual_start = read(number)
            quote = text[left:right] if right <= len(text) else ""
            # The id's digest is a prefix of the recomputed fingerprint: twelve
            # hex chars for ids issued now, the full sixty-four for older ones —
            # either way the match is over every character the id carries.
            if quote and _fingerprint(current.version, quote).startswith(digest):
                if visual_start is not None and right > visual_start:
                    result["evidence"] = [
                        Evidence(
                            number, left, right, quote, quote_digest(quote), ocr=True
                        ).to_dict()
                    ]
                return {**result, "quote": quote, "stale": False, "reason": "ok"}
    except (MaterialConflictError, MaterialNotFoundError):
        pass
    return result
