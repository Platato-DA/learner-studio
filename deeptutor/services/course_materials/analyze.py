"""Turn page text into chapters, knowledge points and syllabus alignment.

The rule this module exists to enforce: **no claim without a page**. Every
knowledge point it produces carries the exact character range of the sentence
that supports it, and every syllabus match carries the score and the basis that
produced it. Nothing here calls a model — the first slice must be able to prove
its own output from the file alone, offline.

Matching is deliberately conservative. A unit that cannot be tied to any page
is reported as unmatched instead of being assigned the nearest-looking title;
"we do not know yet" is a usable answer, a fabricated alignment is not.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
import hashlib
import json
import math
import re
from typing import Sequence

from .extract import (
    OCR_CONFIDENCE_MIN,
    PAGE_AVAILABLE_CHARS,
    SLIDE_AVAILABLE_CHARS,
    ExtractionResult,
)
from .types import (
    ANALYZER_VERSION,
    KP_CONFIRMED,
    MAX_CHAPTERS,
    MAX_CHARS_PER_PAGE,
    MAX_POINTS_PER_CHAPTER,
    MAX_QUOTE_CHARS,
    MAX_SUMMARY_CHARS,
    MAX_SYLLABUS_CANDIDATES,
    MAX_TITLE_CHARS,
    PAGE_AVAILABLE,
    PAGE_PARTIAL,
    PAGE_UNAVAILABLE,
    REASON_CORRUPT,
    REASON_EMPTY_PAGE,
    REASON_FORMULA_TEXT_INCOMPLETE,
    REASON_IMAGE_ONLY,
    REASON_NO_POINTS,
    REASON_OCR_LOW_CONFIDENCE,
    REASON_PAGE_LIMIT_EXCEEDED,
    REASON_SPARSE_TEXT,
    REASON_TEXT_LAYER,
    REASON_TIME_BUDGET,
    REASON_UNSUPPORTED,
    Chapter,
    Evidence,
    KnowledgePoint,
    PageRecord,
    PageSpan,
    SyllabusMatch,
    normalise_text,
    quote_digest,
    stable_id,
)

#: Below this a match is noise, not a suggestion.
MIN_MATCH_SCORE = 0.18

#: Bounded sample of pages per chapter used to derive points, so one dense
#: chapter cannot dominate the point list with its first page.

_CLAUSE_SPLIT = re.compile(r"[,，;；:：、—–]\s*")
_SENTENCE_END = re.compile(r"[.!?。！？]+[\"'”’)\]）】]?")
_FORMULA_CUE = re.compile(r"[=≈≤≥∑∫√±×÷∂]|[\w)]\s*[\^_]\s*\w")
_UNMAPPED_GLYPH = re.compile(r"[\ufffd\u25a1\ue000-\uf8ff]|\(cid:\d+\)", re.IGNORECASE)
_EMPTY_EQUATION = re.compile(r"[A-Za-z0-9()*/^+\-\u0370-\u03ff ]{1,48}\s*[=≈]\s*$")
_FORMULA_CONTINUATION = re.compile(r"[+\-]?\s*(?:[\d(∑∫√]|[A-Za-z]\b|[A-Za-z]+\()")
_LATIN_TERM = re.compile(r"\b[A-Z][A-Za-z][A-Za-z-]{2,}\b")
_CJK_TERM = re.compile(r"[「『“\"]([^」』”\"]{2,20})[」』”\"]")
_HEADING_NUMBER = re.compile(
    r"^(?:第[一二三四五六七八九十百]+[章节讲]\s*|[0-9]+(?:\.[0-9]+){0,3}\s+)"
)
#: Running heads and footers: "… / 物理页 3", "Chapter 4 - 12", "第 3 页".
_PAGE_MARKER = re.compile(
    r"(?:\s*[/|·]\s*(?:物理)?页\s*\d+|\s*[/|·]\s*(?:physical\s+)?page\s*\d+"
    r"|\s*[-–—]\s*\d{1,4}\s*$|第\s*\d{1,4}\s*页)\s*$",
    re.IGNORECASE,
)
#: A line that opens a new labelled block: "[S2] …", "3. …", "二、…".
_LABEL = re.compile(
    r"^(?:\[[^\]]{1,8}\]|[(（]\d{1,2}[)）]|\d{1,2}[.、)]|[一二三四五六七八九十]{1,3}[、.])\s*"
)
#: Characters that mean "this fragment finished a thought".
_TERMINAL = ".!?。！？…:：;；"
_NON_WORD = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff]+")

_STOP_TERMS = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "into",
    "when",
    "which",
    "what",
    "your",
    "you",
    "are",
    "his",
    "her",
    "its",
    "their",
    "our",
    "not",
    "but",
    "has",
    "have",
    "was",
    "were",
    "will",
    "would",
    "can",
    "could",
    "how",
    "why",
    "all",
    "any",
    "one",
    "two",
    "three",
    "use",
    "using",
    "used",
    "about",
    "chapter",
    "section",
    "lecture",
    "week",
    "course",
    "topic",
    "的",
    "了",
    "和",
    "与",
    "及",
    "或",
    "在",
    "是",
    "有",
    "为",
    "对",
    "从",
    "把",
    "被",
    "这",
    "那",
    "一个",
    "我们",
    "你们",
    "他们",
    "可以",
    "如何",
    "什么",
    "章节",
    "第",
    "章",
    "讲",
    "课",
    "周",
}


# ---------------------------------------------------------------------------
# Page classification
# ---------------------------------------------------------------------------


def _formula_text_incomplete(raw_text: str) -> bool:
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    for index, line in enumerate(lines):
        for missing in _UNMAPPED_GLYPH.finditer(line):
            if _FORMULA_CUE.search(line[max(0, missing.start() - 32) : missing.end() + 32]):
                return True
        if _EMPTY_EQUATION.fullmatch(line):
            following = lines[index + 1] if index + 1 < len(lines) else ""
            if not _FORMULA_CONTINUATION.match(following):
                return True
    return False


def classify_pages(extraction: ExtractionResult) -> list[PageRecord]:
    """Assign every extracted page a status and a reason.

    Failed pages stay in the list. A coverage figure whose denominator silently
    shrinks whenever a page fails is the exact number that misleads a student
    into trusting an incomplete read.
    """
    records: list[PageRecord] = []
    enough = SLIDE_AVAILABLE_CHARS if extraction.page_kind == "slide" else PAGE_AVAILABLE_CHARS
    for page in extraction.pages:
        text = normalise_text(page.text)
        if page.failure == "time_budget":
            records.append(
                PageRecord(
                    number=page.number,
                    status=PAGE_UNAVAILABLE,
                    reason=REASON_TIME_BUDGET,
                    characters=0,
                    images=page.images,
                    text="",
                )
            )
            continue
        if page.failure == "corrupt":
            records.append(
                PageRecord(
                    number=page.number,
                    status=PAGE_UNAVAILABLE,
                    reason=REASON_CORRUPT,
                    characters=0,
                    images=page.images,
                    text="",
                )
            )
            continue
        characters = len(text)
        body_chars = characters if extraction.page_kind == "slide" else None
        if page.notes:
            # Keep notes searchable at the same offsets as older indexes.
            # Only visible words count toward slide coverage and structure.
            text = "\n".join(filter(None, (text, page.notes)))[:MAX_CHARS_PER_PAGE].rstrip()
        if characters == 0:
            reason = REASON_IMAGE_ONLY if page.images else REASON_EMPTY_PAGE
            if page.formula_incomplete:
                reason = REASON_FORMULA_TEXT_INCOMPLETE
            records.append(
                PageRecord(
                    number=page.number,
                    status=PAGE_UNAVAILABLE,
                    reason=reason,
                    characters=0,
                    ocr=page.ocr,
                    images=page.images,
                    text=text,
                    body_chars=body_chars,
                    ocr_confidence=page.ocr_confidence,
                )
            )
            continue
        if page.ocr and 0.0 <= page.ocr_confidence < OCR_CONFIDENCE_MIN:
            # The engine produced text but did not read it well: keep the text
            # (it may still be the only copy) while telling the student that
            # this page's words are guessed, not read. This check runs before
            # the length check — "the scan read badly" is the more actionable
            # reason whenever both would apply.
            records.append(
                PageRecord(
                    number=page.number,
                    status=PAGE_PARTIAL,
                    reason=REASON_OCR_LOW_CONFIDENCE,
                    characters=characters,
                    ocr=page.ocr,
                    images=page.images,
                    text=text,
                    ocr_confidence=page.ocr_confidence,
                )
            )
            continue
        formula_incomplete = page.formula_incomplete or (
            extraction.parser in ("pymupdf", "pptx")
            and not page.ocr
            and _formula_text_incomplete(page.text)
        )
        if formula_incomplete or characters < enough:
            records.append(
                PageRecord(
                    number=page.number,
                    status=PAGE_PARTIAL,
                    reason=REASON_FORMULA_TEXT_INCOMPLETE
                    if formula_incomplete
                    else REASON_SPARSE_TEXT,
                    characters=characters,
                    body_chars=body_chars,
                    ocr=page.ocr,
                    images=page.images,
                    text=text,
                    ocr_confidence=page.ocr_confidence,
                )
            )
            continue
        records.append(
            PageRecord(
                number=page.number,
                status=PAGE_AVAILABLE,
                reason=REASON_TEXT_LAYER,
                characters=characters,
                body_chars=body_chars,
                ocr=page.ocr,
                images=page.images,
                text=text,
                ocr_confidence=page.ocr_confidence,
            )
        )
    # Pages the extractor never reached (page cap) are still part of the file.
    # They are over the automatic-read budget, not an unsupported format:
    # the student can split the file or read one of these pages visually.
    covered = {record.number for record in records}
    for number in range(1, max(extraction.total_pages, 0) + 1):
        if number in covered:
            continue
        records.append(
            PageRecord(
                number=number,
                status=PAGE_UNAVAILABLE,
                reason=REASON_PAGE_LIMIT_EXCEEDED if extraction.truncated else REASON_EMPTY_PAGE,
                characters=0,
                text="",
            )
        )
    records.sort(key=lambda record: record.number)
    return records


def page_reason_key(reason: str) -> str:
    """Stable message key; the API maps it to a sentence in both languages."""
    return {
        REASON_TEXT_LAYER: "Read from the text layer",
        REASON_SPARSE_TEXT: "Only a few characters on this page",
        REASON_NO_POINTS: "Text here did not yield a usable point",
        REASON_IMAGE_ONLY: "Image-only page, no text layer",
        REASON_EMPTY_PAGE: "No text on this page",
        REASON_TIME_BUDGET: "Parsing stopped before reaching this page",
        REASON_CORRUPT: "This page could not be read",
        REASON_UNSUPPORTED: "This page format is not supported yet",
        REASON_PAGE_LIMIT_EXCEEDED: "Beyond the page limit for one material",
        REASON_OCR_LOW_CONFIDENCE: "Scanned page read with low confidence",
        REASON_FORMULA_TEXT_INCOMPLETE: "Formula symbols may be missing. Check the original page.",
    }.get(reason, "Reading status unknown")


# ---------------------------------------------------------------------------
# Chapters
# ---------------------------------------------------------------------------


def _clean_chapter_title(title: str, fallback: str) -> str:
    cleaned = " ".join(str(title or "").split())
    # A running head repeats the same title on every page with a different page
    # number glued on. Stripping the number lets those pages group as one chapter.
    cleaned = _PAGE_MARKER.sub("", cleaned).strip()
    cleaned = _HEADING_NUMBER.sub("", cleaned).strip() or cleaned
    cleaned = cleaned.strip(" -—–|·")
    if not cleaned or not re.search(r"[A-Za-z\u4e00-\u9fff]", cleaned):
        return fallback
    return cleaned[:MAX_TITLE_CHARS]


def _pages_in_range(records: Sequence[PageRecord], start: int, end: int) -> list[int]:
    return [record.number for record in records if start <= record.number <= end]


def build_chapters(
    pages: Sequence[PageRecord],
    headings: Sequence[PageSpan],
    toc: Sequence[tuple[int, str, int]],
) -> list[Chapter]:
    """Group pages into chapters, preferring the file's own outline."""
    if not pages:
        return []
    last_page = pages[-1].number

    if toc:
        entries = _flatten_toc(toc)
        if entries:
            chapters: list[Chapter] = []
            for index, (title, start) in enumerate(entries):
                end = entries[index + 1][1] - 1 if index + 1 < len(entries) else last_page
                if end < start:
                    end = last_page
                chapters.append(
                    Chapter(
                        id=stable_id("ch", str(len(chapters)), title),
                        title=_clean_chapter_title(title, f"Part {len(chapters) + 1}"),
                        start_page=start,
                        end_page=end,
                        pages=_pages_in_range(pages, start, end),
                        source="toc",
                    )
                )
            return chapters[:MAX_CHAPTERS]

    by_page: dict[int, list[str]] = {}
    for heading in headings:
        by_page.setdefault(heading.page, []).append(heading.text)
    if by_page:
        starts = sorted(by_page)
        first = starts[0]
        chapters = []
        if first > 1:
            chapters.append(
                Chapter(
                    id=stable_id("ch", "opening"),
                    title="Opening",
                    start_page=1,
                    end_page=first - 1,
                    pages=_pages_in_range(pages, 1, first - 1),
                    source="pages",
                )
            )
        for index, start in enumerate(starts):
            end = starts[index + 1] - 1 if index + 1 < len(starts) else last_page
            title = by_page[start][0]
            chapters.append(
                Chapter(
                    id=stable_id("ch", str(start), title),
                    title=_clean_chapter_title(title, f"Part {len(chapters) + 1}"),
                    start_page=start,
                    end_page=end,
                    pages=_pages_in_range(pages, start, end),
                    source="heading",
                )
            )
        # A chapter that only repeats its neighbour's title adds no structure.
        deduped: list[Chapter] = []
        for chapter in chapters:
            if deduped and deduped[-1].title.casefold() == chapter.title.casefold():
                deduped[-1].end_page = max(deduped[-1].end_page, chapter.end_page)
                deduped[-1].pages = sorted(set(deduped[-1].pages) | set(chapter.pages))
                continue
            deduped.append(chapter)
        return deduped[:MAX_CHAPTERS]

    group = 6
    chapters = []
    for start in range(1, last_page + 1, group):
        end = min(start + group - 1, last_page)
        chapters.append(
            Chapter(
                id=stable_id("ch", "part", str(start)),
                title=f"Part {len(chapters) + 1}",
                start_page=start,
                end_page=end,
                pages=_pages_in_range(pages, start, end),
                source="pages",
            )
        )
    return chapters[:MAX_CHAPTERS]


