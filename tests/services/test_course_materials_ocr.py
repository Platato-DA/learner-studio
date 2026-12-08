"""Scanned-page OCR: engine selection, honest confidence, graceful absence.

A page with no text layer is the most common shape a real exam paper takes.
These tests build the scanned page inside the test itself — render text, bake
it into pixels, embed the image — so no fixture file or external binary is
required beyond the OCR engine under test.
"""

from __future__ import annotations

import pytest

fitz = pytest.importorskip("fitz")

from deeptutor.services.course_materials import extract as extract_mod
from deeptutor.services.course_materials.extract import (
    _ocr_backend,
    extract_original,
    ocr_available,
)

_SCANNED_LINE = "2019年全国硕士研究生招生考试 数学（一）试题"


def _image_only_pdf(text: str = _SCANNED_LINE) -> bytes:
    """A one-page PDF whose only content is a rendered image of ``text``."""
    source = fitz.open()
    try:
        page = source.new_page(width=595, height=300)
        page.insert_text(fitz.Point(60, 150), text, fontname="china-s", fontsize=18)
        pixels = page.get_pixmap(matrix=fitz.Matrix(2, 2))
        scanned = fitz.open()
        try:
            image_page = scanned.new_page(width=595, height=300)
            image_page.insert_image(fitz.Rect(0, 0, 595, 300), stream=pixels.tobytes("png"))
            return scanned.tobytes()
        finally:
            scanned.close()
    finally:
        source.close()


def test_ocr_disabled_by_env(monkeypatch) -> None:
    monkeypatch.setenv("DEEPTUTOR_COURSE_OCR", "0")
    assert _ocr_backend() is None
    assert not ocr_available()


def test_scanned_chinese_page_is_read_when_ocr_engine_present() -> None:
    pytest.importorskip("rapidocr_onnxruntime")
    result = extract_original(_image_only_pdf(), filename="scan.pdf")
    page = result.pages[0]
    assert page.ocr is True
    assert page.ocr_confidence > 0.0
    assert "招生考试" in page.text
    assert "ocr-rapidocr" in result.parser_signature


def test_scanned_page_without_engine_reports_gap_not_blank(monkeypatch) -> None:
    """With no usable engine the page must stay honestly unavailable."""
    monkeypatch.setattr(extract_mod, "_ocr_backend", lambda: None)
    result = extract_original(_image_only_pdf(), filename="scan.pdf")
    page = result.pages[0]
    assert page.ocr is False
    assert page.text == ""
    assert "ocr-" not in result.parser_signature
