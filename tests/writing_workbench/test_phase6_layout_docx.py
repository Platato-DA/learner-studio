"""Offline and real-machine tests for Phase 6 DOCX layout export."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import io
import os
import re
import subprocess
import time
import zipfile

import fitz
from lxml import etree
import pytest

from deeptutor.services.writing_workbench import phase6_layout_docx as phase6
from deeptutor.services.writing_workbench.models import (
    GateId,
    GateState,
    LayoutMeasurementMode,
    PolishDecisionState,
    TailPageMarginStatus,
    WritingProject,
)
from deeptutor.services.writing_workbench.phase6_layout_docx import WritingLayoutError
from tests.writing_workbench.test_phase5_polish import (
    _footnote,
    _polish_paragraph,
    _project,
    _run,
    _section_draft,
)
from tests.writing_workbench.test_wave5_long_document import _long_project

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
SOFFICE = "/Applications/LibreOffice.app/Contents/MacOS/soffice"


def _qn(tag):
    return f"{{{W}}}{tag}"


def _layout_project(**kwargs):
    return _project(
        markdown="第一段，围绕案件事实展开分析。[^1]\n\n第二段继续论证。",
        footnotes=[_footnote()],
        footnote_ids=["note-1"],
        **kwargs,
    )


@pytest.fixture()
def export_dir(tmp_path, monkeypatch):
    directory = tmp_path / "exports"
    directory.mkdir()
    monkeypatch.setattr(phase6, "ensure_project_exports_dir", lambda _w, _t: directory)
    monkeypatch.setattr(phase6, "docx_export_path", lambda _w, _t: directory / "latest.docx")
    monkeypatch.setattr(
        phase6, "measured_pdf_export_path", lambda _w, _t: directory / "measurement.pdf"
    )
    return directory


def _zip(data):
    return zipfile.ZipFile(io.BytesIO(data))


def _cjk_glyph_stats(pdf: bytes) -> tuple[int, int]:
    with fitz.open(stream=pdf, filetype="pdf") as document:
        return phase6._cjk_glyph_stats(document)


def _has_ink(page, rect) -> int:
    if rect.is_empty or not rect.intersects(page.rect):
        return 0
    inset_x, inset_y = rect.width * 0.12, rect.height * 0.18
    glyph = fitz.Rect(
        rect.x0 + inset_x,
        rect.y0 + inset_y,
        rect.x1 - inset_x,
        rect.y1 - inset_y,
    )
    bounds = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=glyph, colorspace=fitz.csGRAY)
    return sum(pixel < 160 for pixel in bounds.samples)


def _cjk_ink_summary(pdf: bytes) -> dict[str, int]:
    summary = {
        "body_tested": 0,
        "body_with_ink": 0,
        "footnote_tested": 0,
        "footnote_with_ink": 0,
    }
    with fitz.open(stream=pdf, filetype="pdf") as document:
        for page in document:
            if summary["body_tested"] >= 200 and summary["footnote_tested"] >= 200:
                break
            for block in page.get_text("rawdict")["blocks"]:
                for line in block.get("lines", []):
                    for span in line["spans"]:
                        group = "footnote" if span.get("size", 12) <= 10 else "body"
                        for char in span["chars"]:
                            codepoint = ord(char["c"][:1] or "\x00")
                            if not 0x3400 <= codepoint <= 0x9FFF:
                                continue
                            if summary[f"{group}_tested"] >= 200:
                                continue
                            summary[f"{group}_tested"] += 1
                            if _has_ink(page, fitz.Rect(char["bbox"])) >= 3:
                                summary[f"{group}_with_ink"] += 1
    return summary


def _libreoffice_only_fontconfig(path) -> None:
    cache = path.parent / "fc-cache"
    cache.mkdir()
    path.write_text(
        '<?xml version="1.0"?>\n'
        "<fontconfig>\n"
        "  <dir>/Applications/LibreOffice.app/Contents/Resources/fonts/truetype</dir>\n"
        f"  <cachedir>{cache}</cachedir>\n"
        "</fontconfig>\n",
        encoding="utf-8",
    )


def _raw_libreoffice_pdf(docx_bytes: bytes, fontconfig, work):
    output = work / "output"
    profile = work / "profile"
    output.mkdir()
    profile.mkdir()
    source = work / "input.docx"
    source.write_bytes(docx_bytes)
    env = os.environ.copy()
    env["FONTCONFIG_FILE"] = str(fontconfig)
    subprocess.run(
        [
            SOFFICE,
            f"-env:UserInstallation={profile.as_uri()}",
            "--headless",
            "--convert-to",
            "pdf",
            "--outdir",
            str(output),
            str(source),
        ],
        check=True,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=phase6.CONVERSION_TIMEOUT_SECONDS,
    )
    return (output / "input.pdf").read_bytes()


def test_build_docx_has_native_page_bottom_footnotes_layout_and_scrubbed_metadata():
    project = _layout_project()
    data, fingerprint = phase6.build_docx_bytes(project)
    assert fingerprint == phase6.content_fingerprint(project)
    with _zip(data) as package:
        assert package.testzip() is None
        names = set(package.namelist())
        assert "word/footnotes.xml" in names
        document = package.read("word/document.xml").decode()
        footnotes = package.read("word/footnotes.xml").decode()
        rels = package.read("word/_rels/document.xml.rels").decode()
        types = package.read("[Content_Types].xml").decode()
        styles = package.read("word/styles.xml").decode()
        settings = package.read("word/settings.xml").decode()
        styles_with_effects = package.read("word/stylesWithEffects.xml").decode()
        core = package.read("docProps/core.xml").decode()
        app = package.read("docProps/app.xml").decode()
        root_rels = package.read("_rels/.rels").decode()
        footer = package.read("word/footer1.xml").decode()
    assert 'w:footnoteReference w:id="1"' in document
    assert 'w:type="separator" w:id="-1"' in footnotes
    assert 'w:type="continuationSeparator" w:id="0"' in footnotes
    assert '<w:footnote w:id="1">' in footnotes
    assert "最高人民法院（2021）最高法民终123号民事判决书。" in footnotes
    assert "relationships/footnotes" in rels and 'Target="footnotes.xml"' in rels
    assert 'PartName="/word/footnotes.xml"' in types and "footnotes+xml" in types
    styles_root = etree.fromstring(styles.encode())
    styles_by_id = {node.get(_qn("styleId")): node for node in styles_root.findall(_qn("style"))}
    footnote_text_style = styles_by_id["FootnoteText"]
    assert footnote_text_style.get(_qn("type")) == "paragraph"
    assert footnote_text_style.find(f"{_qn('rPr')}/{_qn('sz')}").get(_qn("val")) == "18"
    assert footnote_text_style.find(f"{_qn('rPr')}/{_qn('szCs')}").get(_qn("val")) == "18"
    footnote_reference_style = styles_by_id["FootnoteReference"]
    assert footnote_reference_style.get(_qn("type")) == "character"
    assert (
        footnote_reference_style.find(f"{_qn('rPr')}/{_qn('vertAlign')}").get(_qn("val"))
        == "superscript"
    )
    for style_id in ("Title", "Heading1"):
        fonts = styles_by_id[style_id].find(f"{_qn('rPr')}/{_qn('rFonts')}")
        assert fonts.get(_qn("ascii")) == "Times New Roman"
        assert fonts.get(_qn("hAnsi")) == "Times New Roman"
        assert fonts.get(_qn("eastAsia")) == "宋体"
        assert (
            styles_by_id[style_id].find(f"{_qn('rPr')}/{_qn('color')}").get(_qn("val")) == "000000"
        )
    footnotes_root = etree.fromstring(footnotes.encode())
    normal_notes = [
        node for node in footnotes_root.findall(_qn("footnote")) if node.get(_qn("type")) is None
    ]
    assert [node.get(_qn("id")) for node in normal_notes] == ["1"]
    first_paragraph = normal_notes[0].find(_qn("p"))
    assert first_paragraph.find(f"{_qn('pPr')}/{_qn('pStyle')}").get(_qn("val")) == "FootnoteText"
    reference_run, text_run = first_paragraph.findall(_qn("r"))
    assert (
        reference_run.find(f"{_qn('rPr')}/{_qn('rStyle')}").get(_qn("val")) == "FootnoteReference"
    )
    assert reference_run.find(_qn("footnoteRef")) is not None
    assert text_run.find(_qn("t")).text == " 最高人民法院（2021）最高法民终123号民事判决书。"
    assert 'w:pos w:val="pageBottom"' in settings and 'w:numRestart w:val="continuous"' in settings
    assert document.index("<w:footnotePr>") < document.index("<w:pgSz")
    assert (
        'w:firstLineChars="200"' in document
        and "PAGE" in footer
        and 'w:jc w:val="center"' in footer
    )
    assert 'w:eastAsia="宋体"' in document or 'w:eastAsia="宋体"' in styles
    assert "<dc:creator/>" in core or "<dc:creator></dc:creator>" in core
    assert "python-docx" not in core and "generated by python-docx" not in core
    assert "2013-12-23T23:15:00Z" not in core
    core_root = etree.fromstring(core.encode())
    timestamps = {
        etree.QName(node).localname: node.text
        for node in core_root.iter()
        if etree.QName(node).localname in {"created", "modified"}
    }
    assert set(timestamps) == {"created", "modified"}
    parsed = {
        key: datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        for key, value in timestamps.items()
    }
    now = datetime.now(timezone.utc)
    assert all(abs((now - value).total_seconds()) < 60 for value in parsed.values())
    assert "<Template" not in app and "<Application" not in app
    assert "<Company" not in app and "<Manager" not in app and "<AppVersion" not in app
    assert "docProps/custom.xml" not in names
    assert 'PartName="/docProps/custom.xml"' not in types
    assert "relationships/custom-properties" not in root_rels
    for xml_part in (document, settings, styles, styles_with_effects):
        assert "w:rsid" not in xml_part
    assert "w14:docId" not in settings
    assert 'w:val="18"' in styles  # 9pt uses half-point units


def test_postprocess_removes_custom_properties_part_and_references():
    project = _layout_project()
    base, _xml_ids, note_text = phase6._base_docx_bytes(project)
    with _zip(base) as package:
        parts = {info.filename: package.read(info.filename) for info in package.infolist()}
    parts["docProps/custom.xml"] = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
        b'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
        b'<property fmtid="{D5CDD505-0000-0000-0000-000000000000}" pid="2" name="Tool">'
        b"<vt:lpwstr>metadata-probe</vt:lpwstr></property></Properties>"
    )

    types_root = etree.fromstring(parts["[Content_Types].xml"])
    override = etree.SubElement(types_root, f"{{{CT}}}Override")
    override.set("PartName", "/docProps/custom.xml")
    override.set(
        "ContentType", "application/vnd.openxmlformats-officedocument.custom-properties+xml"
    )
    parts["[Content_Types].xml"] = etree.tostring(
        types_root, xml_declaration=True, encoding="UTF-8", standalone=True
    )
    rels_root = etree.fromstring(parts["_rels/.rels"])
    relationship = etree.SubElement(rels_root, f"{{{REL}}}Relationship")
    relationship.set("Id", "rIdCustomPropertiesProbe")
    relationship.set(
        "Type",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties",
    )
    relationship.set("Target", "docProps/custom.xml")
    parts["_rels/.rels"] = etree.tostring(
        rels_root, xml_declaration=True, encoding="UTF-8", standalone=True
    )

    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(parts.items()):
            archive.writestr(name, data)
    result = phase6.postprocess_docx(
        output.getvalue(),
        note_text_by_xml_id=note_text,
        western_font=project.layout.western_font_family,
        east_asia_font=project.layout.chinese_font_family,
    )
    with _zip(result) as package:
        names = set(package.namelist())
        types = package.read("[Content_Types].xml").decode()
        root_rels = package.read("_rels/.rels").decode()
    assert "docProps/custom.xml" not in names
    assert 'PartName="/docProps/custom.xml"' not in types
    assert "relationships/custom-properties" not in root_rels


def test_build_gate_and_footnote_errors_are_structured():
    unlocked = _layout_project(gate2_state=GateState.UNLOCKED)
    with pytest.raises(WritingLayoutError) as excinfo:
        phase6.build_docx_bytes(unlocked)
    assert excinfo.value.code == "gate2_not_locked"
    assert excinfo.value.field == "gates.gate2"

    broken = _layout_project()
    broken.footnotes[0].text = ""
    with pytest.raises(WritingLayoutError) as excinfo:
        phase6.build_docx_bytes(broken)
    assert excinfo.value.code in {"footnote_consistency_invalid", "empty_section_markdown"}


def test_build_writes_hash_matched_private_artifact_and_estimated_fallback(export_dir, monkeypatch):
    monkeypatch.setattr(phase6, "discover_soffice", lambda: None)
    project = _layout_project()
    updated, export, measurement = phase6.build_docx(project, measure_after_build=True)
    path = export_dir / "latest.docx"
    data = path.read_bytes()
    assert path.stat().st_mode & 0o777 == 0o600
    assert hashlib.sha256(data).hexdigest() == export.docx_sha256
    assert phase6.read_docx_export(updated) == data
    assert measurement is not None
    assert measurement.mode is LayoutMeasurementMode.ESTIMATED_ONLY
    assert measurement.embedded_fonts == [] and measurement.short_tail_lines == []
    assert measurement.unavailable_reason and "LibreOffice" in measurement.unavailable_reason
    assert updated.layout_measurement == measurement.to_record()
    assert measurement.target_font_matched is False

    export.docx_sha256 = "0" * 64
    tampered = updated.model_copy(update={"docx_export": export})
    with pytest.raises(WritingLayoutError, match="artifact"):
        phase6.read_docx_export(tampered)


def test_polish_applied_requires_nonstale_fully_decided_run(export_dir):
    project = _layout_project()
    paragraph = _polish_paragraph("body-1", 0, "第一段，围绕案件事实展开分析。[^1]", "润色。[^1]")
    project = project.model_copy(update={"polish_run": _run([paragraph])})
    updated, export, _ = phase6.build_docx(project)
    assert export.polish_applied is False
    paragraph.decision = PolishDecisionState.ACCEPT
    project = project.model_copy(update={"polish_run": _run([paragraph])})
    updated, export, _ = phase6.build_docx(project)
    assert export.polish_applied is True
    paragraph.decision = PolishDecisionState.REJECT
    project = project.model_copy(update={"polish_run": _run([paragraph])})
    updated, export, _ = phase6.build_docx(project)
    assert export.polish_applied is False


def _simple_pdf(short_tail=False):
    document = fitz.open()
    page = document.new_page(width=595, height=842)
    text = "This is a complete academic paragraph ending"
    if short_tail:
        text += "\ntail"
    page.insert_textbox(fitz.Rect(90, 90, 500, 160), text, fontsize=12)
    payload = document.tobytes()
    document.close()
    return payload


def test_word_pdf_validation_measurement_classification_and_preview(export_dir):
    with pytest.raises(WritingLayoutError) as excinfo:
        phase6.validate_pdf_bytes(b"not a pdf")
    assert excinfo.value.code == "invalid_pdf"

    project = _layout_project()
    updated, export, _ = phase6.build_docx(project)
    pdf = _simple_pdf(short_tail=True)
    measured, report = phase6.measure_word_pdf(updated, pdf)
    assert report.mode is LayoutMeasurementMode.WORD_PDF_MEASURED
    assert report.actual_pages == 1
    assert report.measured_pdf_sha256 == hashlib.sha256(pdf).hexdigest()
    assert report.target_font_matched is False
    assert report.font_substitution_warning
    assert report.tail_page_margin_status is TailPageMarginStatus.TOO_SPARSE
    assert (export_dir / "measurement.pdf").read_bytes().startswith(b"%PDF-")
    png = phase6.preview_layout(measured, 1)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    with pytest.raises(WritingLayoutError):
        phase6.preview_layout(measured, 2)


def test_measure_layout_rejects_explicitly_stale_docx_export(export_dir):
    project = _layout_project()
    updated, export, _ = phase6.build_docx(project)
    stale_export = export.model_copy(update={"stale": True, "stale_reason": "superseded"})
    stale_project = updated.model_copy(update={"docx_export": stale_export})
    with pytest.raises(WritingLayoutError) as excinfo:
        phase6.measure_layout(stale_project)
    assert excinfo.value.code == "docx_export_stale"
    assert excinfo.value.field == "docx_export"


def _pdf_with_footer_over_within_target_body():
    document = fitz.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((90, 660), "Body final line", fontsize=12)
    page.insert_text((297, 800), "7", fontsize=12)
    payload = document.tobytes()
    document.close()
    return payload


def test_tail_margin_ignores_centered_footer_page_number():
    project = _layout_project()
    pdf = _pdf_with_footer_over_within_target_body()
    report = phase6._measure_pdf(project, pdf, mode=LayoutMeasurementMode.WORD_PDF_MEASURED)
    expected_ratio = (770.0 - 663.5880126953125) / (770.0 - 72.0)
    assert report.tail_page_margin_ratio == pytest.approx(expected_ratio, abs=0.0001)
    assert report.tail_page_margin_status is TailPageMarginStatus.WITHIN_TARGET


def test_short_tail_rejects_title_heading_footnote_and_footer_artifacts():
    project = _layout_project()
    document = fitz.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((250, 110), "题", fontname="china-s", fontsize=16)
    page.insert_text((90, 150), "短", fontname="china-s", fontsize=14)
    page.insert_text((90, 740), "注文", fontname="china-s", fontsize=9)
    page.insert_text((297, 800), "1", fontsize=12)
    payload = document.tobytes()
    document.close()
    report = phase6._measure_pdf(project, payload, mode=LayoutMeasurementMode.WORD_PDF_MEASURED)
    assert report.short_tail_lines == []


def test_short_tail_accepts_cjk_terminal_line_in_body_block():
    project = _project(markdown="正文正文正文正文正文正文正文正文尾行")
    document = fitz.open()
    page = document.new_page(width=595, height=842)
    page.insert_textbox(
        fitz.Rect(90, 90, 500, 160),
        "正文正文正文正文正文正文正文正文\n尾行",
        fontname="china-s",
        fontsize=12,
    )
    payload = document.tobytes()
    document.close()
    report = phase6._measure_pdf(project, payload, mode=LayoutMeasurementMode.WORD_PDF_MEASURED)
    assert any(
        row.line_text == "尾行" and row.section_id is not None for row in report.short_tail_lines
    )


def test_word_pdf_short_tail_width_detection_unit():
    project = _project(markdown="This is a complete academic paragraph ending tail")
    report = phase6._measure_pdf(
        project,
        _simple_pdf(short_tail=True),
        mode=LayoutMeasurementMode.WORD_PDF_MEASURED,
    )
    assert any(row.width_ratio < 0.20 and row.page_number == 1 for row in report.short_tail_lines)


def _replacement_project(base: WritingProject) -> WritingProject:
    changed_draft = _section_draft(
        "body-1", "Replacement body text without notes.", footnote_ids=[]
    )
    return base.model_copy(update={"section_drafts": [changed_draft], "footnotes": []})


def test_measure_word_pdf_requires_present_current_fingerprint_matched_docx(export_dir):
    pdf = _simple_pdf()
    project = _layout_project()
    with pytest.raises(WritingLayoutError) as excinfo:
        phase6.measure_word_pdf(project, pdf)
    assert excinfo.value.code == "docx_export_missing"

    updated, export, _ = phase6.build_docx(project)
    stale_export = export.model_copy(update={"stale": True, "stale_reason": "superseded"})
    stale_project = updated.model_copy(update={"docx_export": stale_export})
    with pytest.raises(WritingLayoutError) as excinfo:
        phase6.measure_word_pdf(stale_project, pdf)
    assert excinfo.value.code == "docx_export_stale"

    mismatched_export = export.model_copy(update={"content_fingerprint": "0" * 64})
    mismatched_project = updated.model_copy(update={"docx_export": mismatched_export})
    with pytest.raises(WritingLayoutError) as excinfo:
        phase6.measure_word_pdf(mismatched_project, pdf)
    assert excinfo.value.code == "docx_export_stale"


def test_failed_measure_after_build_leaves_previous_docx_and_pdf_unchanged(export_dir, monkeypatch):
    project = _layout_project()
    built, _export, _ = phase6.build_docx(project)
    measured, _report = phase6.measure_word_pdf(built, _simple_pdf())
    assert measured.layout_measurement is not None
    original_docx = (export_dir / "latest.docx").read_bytes()
    original_pdf = (export_dir / "measurement.pdf").read_bytes()

    monkeypatch.setattr(phase6, "discover_soffice", lambda: "/fake/soffice")

    def fail_conversion(_docx, _soffice):
        raise WritingLayoutError(
            "libreoffice_conversion_failed", "simulated conversion failure", field="measurement"
        )

    monkeypatch.setattr(phase6, "convert_docx_to_pdf_sync", fail_conversion)
    with pytest.raises(WritingLayoutError) as excinfo:
        phase6.build_docx(_replacement_project(measured), measure_after_build=True)
    assert excinfo.value.code == "libreoffice_conversion_failed"
    assert (export_dir / "latest.docx").read_bytes() == original_docx
    assert (export_dir / "measurement.pdf").read_bytes() == original_pdf


def test_read_docx_restores_missing_fixed_artifact_from_verified_recovery(export_dir):
    updated, _export, _ = phase6.build_docx(_layout_project())
    original_docx = (export_dir / "latest.docx").read_bytes()
    _rebuilt, _rebuilt_export, _ = phase6.build_docx(_replacement_project(updated))
    path = export_dir / "latest.docx"
    path.unlink()

    assert phase6.read_docx_export(updated) == original_docx
    assert path.read_bytes() == original_docx
    assert path.stat().st_mode & 0o777 == 0o600


def test_read_docx_recovers_previous_pair_after_post_write_inconsistency(export_dir):
    original_updated, _export, _ = phase6.build_docx(_layout_project())
    original_docx = (export_dir / "latest.docx").read_bytes()

    _rebuilt, rebuilt_export, _ = phase6.build_docx(_replacement_project(original_updated))
    assert rebuilt_export.docx_sha256 != hashlib.sha256(original_docx).hexdigest()
    assert (export_dir / "latest.docx").read_bytes() != original_docx

    assert phase6.read_docx_export(original_updated) == original_docx
    assert (export_dir / "latest.docx").read_bytes() == original_docx
    backup = export_dir / f".latest.docx.{hashlib.sha256(original_docx).hexdigest()}.recovery"
    assert backup.read_bytes() == original_docx
    assert backup.stat().st_mode & 0o777 == 0o600


def test_read_measured_pdf_recovers_previous_pair_after_post_write_inconsistency(export_dir):
    built, _export, _ = phase6.build_docx(_layout_project())
    first_pdf = _simple_pdf()
    first_measured, first_report = phase6.measure_word_pdf(built, first_pdf)
    assert first_report.measured_pdf_sha256 == hashlib.sha256(first_pdf).hexdigest()

    second_pdf = _simple_pdf(short_tail=True)
    _second_measured, second_report = phase6.measure_word_pdf(first_measured, second_pdf)
    assert second_report.measured_pdf_sha256 != first_report.measured_pdf_sha256
    assert (export_dir / "measurement.pdf").read_bytes() == second_pdf

    assert phase6.read_measured_pdf(first_measured) == first_pdf
    assert (export_dir / "measurement.pdf").read_bytes() == first_pdf
    backup = export_dir / f".measurement.pdf.{hashlib.sha256(first_pdf).hexdigest()}.recovery"
    assert backup.read_bytes() == first_pdf
    assert backup.stat().st_mode & 0o777 == 0o600


def test_read_measured_pdf_and_preview_reject_content_drift_without_stale_flag(export_dir):
    built, _export, _ = phase6.build_docx(_layout_project())
    measured, _report = phase6.measure_word_pdf(built, _simple_pdf())
    changed_draft = _section_draft("body-1", "Changed content after measurement.", footnote_ids=[])
    drifted = measured.model_copy(update={"section_drafts": [changed_draft]})
    assert measured.layout_measurement is not None
    assert measured.layout_measurement.content_fingerprint != phase6.content_fingerprint(drifted)

    with pytest.raises(WritingLayoutError) as excinfo:
        phase6.read_measured_pdf(drifted)
    assert excinfo.value.code == "measured_pdf_unavailable"
    with pytest.raises(WritingLayoutError) as excinfo:
        phase6.preview_layout(drifted, 1)
    assert excinfo.value.code == "measured_pdf_unavailable"


def _rename_pdf_font(document, resource_name: str, pdf_name: str) -> None:
    for page in document:
        for row in page.get_fonts(full=True):
            if row[4] != resource_name:
                continue
            xrefs = {row[0]}
            kind, value = document.xref_get_key(row[0], "DescendantFonts")
            if kind == "array":
                descendant_match = re.search(r"(\d+)\s+0\s+R", value)
                if descendant_match:
                    descendant = int(descendant_match.group(1))
                    xrefs.add(descendant)
                    descriptor_kind, descriptor_value = document.xref_get_key(
                        descendant, "FontDescriptor"
                    )
                    if descriptor_kind == "xref":
                        descriptor_match = re.search(r"(\d+)\s+0\s+R", descriptor_value)
                        if descriptor_match:
                            xrefs.add(int(descriptor_match.group(1)))
            for xref in xrefs:
                for key in ("BaseFont", "FontName"):
                    kind, _value = document.xref_get_key(xref, key)
                    if kind == "name":
                        document.xref_set_key(xref, key, f"/{pdf_name}")


def _embedded_font_matrix_pdf(latin_font_name: str, cjk_font_name: str) -> bytes:
    latin_buffer = fitz.Font(fontname="helv").buffer
    cjk_buffer = fitz.Font(fontname="cjk").buffer
    document = fitz.open()
    page = document.new_page(width=595, height=842)
    page.insert_font(fontname="F0", fontbuffer=latin_buffer)
    page.insert_font(fontname="F1", fontbuffer=cjk_buffer)
    page.insert_text((90, 100), "Hello academic text", fontname="F0", fontsize=12)
    page.insert_text((90, 130), "正文内容分析", fontname="F1", fontsize=12)
    document.subset_fonts()
    _rename_pdf_font(document, "F0", latin_font_name)
    _rename_pdf_font(document, "F1", cjk_font_name)
    payload = document.tobytes()
    document.close()
    return payload


@pytest.mark.parametrize(
    ("latin_font_name", "cjk_font_name", "expected_match", "warning_evidence"),
    [
        ("TimesNewRoman", "SimSun", True, None),
        ("TimesNewRoman", "NotoSansCJK", False, "NotoSansCJK"),
        ("ArialSubstitute", "SimSun", False, "ArialSubstitute"),
    ],
)
def test_font_audit_embedded_substitution_matrix(
    latin_font_name, cjk_font_name, expected_match, warning_evidence
):
    report = phase6._measure_pdf(
        _layout_project(),
        _embedded_font_matrix_pdf(latin_font_name, cjk_font_name),
        mode=LayoutMeasurementMode.WORD_PDF_MEASURED,
    )
    assert report.target_font_matched is expected_match
    if expected_match:
        assert report.font_substitution_warning is None
    else:
        assert report.font_substitution_warning is not None
        assert warning_evidence in report.font_substitution_warning


def test_font_audit_nonembedded_target_fonts_are_not_success():
    document = fitz.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((90, 100), "Hello academic text", fontname="helv", fontsize=12)
    page.insert_text((90, 130), "正文内容分析", fontname="china-s", fontsize=12)
    _rename_pdf_font(document, "helv", "TimesNewRoman")
    _rename_pdf_font(document, "china-s", "SimSun")
    payload = document.tobytes()
    document.close()

    report = phase6._measure_pdf(
        _layout_project(), payload, mode=LayoutMeasurementMode.WORD_PDF_MEASURED
    )
    assert report.target_font_matched is False
    assert report.font_substitution_warning is not None
    assert "referenced but not embedded" in report.font_substitution_warning
    assert "TimesNewRoman" in report.font_substitution_warning
    assert "SimSun" in report.font_substitution_warning


def test_font_audit_mixed_script_span_does_not_claim_false_success():
    cjk_buffer = fitz.Font(fontname="cjk").buffer
    document = fitz.open()
    page = document.new_page(width=595, height=842)
    page.insert_font(fontname="F0", fontbuffer=cjk_buffer)
    page.insert_text((90, 100), "Hello正文", fontname="F0", fontsize=12)
    document.subset_fonts()
    _rename_pdf_font(document, "F0", "SimSun")
    payload = document.tobytes()
    document.close()

    report = phase6._measure_pdf(
        _layout_project(), payload, mode=LayoutMeasurementMode.WORD_PDF_MEASURED
    )
    assert report.target_font_matched is False
    assert report.font_substitution_warning is not None
    assert "mixed-script" in report.font_substitution_warning


def _pdf_with_body_line_at(y: float) -> bytes:
    document = fitz.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((90, y), "Body final line", fontsize=12)
    payload = document.tobytes()
    document.close()
    return payload


def test_tail_margin_near_full_page_is_too_tight():
    report = phase6._measure_pdf(
        _layout_project(),
        _pdf_with_body_line_at(730),
        mode=LayoutMeasurementMode.WORD_PDF_MEASURED,
    )
    expected_ratio = (770.0 - 733.5880126953125) / (770.0 - 72.0)
    assert report.tail_page_margin_ratio == pytest.approx(expected_ratio, abs=0.0001)
    assert report.tail_page_margin_status is TailPageMarginStatus.TOO_TIGHT_OVERFLOW_RISK


def test_tail_margin_seventeen_percent_unused_body_area_is_within_target():
    report = phase6._measure_pdf(
        _layout_project(),
        _pdf_with_body_line_at(647.75),
        mode=LayoutMeasurementMode.WORD_PDF_MEASURED,
    )
    assert report.tail_page_margin_ratio == pytest.approx(0.17, abs=0.0001)
    assert report.tail_page_margin_status is TailPageMarginStatus.WITHIN_TARGET


def test_short_tail_unexpected_construction_error_is_not_swallowed(monkeypatch):
    def broken_entry(**_kwargs):
        raise RuntimeError("simulated measurement contract bug")

    monkeypatch.setattr(phase6, "ShortTailLineEntry", broken_entry)
    with pytest.raises(RuntimeError, match="simulated measurement contract bug"):
        phase6._measure_pdf(
            _project(markdown="This is a complete academic paragraph ending tail"),
            _simple_pdf(short_tail=True),
            mode=LayoutMeasurementMode.WORD_PDF_MEASURED,
        )


@pytest.mark.integration
def test_real_libreoffice_cjk_footnotes_measurement_and_png(export_dir):
    if not os.path.exists(SOFFICE):
        pytest.skip("LibreOffice.app is not installed")
    monkeytext = (
        "第一段，围绕案件事实展开分析。" * 24 + "。[^1]\n\n" + "第二段继续论证。" * 90 + "\n行尾。"
    )
    project = _project(
        markdown=monkeytext,
        footnotes=[_footnote()],
        footnote_ids=["note-1"],
    )
    data, _fingerprint = phase6.build_docx_bytes(project)
    pdf = phase6.convert_docx_to_pdf_sync(data, SOFFICE)
    assert pdf.startswith(b"%PDF-")
    rendered = fitz.open(stream=pdf, filetype="pdf")
    assert 1 <= rendered.page_count <= 5
    glyph_slots, missing_glyph_slots = phase6._cjk_glyph_stats(rendered)
    assert glyph_slots > 0
    assert missing_glyph_slots == 0
    ink = _cjk_ink_summary(pdf)
    assert ink["body_tested"] > 0
    assert ink["body_with_ink"] == ink["body_tested"]
    assert ink["footnote_tested"] > 0
    assert ink["footnote_with_ink"] == ink["footnote_tested"]
    fonts = [row for page in rendered for row in page.get_fonts(full=True)]
    assert fonts and all(row[1] not in {"", "n/a"} for row in fonts)
    bottom_text = ""
    for page in rendered:
        for block in page.get_text("dict")["blocks"]:
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                if line["bbox"][1] > page.rect.height * 0.72:
                    bottom_text += "".join(span.get("text", "") for span in line["spans"])
    assert "最高人民法院" in bottom_text and "民事判决书" in bottom_text
    rendered.close()

    project = project.model_copy(update={"workspace_id": "ws", "task_id": "task"})
    updated, _export, report = phase6.build_docx(project, measure_after_build=True)
    assert report is not None
    assert report.mode is LayoutMeasurementMode.LIBREOFFICE_MEASURED
    assert report.embedded_fonts
    assert report.actual_pages >= 1
    assert 0.0 <= report.tail_page_margin_ratio <= 1.0
    if report.tail_page_margin_ratio < project.layout.tail_page_safety_margin_ratio_min:
        expected_status = TailPageMarginStatus.TOO_TIGHT_OVERFLOW_RISK
    elif report.tail_page_margin_ratio > project.layout.tail_page_safety_margin_ratio_max:
        expected_status = TailPageMarginStatus.TOO_SPARSE
    else:
        expected_status = TailPageMarginStatus.WITHIN_TARGET
    assert report.tail_page_margin_status is expected_status
    assert any("行尾" in row.line_text for row in report.short_tail_lines)
    assert any(row.section_id is not None for row in report.short_tail_lines)
    stored_pdf = (export_dir / "measurement.pdf").read_bytes()
    assert stored_pdf.startswith(b"%PDF-")
    assert hashlib.sha256(stored_pdf).hexdigest() == report.measured_pdf_sha256
    assert phase6.preview_layout(updated, 1).startswith(b"\x89PNG")


def test_macos_conversion_environment_generates_isolated_fontconfig(tmp_path, monkeypatch):
    monkeypatch.setattr(phase6.sys, "platform", "darwin")
    monkeypatch.delenv("FONTCONFIG_FILE", raising=False)

    bundled = tmp_path / "LibreOffice.app" / "Contents" / "Resources" / "fonts" / "truetype"
    bundled.mkdir(parents=True)
    fake_soffice = tmp_path / "LibreOffice.app" / "Contents" / "MacOS" / "soffice"
    fake_soffice.parent.mkdir(parents=True)
    fake_soffice.write_text("", encoding="utf-8")

    env = phase6._conversion_environment(tmp_path, str(fake_soffice))

    config = tmp_path / "fonts.conf"
    assert env["FONTCONFIG_FILE"] == str(config)
    assert env["XDG_CACHE_HOME"] == str(tmp_path / "xdg-cache")
    xml = config.read_text(encoding="utf-8")
    assert f"<cachedir>{tmp_path / 'fc-cache'}</cachedir>" in xml
    for directory in phase6._MACOS_SYSTEM_FONT_DIRS:
        if os.path.isdir(directory):
            assert f"<dir>{directory}</dir>" in xml
    assert f"<dir>{bundled}</dir>" in xml
    for source in (
        "宋体",
        "SimSun",
        "黑体",
        "SimHei",
        "楷体",
        "KaiTi",
        "仿宋",
        "FangSong",
        "微软雅黑",
        "Microsoft YaHei",
    ):
        assert f"<family>{source}</family>" in xml
    for target in ("Songti SC", "PingFang SC", "Kaiti SC", "STFangsong", "Hiragino Sans GB"):
        assert f"<family>{target}</family>" in xml

    monkeypatch.setenv("FONTCONFIG_FILE", "/custom/fonts.conf")
    explicit = phase6._conversion_environment(tmp_path, str(fake_soffice))
    assert explicit["FONTCONFIG_FILE"] == "/custom/fonts.conf"


@pytest.mark.integration
def test_real_libreoffice_long_chinese_document_has_zero_missing_glyphs_and_ink(export_dir):
    if not os.path.exists(SOFFICE):
        pytest.skip("LibreOffice.app is not installed")
    project = _long_project("task-long-glyph")
    extra_cjk = "补充核对中文长文字形。" * 1000
    project = project.model_copy(
        update={
            "section_drafts": [
                draft.model_copy(
                    update={
                        "markdown": draft.markdown + extra_cjk,
                        "char_count": len(draft.markdown + extra_cjk),
                    }
                )
                if draft.section_id == "body-1"
                else draft
                for draft in project.section_drafts
            ]
        }
    )
    gates = dict(project.gates)
    gates[GateId.GATE2] = gates[GateId.GATE2].model_copy(
        update={"state": GateState.LOCKED, "locked_at": "2026-01-01T00:00:00+00:00"}
    )
    project = project.model_copy(update={"gates": gates})
    data, _fingerprint = phase6.build_docx_bytes(project)

    started = time.perf_counter()
    pdf = phase6.convert_docx_to_pdf_sync(data, SOFFICE)
    conversion_seconds = time.perf_counter() - started

    assert pdf.startswith(b"%PDF-")
    assert conversion_seconds < phase6.CONVERSION_TIMEOUT_SECONDS
    scan_started = time.perf_counter()
    glyph_slots, missing_glyph_slots = _cjk_glyph_stats(pdf)
    scan_seconds = time.perf_counter() - scan_started
    assert glyph_slots > 80_000
    assert missing_glyph_slots == 0
    assert scan_seconds < 2.0
    ink = _cjk_ink_summary(pdf)
    assert ink["body_tested"] > 0
    assert ink["body_with_ink"] == ink["body_tested"]
    assert ink["footnote_tested"] > 0
    assert ink["footnote_with_ink"] == ink["footnote_tested"]

    updated, _export, report = phase6.build_docx(project, measure_after_build=True)
    assert report is not None
    assert report.mode is LayoutMeasurementMode.LIBREOFFICE_MEASURED
    stored_pdf = (export_dir / "measurement.pdf").read_bytes()
    assert hashlib.sha256(stored_pdf).hexdigest() == report.measured_pdf_sha256
    assert _cjk_glyph_stats(stored_pdf) == (glyph_slots, 0)
    assert phase6.preview_layout(updated, 1).startswith(b"\x89PNG")


@pytest.mark.integration
def test_real_libreoffice_missing_cjk_glyphs_are_rejected_without_destroying_docx(
    export_dir, tmp_path, monkeypatch
):
    if not os.path.exists(SOFFICE):
        pytest.skip("LibreOffice.app is not installed")
    monkeypatch.setattr(phase6, "discover_soffice", lambda: SOFFICE)
    project = _layout_project().model_copy(update={"workspace_id": "ws", "task_id": "task"})
    built, _export, _measurement = phase6.build_docx(project, measure_after_build=False)
    original_docx = phase6.read_docx_export(built)
    fontconfig = tmp_path / "fonts.conf"
    _libreoffice_only_fontconfig(fontconfig)
    monkeypatch.setenv("FONTCONFIG_FILE", str(fontconfig))

    with pytest.raises(WritingLayoutError) as excinfo:
        phase6.measure_layout(built)

    assert excinfo.value.code == "pdf_glyphs_unreadable"
    assert "CJK glyph slots" in excinfo.value.message
    assert not (export_dir / "measurement.pdf").exists()
    assert built.layout_measurement is None
    assert phase6.read_docx_export(built) == original_docx

    raw_work = tmp_path / "raw-conversion"
    raw_work.mkdir()
    unreadable_pdf = _raw_libreoffice_pdf(original_docx, fontconfig, raw_work)
    glyph_slots, missing_glyph_slots = _cjk_glyph_stats(unreadable_pdf)
    assert glyph_slots > 0
    assert missing_glyph_slots == glyph_slots
    with pytest.raises(WritingLayoutError) as upload_error:
        phase6.measure_word_pdf(built, unreadable_pdf)
    assert upload_error.value.code == "pdf_glyphs_unreadable"
    assert not (export_dir / "measurement.pdf").exists()
    assert phase6.read_docx_export(built) == original_docx
