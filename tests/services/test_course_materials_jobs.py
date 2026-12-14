"""Courseware job control: progress, dedup, write-back safety, OCR, concurrency.

These cover the guarantees a polling client and a racing uploader rely on:
progress is observable while a parse runs, an identical upload returns the same
material, a stale parse thread cannot overwrite a replaced file, OCR confidence
is recorded per page, and parsing is bounded to a couple of slots.
"""

from __future__ import annotations

import io
import threading
import time

import pytest

fitz = pytest.importorskip("fitz")

from deeptutor.services.course_materials import (
    CourseMaterialService,
    MaterialConfirmationRequiredError,
)
import deeptutor.services.course_materials.extract as extract_module
from deeptutor.services.course_materials.extract import (
    ExtractedPage,
    ExtractionResult,
)
import deeptutor.services.course_materials.service as service_module
from deeptutor.services.course_materials.service import _PARSE_RUNNING, _PARSE_WAITERS

PAGE = (
    "二分查找依赖有序这一前提。若数组未排序，必须先排序或改用线性扫描。\n"
    "示例数组[2,5,9,12,18]，目标12，第一次比较取中间位置。\n"
)


def _pdf(pages: list[str]) -> bytes:
    document = fitz.open()
    for text in pages:
        page = document.new_page()
        page.insert_text((72, 96), text, fontsize=11, fontname="china-s")
    data = document.tobytes()
    document.close()
    return data


def _image_pdf() -> bytes:
    """A one-page PDF whose only content is a raster image (no text layer)."""
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 24, 24))
    pix.set_rect(fitz.IRect(0, 0, 24, 24), (200, 30, 30))
    png = pix.tobytes("png")
    document = fitz.open()
    page = document.new_page(width=200, height=200)
    page.insert_image(fitz.Rect(10, 10, 190, 190), stream=png)
    data = document.tobytes()
    document.close()
    return data


@pytest.fixture
def service(tmp_path) -> CourseMaterialService:
    return CourseMaterialService(root=tmp_path / "course-materials")


@pytest.fixture(autouse=True)
def _clean_parse_state():
    yield
    with service_module._PARSE_COND:
        _PARSE_RUNNING.clear()
        _PARSE_WAITERS.clear()


def _fake_extraction(pages: int = 10) -> ExtractionResult:
    return ExtractionResult(
        pages=[ExtractedPage(number=index, text=PAGE, images=0) for index in range(1, pages + 1)],
        parser="fake",
        parser_signature="fake-v1",
        total_pages=pages,
    )


def _wait_for_material(
    service, course_id: str, material_id: str, status: str, timeout: float = 15.0
):
    deadline = time.time() + timeout
    while time.time() < deadline:
        material = service.get_material(course_id, material_id)
        if material.status == status:
            return material
        time.sleep(0.05)
    raise AssertionError(
        f"material {material_id} did not reach {status} "
        f"(stuck at {service.get_material(course_id, material_id).status})"
    )


def test_mid_parse_progress_is_visible_in_the_job(service, monkeypatch) -> None:
    started = threading.Event()
    proceed = threading.Event()
    calls: list[tuple[int, int]] = []

    def slow_extract(data, *, filename, time_budget, progress=None):
        if progress is not None:
            progress(4, 10)
            calls.append((4, 10))
        started.set()
        assert proceed.wait(timeout=10)
        return _fake_extraction(10)

    monkeypatch.setattr(service_module, "extract_original", slow_extract)
    material = service.import_material(
        "course-1", filename="lecture.pdf", data=_pdf([PAGE]), background=True
    )
    assert started.wait(timeout=10)

    job = service.get_job("course-1", material.id)
    assert job.state == "parsing"
    assert job.pages_done == 4
    assert job.pages_total == 10
    assert "4" in job.message

    proceed.set()
    _wait_for_material(service, "course-1", material.id, "ready")
    final = service.get_job("course-1", material.id)
    assert final.state == "ready"
    assert final.pages_done == 10
    assert calls == [(4, 10)]


def test_import_dedup_returns_the_existing_material(service) -> None:
    data = _pdf([PAGE])
    first = service.import_material("course-1", filename="lecture.pdf", data=data, background=False)
    second = service.import_material(
        "course-1", filename="lecture.pdf", data=data, background=False
    )
    with pytest.raises(MaterialConfirmationRequiredError):
        service.import_material("course-1", filename="renamed.pdf", data=data, background=False)
    third = service.import_material(
        "course-1",
        filename="renamed.pdf",
        data=data,
        background=False,
        confirm_replace=True,
    )

    assert second.id == first.id
    assert third.id == first.id, "dedup is by content, not by filename"
    assert third.filename == "renamed.pdf"
    assert [item.id for item in service.list_materials("course-1")] == [first.id]

    different = service.import_material(
        "course-1", filename="other.pdf", data=_pdf([PAGE, PAGE]), background=False
    )
    assert different.id != first.id
    assert len(service.list_materials("course-1")) == 2