def _flatten_toc(toc: Sequence[tuple[int, str, int]]) -> list[tuple[str, int]]:
    """Use the shallowest level that has at least two entries."""
    rows = [
        (int(level), str(title).strip(), int(page))
        for level, title, page in toc
        if str(title).strip()
    ]
    if not rows:
        return []
    levels = sorted({level for level, _, _ in rows})
    chosen = levels[0]
    if len([row for row in rows if row[0] == chosen]) < 2 and len(levels) > 1:
        chosen = levels[1]
    entries: list[tuple[str, int]] = []
    seen_pages: set[int] = set()
    for level, title, page in rows:
        if level != chosen or page in seen_pages:
            continue
        seen_pages.add(page)
        entries.append((title, page))
    return entries


# ---------------------------------------------------------------------------
# Knowledge points
# ---------------------------------------------------------------------------

#: Slide titles are short by design. Four Unicode characters is enough for the
#: common Chinese slide heading (“过拟合与正则化” is seven), while the stricter
#: eight-character title rule still applies to prose pages.
SLIDE_TITLE_MIN_CHARS = 4
SLIDE_BODY_MIN_CHARS = 4


@dataclass(slots=True)
class _Sentence:
    start: int
    end: int
    text: str


def sentence_spans(text: str) -> list[_Sentence]:
    """Sentence ranges inside one page, offsets into the stored page text.

    A PDF line is a typesetting artefact, not a thought: mid-word breaks such as
    ``left=m`` / ``id+1`` are common. Splitting on newlines would hand the
    student fragments that start in the middle of a clause, and those fragments
    then become *claims* with page numbers attached. So wrapped lines are first
    rejoined into paragraphs — while the offsets still address the stored text,
    because that is what the evidence quote is verified against.
    """
    spans: list[_Sentence] = []
    for start, end in _paragraph_ranges(text):
        fragment_start = start
        for match in _SENTENCE_END.finditer(text, start, end):
            if (
                match.group() == "."
                and start < match.start()
                and match.end() < end
                and text[match.start() - 1].isdigit()
                and text[match.end()].isdigit()
            ):
                continue  # A decimal point is part of the original numerical claim.
            _append_sentence(spans, text, fragment_start, match.end())
            fragment_start = match.end()
        _append_sentence(spans, text, fragment_start, end)
    return spans


