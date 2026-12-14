"""Courseware ingestion: page statuses, knowledge points, evidence, alignment.

These tests build their own PDFs so the assertions do not depend on a particular
fixture file, and they check the two things that make the feature honest: a page
that could not be read is reported as such, and a quote is verified against the
stored original rather than echoed back from the request.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

fitz = pytest.importorskip("fitz")

from deeptutor.services.course_materials import (
    MAX_MATERIAL_BYTES,
    CourseMaterialService,
    MaterialConfirmationRequiredError,
    MaterialConflictError,
    MaterialNotFoundError,
    MaterialRejectedError,
)
from deeptutor.services.course_materials.analyze import (
    derive_knowledge_points,
    display_text,
    verify_quote,
)
from deeptutor.services.course_materials.types import (
    MAX_POINTS_PER_CHAPTER,
    Chapter,
    PageRecord,
)

PAGE_ONE = (
    "二分查找依赖有序这一前提。若数组未排序，必须先排序或改用线性扫描。\n"
    "本练习要求不调用标准库的排序函数，手写一次排序并说明代价。\n"
    "[S2] 算法：令left=0、right=n-1，循环直到left大于right。\n"
    "示例数组[2,5,9,12,18]，目标12。\n"
    "第一次比较取中间位置，之后根据比较结果舍弃一半候选区间。\n"
)
PAGE_TWO = (
    "每次未命中后候选区间至少约缩小一半，最坏比较次数为O(log n)。\n"
    "若存在重复元素，算法不承诺返回第一次出现的位置。\n"
    "因此检查重复要求额外的边界处理，例如找到目标后继续向左收敛。\n"
)
#: Shorter than a lecture page, so it is only partially readable.
SHORT_PAGE = "二分查找依赖有序这一前提。\n"


def _pdf(pages: list[str]) -> bytes:
    document = fitz.open()
    for text in pages:
        page = document.new_page()
        page.insert_text((72, 96), text, fontsize=11, fontname="china-s")
    data = document.tobytes()
    document.close()
    return data


def _blank_pdf(count: int = 1) -> bytes:
    document = fitz.open()
    for _ in range(count):
        document.new_page()
    data = document.tobytes()
    document.close()
    return data


@pytest.fixture
def service(tmp_path) -> CourseMaterialService:
    return CourseMaterialService(root=tmp_path / "course-materials")


def _import(service: CourseMaterialService, data: bytes, name: str = "lecture.pdf", **kwargs):
    return service.import_material("course-1", filename=name, data=data, background=False, **kwargs)


def test_pdf_import_reports_pages_and_extracts_points(service) -> None:
    material = _import(service, _pdf([PAGE_ONE, PAGE_TWO]))

    assert material.status == "ready"
    assert material.page_count == 2
    assert material.counts["available"] == 2
    assert material.counts["unavailable"] == 0
    assert material.version and len(material.version) == 64

    pages = service.get_pages("course-1", material.id)
    assert [page.number for page in pages] == [1, 2]
    assert all(page.status == "available" for page in pages)

    assert material.knowledge_points, "a readable page must produce at least one point"
    for point in material.knowledge_points:
        assert point.evidence, f"{point.title} has no evidence"
        assert point.page in (1, 2)
        first = point.evidence[0]
        stored = next(page for page in pages if page.number == first.page)
        assert stored.text[first.start : first.end] == first.quote
        assert "\n" not in point.summary


def test_points_are_readable_sentences_not_running_heads(service) -> None:
    material = _import(service, _pdf([PAGE_ONE, PAGE_TWO]))

    titles = [point.title for point in material.knowledge_points]
    assert any("二分查找" in title for title in titles)
    for title in titles:
        assert len(title) >= 12
        assert not title.startswith("["), "the source label must not leak into a title"
        assert "物理页" not in title


def test_chapter_budget_covers_every_readable_page_before_dense_ones() -> None:
    crowded = (
        "。\n".join(
            [
                "采样间隔决定相邻观测点之间的时间距离",
                "量化误差来源于有限精度的幅值表示",
                "滤波器组可以分离不同频率的信号成分",
                "傅里叶变换把时域波形映射到频域",
                "卷积运算描述线性系统的输入输出关系",
                "奈奎斯特率给出无混叠采样的下限",
                "调制技术把基带波形搬移到载波频率",
                "解调过程恢复出原始的基带波形",
                "信道噪声影响传输过程的可靠性",
                "编码冗余提升传输过程的纠错能力",
            ]
        )
        + "。\n"
    )
    sparse_two = "窗函数泄漏会降低频谱分析的精度。\n零极点分布决定系统滤波的稳定特性。\n"
    sparse_three = "自适应滤波器根据误差信号调整系数。\n小波变换同时提供时间与频率的分辨率。\n"

    def record(number: int, text: str) -> PageRecord:
        return PageRecord(
            number=number,
            status="available",
            reason="text_layer",
            characters=len(text),
            text=text,
        )

    chapter = Chapter(
        id="ch-1",
        title="信号处理基础",
        start_page=1,
        end_page=3,
        pages=[1, 2, 3],
        source="pages",
    )
    points = derive_knowledge_points(
        "material-1",
        [chapter],
        [record(1, crowded), record(2, sparse_two), record(3, sparse_three)],
    )

    assert len(points) == MAX_POINTS_PER_CHAPTER
    covered = {point.page for point in points}
    assert 2 in covered, "a dense first page must not starve page 2 of the chapter budget"
    assert 3 in covered, "a dense first page must not starve page 3 of the chapter budget"


def test_dense_chapter_stops_building_candidates_at_the_budget(monkeypatch):
    import random

    from deeptutor.services.course_materials import analyze

    randomizer = random.Random(813)
    pages = []
    for number in range(1, 41):
        text = "".join(
            "".join(chr(randomizer.randrange(0x4E00, 0x9FA5)) for _ in range(15)) + "。\n"
            for _ in range(250)
        )
        pages.append(
            PageRecord(
                number=number,
                status="available",
                reason="text_layer",
                characters=len(text),
                text=text,
            )
        )
    chapter = Chapter(
        id="ch-1",
        title="信号处理",
        start_page=1,
        end_page=40,
        pages=list(range(1, 41)),
        source="pages",
    )
    built = []
    original = analyze._point_from_span

    def counted(*args, **kwargs):
        point = original(*args, **kwargs)
        built.append(point.page)
        return point

    monkeypatch.setattr(analyze, "_point_from_span", counted)
    points = derive_knowledge_points("synthetic", [chapter], pages)
    assert [point.page for point in points] == list(range(1, MAX_POINTS_PER_CHAPTER + 1))
    assert built == [point.page for point in points]


def test_page_text_is_served_from_the_stored_page(service) -> None:
    material = _import(service, _pdf([PAGE_ONE, PAGE_TWO]))

    payload = service.page_text("course-1", material.id, 2)
    assert payload["page"]["number"] == 2
    assert payload["version"] == material.version
    assert "O(log n)" in payload["page"]["text"]
    with pytest.raises(MaterialNotFoundError):
        service.page_text("course-1", material.id, 9)


def test_short_page_is_partial_with_a_reason(service) -> None:
    material = _import(service, _pdf([SHORT_PAGE]), name="slide.pdf")

    assert material.counts["partial"] == 1
    page = service.get_pages("course-1", material.id)[0]
    assert page.status == "partial"
    assert page.reason == "sparse_text"
    assert page.text.strip(), "a partial page is still worth reading"


def test_unreadable_page_is_reported_not_faked(service) -> None:
    material = _import(service, _blank_pdf(2), name="scan.pdf")

    assert material.status == "failed"
    assert material.counts["unavailable"] == 2
    assert material.page_count == 2, "failed pages stay in the denominator"
    assert material.knowledge_points == []
    pages = service.get_pages("course-1", material.id)
    assert {page.status for page in pages} == {"unavailable"}
    # A page with neither text nor a picture is empty, not a failed OCR pass:
    # both are honest gaps, and the reason says which one it is.
    assert {page.reason for page in pages} <= {"image_only", "empty_page"}


def test_plain_text_import_chunks_without_inventing_pages(service) -> None:
    body = "# 第一讲 线性表\n\n" + ("线性表支持按下标访问，代价是插入需要移动元素。" * 40)
    material = _import(service, body.encode("utf-8"), name="notes.md")

    assert material.status == "ready"
    assert material.parser == "text"
    assert material.page_count >= 1
    assert material.knowledge_points


def test_import_rejects_bad_input_with_a_reason(service) -> None:
    with pytest.raises(MaterialRejectedError):
        _import(service, b"", name="empty.pdf")
    with pytest.raises(MaterialRejectedError):
        _import(service, b"data", name="slides.key")
    with pytest.raises(MaterialRejectedError):
        _import(service, b"x" * (MAX_MATERIAL_BYTES + 1), name="huge.pdf")


def test_evidence_quote_round_trips_and_dies_with_its_version(service) -> None:
    material = _import(service, _pdf([PAGE_ONE]))
    point = material.knowledge_points[0]

    fresh = service.read_evidence("course-1", point.id)
    assert fresh["reason"] == "ok"
    assert fresh["stale"] is False
    assert fresh["quote"] and fresh["quote"] == point.evidence[0].quote
    assert fresh["version"] == material.version

    # A citation made from an earlier file version cannot borrow the current
    # wording: the version mismatch is a stale reading, not a fresh quote.
    older = service.read_evidence("course-1", point.id, version="0" * 64)
    assert older["stale"] is True
    assert older["reason"] == "stale_evidence"
    assert older["quote"] == ""

    service.replace_original(
        "course-1",
        material.id,
        filename="lecture-v2.pdf",
        data=_pdf(["完全不同的内容：栈与队列的区别。"]),
        units=[],
        background=False,
    )
    with pytest.raises(MaterialNotFoundError):
        service.read_evidence("course-1", point.id)


def test_stale_evidence_is_flagged_when_text_moves(service) -> None:
    material = _import(service, _pdf([PAGE_ONE]))
    point = material.knowledge_points[0]
    evidence = point.evidence[0]
    stored = service.page_text("course-1", material.id, evidence.page)["page"]["text"]
    assert verify_quote(
        stored, start=evidence.start, end=evidence.end, expected_hash=evidence.quote_hash
    ).ok

    check = verify_quote(
        "改写的页面内容", start=evidence.start, end=evidence.end, expected_hash=evidence.quote_hash
    )
    assert check.ok is False
    assert check.reason == "stale_evidence"


def test_syllabus_alignment_carries_weight_and_date(service) -> None:
    units = [
        {
            "id": "u1",
            "title": "二分查找的边界条件",
            "topics": ["二分查找", "有序数组"],
            "weight": 40,
            "exam_date": "2026-12-15",
        },
        {"id": "u2", "title": "图的遍历", "topics": ["深度优先"]},
    ]
    material = _import(service, _pdf([PAGE_ONE, PAGE_TWO]), units=units)

    by_id = {view["unit_id"]: view for view in material.units}
    assert by_id["u1"]["weight"] == 40
    assert by_id["u1"]["exam_date"] == "2026-12-15"
    assert by_id["u1"]["status"] == "candidate"
    assert by_id["u1"]["candidates"]
    assert by_id["u2"]["status"] == "unmatched"
    assert by_id["u2"]["weight"] is None, "unknown weight must stay unknown"

    matched = [
        match.unit_id for point in material.knowledge_points for match in point.syllabus_matches
    ]
    assert "u1" in matched


def test_confirm_point_records_a_student_check_and_guards_the_version(service) -> None:
    units = [{"id": "u1", "title": "二分查找的边界条件", "topics": ["二分查找"]}]
    material = _import(service, _pdf([PAGE_ONE]), units=units)
    point = next(p for p in material.knowledge_points if p.syllabus_matches)

    confirmed = service.confirm_point(
        "course-1",
        material.id,
        point.id,
        expected_alignment_version=material.alignment_version,
    )
    stored = next(p for p in confirmed.knowledge_points if p.id == point.id)
    assert stored.status == "confirmed"
    assert stored.confirmed_at > 0
    assert next(v for v in confirmed.units if v["unit_id"] == "u1")["status"] == "confirmed"

    repeated = service.confirm_point(
        "course-1", material.id, point.id, expected_alignment_version=material.alignment_version
    )
    assert next(p for p in repeated.knowledge_points if p.id == point.id).status == "confirmed"

    with pytest.raises(MaterialConflictError):
        service.confirm_point(
            "course-1", material.id, point.id, expected_alignment_version="stale-version"
        )


def test_realign_keeps_student_confirmations(service) -> None:
    units = [{"id": "u1", "title": "二分查找的边界条件", "topics": ["二分查找"]}]
    material = _import(service, _pdf([PAGE_ONE]), units=units)
    point = next(p for p in material.knowledge_points if p.syllabus_matches)
    service.confirm_point(
        "course-1", material.id, point.id, expected_alignment_version=material.alignment_version
    )

    realigned = service.realign(
        "course-1", material.id, [{"id": "u1", "title": "排序算法", "topics": ["排序"]}]
    )
    stored = next(p for p in realigned.knowledge_points if p.id == point.id)
    assert stored.status == "confirmed"
    assert stored.syllabus_matches == []


def test_restart_marks_an_unfinished_parse_as_interrupted(service, tmp_path) -> None:
    material = _import(service, _pdf([PAGE_ONE]))
    root = tmp_path / "course-materials"

    # Simulate a process that died mid-parse: the stored index says parsing and
    # nothing in this process owns the job.
    index_file = root / "course-1" / "index.json"
    index = json.loads(index_file.read_text(encoding="utf-8"))
    index["materials"][0]["status"] = "parsing"
    index_file.write_text(json.dumps(index), encoding="utf-8")
    job_file = root / "course-1" / material.id / "job.json"
    job = json.loads(job_file.read_text(encoding="utf-8"))
    job["state"] = "parsing"
    job_file.write_text(json.dumps(job), encoding="utf-8")

    reopened = CourseMaterialService(root=root)
    assert reopened.get_material("course-1", material.id).status == "interrupted"
    recovered = reopened.get_job("course-1", material.id)
    assert recovered.state == "interrupted"
    assert "restart" in recovered.message.lower()
    # The stored original survives, so the student can retry without uploading.
    assert reopened.retry("course-1", material.id, background=False, units=[]).status == "ready"


def test_retry_rereads_the_stored_original(service) -> None:
    material = _import(service, _blank_pdf(1), name="scan.pdf")
    assert material.status == "failed"

    retried = service.retry("course-1", material.id, background=False, units=[])
    assert retried.status == "failed"
    assert retried.counts["unavailable"] == 1
    assert retried.version == material.version, "retry must not re-upload anything"


def test_delete_removes_the_material_and_its_files(service, tmp_path) -> None:
    material = _import(service, _pdf([PAGE_ONE]))
    folder = tmp_path / "course-materials" / "course-1" / material.id
    assert folder.exists()

    service.delete_material("course-1", material.id)
    assert not folder.exists()
    with pytest.raises(MaterialNotFoundError):
        service.get_material("course-1", material.id)
    assert service.list_materials("course-1") == []


def test_materials_are_isolated_per_course(service) -> None:
    first = _import(service, _pdf([PAGE_ONE]))
    second = service.import_material(
        "course-2", filename="other.pdf", data=_pdf([PAGE_TWO]), background=False
    )

    assert [item.id for item in service.list_materials("course-1")] == [first.id]
    assert [item.id for item in service.list_materials("course-2")] == [second.id]
    with pytest.raises(MaterialNotFoundError):
        service.get_material("course-2", first.id)


def test_display_text_joins_wrapped_chinese_without_spaces() -> None:
    assert display_text("二分查找依赖\n有序这一前提") == "二分查找依赖有序这一前提"
    assert display_text("right=n-\n1 时") == "right=n-1 时"
    assert display_text("the\nquick fox") == "the quick fox"


def test_capability_report_states_what_this_machine_can_read(service) -> None:
    report = service.capability_report()
    assert ".pdf" in report["formats"]
    assert report["max_pages"] > 0
    assert report["max_bytes"] == 25 * 1024 * 1024 == 26_214_400
    assert isinstance(report["ocr"], bool)


def test_bytes_import_api_remains_compatible(service) -> None:
    original = _pdf([PAGE_ONE])
    material = service.import_material(
        "course-1", filename="bytes.pdf", data=original, background=False
    )

    assert material.status == "ready"
    assert material.size_bytes == len(original)
    assert service.read_original("course-1", material.id, version=material.version) == (
        "bytes.pdf",
        original,
    )


def test_extract_original_accepts_bytes_and_a_path(service, tmp_path) -> None:
    from deeptutor.services.course_materials.extract import extract_original

    original = _pdf([PAGE_ONE])
    path = tmp_path / "direct.pdf"
    path.write_bytes(original)

    from_bytes = extract_original(original, filename="direct.pdf")
    from_path = extract_original(path, filename="direct.pdf")

    assert from_bytes.total_pages == from_path.total_pages == 1
    assert [page.text for page in from_bytes.pages] == [page.text for page in from_path.pages]


def test_streaming_text_path_extraction_matches_bytes_across_a_utf8_boundary(tmp_path) -> None:
    from deeptutor.services.course_materials.extract import (
        TEXT_READ_CHUNK_BYTES,
        _iter_text_lines_from_path,
        extract_original,
    )

    body = (
        b"a" * (TEXT_READ_CHUNK_BYTES - 1)
        + "汉".encode("utf-8")
        + "\n# 第一讲\n线性表支持按下标访问。\n".encode("utf-8")
    )
    path = tmp_path / "notes.md"
    path.write_bytes(body)

    from_bytes = extract_original(body, filename="notes.md")
    from_path = extract_original(path, filename="notes.md")

    assert [(page.number, page.text) for page in from_path.pages] == [
        (page.number, page.text) for page in from_bytes.pages
    ]
    first_line = next(_iter_text_lines_from_path(path))
    assert "汉" in first_line
    assert "�" not in first_line


def test_sixteen_mib_padded_pdf_imports_from_path_and_keeps_evidence(
    service, tmp_path, monkeypatch
) -> None:
    """A valid PDF with trailing zero padding exercises the streaming path at 16 MiB."""
    import deeptutor.services.course_materials.service as service_module
    from deeptutor.services.course_materials.service import _digest_file

    seen_sources: list[object] = []
    real_extract = service_module.extract_original

    def spy_extract(source, **kwargs):
        seen_sources.append(source)
        return real_extract(source, **kwargs)

    monkeypatch.setattr(service_module, "extract_original", spy_extract)

    source = tmp_path / "large-lecture.pdf"
    original = _pdf([PAGE_ONE])
    target_size = 16 * 1024 * 1024
    with source.open("wb") as output:
        output.write(original)
        output.truncate(target_size)
    assert source.stat().st_size == target_size

    material = service.import_material_from_path(
        "course-1", filename="large-lecture.pdf", source_path=source, background=False
    )

    assert material.status == "ready"
    assert material.size_bytes == target_size
    assert material.version == _digest_file(source)
    assert seen_sources and isinstance(seen_sources[0], Path)
    stored = service._original_path("course-1", material.id, material.filename)
    assert stored.stat().st_size == target_size
    assert _digest_file(stored) == material.version

    point = material.knowledge_points[0]
    evidence = service.read_evidence("course-1", point.id, version=material.version)
    assert evidence["reason"] == "ok"
    assert evidence["quote"] == point.evidence[0].quote
    assert evidence["stale"] is False


# --------------------------------------------------------------------- slides


def _slides(pages: list[tuple[str, list[str]]]) -> bytes:
    """Build a deck; an empty title and no bullets give a genuinely blank slide."""
    import io

    from pptx import Presentation

    deck = Presentation()
    for title, bullets in pages:
        if not title and not bullets:
            deck.slides.add_slide(deck.slide_layouts[6])
            continue
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        if title:
            slide.shapes.title.text = title
        body = slide.placeholders[1].text_frame
        body.text = bullets[0] if bullets else ""
        for line in bullets[1:]:
            body.add_paragraph().text = line
    buffer = io.BytesIO()
    deck.save(buffer)
    return buffer.getvalue()


def _word(blocks: list[tuple[str, list[str]]]) -> bytes:
    import io

    from docx import Document

    document = Document()
    for heading, paragraphs in blocks:
        if heading:
            document.add_heading(heading, level=1)
        for text in paragraphs:
            document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_slides_are_cited_by_slide_number(service) -> None:
    pytest.importorskip("pptx")
    deck = _slides(
        [
            (
                "二分查找的前提",
                ["二分查找要求数组有序，否则不能直接使用。", "若无序，先排序或改用线性扫描。"],
            ),
            ("区间收缩", ["每次比较后候选区间至少缩小一半。"]),
            ("边界处理", ["重复元素需要额外向左收敛。"]),
        ]
    )

    material = _import(service, deck, name="lecture.pptx")

    assert material.status == "ready"
    assert material.page_count == 3
    assert material.page_kind == "slide"
    assert material.counts["available"] == 3

    pages = service.get_pages("course-1", material.id)
    assert [page.number for page in pages] == [1, 2, 3]
    assert "候选区间至少缩小一半" in pages[1].text

    assert material.knowledge_points
    for point in material.knowledge_points:
        assert point.page in (1, 2, 3)
        first = point.evidence[0]
        stored = next(page for page in pages if page.number == first.page)
        assert stored.text[first.start : first.end] == first.quote
    assert all("\n" not in point.summary for point in material.knowledge_points)


def test_a_blank_slide_stays_in_the_denominator(service) -> None:
    pytest.importorskip("pptx")
    deck = _slides(
        [
            ("二分查找的前提", ["二分查找要求数组有序，否则不能直接使用。"]),
            ("", []),
        ]
    )

    material = _import(service, deck, name="lecture.pptx")

    assert material.page_count == 2
    assert material.status == "partial"
    assert material.counts["available"] == 1
    assert material.counts["unavailable"] == 1
    unreadable = next(
        page for page in service.get_pages("course-1", material.id) if page.number == 2
    )
    assert unreadable.reason


def test_word_documents_are_read_by_block(service) -> None:
    pytest.importorskip("docx")
    document = _word(
        [
            (
                "线性表的插入",
                [
                    "线性表的插入需要先检查下标范围，再移动元素。",
                    "移动元素时从表尾开始，避免覆盖尚未移动的数据。",
                ],
            ),
            ("线性表的删除", ["删除操作同样需要移动元素，平均代价与表长成正比。"]),
        ]
    )

    material = _import(service, document, name="notes.docx")

    assert material.status == "ready"
    assert material.page_kind == "block"
    assert material.page_count >= 2
    assert any("线性表" in chapter.title for chapter in material.chapters)

    pages = service.get_pages("course-1", material.id)
    assert material.knowledge_points
    for point in material.knowledge_points:
        first = point.evidence[0]
        stored = next(page for page in pages if page.number == first.page)
        assert stored.text[first.start : first.end] == first.quote


def test_the_live_service_follows_the_current_workspace(monkeypatch, tmp_path) -> None:
    """One process serves several accounts; the cached service must not pin the
    first caller's directory for every later account."""
    from types import SimpleNamespace

    from deeptutor.services.course_materials import service as service_module

    current = {"root": tmp_path / "account-a"}
    monkeypatch.setattr(
        service_module,
        "get_path_service",
        lambda: SimpleNamespace(get_workspace_dir=lambda: current["root"]),
    )
    monkeypatch.setattr(service_module, "_SERVICES", {})

    first = service_module.get_course_material_service()
    current["root"] = tmp_path / "account-b"
    second = service_module.get_course_material_service()

    assert first is not second
    assert first.root == tmp_path / "account-a" / "course-materials"
    assert second.root == tmp_path / "account-b" / "course-materials"
    # The second account's service is cached under its own root, not the first.
    assert service_module.get_course_material_service() is second
    service_module.reset_course_material_service()
    assert service_module.get_course_material_service() is not second


