"""Layout-based PDF cleanup, using only in-memory synthetic courseware."""

from __future__ import annotations

import pytest

fitz = pytest.importorskip("fitz")

from deeptutor.services.course_materials import CourseMaterialService
from deeptutor.services.course_materials.analyze import classify_pages
from deeptutor.services.course_materials.extract import (
    ExtractedPage,
    ExtractionResult,
    MaterialExtractionError,
    extract_original,
)
from deeptutor.services.course_materials.types import MAX_CHARS_PER_PAGE, PageSpan


def _diagonal(page, xy, text, angle=45, gray=0.85, size=16):
    page.insert_text(
        xy,
        text,
        fontname="china-s",
        fontsize=size,
        color=(gray,) * 3,
        morph=(fitz.Point(*xy), fitz.Matrix(angle)),
    )


def _marked_pdf(*, scan=False):
    with fitz.open() as doc, fitz.open() as figure:
        chart = figure.new_page(width=200, height=100)
        chart.draw_polyline([(5, 50), (50, 10), (150, 90), (195, 50)])
        png = chart.get_pixmap().tobytes("png")
        for number in range(1, 2 if scan else 7):
            page = doc.new_page(width=600, height=800)
            page.insert_image((100, 400, 500, 600), stream=png)
            for x in (50, 240, 420):
                for y in (150, 340, 530, 720):
                    _diagonal(page, (x, y), "中国大学MOOC")
            if number == 1:
                # Draw the visible fragment in bounds because PDF readers differ on edge clipping.
                _diagonal(page, (570, 200), "中")
                _diagonal(page, (10, 490), "大学", angle=41)
                _diagonal(page, (10, 690), "MOOC", angle=51)
            if not scan:
                page.insert_text(
                    (60, 130), f"第{number}讲 采样原理", fontname="china-s", fontsize=22
                )
                page.insert_text(
                    (60, 180),
                    f"第{'一二三四五六'[number - 1]}组实验说明采样间隔决定相邻两个观测点的时间距离。",
                    fontname="china-s",
                    fontsize=12,
                )
                page.insert_text((60, 220), "y = sin(2 * pi * t)", fontname="cour", fontsize=12)
        return doc.tobytes()


def test_tiled_marks_and_clips_never_enter_headings_or_citations(tmp_path):
    data = _marked_pdf()
    with fitz.open(stream=data, filetype="pdf") as doc:
        raw = doc[0].get_text().splitlines()
        assert raw.count("中国大学MOOC") == 12
        assert "中" in raw

    result = extract_original(data, filename="signals.pdf")
    assert result.parser_signature.endswith("|page-text-v2")
    assert len(result.pages) == 6
    for page in result.pages:
        title = f"第{page.number}讲 采样原理"
        assert page.images == 1
        assert page.text.splitlines() == [
            title,
            f"第{'一二三四五六'[page.number - 1]}组实验说明采样间隔决定相邻两个观测点的时间距离。",
            "y = sin(2 * pi * t)",
        ]
        assert any(h.page == page.number and h.text == title for h in result.headings)
    assert all(h.text in result.pages[h.page - 1].text for h in result.headings)

    service = CourseMaterialService(root=tmp_path)
    material = service.import_material(
        "signals", filename="signals.pdf", data=data, background=False
    )
    assert material.knowledge_points
    for point in material.knowledge_points:
        reading = service.read_evidence("signals", point.id, version=material.version)
        assert reading["reason"] == "ok"
        assert reading["quote"] in result.pages[point.page - 1].text
        assert not any(word in point.title + point.summary for word in ("中", "大学", "MOOC"))


def test_page_limit_applies_after_removing_watermarks_drawn_before_body():
    rows = [
        f"Sample {number:02d}: The sampling interval is the time between consecutive observations."
        for number in range(90)
    ]
    body = "\n".join(rows[:70])
    overflow = "\n".join(rows)
    assert len(body) < MAX_CHARS_PER_PAGE < len(overflow)

    with fitz.open() as doc:
        page = doc.new_page(width=600, height=960)
        for x in range(20, 550, 40):
            for y in range(60, 940, 30):
                _diagonal(page, (x, y), "课程讲义仅供课堂学习使用", size=5)
        page.insert_text((30, 30), body, fontname="cour", fontsize=7)
        assert len(page.get_text()) > MAX_CHARS_PER_PAGE
        page = doc.new_page(width=600, height=960)
        page.insert_text((30, 30), overflow, fontname="cour", fontsize=7)
        result = extract_original(doc.tobytes(), filename="dense.pdf")

    assert result.pages[0].text == body
    assert result.pages[1].text == overflow[:MAX_CHARS_PER_PAGE]


