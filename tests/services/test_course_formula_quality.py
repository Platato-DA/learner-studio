"""Formula warnings retain readable text and literal decimal source spans."""

import pytest

from deeptutor.services.course_materials.analyze import classify_pages, sentence_spans
from deeptutor.services.course_materials.extract import (
    ExtractedPage,
    ExtractionResult,
    extract_original,
)
from deeptutor.services.course_materials.types import (
    PAGE_AVAILABLE,
    PAGE_PARTIAL,
    PAGE_UNAVAILABLE,
    REASON_FORMULA_TEXT_INCOMPLETE,
    REASON_IMAGE_ONLY,
)


@pytest.mark.parametrize("formula", ["x = 8 + (cid:21)", "x = �", "x + y ="])
def test_uncertain_formula_marks_pdf_text_partial_without_rewriting(formula):
    original = f"This page explains how to solve equations using the original worksheet.\n{formula}"
    extraction = ExtractionResult(
        pages=[ExtractedPage(1, original)], total_pages=1, parser="pymupdf"
    )
    page = classify_pages(extraction)[0]
    assert (page.status, page.reason, page.text) == (
        PAGE_PARTIAL,
        REASON_FORMULA_TEXT_INCOMPLETE,
        original,
    )


def test_readable_wrapped_formula_and_images_keep_their_separate_states():
    normal = "This page explains how to solve equations on the original worksheet.\nx =\n7 + 9"
    extraction = ExtractionResult(
        pages=[ExtractedPage(1, normal), ExtractedPage(2, images=3)],
        total_pages=2,
        parser="pymupdf",
    )
    intact, scanned = classify_pages(extraction)
    assert intact.status == PAGE_AVAILABLE
    assert (scanned.status, scanned.reason) == (PAGE_UNAVAILABLE, REASON_IMAGE_ONLY)


def test_incomplete_formula_detection_reads_the_actual_pdf_text_layer():
    import pymupdf

    text = "This page explains how to solve equations on the original worksheet.\nx + y ="
    with pymupdf.open() as document:
        document.new_page().insert_text((40, 50), text)
        extraction = extract_original(document.tobytes(), filename="formula.pdf", time_budget=5)
    assert classify_pages(extraction)[0].reason == REASON_FORMULA_TEXT_INCOMPLETE
    plain_text = extract_original(text.encode(), filename="formula.txt")
    assert classify_pages(plain_text)[0].status == PAGE_AVAILABLE


def test_fractional_decimal_remains_part_of_the_original_sentence():
    text = "Distance = 3.5 m.\nMeasure the fixed path from the reference point."
    first, _ = sentence_spans(text)
    assert first.text == "Distance = 3.5 m."
    assert text[first.start : first.end] == first.text