def test_an_old_binary_format_names_the_conversion(service) -> None:
    with pytest.raises(MaterialRejectedError) as error:
        _import(service, b"\xd0\xcf\x11\xe0", name="lecture.ppt")
    assert ".pptx" in str(error.value)


def test_an_old_doc_format_names_the_docx_conversion(service) -> None:
    with pytest.raises(MaterialRejectedError) as error:
        _import(service, b"\xd0\xcf\x11\xe0", name="lecture.doc")
    assert ".docx" in str(error.value)


def test_an_image_only_pdf_is_unreadable_when_ocr_is_missing(service, monkeypatch) -> None:
    """Without tesseract, a scanned page reports its gap instead of pretending."""
    monkeypatch.setattr("deeptutor.services.course_materials.extract._ocr_backend", lambda: None)
    document = fitz.open()
    page = document.new_page()
    # A pixmap-only page: no text layer, one embedded image.
    pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 40))
    pixmap.clear_with(0)
    xref = document.get_new_xref()
    document.update_object(
        xref,
        "<< /Type /XObject /Subtype /Image /Width 40 /Height 40 "
        "/ColorSpace /DeviceRGB /BitsPerComponent 8 /Length 4800 >>",
    )
    page.insert_image(fitz.Rect(72, 72, 152, 152), stream=pixmap.tobytes("png"))
    data = document.tobytes()
    document.close()

    material = _import(service, data)

    assert material.status in {"failed", "partial"}
    assert material.counts["unavailable"] >= 1
    pages = service.get_pages("course-1", material.id)
    scan = next(row for row in pages if row.status == "unavailable")
    assert scan.reason in {"image_only", "empty_page"}
    assert scan.ocr is False