def _line_ranges(text: str) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    start = 0
    for index, char in enumerate(text):
        if char == "\n":
            ranges.append((start, index))
            start = index + 1
    ranges.append((start, len(text)))
    return [(left, right) for left, right in ranges if right > left]


def _paragraph_ranges(text: str) -> list[tuple[int, int]]:
    """Join soft-wrapped lines, breaking only where the text really breaks."""
    ranges = _line_ranges(text)
    if not ranges:
        return []
    merged: list[tuple[int, int]] = [ranges[0]]
    for left, right in ranges[1:]:
        previous_left, previous_right = merged[-1]
        previous = text[previous_left:previous_right].rstrip()
        line = text[left:right].strip()
        continues = (
            bool(previous)
            # A heading is a whole block on its own: gluing it to the next line
            # would bury the first sentence of the section inside a title.
            and not previous.startswith("#")
            and previous[-1] not in _TERMINAL
            and len(previous) < 220
            and not _LABEL.match(line)
            # A short line that does not end in punctuation is a title, not a
            # wrapped sentence: glued to the next line it would become one
            # sentence carrying the heading and its first claim. Only a line
            # long enough to have wrapped, or one the next line visibly
            # continues in lower case, is joined.
            and (len(previous) >= 40 or line[:1].islower())
        )
        if continues:
            merged[-1] = (previous_left, right)
        else:
            merged.append((left, right))
    return merged


