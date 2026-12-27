"""Real OOXML parts, parsed through the course-material reader."""

import io

from PIL import Image
from pptx import Presentation
from pptx.opc.packuri import PackURI
from pptx.oxml import parse_xml
from pptx.util import Inches
import pytest

from deeptutor.services.course_materials import CourseMaterialService
from deeptutor.services.course_materials.analyze import classify_pages
from deeptutor.services.course_materials.extract import extract_original
from deeptutor.services.course_materials.types import REASON_FORMULA_TEXT_INCOMPLETE


def _data(deck):
    buffer = io.BytesIO()
    deck.save(buffer)
    return buffer.getvalue()


def _slide(deck):
    return deck.slides.add_slide(deck.slide_layouts[6])


def _picture(slide):
    image = io.BytesIO()
    Image.new("RGB", (10, 10), "white").save(image, "PNG")
    return slide.shapes.add_picture(image, 0, 0, Inches(1), Inches(1))


def _math(slide, equation, *, before="", after="", wrapped=True):
    frame = slide.shapes.add_textbox(0, 0, Inches(6), Inches(1)).text_frame
    paragraph = frame.paragraphs[0]
    paragraph.add_run().text = before
    namespaces = (
        'xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main" '
        'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'
    )
    if wrapped:
        xml = f"<a14:m {namespaces}><m:oMath>{equation}</m:oMath></a14:m>"
    else:
        xml = f"<m:oMath {namespaces}>{equation}</m:oMath>"
    paragraph._p.append(parse_xml(xml))
    paragraph.add_run().text = after


@pytest.mark.parametrize("wrapped", [True, False])
def test_linear_native_equations_preserve_inline_order_and_equation_only_slides(wrapped):
    deck = Presentation()
    equation = "<m:r><m:t>F=</m:t></m:r><m:r><m:t>ma</m:t></m:r>"
    _math(_slide(deck), equation, wrapped=wrapped)
    _math(_slide(deck), equation, before="The force law is ", after=" here.", wrapped=wrapped)
    first, second = classify_pages(extract_original(_data(deck), filename="law.pptx"))
    assert first.text == "F=ma"
    assert (second.status, second.text) == ("available", "The force law is F=ma here.")


@pytest.mark.parametrize("before", ["", "Compute the ratio shown here."])
def test_structured_native_math_never_silently_flattens_a_fraction(before):
    deck = Presentation()
    _math(
        _slide(deck),
        "<m:f><m:num><m:r><m:t>1</m:t></m:r></m:num><m:den><m:r><m:t>2</m:t></m:r></m:den></m:f>",
        before=before,
    )
    (page,) = classify_pages(extract_original(_data(deck), filename="ratio.pptx"))
    assert page.reason == REASON_FORMULA_TEXT_INCOMPLETE
    assert page.text == before
    assert page.status == ("partial" if before else "unavailable")


@pytest.mark.parametrize("suffix", ["wmf", "emf"])
def test_vector_formula_images_warn_even_alongside_readable_text(suffix):
    deck = Presentation()
    slide = _slide(deck)
    slide.shapes.add_textbox(0, 0, Inches(5), Inches(1)).text = "Compute the formula shown below."
    picture = _picture(slide)
    # The slide relationship identifies the image without decoding its opaque bytes.
    part = slide.part.related_part(picture._pic.blip_rId)
    part.partname = PackURI(f"/ppt/media/equation.{suffix}")
    part._content_type = f"image/x-{suffix}"
    (page,) = classify_pages(extract_original(_data(deck), filename="formula.pptx"))
    assert (page.status, page.reason, page.images) == ("partial", REASON_FORMULA_TEXT_INCOMPLETE, 1)
    assert page.text == "Compute the formula shown below."


def test_speaker_notes_do_not_upgrade_blank_image_or_sparse_slides(tmp_path):
    deck = Presentation()
    notes = "Only the speaker can see this sentence."
    for kind in ("blank", "image", "sparse", "body"):
        slide = _slide(deck)
        if kind == "image":
            _picture(slide)
        if kind in ("sparse", "body"):
            slide.shapes.add_textbox(0, 0, Inches(6), Inches(1)).text = (
                "Q" if kind == "sparse" else "This is the entire visible slide."
            )
        slide.notes_slide.notes_text_frame.text = notes

    service = CourseMaterialService(root=tmp_path, reconcile=False)
    material = service.import_material(
        "course", filename="notes.pptx", data=_data(deck), background=False
    )
    pages = service.get_pages("course", material.id)
    assert [(page.status, page.reason) for page in pages] == [
        ("unavailable", "empty_page"),
        ("unavailable", "image_only"),
        ("partial", "sparse_text"),
        ("available", "text_layer"),
    ]
    assert [page.body_chars for page in pages] == [
        0,
        0,
        1,
        len("This is the entire visible slide."),
    ]
    assert all(page.notes_chars == len(notes) for page in pages)
    assert all(notes not in point.summary for point in material.knowledge_points)