def test_an_image_page_with_no_ocr_does_not_claim_a_read(service, monkeypatch) -> None:
    monkeypatch.setattr("deeptutor.services.course_materials.extract._ocr_backend", lambda: None)
    material = _import(service, _blank_pdf(2), name="blank.pdf")

    pages = service.get_pages("course-1", material.id)
    assert len(pages) == 2
    assert all(row.status == "unavailable" for row in pages)
    assert all(row.ocr is False for row in pages)


def test_only_the_top_candidate_can_confirm_a_unit() -> None:
    from types import SimpleNamespace

    from deeptutor.services.course_materials.service import _recompute_unit_status

    points = [
        SimpleNamespace(id="kp_low", status="confirmed"),
        SimpleNamespace(id="kp_high", status="candidate"),
    ]
    view = {
        "unit_id": "u1",
        "title": "二分查找",
        "status": "candidate",
        "candidates": [
            {"point_id": "kp_low", "score": 0.4, "status": "confirmed"},
            {"point_id": "kp_high", "score": 0.9, "status": "candidate"},
        ],
    }

    updated = _recompute_unit_status(view, points)

    # A confirmed point ranked below a suggestion keeps the unit a suggestion:
    # the student's check belongs to the row it endorsed, not to the unit.
    assert updated["status"] == "candidate"
    assert [row["point_id"] for row in updated["candidates"]] == ["kp_high", "kp_low"]
    assert [row["status"] for row in updated["candidates"]] == ["candidate", "confirmed"]

    confirmed_on_top = _recompute_unit_status(
        {
            **view,
            "candidates": [
                {"point_id": "kp_low", "score": 0.9, "status": "confirmed"},
                {"point_id": "kp_high", "score": 0.4, "status": "candidate"},
            ],
        },
        points,
    )
    assert confirmed_on_top["status"] == "confirmed"