def _append_sentence(spans: list[_Sentence], text: str, start: int, end: int) -> None:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    if end - start < 2:
        return
    spans.append(_Sentence(start=start, end=end, text=text[start:end]))


#: A break right after one of these is a split token, not a word gap
#: ("right=n-\n1", "f(\nx)"), so it joins with nothing.
#: Characters a complete sentence ends with. Fragments do not have one.
_SENTENCE_TERMINALS = tuple(".。!！?？…")

_SPLIT_BEFORE = "-=+/<(,、"


def display_text(text: str) -> str:
    """The same characters, with typesetting line breaks taken out.

    Chinese wraps between any two characters, so a break there must not become a
    space — "依赖\n有序" is "依赖有序". Two latin fragments keep a space unless
    the break clearly split a token, because that is where a word gap lives.
    """
    raw = str(text or "")
    out: list[str] = []
    for index, char in enumerate(raw):
        if char != "\n":
            out.append(char)
            continue
        previous = raw[index - 1] if index else ""
        following = raw[index + 1] if index + 1 < len(raw) else ""
        cjk = _is_cjk(previous) or _is_cjk(following)
        if cjk or previous in _SPLIT_BEFORE or not previous or not following:
            continue
        out.append(" ")
    return " ".join("".join(out).split())


def _is_cjk(char: str) -> bool:
    return bool(char) and "\u3000" <= char <= "\u9fff"