def test_concurrent_imports_of_one_file_claim_one_material(service) -> None:
    data = _pdf([PAGE])
    results: list[str] = []
    barrier = threading.Barrier(4)

    def upload() -> None:
        barrier.wait()
        material = service.import_material(
            "course-1", filename="lecture.pdf", data=data, background=False
        )
        results.append(material.id)

    threads = [threading.Thread(target=upload, daemon=True) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert len(set(results)) == 1
    assert len(service.list_materials("course-1")) == 1


def test_deleted_material_is_not_deduped_back(service) -> None:
    data = _pdf([PAGE])
    first = service.import_material("course-1", filename="lecture.pdf", data=data, background=False)
    service.delete_material("course-1", first.id)

    revived = service.import_material(
        "course-1", filename="lecture.pdf", data=data, background=False
    )
    assert revived.id != first.id


def test_stale_parse_cannot_clobber_a_replaced_original(service, monkeypatch) -> None:
    started = threading.Event()
    release = threading.Event()
    used_new_file = threading.Event()

    def slow_extract(data, *, filename, time_budget, progress=None):
        if filename == "old.pdf":
            started.set()
            release.wait(timeout=15)
            return _fake_extraction(3)
        used_new_file.set()
        return _fake_extraction(2)

    monkeypatch.setattr(service_module, "extract_original", slow_extract)
    material = service.import_material(
        "course-1", filename="old.pdf", data=_pdf([PAGE]), background=True
    )
    assert started.wait(timeout=10), "the first parse never entered extraction"

    replaced = service.replace_original(
        "course-1",
        material.id,
        filename="new.md",
        data="# 新文件\n\n线性表支持按下标访问，代价是插入需要移动元素。".encode("utf-8"),
        units=[],
        background=True,
    )
    # The stale parse finishes now; its final save must be refused against the
    # new task id so it cannot overwrite the replaced file's pages.
    release.set()
    current = _wait_for_material(service, "course-1", material.id, "ready")

    assert used_new_file.is_set(), "the replacement file was never parsed"
    assert current.version == replaced.version
    assert current.page_count == 2
    assert current.parser == "fake"
    pages = service.get_pages("course-1", material.id)
    assert [page.number for page in pages] == [1, 2]


def test_failed_replacement_index_write_keeps_confirmed_original(service, monkeypatch) -> None:
    course_id = "course-1"
    original = b"Original confirmed Markdown text. The example is still readable after failure."
    material = service.import_material(
        course_id, filename="lecture.md", data=original, background=False
    )

    def reject_index(_material):
        raise OSError("Index write failed")

    monkeypatch.setattr(service, "_save", reject_index)
    with pytest.raises(OSError, match="Index write failed"):
        service.replace_original(
            course_id,
            material.id,
            filename="lecture.md",
            data=b"A replacement that must be rolled back.",
            expected_version=material.version,
            background=False,
        )
    assert service.read_original(course_id, material.id, version=material.version) == (
        "lecture.md",
        original,
    )
    assert service.page_text(course_id, material.id, 1)["version"] == material.version


def test_failed_replacement_job_write_keeps_quote_and_can_retry(service, monkeypatch) -> None:
    course_id = "course-1"
    original = _pdf([PAGE])
    material = service.import_material(
        course_id, filename="lecture.pdf", data=original, background=False
    )
    previous_job = service.get_job(course_id, material.id)
    point_id = material.knowledge_points[0].id
    quote = service.read_evidence(course_id, point_id, version=material.version)["quote"]
    new_file = (
        b"The new Markdown source uses a different text. It is readable after retrying replacement."
    )
    save_job = service._write_job

    def reject_written_job(job):
        save_job(job)
        raise OSError("Job write acknowledgement failed")

    with monkeypatch.context() as patch:
        patch.setattr(service, "_write_job", reject_written_job)
        with pytest.raises(OSError, match="Job write acknowledgement failed"):
            service.replace_original(
                course_id,
                material.id,
                filename="new.md",
                data=new_file,
                expected_version=material.version,
                background=False,
            )

    current, current_job = service.get_material_with_job(course_id, material.id)
    assert (current.version, current.task_id, current_job.task_id, current_job.state) == (
        material.version,
        material.task_id,
        previous_job.task_id,
        "ready",
    )
    assert service.read_original(course_id, material.id, version=current.version)[1] == original
    assert service.read_evidence(course_id, point_id, version=current.version)["quote"] == quote
    assert quote in service.page_text(course_id, material.id, 1)["page"]["text"]

    changed = service.replace_original(
        course_id,
        material.id,
        filename="new.md",
        data=new_file,
        expected_version=current.version,
        background=False,
    )
    latest, job = service.get_material_with_job(course_id, material.id)
    assert latest.id == changed.id == material.id
    assert latest.task_id == job.task_id != previous_job.task_id
    assert latest.status == job.state == "ready"
    assert service.read_original(course_id, material.id, version=latest.version)[1] == new_file


@pytest.mark.parametrize("index_committed", [False, True])
def test_restarts_with_a_staged_replacement(service, monkeypatch, index_committed) -> None:
    course_id = "course-1"
    old_file = b"A confirmed original with enough plain text to keep the old page readable."
    new_file = (
        b"The replacement writes new words. It can be read after the replacement is recovered."
    )
    original = service.import_material(
        course_id, filename="lecture.md", data=old_file, background=False
    )
    recover = service._recover_replacement

    def stop_before_recovery(material):
        if (
            service._material_dir(course_id, material.id) / ".replacement/transaction.json"
        ).exists():
            raise OSError("Simulated restart before cleanup")
        recover(material)

    def stop_before_index(_material):
        raise OSError("Simulated restart before the index was written")

    with monkeypatch.context() as patch:
        patch.setattr(service, "_recover_replacement", stop_before_recovery)
        if not index_committed:
            patch.setattr(service, "_save", stop_before_index)
        with pytest.raises(OSError, match="Simulated restart"):
            service.replace_original(
                course_id,
                original.id,
                filename="lecture.md",
                data=new_file,
                expected_version=original.version,
                background=False,
            )

    restarted = CourseMaterialService(root=service.root)
    current, job = restarted.get_material_with_job(course_id, original.id)
    assert current.task_id == job.task_id
    assert restarted.read_original(course_id, current.id, version=current.version)[1] == (
        new_file if index_committed else old_file
    )
    assert current.status == job.state == ("interrupted" if index_committed else "ready")
    if index_committed:
        assert restarted.retry(course_id, current.id, background=False).status == "ready"
    else:
        assert restarted.page_text(course_id, current.id, 1)["version"] == original.version


def test_restart_keeps_current_file_after_retry_with_old_replacement_journal(
    service, monkeypatch
) -> None:
    course_id = "course-1"
    old_file = b"A confirmed original with enough plain text to keep the old page readable."
    new_file = b"The replacement writes new words and will be parsed again before the restart."
    original = service.import_material(
        course_id, filename="lecture.md", data=old_file, background=False
    )
    journal = service._material_dir(course_id, original.id) / ".replacement/transaction.json"
    unlink = type(journal).unlink

    def fail_journal_cleanup(path, *args, **kwargs):
        if path == journal:
            raise OSError("Replacement journal cleanup failed")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(type(journal), "unlink", fail_journal_cleanup)
        replaced = service.replace_original(
            course_id,
            original.id,
            filename="lecture.md",
            data=new_file,
            expected_version=original.version,
            background=False,
        )
        retried = service.retry(course_id, original.id, background=False)
        assert retried.task_id != replaced.task_id
        assert journal.exists()

    restarted = CourseMaterialService(root=service.root)
    current, job = restarted.get_material_with_job(course_id, original.id)
    assert restarted.read_original(course_id, original.id, version=retried.version)[1] == new_file
    assert current.task_id == job.task_id == retried.task_id
    assert not journal.exists()


def test_ocr_confidence_is_recorded_and_low_confidence_marks_partial(service, monkeypatch) -> None:
    monkeypatch.setattr(extract_module, "_ocr_backend", lambda: "tesseract")
    monkeypatch.setattr(
        extract_module,
        "_tesseract_tsv",
        lambda image, *, timeout: ("这是扫描件上识别出来的正文内容，足够凑满一页。", 0.42),
    )

    material = service.import_material(
        "course-1", filename="scan.pdf", data=_image_pdf(), background=False
    )

    page = service.get_pages("course-1", material.id)[0]
    assert page.ocr is True
    assert 0.0 <= page.ocr_confidence < 0.6
    assert page.status == "partial"
    assert page.reason == "ocr_low_confidence"
    assert page.text, "low-confidence OCR text is still served, flagged"

    stored = service.page_summaries("course-1", material.id)["pages"][0]
    assert stored["ocr_confidence"] == pytest.approx(0.42, abs=0.001)


@pytest.mark.parametrize(
    ("transcript", "status"),
    [
        ("μ = 100", "partial"),
        ("The sample mean is μ = 100 and the plot has two distinct peaks.", "available"),
    ],
)
def test_vision_replaces_low_confidence_ocr_without_indexing_it(
    service, monkeypatch, transcript, status
) -> None:
    from deeptutor.services.course_source_spans import read_source_page

    garbage = "Misreadcipher is a garbled OCR result containing an incorrect value of 9876."
    monkeypatch.setattr(extract_module, "_ocr_backend", lambda: "tesseract")
    monkeypatch.setattr(extract_module, "_tesseract_tsv", lambda image, *, timeout: (garbage, 0.42))
    monkeypatch.setattr(
        service_module,
        "extract_pdf_page_with_vision",
        lambda source, *, page_number, config: transcript,
    )
    material = service.import_material(
        "course-1", filename="scan.pdf", data=_image_pdf(), background=False
    )
    before = service.get_pages("course-1", material.id)[0]
    assert before.reason == "ocr_low_confidence" and before.text == garbage
    rejected_point = material.knowledge_points[0]
    assert not service.search("course-1", "Misreadcipher")["passages"]

    monkeypatch.setattr(service_module, "_confirmed_vision_config", lambda _: object())
    current, page = service.read_page_with_vision(
        "course-1", material.id, 1, version=material.version, vision_recipient="a" * 64
    )
    assert page.status == status and page.reason == "visual_read"
    assert page.visual_read and page.ocr_confidence == pytest.approx(0.42)
    assert page.effective_text() == transcript and page.characters == len(transcript)
    assert current.counts[status] == 1
    assert not service.search("course-1", "Misreadcipher")["passages"]
    assert service.read_evidence("course-1", rejected_point.id)["stale"]
    hit = service.search("course-1", "μ=100")["passages"][0]
    evidence = service.read_evidence("course-1", hit["point_id"])
    assert not evidence["stale"] and evidence["quote"] == transcript
    assert evidence["evidence"]["start"] == 0 and evidence["evidence"]["ocr"]
    source = read_source_page(
        "course-1", material.id, version=material.version, page=1, service=service
    )
    assert source["text"] == transcript


def test_confident_ocr_text_is_available(service, monkeypatch) -> None:
    monkeypatch.setattr(extract_module, "_ocr_backend", lambda: "tesseract")
    monkeypatch.setattr(
        extract_module,
        "_tesseract_tsv",
        lambda image, *, timeout: ("清晰的扫描正文，识别引擎读得很确定，内容足够凑满一页。", 0.93),
    )

    service.import_material("course-1", filename="scan.pdf", data=_image_pdf(), background=False)

    page = service.get_pages("course-1", service.list_materials("course-1")[0].id)[0]
    assert page.ocr is True
    assert page.ocr_confidence == pytest.approx(0.93, abs=0.001)
    assert page.status in {"available", "partial"}
    assert page.reason != "ocr_low_confidence"


def test_image_only_pages_stay_image_only_without_tesseract(service, monkeypatch) -> None:
    monkeypatch.setattr(extract_module, "_ocr_backend", lambda: None)

    material = service.import_material(
        "course-1", filename="scan.pdf", data=_image_pdf(), background=False
    )

    page = service.get_pages("course-1", material.id)[0]
    assert material.status == "failed"
    assert page.status == "unavailable"
    assert page.reason == "image_only"
    assert page.ocr is False
    assert page.ocr_confidence < 0


def test_parse_cap_queues_extra_jobs_with_a_position(service, monkeypatch) -> None:
    monkeypatch.setenv("DEEPTUTOR_MATERIAL_PARSE_MAX_ACTIVE", "1")
    running = threading.Event()
    release = threading.Event()
    in_flight = 0
    peak = 0
    lock = threading.Lock()

    def gated_extract(data, *, filename, time_budget, progress=None):
        nonlocal in_flight, peak
        with lock:
            in_flight += 1
            peak = max(peak, in_flight)
        running.set()
        release.wait(timeout=15)
        with lock:
            in_flight -= 1
        return _fake_extraction(2)

    monkeypatch.setattr(service_module, "extract_original", gated_extract)
    # Distinct bytes per file: same-course dedup is by content, so identical
    # uploads would collapse into one material and never queue behind each other.
    materials = [
        service.import_material(
            "course-1",
            filename=f"doc-{index}.pdf",
            data=_pdf([PAGE + f"\n第 {index} 份讲义"]),
            background=True,
        )
        for index in range(3)
    ]
    assert running.wait(timeout=10), "no parse ever entered extraction"

    deadline = time.time() + 5
    positions: dict[str, int] = {}
    while time.time() < deadline:
        for material in materials:
            job = service.get_job("course-1", material.id)
            if job.state == "queued" and job.queue_position:
                positions[material.id] = job.queue_position
        if len(positions) >= 2:
            break
        time.sleep(0.05)
    assert len(positions) >= 2, "the capped jobs must sit in the queue visibly"
    assert set(positions.values()) <= {1, 2}

    release.set()
    for material in materials:
        _wait_for_material(service, "course-1", material.id, "ready")
    assert peak == 1, "more than one parse ran at once under cap=1"
