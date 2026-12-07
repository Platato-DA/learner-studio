"""Phase 6 native DOCX layout export and honest rendered-layout measurement."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hashlib
import io
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
from xml.sax.saxutils import escape as xml_escape
import zipfile

from lxml import etree

from deeptutor.services.writing_workbench.models import (
    DocxExportRecord,
    FootnoteEntry,
    GateId,
    GateState,
    LayoutMeasurementMode,
    LayoutMeasurementReport,
    PolishDecisionState,
    ShortTailLineEntry,
    TailPageMarginStatus,
    WritingProject,
    utc_now_iso,
)
from deeptutor.services.writing_workbench.phase5_polish import split_draft_paragraphs
from deeptutor.services.writing_workbench.phase34_verify_draft import (
    _draftable_sections,
    _inline_anchor_matches,
    _title_text,
    assemble_full_markdown,
    validate_footnote_consistency,
)
from deeptutor.services.writing_workbench.storage import (
    docx_export_path,
    ensure_project_exports_dir,
    measured_pdf_export_path,
)

MAX_DOCX_EXPORT_BYTES = 25 * 1024 * 1024
MAX_MEASURED_PDF_BYTES = 60 * 1024 * 1024
MAX_PREVIEW_BYTES = 5 * 1024 * 1024
CONVERSION_TIMEOUT_SECONDS = 45
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W14_NS = "http://schemas.microsoft.com/office/word/2010/wordml"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
FOOTNOTES_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes"
FOOTNOTES_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"
)
CUSTOM_PROPERTIES_REL_TYPE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties"
)
_CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
_DC_NS = "http://purl.org/dc/elements/1.1/"
_EP_NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
_ANCHOR_RE = re.compile(r"\[\^([^\]\s]+)\]")
_CJK_RE = re.compile(r"[\u3400-\u9fff]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_conversion_slots = asyncio.Semaphore(2)
_conversion_thread_slots = threading.BoundedSemaphore(2)


def _w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


def _rel(tag: str) -> str:
    return f"{{{PKG_REL_NS}}}{tag}"


def _ct(tag: str) -> str:
    return f"{{{CT_NS}}}{tag}"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def content_fingerprint(project: WritingProject) -> str:
    """Return the Wave 3 canonical content fingerprint."""

    return _sha256_bytes(assemble_full_markdown(project).encode("utf-8"))


class WritingLayoutError(ValueError):
    """Structured service error raised before persistence or API translation."""

    def __init__(self, code: str, message: str, *, field: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _require_exportable(project: WritingProject) -> None:
    gate = project.gates.get(GateId.GATE2)
    if gate is None or gate.state is not GateState.LOCKED:
        raise WritingLayoutError(
            "gate2_not_locked",
            "Gate 2 must be locked before building or measuring the DOCX layout.",
            field="gates.gate2",
        )
    if not validate_footnote_consistency(project).valid:
        raise WritingLayoutError(
            "footnote_consistency_invalid",
            "Footnote anchors and definitions are inconsistent.",
            field="footnotes",
        )


def _polish_applied(project: WritingProject) -> bool:
    run = project.polish_run
    return bool(
        run is not None
        and not run.stale
        and run.paragraphs
        and all(
            paragraph.decision is not PolishDecisionState.PENDING for paragraph in run.paragraphs
        )
        and any(
            paragraph.decision in {PolishDecisionState.ACCEPT, PolishDecisionState.EDIT}
            for paragraph in run.paragraphs
        )
    )


def _ordered_rows(project: WritingProject):
    drafts = {draft.section_id: draft for draft in project.section_drafts}
    return [
        (section, drafts[section.id])
        for section in _draftable_sections(project)
        if section.id in drafts
    ]


def _footnote_lookup(project: WritingProject) -> dict[str, FootnoteEntry]:
    lookup: dict[str, FootnoteEntry] = {}
    footnotes = {footnote.id: footnote for footnote in project.footnotes}
    for draft in project.section_drafts:
        for footnote_id in draft.footnote_ids:
            footnote = footnotes.get(footnote_id)
            if footnote is not None:
                lookup[footnote.id] = footnote
                lookup[str(footnote.number)] = footnote
    return lookup


def _set_rfonts(style_or_run, *, western: str, east_asia: str) -> None:
    from docx.oxml.ns import qn

    element = getattr(style_or_run, "element", None)
    if element is None:
        element = getattr(style_or_run, "_element", None)
    if element is None:
        return
    rpr = element.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()
    rfonts.set(qn("w:ascii"), western)
    rfonts.set(qn("w:hAnsi"), western)
    rfonts.set(qn("w:cs"), western)
    rfonts.set(qn("w:eastAsia"), east_asia)


def _add_text_with_breaks(paragraph, text: str) -> None:
    lines = text.split("\n")
    for index, line in enumerate(lines):
        if index:
            paragraph.add_run().add_break()
        if line:
            paragraph.add_run(line)


def _add_footnote_reference(paragraph, footnote_id: int) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    run = OxmlElement("w:r")
    properties = OxmlElement("w:rPr")
    style = OxmlElement("w:rStyle")
    style.set(qn("w:val"), "FootnoteReference")
    properties.append(style)
    run.append(properties)
    reference = OxmlElement("w:footnoteReference")
    reference.set(qn("w:id"), str(footnote_id))
    run.append(reference)
    paragraph._p.append(run)  # noqa: SLF001 - python-docx has no footnote API


def _append_body_paragraph(
    document, text: str, lookup: dict[str, FootnoteEntry], xml_ids: dict[str, int]
) -> None:
    from docx.enum.text import WD_LINE_SPACING
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    paragraph = document.add_paragraph()
    paragraph_format = paragraph.paragraph_format
    paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    paragraph_format.line_spacing = document.styles["Normal"].paragraph_format.line_spacing
    ppr = paragraph._p.get_or_add_pPr()  # noqa: SLF001
    ind = ppr.find(qn("w:ind"))
    if ind is None:
        ind = OxmlElement("w:ind")
        ppr.append(ind)
    ind.set(qn("w:firstLineChars"), "200")
    matches = list(_inline_anchor_matches(text))
    cursor = 0
    for match in matches:
        _add_text_with_breaks(paragraph, text[cursor : match.start()])
        footnote = lookup.get(match.group(1))
        if footnote is not None:
            xml_id = xml_ids.setdefault(footnote.id, len(xml_ids) + 1)
            _add_footnote_reference(paragraph, xml_id)
        else:  # consistency validation should prevent this; preserve literally if reached
            _add_text_with_breaks(paragraph, match.group(0))
        cursor = match.end()
    _add_text_with_breaks(paragraph, text[cursor:])


def _add_page_number_footer(document) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    paragraph = document.sections[0].footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for kind in ("begin", "instr", "end"):
        run = OxmlElement("w:r")
        if kind == "instr":
            field = OxmlElement("w:instrText")
            field.set(qn("xml:space"), "preserve")
            field.text = "PAGE"
        else:
            field = OxmlElement("w:fldChar")
            field.set(qn("w:fldCharType"), kind)
        run.append(field)
        paragraph._p.append(run)  # noqa: SLF001


def _base_docx_bytes(project: WritingProject) -> tuple[bytes, dict[str, int], dict[int, str]]:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.shared import Mm, Pt, RGBColor

    document = Document()
    layout = project.layout
    section = document.sections[0]
    section.page_width = Mm(layout.page_width_mm)
    section.page_height = Mm(layout.page_height_mm)
    section.top_margin = Mm(layout.margins.top_mm)
    section.bottom_margin = Mm(layout.margins.bottom_mm)
    section.left_margin = Mm(layout.margins.left_mm)
    section.right_margin = Mm(layout.margins.right_mm)

    normal = document.styles["Normal"]
    normal.font.name = layout.western_font_family
    normal.font.size = Pt(layout.font_size_pt)
    normal.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    normal.paragraph_format.line_spacing = Pt(layout.fixed_line_spacing_pt)
    _set_rfonts(
        normal,
        western=layout.western_font_family,
        east_asia=layout.chinese_font_family,
    )
    for style_name in ("Title", "Heading 1"):
        style = document.styles[style_name]
        style.font.name = layout.western_font_family
        style.font.color.rgb = RGBColor(0, 0, 0)
        _set_rfonts(
            style,
            western=layout.western_font_family,
            east_asia=layout.chinese_font_family,
        )

    title = document.add_heading(_title_text(project), level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    lookup = _footnote_lookup(project)
    xml_ids: dict[str, int] = {}
    note_text_by_xml_id: dict[int, str] = {}
    for budget_section, draft in _ordered_rows(project):
        document.add_heading(draft.title or budget_section.title, level=1)
        for paragraph_text in split_draft_paragraphs(draft.markdown):
            _append_body_paragraph(document, paragraph_text, lookup, xml_ids)
    for footnote_id, xml_id in xml_ids.items():
        footnote = lookup[footnote_id]
        note_text_by_xml_id[xml_id] = footnote.text
    _add_page_number_footer(document)
    output = io.BytesIO()
    document.save(output)
    return output.getvalue(), xml_ids, note_text_by_xml_id


def _xml(parent, tag: str, **attrs):
    node = etree.SubElement(parent, _w(tag))
    for key, value in attrs.items():
        node.set(_w(key), str(value))
    return node


def _footnotes_xml(note_text_by_xml_id: dict[int, str], body_fonts: tuple[str, str]) -> bytes:
    root = etree.Element(_w("footnotes"), nsmap={"w": W_NS})
    for note_type, note_id, marker in (
        ("separator", -1, "separator"),
        ("continuationSeparator", 0, "continuationSeparator"),
    ):
        note = _xml(root, "footnote", type=note_type, id=note_id)
        para = _xml(note, "p")
        run = _xml(para, "r")
        _xml(run, marker)
    western, east_asia = body_fonts
    for note_id in sorted(note_text_by_xml_id):
        note = _xml(root, "footnote", id=note_id)
        para = _xml(note, "p")
        ppr = _xml(para, "pPr")
        pstyle = _xml(ppr, "pStyle")
        pstyle.set(_w("val"), "FootnoteText")
        run = _xml(para, "r")
        rpr = _xml(run, "rPr")
        style = _xml(rpr, "rStyle")
        style.set(_w("val"), "FootnoteReference")
        _xml(run, "footnoteRef")
        text_run = _xml(para, "r")
        text_rpr = _xml(text_run, "rPr")
        fonts = _xml(text_rpr, "rFonts")
        fonts.set(_w("ascii"), western)
        fonts.set(_w("hAnsi"), western)
        fonts.set(_w("eastAsia"), east_asia)
        text_node = _xml(text_run, "t")
        text_node.text = " " + note_text_by_xml_id[note_id]
        text_node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _append_style(root, *, style_id: str, style_type: str, name: str, small_text: bool) -> None:
    if any(style.get(_w("styleId")) == style_id for style in root.findall(_w("style"))):
        return
    style = etree.SubElement(root, _w("style"))
    style.set(_w("type"), style_type)
    style.set(_w("styleId"), style_id)
    name_node = etree.SubElement(style, _w("name"))
    name_node.set(_w("val"), name)
    if small_text:
        ppr = etree.SubElement(style, _w("pPr"))
        spacing = etree.SubElement(ppr, _w("spacing"))
        spacing.set(_w("line"), "240")
        spacing.set(_w("lineRule"), "auto")
    rpr = etree.SubElement(style, _w("rPr"))
    if small_text:
        for tag in ("sz", "szCs"):
            size = etree.SubElement(rpr, _w(tag))
            size.set(_w("val"), "18")
    else:
        vert = etree.SubElement(rpr, _w("vertAlign"))
        vert.set(_w("val"), "superscript")


def _footnote_pr() -> object:
    footnote_pr = etree.Element(_w("footnotePr"))
    for tag, value in (
        ("pos", "pageBottom"),
        ("numFmt", "decimal"),
        ("numStart", "1"),
        ("numRestart", "continuous"),
    ):
        child = etree.SubElement(footnote_pr, _w(tag))
        child.set(_w("val"), value)
    return footnote_pr


def _insert_settings_footnote_pr(root) -> None:
    if root.find(_w("footnotePr")) is not None:
        return
    footnote_pr = _footnote_pr()
    index = len(root)
    for position, child in enumerate(root):
        if etree.QName(child).localname in {"endnotePr", "compat", "docVars", "rsids"}:
            index = position
            break
    root.insert(index, footnote_pr)


def _insert_sect_footnote_pr(root) -> None:
    for sect in root.findall(f".//{_w('sectPr')}"):
        if sect.find(_w("footnotePr")) is not None:
            continue
        footnote_pr = _footnote_pr()
        index = 0
        while index < len(sect) and etree.QName(sect[index]).localname in {
            "headerReference",
            "footerReference",
        }:
            index += 1
        sect.insert(index, footnote_pr)


def _remove_custom_properties(parts: dict[str, bytes]) -> None:
    parts.pop("docProps/custom.xml", None)

    types_name = "[Content_Types].xml"
    if types_name in parts:
        root = etree.fromstring(parts[types_name])
        removed = False
        for node in list(root.findall(_ct("Override"))):
            if node.get("PartName") == "/docProps/custom.xml":
                root.remove(node)
                removed = True
        if removed:
            parts[types_name] = etree.tostring(
                root, xml_declaration=True, encoding="UTF-8", standalone=True
            )

    rels_name = "_rels/.rels"
    if rels_name in parts:
        root = etree.fromstring(parts[rels_name])
        removed = False
        for node in list(root.findall(_rel("Relationship"))):
            if (
                node.get("Type") == CUSTOM_PROPERTIES_REL_TYPE
                or node.get("Target") == "docProps/custom.xml"
            ):
                root.remove(node)
                removed = True
        if removed:
            parts[rels_name] = etree.tostring(
                root, xml_declaration=True, encoding="UTF-8", standalone=True
            )


def _scrub_editing_identifiers(parts: dict[str, bytes]) -> None:
    for name in (
        "word/document.xml",
        "word/settings.xml",
        "word/styles.xml",
        "word/stylesWithEffects.xml",
    ):
        if name not in parts:
            continue
        root = etree.fromstring(parts[name])
        changed = False
        removable = []
        for element in root.iter():
            for attribute in list(element.attrib):
                qname = etree.QName(attribute)
                if qname.namespace == W_NS and qname.localname.lower().startswith("rsid"):
                    del element.attrib[attribute]
                    changed = True
            element_qname = etree.QName(element)
            if (
                element_qname.namespace == W_NS and element_qname.localname in {"rsid", "rsids"}
            ) or (element_qname.namespace == W14_NS and element_qname.localname == "docId"):
                removable.append(element)
        for element in removable:
            parent = element.getparent()
            if parent is not None:
                parent.remove(element)
                changed = True
        if changed:
            parts[name] = etree.tostring(
                root, xml_declaration=True, encoding="UTF-8", standalone=True
            )


def _scrub_package_metadata(parts: dict[str, bytes]) -> None:
    core_name = "docProps/core.xml"
    if core_name in parts:
        root = etree.fromstring(parts[core_name])
        built_at = datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
        for node in root.iter():
            local = etree.QName(node).localname
            if local in {
                "title",
                "subject",
                "creator",
                "keywords",
                "description",
                "lastModifiedBy",
                "category",
            }:
                node.text = ""
            elif local == "revision":
                node.text = "1"
            elif local in {"created", "modified"}:
                node.text = built_at
        parts[core_name] = etree.tostring(
            root, xml_declaration=True, encoding="UTF-8", standalone=True
        )
    app_name = "docProps/app.xml"
    if app_name in parts:
        root = etree.fromstring(parts[app_name])
        removable = [
            node
            for node in root.iter()
            if etree.QName(node).localname
            in {
                "Template",
                "Application",
                "Company",
                "Manager",
                "AppVersion",
            }
        ]
        for node in removable:
            parent = node.getparent()
            if parent is not None:
                parent.remove(node)
        parts[app_name] = etree.tostring(
            root, xml_declaration=True, encoding="UTF-8", standalone=True
        )
    _remove_custom_properties(parts)
    _scrub_editing_identifiers(parts)


def postprocess_docx(
    data: bytes,
    *,
    note_text_by_xml_id: dict[int, str],
    western_font: str,
    east_asia_font: str,
) -> bytes:
    """Add the footnote part, relationships, styles, placement properties, and clean metadata."""

    with zipfile.ZipFile(io.BytesIO(data)) as source:
        parts = {info.filename: source.read(info.filename) for info in source.infolist()}
    if "word/document.xml" not in parts:
        raise WritingLayoutError(
            "docx_invalid", "The generated DOCX has no main document part.", field="docx"
        )

    content_types = etree.fromstring(parts["[Content_Types].xml"])
    if not any(
        node.get("PartName") == "/word/footnotes.xml"
        for node in content_types.findall(_ct("Override"))
    ):
        override = etree.SubElement(content_types, _ct("Override"))
        override.set("PartName", "/word/footnotes.xml")
        override.set("ContentType", FOOTNOTES_CONTENT_TYPE)
    parts["[Content_Types].xml"] = etree.tostring(
        content_types, xml_declaration=True, encoding="UTF-8", standalone=True
    )

    rels_name = "word/_rels/document.xml.rels"
    rels = etree.fromstring(parts[rels_name])
    if not any(
        node.get("Type") == FOOTNOTES_REL_TYPE for node in rels.findall(_rel("Relationship"))
    ):
        used = {node.get("Id", "") for node in rels.findall(_rel("Relationship"))}
        number = 1
        while f"rId{number}" in used:
            number += 1
        relationship = etree.SubElement(rels, _rel("Relationship"))
        relationship.set("Id", f"rId{number}")
        relationship.set("Type", FOOTNOTES_REL_TYPE)
        relationship.set("Target", "footnotes.xml")
    parts[rels_name] = etree.tostring(rels, xml_declaration=True, encoding="UTF-8", standalone=True)

    styles = etree.fromstring(parts["word/styles.xml"])
    _append_style(
        styles,
        style_id="FootnoteText",
        style_type="paragraph",
        name="footnote text",
        small_text=True,
    )
    _append_style(
        styles,
        style_id="FootnoteReference",
        style_type="character",
        name="footnote reference",
        small_text=False,
    )
    parts["word/styles.xml"] = etree.tostring(
        styles, xml_declaration=True, encoding="UTF-8", standalone=True
    )

    settings = etree.fromstring(parts["word/settings.xml"])
    _insert_settings_footnote_pr(settings)
    parts["word/settings.xml"] = etree.tostring(
        settings, xml_declaration=True, encoding="UTF-8", standalone=True
    )
    document = etree.fromstring(parts["word/document.xml"])
    _insert_sect_footnote_pr(document)
    parts["word/document.xml"] = etree.tostring(
        document, xml_declaration=True, encoding="UTF-8", standalone=True
    )
    parts["word/footnotes.xml"] = _footnotes_xml(
        note_text_by_xml_id, (western_font, east_asia_font)
    )
    _scrub_package_metadata(parts)

    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(parts):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, parts[name])
    result = output.getvalue()
    validate_docx_package(result, expected_note_ids=set(note_text_by_xml_id))
    return result


def validate_docx_package(data: bytes, *, expected_note_ids: set[int] | None = None) -> None:
    """Fail before persistence if the generated package is corrupt or internally inconsistent."""

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if archive.testzip() is not None:
                raise ValueError("corrupt zip member")
            names = set(archive.namelist())
            required = {
                "word/document.xml",
                "word/footnotes.xml",
                "word/_rels/document.xml.rels",
                "[Content_Types].xml",
            }
            missing = required - names
            if missing:
                raise ValueError(f"missing parts: {sorted(missing)}")
            document = etree.fromstring(archive.read("word/document.xml"))
            footnotes = etree.fromstring(archive.read("word/footnotes.xml"))
            rels = etree.fromstring(archive.read("word/_rels/document.xml.rels"))
            content_types = etree.fromstring(archive.read("[Content_Types].xml"))
    except (zipfile.BadZipFile, etree.XMLSyntaxError, ValueError) as exc:
        raise WritingLayoutError(
            "docx_validation_failed", "The generated DOCX package failed validation.", field="docx"
        ) from exc
    references = {
        int(node.get(_w("id")))
        for node in document.findall(f".//{_w('footnoteReference')}")
        if (node.get(_w("id")) or "").lstrip("-").isdigit()
    }
    normal_notes = {
        int(node.get(_w("id")))
        for node in footnotes.findall(_w("footnote"))
        if node.get(_w("type")) in {None, "normal"}
    }
    if expected_note_ids is not None and references != expected_note_ids:
        raise WritingLayoutError(
            "docx_footnote_reference_mismatch",
            "DOCX footnote references do not match the generated note ids.",
            field="footnotes",
        )
    if references != normal_notes:
        raise WritingLayoutError(
            "docx_footnote_definition_mismatch",
            "DOCX footnote references do not have exactly matching definitions.",
            field="footnotes",
        )
    if not any(
        node.get("Type") == FOOTNOTES_REL_TYPE for node in rels.findall(_rel("Relationship"))
    ):
        raise WritingLayoutError(
            "docx_missing_footnotes_relationship",
            "The DOCX lacks its footnotes relationship.",
            field="docx",
        )
    if not any(
        node.get("PartName") == "/word/footnotes.xml"
        and node.get("ContentType") == FOOTNOTES_CONTENT_TYPE
        for node in content_types.findall(_ct("Override"))
    ):
        raise WritingLayoutError(
            "docx_missing_footnotes_content_type",
            "The DOCX lacks its footnotes content type.",
            field="docx",
        )
    try:
        from docx import Document

        Document(io.BytesIO(data))
    except Exception as exc:
        raise WritingLayoutError(
            "docx_reopen_failed", "python-docx cannot reopen the generated DOCX.", field="docx"
        ) from exc


def build_docx_bytes(project: WritingProject) -> tuple[bytes, str]:
    """Build and validate the native DOCX bytes for the current project without persisting them."""

    _require_exportable(project)
    base, _xml_ids, note_text = _base_docx_bytes(project)
    result = postprocess_docx(
        base,
        note_text_by_xml_id=note_text,
        western_font=project.layout.western_font_family,
        east_asia_font=project.layout.chinese_font_family,
    )
    if len(result) > MAX_DOCX_EXPORT_BYTES:
        raise WritingLayoutError(
            "docx_too_large", "The generated DOCX exceeds the export size bound.", field="docx"
        )
    return result, content_fingerprint(project)


def _atomic_replace_bytes(target: Path, data: bytes, *, max_bytes: int, field: str) -> None:
    if not data or len(data) > max_bytes:
        raise WritingLayoutError(
            "artifact_size_invalid", f"The {field} artifact exceeds its size bound.", field=field
        )
    parent = target.parent
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=parent, prefix=".pending-", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        if target.is_symlink():
            raise WritingLayoutError(
                "insecure_path", f"The fixed {field} path cannot be a symbolic link.", field=field
            )
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _recovery_artifact_path(target: Path, digest: str) -> Path:
    return target.with_name(f".{target.name}.{digest}.recovery")


def _read_file_bytes(path: Path, *, max_bytes: int, field: str) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except FileNotFoundError as exc:
        raise WritingLayoutError(
            "artifact_missing", f"The fixed {field} artifact is missing.", field=field
        ) from exc
    except OSError as exc:
        raise WritingLayoutError(
            "insecure_path", f"The fixed {field} path is not safe to read.", field=field
        ) from exc
    with os.fdopen(descriptor, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > max_bytes:
            raise WritingLayoutError(
                "artifact_invalid", f"The fixed {field} artifact is invalid.", field=field
            )
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise WritingLayoutError(
            "artifact_invalid", f"The fixed {field} artifact is invalid.", field=field
        )
    return data


def _read_file_bytes_or_none(path: Path, *, max_bytes: int, field: str) -> bytes | None:
    try:
        return _read_file_bytes(path, max_bytes=max_bytes, field=field)
    except WritingLayoutError:
        return None


def _write_recovery_copy(target: Path, data: bytes, *, max_bytes: int, field: str) -> str:
    digest = _sha256_bytes(data)
    recovery = _recovery_artifact_path(target, digest)
    existing = _read_file_bytes_or_none(recovery, max_bytes=max_bytes, field=field)
    if existing is not None and _sha256_bytes(existing) == digest:
        return digest
    _atomic_replace_bytes(recovery, data, max_bytes=max_bytes, field=field)
    return digest


def _prune_recovery_copies(target: Path, keep_digests: set[str]) -> None:
    prefix = f".{target.name}."
    suffix = ".recovery"
    try:
        children = list(target.parent.iterdir())
    except (FileNotFoundError, NotADirectoryError):
        return
    for child in children:
        if not (child.name.startswith(prefix) and child.name.endswith(suffix)):
            continue
        digest = child.name[len(prefix) : -len(suffix)]
        if not re.fullmatch(r"[0-9a-f]{64}", digest) or digest in keep_digests:
            continue
        try:
            mode = child.lstat().st_mode
        except FileNotFoundError:
            continue
        if stat.S_ISREG(mode) or stat.S_ISLNK(mode):
            try:
                child.unlink()
            except FileNotFoundError:
                continue


def _stage_backup_before_overwrite(
    target: Path, *, max_bytes: int, field: str, preserve_sha256: str | None
) -> set[str]:
    keep_digests = set()
    if preserve_sha256 is not None:
        keep_digests.add(preserve_sha256)
    current_data = _read_file_bytes_or_none(target, max_bytes=max_bytes, field=field)
    if current_data is not None:
        keep_digests.add(
            _write_recovery_copy(target, current_data, max_bytes=max_bytes, field=field)
        )
    return keep_digests


def _write_artifact(
    path: Path,
    data: bytes,
    *,
    max_bytes: int,
    field: str,
    preserve_sha256: str | None = None,
) -> str:
    keep_digests = _stage_backup_before_overwrite(
        path, max_bytes=max_bytes, field=field, preserve_sha256=preserve_sha256
    )
    _atomic_replace_bytes(path, data, max_bytes=max_bytes, field=field)
    _prune_recovery_copies(path, keep_digests)
    return _sha256_bytes(data)


def _read_verified_file_once(
    path: Path, expected_sha256: str, *, max_bytes: int, field: str
) -> bytes:
    data = _read_file_bytes(path, max_bytes=max_bytes, field=field)
    if _sha256_bytes(data) != expected_sha256:
        raise WritingLayoutError(
            "artifact_hash_mismatch",
            f"The fixed {field} artifact does not match its metadata.",
            field=field,
        )
    return data


def _restore_backup_artifact(
    target: Path, expected_sha256: str, *, max_bytes: int, field: str
) -> bool:
    backup_data = _read_file_bytes_or_none(
        _recovery_artifact_path(target, expected_sha256), max_bytes=max_bytes, field=field
    )
    if backup_data is None or _sha256_bytes(backup_data) != expected_sha256:
        return False
    current_data = _read_file_bytes_or_none(target, max_bytes=max_bytes, field=field)
    if current_data is not None and _sha256_bytes(current_data) != expected_sha256:
        _write_recovery_copy(target, current_data, max_bytes=max_bytes, field=field)
    _atomic_replace_bytes(target, backup_data, max_bytes=max_bytes, field=field)
    return True


def _read_verified_file(path: Path, expected_sha256: str, *, max_bytes: int, field: str) -> bytes:
    try:
        return _read_verified_file_once(path, expected_sha256, max_bytes=max_bytes, field=field)
    except WritingLayoutError as exc:
        if exc.code not in {"artifact_missing", "artifact_hash_mismatch"}:
            raise
        original_error = exc
    if _restore_backup_artifact(path, expected_sha256, max_bytes=max_bytes, field=field):
        return _read_verified_file_once(path, expected_sha256, max_bytes=max_bytes, field=field)
    raise original_error


def build_docx(project: WritingProject, *, measure_after_build: bool = False):
    """Build the fixed latest DOCX artifact and return updated project plus export metadata.

    Returns ``(updated_project, export_record, measurement_report_or_none)``; the caller
    persists the project in its mutation boundary.
    """

    data, fingerprint = build_docx_bytes(project)
    measurement_report = None
    measurement_pdf = None
    if measure_after_build:
        measurement_report, measurement_pdf = _measure_docx_bytes(project, data)

    ensure_project_exports_dir(project.workspace_id, project.task_id)
    previous_docx_sha256 = (
        project.docx_export.docx_sha256 if project.docx_export is not None else None
    )
    digest = _write_artifact(
        docx_export_path(project.workspace_id, project.task_id),
        data,
        max_bytes=MAX_DOCX_EXPORT_BYTES,
        field="docx",
        preserve_sha256=previous_docx_sha256,
    )
    export = DocxExportRecord(
        docx_sha256=digest,
        content_fingerprint=fingerprint,
        built_at=utc_now_iso(),
        polish_applied=_polish_applied(project),
    )
    updated = project.model_copy(deep=True)
    updated.docx_export = export
    if measurement_report is not None:
        updated, measurement_report = _store_measurement(
            updated, measurement_report, measurement_pdf
        )
    elif updated.layout_measurement is not None and (
        updated.layout_measurement.content_fingerprint != fingerprint
        or not _measured_pdf_matches(updated, must_exist=False)
    ):
        previous = updated.layout_measurement
        updated.layout_measurement = previous.model_copy(
            update={
                "stale": True,
                "stale_reason": "The DOCX export changed; rerun layout measurement.",
            }
        )
    updated.updated_at = utc_now_iso()
    return updated, export, measurement_report


_MACOS_SYSTEM_FONT_DIRS = (
    "/System/Library/Fonts",
    "/System/Library/Fonts/Supplemental",
    "/Library/Fonts",
)
_MACOS_CJK_FONT_ALIASES = (
    (("宋体", "SimSun"), ("Songti SC", "STSong", "PingFang SC")),
    (("黑体", "SimHei"), ("Heiti SC", "PingFang SC")),
    (("楷体", "KaiTi", "楷体_GB2312"), ("Kaiti SC", "STKaiti", "Songti SC")),
    (("仿宋", "FangSong", "仿宋_GB2312"), ("STFangsong", "Songti SC")),
    (("微软雅黑", "Microsoft YaHei"), ("PingFang SC", "Hiragino Sans GB")),
)


def _libreoffice_bundled_font_dir(soffice: str) -> Path | None:
    path = Path(soffice).resolve()
    candidates = []
    if path.parent.name == "MacOS":
        candidates.append(path.parent.parent / "Resources" / "fonts" / "truetype")
    candidates.append(path.parent.parent / "share" / "fonts" / "truetype")
    return next((candidate for candidate in candidates if candidate.is_dir()), None)


def _write_macos_fontconfig(work: Path, soffice: str) -> Path:
    font_dirs = [Path(value) for value in _MACOS_SYSTEM_FONT_DIRS if Path(value).is_dir()]
    bundled = _libreoffice_bundled_font_dir(soffice)
    if bundled is not None:
        font_dirs.append(bundled)
    cache_dir = work / "fc-cache"
    cache_dir.mkdir()
    lines = [
        '<?xml version="1.0"?>',
        "<fontconfig>",
        *[f"  <dir>{xml_escape(str(directory))}</dir>" for directory in font_dirs],
        f"  <cachedir>{xml_escape(str(cache_dir))}</cachedir>",
    ]
    for source_families, target_families in _MACOS_CJK_FONT_ALIASES:
        prefer = "".join(f"<family>{xml_escape(family)}</family>" for family in target_families)
        for source_family in source_families:
            lines.extend(
                [
                    '  <alias binding="strong">',
                    f"    <family>{xml_escape(source_family)}</family>",
                    f"    <prefer>{prefer}</prefer>",
                    "  </alias>",
                ]
            )
    lines.append("</fontconfig>")
    config = work / "fonts.conf"
    config.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return config


def _conversion_environment(work: Path, soffice: str) -> dict[str, str]:
    env = os.environ.copy()
    if sys.platform == "darwin" and "FONTCONFIG_FILE" not in env:
        env["FONTCONFIG_FILE"] = str(_write_macos_fontconfig(work, soffice))
        xdg_cache = work / "xdg-cache"
        xdg_cache.mkdir()
        env["XDG_CACHE_HOME"] = str(xdg_cache)
    return env


def discover_soffice() -> str | None:
    """Discover LibreOffice in the exact product order."""

    configured = os.environ.get("LEARNER_STUDIO_SOFFICE_PATH", "").strip()
    candidates = [configured] if configured else []
    for executable in ("soffice", "libreoffice"):
        resolved = shutil.which(executable)
        if resolved:
            candidates.append(resolved)
    candidates.extend(
        [
            "/Applications/LibreOffice.app/Contents/MacOS/soffice",
            r"C:\Program Files\LibreOffice\program\soffice.exe",
            r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        ]
    )
    for candidate in candidates:
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def _convert_sync(docx_bytes: bytes, soffice: str) -> bytes:
    with tempfile.TemporaryDirectory(prefix="learner-writing-layout-") as workdir:
        work = Path(workdir)
        source = work / "input.docx"
        output_dir = work / "output"
        profile = work / "profile"
        output_dir.mkdir()
        profile.mkdir()
        source.write_bytes(docx_bytes)
        try:
            process = subprocess.Popen(
                [
                    soffice,
                    f"-env:UserInstallation={profile.as_uri()}",
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    str(output_dir),
                    str(source),
                ],
                cwd=work,
                env=_conversion_environment(work, soffice),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=os.name == "posix",
            )
        except OSError as exc:
            raise WritingLayoutError(
                "libreoffice_start_failed", "Could not start LibreOffice.", field="measurement"
            ) from exc
        try:
            process.communicate(timeout=CONVERSION_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired as exc:
            try:
                if os.name == "posix" and hasattr(os, "killpg"):
                    os.killpg(process.pid, signal.SIGKILL)
                else:
                    process.kill()
            except OSError:
                try:
                    process.kill()
                except OSError:
                    pass
            process.communicate()
            raise WritingLayoutError(
                "libreoffice_timeout", "LibreOffice conversion timed out.", field="measurement"
            ) from exc
        rendered = output_dir / "input.pdf"
        if process.returncode != 0 or not rendered.is_file():
            raise WritingLayoutError(
                "libreoffice_conversion_failed",
                "LibreOffice could not convert the DOCX to PDF.",
                field="measurement",
            )
        pdf = rendered.read_bytes()
        validate_pdf_bytes(pdf)
        validate_pdf_glyphs_readable(pdf)
        return pdf


async def convert_docx_to_pdf(docx_bytes: bytes, soffice: str) -> bytes:
    async with _conversion_slots:
        return await asyncio.to_thread(_convert_sync, docx_bytes, soffice)


def convert_docx_to_pdf_sync(docx_bytes: bytes, soffice: str) -> bytes:
    """Synchronous conversion seam for the service and offline tests."""

    # The service is currently synchronous like the other writing-workbench phases.
    # Serialize conversion in-process even when callers invoke it from several threads.
    with _conversion_thread_slots:
        return _convert_sync(docx_bytes, soffice)


def _cjk_glyph_stats(document) -> tuple[int, int]:
    total = 0
    missing = 0
    for page in document:
        for span in page.get_texttrace():
            for codepoint, glyph_id, *_ in span["chars"]:
                if 0x3400 <= codepoint <= 0x9FFF:
                    total += 1
                    if glyph_id == 0:
                        missing += 1
    return total, missing


def _raise_for_unreadable_cjk_glyphs(document) -> None:
    total, missing = _cjk_glyph_stats(document)
    if missing:
        raise WritingLayoutError(
            "pdf_glyphs_unreadable",
            "The rendered PDF is unreadable: "
            f"{missing} of {total} CJK glyph slots are missing. "
            "The intact DOCX remains available; check the local Chinese fonts "
            "or open the DOCX in Word, export a PDF, and upload it for review.",
            field="pdf",
        )


def validate_pdf_glyphs_readable(pdf: bytes) -> None:
    """Reject a PDF whose extractable CJK text is backed by missing glyphs."""

    import fitz

    try:
        document = fitz.open(stream=pdf, filetype="pdf")
    except Exception as exc:
        raise WritingLayoutError(
            "invalid_pdf", "PyMuPDF could not open the PDF.", field="pdf"
        ) from exc
    try:
        _raise_for_unreadable_cjk_glyphs(document)
    finally:
        document.close()


def validate_pdf_bytes(data: bytes) -> None:
    if not data.startswith(b"%PDF-"):
        raise WritingLayoutError(
            "invalid_pdf", "The uploaded Word PDF does not have a PDF header.", field="pdf"
        )
    if len(data) > MAX_MEASURED_PDF_BYTES:
        raise WritingLayoutError(
            "pdf_too_large", "The Word PDF exceeds the measurement size bound.", field="pdf"
        )


def _font_names(document) -> tuple[list[str], list[str]]:
    embedded: list[str] = []
    missing: list[str] = []
    seen = set()
    for page in document:
        for row in page.get_fonts(full=True):
            xref, extension, _kind, basefont = row[:4]
            if xref in seen:
                continue
            seen.add(xref)
            name = str(basefont or "").strip()
            if not name:
                continue
            embedded_bytes = b""
            try:
                extracted = document.extract_font(xref)
                if isinstance(extracted, tuple) and len(extracted) >= 4:
                    embedded_bytes = extracted[3] or b""
            except Exception:
                embedded_bytes = b""
            if extension not in {"", "n/a", None} or embedded_bytes:
                if name not in embedded:
                    embedded.append(name)
            elif name not in missing:
                missing.append(name)
    return embedded, missing


def _normal_font(value: str) -> str:
    return re.sub(r"[^a-z0-9\u3400-\u9fff]+", "", value.casefold())


def _font_alias_matches(font_name: str, aliases: set[str]) -> bool:
    candidate = _normal_font(font_name.split("+")[-1])
    return bool(candidate) and any(
        alias and (alias in candidate or candidate in alias) for alias in aliases
    )


def _east_asian_aliases(family: str) -> set[str]:
    aliases = {_normal_font(family)}
    if _normal_font(family) in {"simsun", "宋体"}:
        aliases.update({"simsun", "宋体"})
    return aliases


def _bounded_font_warning(reasons: list[str]) -> str:
    detail = "; ".join(dict.fromkeys(reasons))
    if not detail:
        detail = "the audit could not establish per-script embedded target-font evidence"
    message = f"Font substitution may have occurred; {detail}."
    if len(message) > 1000:
        message = message[:997].rstrip() + "..."
    return message


def _target_fonts_matched(
    project: WritingProject,
    embedded: list[str],
    missing: list[str],
    *,
    body_usage: list[tuple[str, str]],
    attribution_unknown: bool,
) -> tuple[bool, str | None]:
    western_aliases = {_normal_font(project.layout.western_font_family)}
    east_asian_aliases = _east_asian_aliases(project.layout.chinese_font_family)
    scripts = {script for script, _font in body_usage}
    requirements = []
    if "latin" in scripts:
        requirements.append(
            ("latin", "western", project.layout.western_font_family, western_aliases)
        )
    if "cjk" in scripts:
        requirements.append(
            ("cjk", "East Asian", project.layout.chinese_font_family, east_asian_aliases)
        )

    reasons: list[str] = []
    if not requirements:
        reasons.append("no script-attributable Latin or East Asian body text was found")
    if attribution_unknown:
        reasons.append("some mixed-script body spans cannot be attributed to one font")

    all_positive = bool(requirements)
    for script, label, family, aliases in requirements:
        fonts = [font for used_script, font in body_usage if used_script == script]
        target_seen = any(_font_alias_matches(font, aliases) for font in fonts)
        target_embedded = any(_font_alias_matches(name, aliases) for name in embedded)
        positive = target_seen and target_embedded
        substitutes = sorted({font for font in fonts if not _font_alias_matches(font, aliases)})
        if substitutes:
            reasons.append(
                f"{label} body text uses non-target font(s): {', '.join(substitutes[:5])}"
            )
        if not positive:
            all_positive = False
            if target_seen and not target_embedded:
                reasons.append(f"the {label} target font '{family}' is referenced but not embedded")
            elif not target_seen:
                reasons.append(
                    f"no positive body-text evidence for the {label} target font '{family}'"
                )
            elif not target_embedded:
                reasons.append(f"the {label} target font '{family}' has no embedded evidence")

    if missing:
        reasons.append(f"non-embedded font(s) are referenced: {', '.join(missing[:5])}")
    if all_positive and not reasons:
        return True, None
    return False, _bounded_font_warning(reasons)


def _page_lines(page) -> list[dict]:
    rows = []
    for block in page.get_text("dict").get("blocks", []):
        if block.get("type") != 0:
            continue
        block_lines = block.get("lines", [])
        for line_index, line in enumerate(block_lines):
            text = "".join(str(span.get("text") or "") for span in line.get("spans", [])).strip()
            if not text:
                continue
            spans = [
                {
                    "text": str(span.get("text") or ""),
                    "font": str(span.get("font") or ""),
                }
                for span in line.get("spans", [])
                if str(span.get("text") or "").strip()
            ]
            sizes = [
                float(span.get("size") or 0)
                for span in line.get("spans", [])
                if str(span.get("text") or "").strip()
            ]
            rows.append(
                {
                    "text": text,
                    "bbox": tuple(float(v) for v in line.get("bbox", (0, 0, 0, 0))),
                    "size": max(sizes or [0.0]),
                    "terminal_in_multi_line_block": len(block_lines) > 1
                    and line_index == len(block_lines) - 1,
                    "spans": spans,
                }
            )
    return rows


def _row_in_body_geometry(project: WritingProject, page, row: dict) -> bool:
    body_size = float(project.layout.font_size_pt)
    left = project.layout.margins.left_mm * 72 / 25.4
    right = page.rect.width - project.layout.margins.right_mm * 72 / 25.4
    top = project.layout.margins.top_mm * 72 / 25.4
    bottom = page.rect.height - project.layout.margins.bottom_mm * 72 / 25.4
    x0, y0, x1, y1 = row["bbox"]
    return bool(
        body_size * 0.90 <= row["size"] <= body_size * 1.30
        and x0 >= left - 2
        and x1 <= right + 2
        and y0 >= top - 1
        and y1 <= bottom + 1
    )


def _body_font_usage(project: WritingProject, document) -> tuple[list[tuple[str, str]], bool]:
    usage: list[tuple[str, str]] = []
    attribution_unknown = False
    for page in document:
        for row in _page_lines(page):
            if not _row_in_body_geometry(project, page, row):
                continue
            for span in row["spans"]:
                text = span["text"]
                has_latin = bool(_LATIN_RE.search(text))
                has_cjk = bool(_CJK_RE.search(text))
                if has_latin and has_cjk:
                    attribution_unknown = True
                    continue
                if not (has_latin or has_cjk):
                    continue
                usage.append(("latin" if has_latin else "cjk", span["font"]))
    return usage, attribution_unknown


def _paragraph_tail_map(project: WritingProject) -> list[tuple[str, str, int]]:
    rows = []
    for _section, draft in _ordered_rows(project):
        for index, paragraph in enumerate(split_draft_paragraphs(draft.markdown)):
            plain = _ANCHOR_RE.sub("", paragraph)
            compact = re.sub(r"\s+", "", plain)
            if compact:
                rows.append((compact[-8:], draft.section_id, index))
    return rows


def _short_tail_entries(project: WritingProject, document) -> list[ShortTailLineEntry]:
    tail_map = _paragraph_tail_map(project)
    entries = []
    usable_width = (
        (
            project.layout.page_width_mm
            - project.layout.margins.left_mm
            - project.layout.margins.right_mm
        )
        * 72
        / 25.4
    )
    for page_index, page in enumerate(document, 1):
        for row in _page_lines(page):
            compact = re.sub(r"\s+", "", row["text"])
            if not compact:
                continue
            x0, _y0, x1, _y1 = row["bbox"]
            if not _row_in_body_geometry(project, page, row):
                continue
            if compact.isdigit() and len(compact) <= 4:
                continue
            width_ratio = max(0.0, min(1.0, (x1 - x0) / max(1.0, usable_width)))
            cjk_count = len(_CJK_RE.findall(compact))
            if not (1 <= cjk_count <= 6 or width_ratio < 0.20):
                continue
            section_id = None
            paragraph_index = None
            for suffix, candidate_section, candidate_index in tail_map:
                if compact == suffix or (len(compact) <= len(suffix) and suffix.endswith(compact)):
                    section_id = candidate_section
                    paragraph_index = candidate_index
                    break
            if section_id is None and not row["terminal_in_multi_line_block"]:
                continue
            if paragraph_index is not None and paragraph_index > 100000:
                paragraph_index = None
            line_text = row["text"][:1000]
            if "\x00" in line_text:
                continue
            entries.append(
                ShortTailLineEntry(
                    page_number=page_index,
                    line_text=line_text,
                    char_count=len(line_text),
                    width_ratio=round(width_ratio, 4),
                    section_id=section_id,
                    paragraph_index=paragraph_index,
                )
            )
            if len(entries) >= 500:
                return entries
    return entries


def _tail_margin(project: WritingProject, document) -> tuple[float, TailPageMarginStatus]:
    page = document[-1]
    top = project.layout.margins.top_mm * 72 / 25.4
    bottom = page.rect.height - project.layout.margins.bottom_mm * 72 / 25.4
    body_lines = [row for row in _page_lines(page) if _row_in_body_geometry(project, page, row)]
    if not body_lines or bottom <= top:
        ratio = 1.0
    else:
        last_y = max(row["bbox"][3] for row in body_lines)
        ratio = max(0.0, min(1.0, (bottom - last_y) / (bottom - top)))
    minimum = project.layout.tail_page_safety_margin_ratio_min
    maximum = project.layout.tail_page_safety_margin_ratio_max
    if ratio < minimum:
        status = TailPageMarginStatus.TOO_TIGHT_OVERFLOW_RISK
    elif ratio > maximum:
        status = TailPageMarginStatus.TOO_SPARSE
    else:
        status = TailPageMarginStatus.WITHIN_TARGET
    return round(ratio, 4), status


def _measure_pdf(
    project: WritingProject, pdf: bytes, *, mode: LayoutMeasurementMode
) -> LayoutMeasurementReport:
    import fitz

    validate_pdf_bytes(pdf)
    try:
        document = fitz.open(stream=pdf, filetype="pdf")
    except Exception as exc:
        raise WritingLayoutError(
            "invalid_pdf", "PyMuPDF could not open the measurement PDF.", field="pdf"
        ) from exc
    try:
        if not 1 <= document.page_count <= 10000:
            raise WritingLayoutError(
                "invalid_pdf",
                "The measurement PDF page count is outside the accepted bounds.",
                field="pdf",
            )
        _raise_for_unreadable_cjk_glyphs(document)
        embedded, missing = _font_names(document)
        body_usage, attribution_unknown = _body_font_usage(project, document)
        matched, warning = _target_fonts_matched(
            project,
            embedded,
            missing,
            body_usage=body_usage,
            attribution_unknown=attribution_unknown,
        )
        ratio, status = _tail_margin(project, document)
        actual = document.page_count
        return LayoutMeasurementReport(
            mode=mode,
            actual_pages=actual,
            target_pages=project.target_pages,
            page_delta=actual - project.target_pages,
            target_font_matched=matched,
            font_substitution_warning=warning,
            tail_page_margin_ratio=ratio,
            tail_page_margin_status=status,
            measured_pdf_sha256=_sha256_bytes(pdf),
            content_fingerprint=content_fingerprint(project),
            measured_at=utc_now_iso(),
            embedded_fonts=embedded[:100],
            short_tail_lines=_short_tail_entries(project, document),
        )
    finally:
        document.close()


def _estimated_report(project: WritingProject, reason: str) -> LayoutMeasurementReport:
    chars = sum(len(draft.markdown) for _section, draft in _ordered_rows(project))
    average_capacity = max(
        1, (project.layout.chars_per_page_min + project.layout.chars_per_page_max) // 2
    )
    actual = max(1, (chars + average_capacity - 1) // average_capacity)
    remainder = chars % average_capacity
    fill = 1.0 if remainder == 0 else remainder / average_capacity
    ratio = max(0.0, min(1.0, 1.0 - fill))
    minimum = project.layout.tail_page_safety_margin_ratio_min
    maximum = project.layout.tail_page_safety_margin_ratio_max
    status = (
        TailPageMarginStatus.WITHIN_TARGET
        if minimum <= ratio <= maximum
        else TailPageMarginStatus.TOO_TIGHT_OVERFLOW_RISK
        if ratio < minimum
        else TailPageMarginStatus.TOO_SPARSE
    )
    return LayoutMeasurementReport(
        mode=LayoutMeasurementMode.ESTIMATED_ONLY,
        actual_pages=actual,
        target_pages=project.target_pages,
        page_delta=actual - project.target_pages,
        target_font_matched=False,
        font_substitution_warning="Fonts were not measured because no rendered PDF is available.",
        tail_page_margin_ratio=round(ratio, 4),
        tail_page_margin_status=status,
        unavailable_reason=reason,
        content_fingerprint=content_fingerprint(project),
        measured_at=utc_now_iso(),
        embedded_fonts=[],
        short_tail_lines=[],
    )


def _export_docx_bytes(project: WritingProject) -> bytes:
    export = project.docx_export
    if export is None:
        raise WritingLayoutError(
            "docx_export_missing",
            "Build the DOCX before measuring its layout.",
            field="docx_export",
        )
    if export.stale:
        raise WritingLayoutError(
            "docx_export_stale",
            "The fixed DOCX export is marked stale; rebuild it before measuring.",
            field="docx_export",
        )
    if export.content_fingerprint != content_fingerprint(project):
        raise WritingLayoutError(
            "docx_export_stale",
            "The fixed DOCX was built from different content; rebuild it before measuring.",
            field="docx_export",
        )
    return _read_verified_file(
        docx_export_path(project.workspace_id, project.task_id),
        export.docx_sha256,
        max_bytes=MAX_DOCX_EXPORT_BYTES,
        field="docx",
    )


def _store_measurement(project: WritingProject, report: LayoutMeasurementReport, pdf: bytes | None):
    if pdf is not None:
        ensure_project_exports_dir(project.workspace_id, project.task_id)
        previous_pdf_sha256 = (
            project.layout_measurement.measured_pdf_sha256
            if project.layout_measurement is not None
            else None
        )
        digest = _write_artifact(
            measured_pdf_export_path(project.workspace_id, project.task_id),
            pdf,
            max_bytes=MAX_MEASURED_PDF_BYTES,
            field="pdf",
            preserve_sha256=previous_pdf_sha256,
        )
        if digest != report.measured_pdf_sha256:
            raise WritingLayoutError(
                "measurement_pdf_hash_mismatch",
                "The stored measurement PDF digest does not match the report.",
                field="pdf",
            )
    updated = project.model_copy(deep=True)
    updated.layout_measurement = report.to_record()
    updated.updated_at = utc_now_iso()
    return updated, report


def _measure_docx_bytes(
    project: WritingProject, docx_bytes: bytes
) -> tuple[LayoutMeasurementReport, bytes | None]:
    soffice = discover_soffice()
    if soffice is None:
        return (
            _estimated_report(
                project, "LibreOffice is unavailable and no Word-exported PDF has been supplied."
            ),
            None,
        )
    pdf = convert_docx_to_pdf_sync(docx_bytes, soffice)
    return _measure_pdf(project, pdf, mode=LayoutMeasurementMode.LIBREOFFICE_MEASURED), pdf


def measure_layout(project: WritingProject):
    """Measure the latest DOCX through LibreOffice, or return an honest estimated-only report."""

    _require_exportable(project)
    docx_bytes = _export_docx_bytes(project)
    report, pdf = _measure_docx_bytes(project, docx_bytes)
    return _store_measurement(project, report, pdf)


def measure_word_pdf(project: WritingProject, pdf: bytes):
    """Measure a learner-supplied PDF exported from Word for the same document."""

    _require_exportable(project)
    _export_docx_bytes(project)
    validate_pdf_bytes(pdf)
    report = _measure_pdf(project, pdf, mode=LayoutMeasurementMode.WORD_PDF_MEASURED)
    return _store_measurement(project, report, pdf)


def _measured_pdf_matches(project: WritingProject, *, must_exist: bool = True) -> bool:
    record = project.layout_measurement
    if record is None or record.measured_pdf_sha256 is None:
        return False
    try:
        _read_verified_file(
            measured_pdf_export_path(project.workspace_id, project.task_id),
            record.measured_pdf_sha256,
            max_bytes=MAX_MEASURED_PDF_BYTES,
            field="pdf",
        )
        return True
    except WritingLayoutError:
        if must_exist:
            raise
        return False


def read_docx_export(project: WritingProject) -> bytes:
    """Read the fixed DOCX only when it matches persisted metadata."""

    return _export_docx_bytes(project)


def read_measured_pdf(project: WritingProject) -> bytes:
    """Read the fixed measured PDF only when it matches persisted metadata."""

    record = project.layout_measurement
    if (
        record is None
        or record.measured_pdf_sha256 is None
        or record.stale
        or record.content_fingerprint != content_fingerprint(project)
    ):
        raise WritingLayoutError(
            "measured_pdf_unavailable", "No current measured PDF is available.", field="measurement"
        )
    return _read_verified_file(
        measured_pdf_export_path(project.workspace_id, project.task_id),
        record.measured_pdf_sha256,
        max_bytes=MAX_MEASURED_PDF_BYTES,
        field="pdf",
    )


def preview_layout(project: WritingProject, page_number: int) -> bytes:
    """Render one bounded PNG preview page from the latest measured PDF."""

    import fitz

    if (
        not isinstance(page_number, int)
        or isinstance(page_number, bool)
        or not 1 <= page_number <= 10000
    ):
        raise WritingLayoutError(
            "preview_page_out_of_range",
            "Choose a valid one-based preview page.",
            field="page_number",
        )
    pdf = read_measured_pdf(project)
    try:
        document = fitz.open(stream=pdf, filetype="pdf")
    except Exception as exc:
        raise WritingLayoutError(
            "invalid_pdf", "The stored measurement PDF could not be opened.", field="pdf"
        ) from exc
    try:
        if page_number > document.page_count:
            raise WritingLayoutError(
                "preview_page_out_of_range",
                "The measurement PDF does not have that page.",
                field="page_number",
            )
        page = document[page_number - 1]
        scale = min(130 / 72, 1800 / max(page.rect.width, page.rect.height))
        png = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).tobytes("png")
    finally:
        document.close()
    if not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png) > MAX_PREVIEW_BYTES:
        raise WritingLayoutError(
            "preview_invalid", "The rendered PNG preview is invalid or too large.", field="preview"
        )
    return png


__all__ = [
    "MAX_DOCX_EXPORT_BYTES",
    "MAX_MEASURED_PDF_BYTES",
    "WritingLayoutError",
    "build_docx",
    "build_docx_bytes",
    "content_fingerprint",
    "convert_docx_to_pdf_sync",
    "discover_soffice",
    "measure_layout",
    "measure_word_pdf",
    "postprocess_docx",
    "preview_layout",
    "read_docx_export",
    "read_measured_pdf",
    "validate_docx_package",
    "validate_pdf_bytes",
    "validate_pdf_glyphs_readable",
]