def test_slide_titles_of_four_to_seven_chars_yield_exact_evidence(service) -> None:
    pytest.importorskip("pptx")
    titles = ["过拟合正则", "交叉验证", "特征缩放"]
    deck = _slides(
        [
            (titles[0], ["训练误差很低但泛化变差", "正则项限制模型复杂度"]),
            (titles[1], ["轮换验证折估计泛化", "每折轮流作为验证集"]),
            (titles[2], ["把特征放到相近尺度", "避免大尺度主导距离"]),
        ]
    )

    material = _import(service, deck, name="slides.pptx")

    assert material.status == "ready"
    assert material.page_kind == "slide"
    assert material.counts["available"] == 3
    found = {point.title for point in material.knowledge_points}
    assert set(titles) <= found
    pages = service.get_pages("course-1", material.id)
    for point in material.knowledge_points:
        first = point.evidence[0]
        stored = next(page for page in pages if page.number == first.page)
        assert stored.text[first.start : first.end] == first.quote
        assert first.quote in stored.text


def test_slide_fragments_without_title_or_body_do_not_become_points(service) -> None:
    pytest.importorskip("pptx")
    lone_title = _slides([("过拟合正则", [""]), ("交叉验证", ["定义"])])
    body_only = _slides([("", ["训练误差很低但泛化变差"])])

    title_only_material = _import(service, lone_title, name="title-only.pptx")
    body_only_material = service.import_material(
        "course-2", filename="body-only.pptx", data=body_only, background=False
    )

    assert title_only_material.knowledge_points == []
    assert body_only_material.knowledge_points == []