def page_furniture(pages: Sequence[PageRecord]) -> set[str]:
    """Lines repeated on most pages: running heads, footers, watermarks.

    These are the lines a reader's eye skips. Left in, they become chapter
    titles and "knowledge points" — the exact sort of confident nonsense that
    teaches a student to stop trusting the page statuses.
    """
    seen: dict[str, int] = {}
    page_count = 0
    for page in pages:
        body = page.text[: page.body_chars]
        if not body:
            continue
        page_count += 1
        for line in {_furniture_key(row) for row in body.splitlines()}:
            if line:
                seen[line] = seen.get(line, 0) + 1
    if page_count < 2:
        return set()
    threshold = max(2, int(page_count * 0.6 + 0.5))
    return {line for line, count in seen.items() if count >= threshold}


def _furniture_key(line: str) -> str:
    normalised = display_text(_PAGE_MARKER.sub("", line)).casefold()
    return re.sub(r"\d+", "#", normalised).strip(" -–—|·")


def _title_from_sentence(text: str) -> str:
    candidate = _LABEL.sub("", text.strip()).strip()
    candidate = candidate.rstrip(".。!！?？;；,，")
    # "术语：说明" and "规则甲：…" name the thing before the colon, so a colon
    # is the best title boundary when one appears early enough.
    colon = re.search(r"[:：]", candidate)
    if colon and colon.start() >= 6:
        return candidate[: colon.start()].strip()[:MAX_TITLE_CHARS]
    for match in _CLAUSE_SPLIT.finditer(candidate):
        if match.start() < 12:
            continue
        head = candidate[: match.start()]
        if _unbalanced(head):
            continue
        return head.strip()[:MAX_TITLE_CHARS]
    if _unbalanced(candidate):
        candidate = candidate[: _first_open(candidate)].strip()
    if len(candidate) > MAX_TITLE_CHARS:
        candidate = candidate[:MAX_TITLE_CHARS].rstrip()
    return candidate.strip()


def _unbalanced(text: str) -> bool:
    pairs = {"[": "]", "(": ")", "（": "）", "【": "】"}
    return any(text.count(left) > text.count(right) for left, right in pairs.items())


def _first_open(text: str) -> int:
    indexes = [index for index in (text.find("["), text.find("("), text.find("（")) if index >= 0]
    return min(indexes) if indexes else len(text)


def _tokens(text: str) -> set[str]:
    """Bilingual bag of comparable tokens: latin words and CJK bigrams."""
    lowered = str(text or "").casefold()
    tokens: set[str] = set()
    for word in re.findall(r"[a-z][a-z0-9-]{2,}", lowered):
        if word not in _STOP_TERMS:
            tokens.add(word)
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", lowered):
        for index in range(len(run) - 1):
            bigram = run[index : index + 2]
            if bigram not in _STOP_TERMS:
                tokens.add(bigram)
    return tokens


def token_set(text: str) -> set[str]:
    """Public view of the analyser's tokens, so scoring stays one implementation."""
    return set(_tokens(text))