def test_rereading_v1_keeps_verified_citations_and_confirmations(tmp_path, monkeypatch):
    data = _marked_pdf()
    with fitz.open(stream=data, filetype="pdf") as doc:
        legacy = ExtractionResult(
            parser="pymupdf",
            parser_signature="pymupdf-1.26.7|page-text-v1",
            total_pages=len(doc),
            pages=[ExtractedPage(page.number + 1, page.get_text("text")) for page in doc],
            headings=[PageSpan(page.number + 1, "中国大学MOOC", 16) for page in doc],
        )
    service = CourseMaterialService(root=tmp_path)
    with monkeypatch.context() as patch:
        patch.setattr(
            "deeptutor.services.course_materials.service.extract_original", lambda *a, **kw: legacy
        )
        old = service.import_material("signals", filename="notes.pdf", data=data, background=False)
    first = old.knowledge_points[0]
    confirmed = service.confirm_point("signals", old.id, first.id, confirmed=True)
    original = service.read_evidence("signals", first.id, version=old.version)
    assert original["reason"] == "ok"
    new = service.retry("signals", old.id, background=False)
    assert new.parser_signature.endswith("|page-text-v2")
    assert new.chapters[0].title != old.chapters[0].title
    aligned = service.realign("signals", old.id, [])
    point = next(p for p in aligned.knowledge_points if p.id == first.id)
    assert point.confirmed_at == confirmed.knowledge_points[0].confirmed_at > 0
    updated = service.read_evidence("signals", first.id, version=old.version)
    assert updated["status"] == "confirmed" and updated["reason"] == "ok"
    assert updated["quote"] == original["quote"]
    assert updated["evidence"]["start"] < original["evidence"]["start"]


def test_watermark_cannot_make_a_scan_readable(monkeypatch):
    monkeypatch.setenv("DEEPTUTOR_COURSE_OCR", "0")
    result = extract_original(_marked_pdf(scan=True), filename="scan.pdf")
    (page,) = classify_pages(result)
    assert page.text == "" and page.images == 1
    assert page.status == "unavailable" and page.reason == "image_only"


@pytest.mark.parametrize("count", [1, 2])
def test_protect_chart_labels_formulas_and_table_cells(count):
    with fitz.open() as doc:
        for number in range(count):
            page = doc.new_page()
            page.insert_text((60, 48), "Notes", fontsize=12)
            page.insert_text((60, 140), "sin(x)^2 + cos(x)^2 = 1", fontsize=12)
            page.insert_text((60, 530), "纵轴振幅", fontname="china-s", rotate=90)
            for y in (330, 350, 370, 390):
                page.insert_text((180, y), "42")
            if number == 0:
                _diagonal(page, (110, 250), "峰值", gray=0, size=24)
                _diagonal(page, (190, 250), "示例", size=24)
            for y in (200, 290, 510, 640):
                page.insert_text((385, y), "tiled")
        result = extract_original(doc.tobytes(), filename="chart.pdf")
    for page in result.pages:
        assert page.text.splitlines()[:7] == [
            "Notes",
            "sin(x)^2 + cos(x)^2 = 1",
            "纵轴振幅",
            "42",
            "42",
            "42",
            "42",
        ]
        assert "tiled" not in page.text
    assert "峰值" in result.pages[0].text
    assert ("示例" in result.pages[0].text) == (count == 2)


@pytest.mark.parametrize(("count", "hits"), [(4, 2), (8, 3)])
def test_document_frequency_and_fragment_angle(count, hits):
    with fitz.open() as doc:
        for i in range(count):
            page = doc.new_page()
            if i < hits:
                _diagonal(page, (150, 180), "OpenCourse")
            if i == 0:
                _diagonal(page, (250, 320), "Course", angle=25, gray=0)
                _diagonal(page, (250, 500), "Open", angle=43)
                page.insert_text((80, 420), "OpenCourse")
                page.insert_text((100, 470), "OpenCourse", rotate=90)
        result = extract_original(doc.tobytes(), filename="notes.pdf")
    assert result.pages[0].text.splitlines() == ["Course", "OpenCourse", "OpenCourse"]
    assert all(not page.text for page in result.pages[1:])


def test_repeat_templates_must_stay_in_the_margins():
    with fitz.open() as doc:
        for i in range(8):
            page = doc.new_page(height=800)
            page.insert_text((50, 40), f"Lecture | {i + 1}")
            page.insert_text((50, 85), "Top boundary")
            page.insert_text((50, 120), f"Lecture | {i + 1}")
            page.insert_text((50, 710), "Last paragraph")
            page.insert_text((50, 760), f"Page {i + 1} of 8")
        result = extract_original(doc.tobytes(), filename="notes.pdf")
    for page in result.pages:
        assert page.text.splitlines() == [
            "Top boundary",
            f"Lecture | {page.number}",
            "Last paragraph",
        ]


def test_parse_once_and_fallback_to_plain_text(monkeypatch):
    with fitz.open() as doc:
        for i in range(2):
            doc.new_page().insert_text((50, 100), f"Sample {i}")
        data = doc.tobytes()
    calls = []
    original = fitz.Page.get_text

    def read(page, mode, **kwargs):
        calls.append((page.number, mode))
        if page.number == 1 and mode == "dict":
            raise RuntimeError("no layout")
        return original(page, mode, **kwargs)

    monkeypatch.setattr(fitz.Page, "get_text", read)
    result = extract_original(data, filename="notes.pdf")
    assert calls == [(0, "dict"), (1, "dict"), (1, "text")]
    assert [page.text for page in result.pages] == ["Sample 0", "Sample 1"]


def test_unreadable_originals_stay_unreadable():
    with fitz.open() as doc:
        doc.new_page()
        data = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="reader")
    assert extract_original(data, filename="encrypted.pdf").encrypted
    with pytest.raises(MaterialExtractionError) as error:
        extract_original(b"%PDF-broken", filename="broken.pdf")
    assert error.value.reason == "corrupt"