def test_long_filename_is_truncated_without_losing_extension(service) -> None:
    name = "机器学习期末复习讲义" * 20 + ".pdf"

    material = _import(service, _pdf([PAGE_ONE]), name=name)

    assert len(material.filename) == 180
    assert material.filename.endswith(".pdf")
    assert material.status == "ready"
    assert (
        service.read_original("course-1", material.id, version=material.version)[0]
        == material.filename
    )


def test_same_bytes_renamed_reupload_requires_confirmation_and_preserves_confirmed(service) -> None:
    original = _pdf([PAGE_ONE])
    material = _import(service, original, name="原文件名.pdf")
    point = material.knowledge_points[0]
    confirmed = service.confirm_point("course-1", material.id, point.id, confirmed=True)
    confirmed_point = next(item for item in confirmed.knowledge_points if item.id == point.id)
    confirmed_at = confirmed_point.confirmed_at

    with pytest.raises(MaterialConfirmationRequiredError) as error:
        _import(service, original, name="换名后的讲义.pdf")
    assert error.value.existing_material_id == material.id
    assert error.value.existing_filename == "原文件名.pdf"
    assert error.value.confirmed_count == 1
    detail = error.value.detail()
    assert detail["code"] == "same_bytes_requires_confirmation"
    assert detail["needs_confirmation"] is True
    assert detail["duplicate_material"] == {
        "id": material.id,
        "material_id": material.id,
        "filename": "原文件名.pdf",
        "confirmed_count": 1,
    }
    assert len(service.list_materials("course-1")) == 1

    replaced = _import(service, original, name="换名后的讲义.pdf", confirm_replace=True)

    assert replaced.id == material.id
    assert replaced.filename == "换名后的讲义.pdf"
    assert len(service.list_materials("course-1")) == 1
    preserved = next(item for item in replaced.knowledge_points if item.id == point.id)
    assert preserved.status == "confirmed"
    assert preserved.confirmed_at == confirmed_at
    assert service.read_original("course-1", material.id, version=material.version) == (
        "换名后的讲义.pdf",
        original,
    )