def _cosine(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    overlap = len(left & right)
    if not overlap:
        return 0.0
    return overlap / math.sqrt(len(left) * len(right))


def _terms_in(text: str) -> list[str]:
    terms: list[str] = []
    for match in _LATIN_TERM.finditer(text):
        term = match.group(0)
        if term.casefold() not in _STOP_TERMS and term not in terms:
            terms.append(term)
    for match in _CJK_TERM.finditer(text):
        term = match.group(1).strip()
        if term and term not in terms:
            terms.append(term)
    return terms[:6]


def _line_entries(text: str) -> list[_Sentence]:
    """Non-empty physical lines with offsets into the stored page text."""
    entries: list[_Sentence] = []
    for left, right in _line_ranges(text):
        start, end = left, right
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if end > start:
            entries.append(_Sentence(start=start, end=end, text=text[start:end]))
    return entries


def _clean_slide_title(text: str) -> str:
    """The first slide line as a title, without labels or page furniture."""
    candidate = _LABEL.sub("", str(text or "").strip()).strip()
    candidate = _PAGE_MARKER.sub("", candidate).strip()
    candidate = candidate.strip(" -—–|·").rstrip(":：").strip()
    if not candidate or len(candidate) > MAX_TITLE_CHARS:
        return ""
    if not re.search(r"[A-Za-z\u4e00-\u9fff]", candidate):
        return ""
    return candidate


def _slide_structure(text: str, furniture: set[str]) -> tuple[str, _Sentence] | None:
    """Return ``(title, first_body_line)`` for a genuinely structured slide.

    Slide text has no sentence punctuation contract. The safe unit is the one a
    reader can see on the slide itself: a title line plus at least one bullet
    or body line. Without both halves this returns ``None`` rather than
    inventing a point out of a lone fragment.
    """
    lines = _line_entries(text)
    if len(lines) < 2:
        return None
    title = _clean_slide_title(lines[0].text)
    if len(title) < SLIDE_TITLE_MIN_CHARS:
        return None
    if _furniture_key(lines[0].text) in furniture:
        return None
    for line in lines[1:]:
        body = display_text(line.text)
        if len(body) < SLIDE_BODY_MIN_CHARS:
            continue
        if _furniture_key(line.text) in furniture:
            continue
        return title, line
    return None


def _point_from_span(
    material_id: str,
    chapter: Chapter,
    record: PageRecord,
    *,
    title: str,
    start: int,
    end: int,
) -> KnowledgePoint:
    """Build one point whose quote is copied, unedited, from stored page text."""
    bounded_start = max(0, min(int(start), len(record.text)))
    bounded_end = max(bounded_start, min(int(end), len(record.text)))
    quote = record.text[bounded_start:bounded_end][:MAX_QUOTE_CHARS]
    evidence = [
        Evidence(
            page=record.number,
            start=bounded_start,
            end=bounded_start + len(quote),
            quote=quote,
            quote_hash=quote_digest(quote),
            ocr=record.ocr,
        )
    ]
    return KnowledgePoint(
        id=stable_id("kp", material_id, chapter.id, title.casefold()),
        chapter_id=chapter.id,
        title=title,
        summary=display_text(quote)[:MAX_SUMMARY_CHARS].strip(),
        page=record.number,
        evidence=evidence,
        terms=_terms_in(quote),
    )


def _page_point_candidates(
    material_id: str,
    chapter: Chapter,
    record: PageRecord,
    *,
    slide_mode: bool,
    furniture: set[str],
) -> Iterator[tuple[KnowledgePoint, set[str], bool]]:
    """Yield one page's candidates in reading order.

    Each entry is ``(point, title_tokens, allow_chapter_title)`` — the same
    triple the chapter loop hands to its acceptance closure.
    """
    slide_body: _Sentence | None = None
    visible_text = record.text[: record.body_chars]
    if slide_mode:
        structure = _slide_structure(visible_text, furniture)
        if structure is None:
            # No title line, or no substantive body line: a slide-shaped
            # fragment must not become a confident knowledge point.
            return
        slide_title, slide_body = structure
        point = _point_from_span(
            material_id,
            chapter,
            record,
            title=slide_title,
            start=slide_body.start,
            end=slide_body.end,
        )
        yield point, _tokens(slide_title), True

    for sentence in sentence_spans(visible_text):
        if slide_mode:
            if slide_body is None or sentence.start < slide_body.start:
                # The title line names the slide; it is not itself the
                # evidence-backed claim.
                continue
            if sentence.start < slide_body.end and sentence.end > slide_body.start:
                # The structural point above already represents the first
                # body line under the slide title.
                continue
            body = display_text(sentence.text)
            if len(body) < SLIDE_BODY_MIN_CHARS:
                continue
            # Repeated running heads/footers stay noise on slides too.
            if any(
                _furniture_key(line) in furniture
                for line in sentence.text.splitlines()
                if line.strip()
            ):
                continue
        else:
            body = display_text(sentence.text)
            # A short sentence can still be the whole claim ("二分查找依赖
            # 有序这一前提。"), so length alone is the wrong filter. What
            # separates a claim from a fragment is punctuation: a table cell
            # or a running head does not end in a full stop.
            is_formula_or_bullet = any(char in body for char in "=：:•→") or bool(
                _LABEL.match(body)
            )
            if len(body) < 6 or (
                not body.endswith(_SENTENCE_TERMINALS) and not is_formula_or_bullet
            ):
                continue
            if _furniture_key(body) in furniture:
                continue

        title = _title_from_sentence(body)
        if len(title) < (SLIDE_TITLE_MIN_CHARS if slide_mode else 4):
            continue
        point = _point_from_span(
            material_id,
            chapter,
            record,
            title=title,
            start=sentence.start,
            end=sentence.end,
        )
        yield point, _tokens(title), False


def derive_knowledge_points(
    material_id: str,
    chapters: Sequence[Chapter],
    pages: Sequence[PageRecord],
    *,
    page_kind: str = "page",
    previous_points: Sequence[KnowledgePoint] = (),
) -> list[KnowledgePoint]:
    """Derive candidate points from headings, falling back to leading sentences.

    Each point cites characters copied verbatim out of a page. Prose pages keep
    the strict sentence gate; slides use their own visible structure — a title
    line plus at least one bullet/body line — because slide text commonly has
    no sentence-final punctuation at all. In both cases the summary is the same
    stored text trimmed, never a paraphrase.
    """
    slide_mode = str(page_kind or "").strip().lower() == "slide"
    by_number = {record.number: record for record in pages}
    furniture = page_furniture(pages)
    points: list[KnowledgePoint] = []
    seen_titles: list[set[str]] = []

    for chapter in chapters:
        readable = [
            by_number[number]
            for number in chapter.pages
            if number in by_number and by_number[number].status != PAGE_UNAVAILABLE
        ]
        if not readable:
            continue
        chapter_title_key = _tokens(chapter.title)
        chapter_points: list[KnowledgePoint] = []

        def accept(
            point: KnowledgePoint,
            title_tokens: set[str],
            *,
            allow_chapter_title: bool = False,
        ) -> bool:
            if len(chapter_points) >= MAX_POINTS_PER_CHAPTER or not title_tokens:
                return False
            # A heading restated as a "point" teaches nothing new. The test is
            # "adds no new word", not a similarity ratio. The structural slide
            # point is exempt because its evidence is the body line under that
            # slide title rather than the title restating itself.
            if not allow_chapter_title and chapter_title_key and title_tokens <= chapter_title_key:
                return False
            if any(_overlap(title_tokens, existing) >= 0.8 for existing in seen_titles):
                return False
            if any(existing.id == point.id for existing in points + chapter_points):
                return False
            chapter_points.append(point)
            seen_titles.append(title_tokens)
            return True

        # Give each page its first accepted claim, then resume those same
        # iterators in reading order. Never construct a point past the cap.
        remaining = []
        for record in readable:
            if len(chapter_points) >= MAX_POINTS_PER_CHAPTER:
                break
            candidates = _page_point_candidates(
                material_id, chapter, record, slide_mode=slide_mode, furniture=furniture
            )
            for point, title_tokens, allow_title in candidates:
                if accept(point, title_tokens, allow_chapter_title=allow_title):
                    remaining.append(candidates)
                    break
        for candidates in remaining:
            if len(chapter_points) >= MAX_POINTS_PER_CHAPTER:
                break
            for point, title_tokens, allow_title in candidates:
                accept(point, title_tokens, allow_chapter_title=allow_title)
                if len(chapter_points) >= MAX_POINTS_PER_CHAPTER:
                    break
        points.extend(chapter_points)
    if previous_points:
        # A cleaned PDF heading changes the chapter-derived ID and quote offsets.
        # Keep references to the same passage, using only newly extracted evidence.
        previous_ids = {
            (old.page, old.title, old.evidence[0].quote_hash): old.id
            for old in previous_points
            if old.evidence
        }
        reserved = set(previous_ids.values())
        for point in points:
            digest = point.evidence[0].quote_hash
            previous_id = previous_ids.get((point.page, point.title, digest))
            if previous_id:
                point.id = previous_id
            elif point.id in reserved:
                # A matching title alone must not inherit another passage's confirmation.
                point.id = stable_id("kp", point.id, str(point.page), digest)
    return points


def _overlap(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / min(len(left), len(right))


# ---------------------------------------------------------------------------
# Syllabus alignment
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class SyllabusUnitView:
    unit_id: str
    title: str
    weight: float | None
    exam_date: str
    status: str
    candidates: list[dict[str, object]] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "unit_id": self.unit_id,
            "title": self.title,
            "weight": self.weight,
            "exam_date": self.exam_date,
            "status": self.status,
            "candidates": self.candidates,
        }


def align_syllabus(
    points: Sequence[KnowledgePoint],
    units: Sequence[dict[str, object]],
) -> list[SyllabusUnitView]:
    """Score every point against every unit, then report each unit's state.

    The score is attached to the point as well, because the point card is where
    a student decides whether the alignment is right.
    """
    prepared: list[tuple[dict[str, object], set[str], str]] = []
    for raw in units:
        unit_id = str(raw.get("id") or "").strip()
        title = " ".join(str(raw.get("title") or "").split())
        if not unit_id or not title:
            continue
        topics = raw.get("topics")
        topic_text = " ".join(
            str(topic)
            for topic in (topics if isinstance(topics, list) else [])
            if str(topic).strip()
        )
        prepared.append(
            (
                raw,
                _tokens(f"{title} {topic_text}"),
                f"{title} {topic_text}".casefold(),
            )
        )

    views: dict[str, SyllabusUnitView] = {}
    for raw, unit_tokens, unit_haystack in prepared:
        unit_id = str(raw.get("id") or "").strip()
        weight_value = raw.get("weight")
        try:
            weight = None if weight_value is None else max(0.0, min(100.0, float(weight_value)))
        except (TypeError, ValueError):
            weight = None
        views[unit_id] = SyllabusUnitView(
            unit_id=unit_id,
            title=" ".join(str(raw.get("title") or "").split()),
            weight=weight,
            exam_date=str(raw.get("exam_date") or "").strip()[:10],
            status="unmatched",
        )
        for point in points:
            score = _cosine(_tokens(f"{point.title} {point.summary}"), unit_tokens)
            basis = "title+summary"
            if score == 0.0 and point.title.casefold() in unit_haystack:
                score = 0.3
                basis = "substring"
            if score < MIN_MATCH_SCORE:
                continue
            point.syllabus_matches.append(SyllabusMatch(unit_id=unit_id, score=score, basis=basis))
            views[unit_id].candidates.append(
                {
                    "point_id": point.id,
                    "title": point.title,
                    "page": point.page,
                    "score": round(score, 3),
                    "status": point.status,
                }
            )

    for point in points:
        point.syllabus_matches.sort(key=lambda match: match.score, reverse=True)
        del point.syllabus_matches[MAX_SYLLABUS_CANDIDATES:]

    for view in views.values():
        view.candidates.sort(key=lambda row: float(row["score"]), reverse=True)
        del view.candidates[MAX_SYLLABUS_CANDIDATES:]
        if not view.candidates:
            view.status = "unmatched"
            continue
        confirmed = any(
            point.status == KP_CONFIRMED
            for point in points
            if point.id == view.candidates[0]["point_id"]
        )
        view.status = "confirmed" if confirmed else "candidate"
    ordered: list[SyllabusUnitView] = []
    for raw, _unit_tokens, _unit_haystack in prepared:
        view = views.get(str(raw.get("id") or "").strip())
        if view is not None:
            ordered.append(view)
    return ordered


def alignment_version(units: Sequence[dict[str, object]], material_version: str) -> str:
    """Fingerprint of what an alignment was computed from."""
    snapshot = {
        "analyzer": ANALYZER_VERSION,
        "material": material_version,
        "units": [
            {
                "id": str(raw.get("id") or ""),
                "title": str(raw.get("title") or ""),
                "topics": [str(topic) for topic in (raw.get("topics") or [])]
                if isinstance(raw.get("topics"), list)
                else [],
                "weight": raw.get("weight"),
                "exam_date": raw.get("exam_date"),
            }
            for raw in units
        ],
    }
    encoded = json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Evidence checks
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class QuoteCheck:
    ok: bool
    quote: str
    reason: str

    def to_dict(self) -> dict[str, object]:
        return {"ok": self.ok, "quote": self.quote, "reason": self.reason}


def verify_quote(
    page_text: str,
    *,
    start: int,
    end: int,
    expected_hash: str,
) -> QuoteCheck:
    """Copy a quote from stored page text and prove it is still the same one."""
    text = str(page_text or "")
    start = max(0, min(int(start), len(text)))
    end = max(start, min(int(end), len(text)))
    quote = text[start:end]
    if not quote:
        return QuoteCheck(ok=False, quote="", reason="stale_evidence")
    if expected_hash and quote_digest(quote) != expected_hash:
        return QuoteCheck(ok=False, quote=quote, reason="stale_evidence")
    return QuoteCheck(ok=True, quote=quote, reason="ok")


def summarise_pages(pages: Sequence[PageRecord]) -> dict[str, int]:
    available = sum(1 for page in pages if page.status == PAGE_AVAILABLE)
    partial = sum(1 for page in pages if page.status == PAGE_PARTIAL)
    unavailable = sum(1 for page in pages if page.status == PAGE_UNAVAILABLE)
    return {
        "available": available,
        "partial": partial,
        "unavailable": unavailable,
        "ocr": sum(1 for page in pages if page.ocr),
    }


def build_analysis(
    *,
    material_id: str,
    material_version: str,
    extraction: ExtractionResult,
    units: Sequence[dict[str, object]],
    page_kind: str | None = None,
    previous_points: Sequence[KnowledgePoint] = (),
) -> tuple[list[PageRecord], list[Chapter], list[KnowledgePoint], list[SyllabusUnitView], str]:
    pages = classify_pages(extraction)
    chapters = build_chapters(pages, extraction.headings, extraction.toc)
    points = derive_knowledge_points(
        material_id,
        chapters,
        pages,
        page_kind=page_kind or extraction.page_kind,
        previous_points=previous_points,
    )
    views = align_syllabus(points, units)
    version = alignment_version(units, material_version)
    return pages, chapters, points, views, version


__all__ = [
    "MIN_MATCH_SCORE",
    "QuoteCheck",
    "SyllabusUnitView",
    "align_syllabus",
    "alignment_version",
    "build_analysis",
    "build_chapters",
    "classify_pages",
    "derive_knowledge_points",
    "page_reason_key",
    "sentence_spans",
    "summarise_pages",
    "verify_quote",
]