def test_same_bytes_same_name_without_confirmations_keeps_retry_compatibility(service) -> None:
    original = _pdf([PAGE_ONE])
    material = _import(service, original, name="lecture.pdf")

    again = _import(service, original, name="lecture.pdf")

    assert again.id == material.id
    assert len(service.list_materials("course-1")) == 1


def test_delete_retires_material_ids_before_files_disappear(service) -> None:
    material = _import(service, _pdf([PAGE_ONE]))

    service.delete_material("course-1", material.id)
    service._write_pages(material, service._read_pages(material))

    assert not service._pages_file("course-1", material.id).exists()


def test_delete_course_materials_removes_only_that_course_directory(service) -> None:
    first = _import(service, _pdf([PAGE_ONE]), name="first.pdf")
    second = service.import_material(
        "course-2", filename="second.pdf", data=_pdf([PAGE_TWO]), background=False
    )
    first_dir = service.course_directory("course-1")
    second_dir = service.course_directory("course-2")
    assert (first_dir / first.id).exists()
    assert (second_dir / second.id).exists()

    result = service.delete_course_materials("course-1")

    assert result["deleted"] == 1
    assert result["path"] == str(first_dir)
    assert not first_dir.exists()
    assert (second_dir / second.id / "original.pdf").exists()
    assert [item.id for item in service.list_materials("course-2")] == [second.id]
