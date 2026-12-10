"""Deterministic phase 0-1 digestion tests with scripted model seams only."""

from __future__ import annotations

import copy
import hashlib
import io
import json
from types import SimpleNamespace
import zipfile

from pydantic import ValidationError
import pytest

pytest.importorskip("docx")
pytest.importorskip("fitz")

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml.ns import qn
from docx.shared import Mm, Pt
import fitz

from deeptutor.services.writing_workbench import (
    DigestSourceType,
    SampleClassification,
    SupplementaryMaterialInput,
    WritingProject,
    WritingSample,
    WritingSourceRef,
)
import deeptutor.services.writing_workbench.phase01_digest as phase01_digest
from deeptutor.services.writing_workbench.phase01_digest import (
    MISSING_CLASS_A_SAMPLE_WARNING,
    DigestProseError,
    build_style_profile_a,
    collect_digest_sources,
    extract_format_spec_b,
    extract_sample_text,
    generate_digest,
)

TS = "2026-01-01T00:00:00+00:00"
CANARY = "BCLASS-CANARY-9f27d51e-never-in-prompt"


def _sample(
    sample_id: str,
    classification: SampleClassification,
    extension: str,
    data: bytes,
) -> WritingSample:
    media_type = {
        ".txt": "text/plain",
        ".md": "text/markdown",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".pdf": "application/pdf",
    }[extension]
    return WritingSample(
        id=sample_id,
        classification=classification,
        original_filename=f"original-{sample_id}{extension}",
        stored_relative_filename=f"{sample_id}{extension}",
        media_type=media_type,
        extension=extension,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        uploaded_at=TS,
    )


def _project(
    *,
    samples: list[WritingSample],
    assignment_prompt: str = "Analyse the approved case and use current primary sources.",
    selected_sources: list[WritingSourceRef] | None = None,
    library_id: str | None = None,
) -> WritingProject:
    return WritingProject(
        task_id="writing-task",
        workspace_id="study-workspace",
        library_id=library_id,
        assignment_prompt=assignment_prompt,
        selected_sources=selected_sources or [],
        samples=samples,
    )


def _reader(mapping: dict[str, bytes]):
    def read(project: WritingProject, sample: WritingSample) -> bytes:
        return mapping[sample.id]

    return read


def _inject_footnote(package: bytes, canary: str) -> bytes:
    source = io.BytesIO(package)
    output = io.BytesIO()
    with zipfile.ZipFile(source) as zin, zipfile.ZipFile(output, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/document.xml":
                xml = data.decode("utf-8")
                xml = xml.replace(
                    "</w:body>",
                    '<w:p><w:r><w:footnoteReference w:id="2"/></w:r></w:p></w:body>',
                )
                data = xml.encode("utf-8")
            zout.writestr(item, data)
        zout.writestr(
            "word/footnotes.xml",
            (
                '<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:footnote w:id="2"><w:p><w:r><w:t>'
                f"Footnote body {canary}"
                "</w:t></w:r></w:p></w:footnote>"
                "</w:footnotes>"
            ).encode("utf-8"),
        )
    return output.getvalue()


def _format_docx(canary: str = CANARY) -> bytes:
    document = Document()
    section = document.sections[0]
    section.top_margin = Mm(20)
    section.bottom_margin = Mm(22)
    section.left_margin = Mm(30)
    section.right_margin = Mm(28)

    normal = document.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(12)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    normal.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    normal.paragraph_format.line_spacing = Pt(20)

    heading = document.styles["Heading 1"]
    heading.font.name = "Arial"
    heading.font.size = Pt(16)
    heading.font.bold = True
    heading.element.rPr.rFonts.set(qn("w:eastAsia"), "黑体")
    heading.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    heading.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    heading.paragraph_format.line_spacing = Pt(24)

    document.add_paragraph("Heading display text must stay out", style="Heading 1")
    document.add_paragraph(f"Body copy embeds {canary} for isolation.", style="Normal")
    buffer = io.BytesIO()
    document.save(buffer)
    return _inject_footnote(buffer.getvalue(), canary)


def _pdf_bytes(canary: str = CANARY) -> bytes:
    with fitz.open() as document:
        page = document.new_page(width=595, height=842)
        page.insert_text((72, 72), "Reference heading", fontsize=18, fontname="helv")
        page.insert_text((72, 104), f"Reference body {canary}", fontsize=12, fontname="helv")
        page.insert_text((72, 124), "Another body line", fontsize=12, fontname="helv")
        return document.tobytes()


def _samples() -> tuple[list[WritingSample], dict[str, bytes]]:
    class_a = (
        "首先，本案聚焦合同解释。因此，作者逐步追问责任边界。\n"
        "然而，证据仍然有限。最后的判断保持克制。"
    ).encode("utf-8")
    class_b = _format_docx()
    samples = [
        _sample("sample-a", SampleClassification.CLASS_A_HANDWRITTEN, ".txt", class_a),
        _sample("sample-b", SampleClassification.CLASS_B_FORMAT_REF, ".docx", class_b),
    ]
    return samples, {"sample-a": class_a, "sample-b": class_b}


def _valid_model_output(source_id: str) -> dict:
    return {
        "logic_outline": [
            {
                "id": "logic-1",
                "parent_id": None,
                "position": 0,
                "title": "Issue-first structure",
                "summary": "Open the issue and close the conflict.",
                "source_ids": [source_id],
            }
        ],
        "knowledge_outline": [
            {
                "id": "knowledge-1",
                "parent_id": None,
                "position": 0,
                "title": "Statutory elements",
                "summary": "Identify the legal elements.",
                "source_ids": [source_id],
            }
        ],
        "prompt_mapping": [
            {
                "prompt_excerpt": "Analyse the approved case.",
                "requirement": "Map facts to current legal elements.",
                "source_ids": [source_id],
                "outline_item_ids": ["logic-1"],
            }
        ],
    }


def test_docx_format_extraction_captures_layout_without_body_text():
    spec = extract_format_spec_b(_format_docx(), filename="reference.docx")

    assert spec.body_chinese_font_family == "宋体"
    assert spec.body_western_font_family == "Times New Roman"
    assert spec.body_font_size_pt == pytest.approx(12)
    assert spec.body_fixed_line_spacing_pt == pytest.approx(20)
    assert spec.margins is not None
    assert spec.margins.top_mm == pytest.approx(20)
    assert spec.margins.bottom_mm == pytest.approx(22)
    assert spec.margins.left_mm == pytest.approx(30)
    assert spec.margins.right_mm == pytest.approx(28)

    heading = next(row for row in spec.heading_styles if row.level == 1)
    assert heading.style_name == "Heading 1"
    assert heading.chinese_font_family == "黑体"
    assert heading.western_font_family == "Arial"
    assert heading.font_size_pt == pytest.approx(16)
    assert heading.fixed_line_spacing_pt == pytest.approx(24)
    assert heading.bold is True
    assert heading.alignment == "center"
    assert "footnote" in spec.footnote_convention.lower()

    encoded = json.dumps(spec.model_dump(mode="json"), ensure_ascii=False)
    assert CANARY not in encoded
    assert "Body copy embeds" not in encoded
    assert "Heading display text" not in encoded


def test_pdf_and_markdown_format_extraction_capture_structure_only():
    pdf_spec = extract_format_spec_b(_pdf_bytes(), filename="reference.pdf")
    assert pdf_spec.body_font_size_pt == pytest.approx(12, abs=0.8)
    assert pdf_spec.heading_styles
    assert max(row.font_size_pt or 0 for row in pdf_spec.heading_styles) >= 16
    assert CANARY not in json.dumps(pdf_spec.model_dump(mode="json"), ensure_ascii=False)

    markdown = (
        "# Reference heading\n\n"
        f"Markdown body {CANARY}.\n\n"
        "## Second level\n\n"
        "[^1]: Footnote body that must not be copied.\n"
    ).encode("utf-8")
    markdown_spec = extract_format_spec_b(markdown, filename="reference.md")
    assert {row.level for row in markdown_spec.heading_styles} == {1, 2}
    assert "footnote" in markdown_spec.footnote_convention.lower()
    encoded = json.dumps(markdown_spec.model_dump(mode="json"), ensure_ascii=False)
    assert CANARY not in encoded
    assert "Footnote body" not in encoded
    assert "Reference heading" not in encoded


def test_class_a_text_and_style_statistics_are_deterministic_and_bounded():
    text = (
        "首先，本案聚焦合同解释。因此，作者逐步追问责任边界。\n"
        "然而，证据仍然有限。最后的判断保持克制。"
    )
    extracted = extract_sample_text(text.encode("utf-8"), filename="handwritten.txt")
    assert extracted == text

    profile = build_style_profile_a([("sample-a", extracted)])
    assert profile.sentence_length.sample_count == 4
    assert profile.sentence_length.minimum > 0
    assert (
        profile.sentence_length.minimum
        <= profile.sentence_length.mean
        <= profile.sentence_length.maximum
    )
    assert any("因此" in habit for habit in profile.connective_habits)
    assert any("然而" in habit for habit in profile.connective_habits)
    assert profile.paragraph_opening_traits
    assert profile.evidence_excerpts
    assert all(row.sample_id == "sample-a" for row in profile.evidence_excerpts)
    assert all(len(row.excerpt) <= 180 for row in profile.evidence_excerpts)


@pytest.mark.asyncio
async def test_collect_digest_sources_builds_an_internally_consistent_manifest(monkeypatch):
    version = "b" * 64
    reference = WritingSourceRef(
        kind="course_material",
        library_id="course:law",
        source_key="course_material:law:mat-1",
        label="Judgment materials",
        course_id="law",
        version=version,
    )
    samples, bytes_by_id = _samples()
    project = _project(
        samples=samples,
        selected_sources=[reference],
        library_id="course:law",
    )

    async def resolve_library(library_id: str):
        assert library_id == "course:law"
        return {
            "sources": [
                {
                    "key": "course_material:law:mat-1",
                    "kind": "course_material",
                    "ref_id": "mat-1",
                    "label": "Judgment materials",
                    "available": True,
                    "qa_ready": True,
                    "ref": {"material_id": "mat-1", "version": version},
                    "detail": {},
                }
            ]
        }

    async def material_detail(library_id, material_id, *, source="", version=""):
        assert (library_id, material_id, source, version) == (
            "course:law",
            "mat-1",
            "course_material:law:mat-1",
            version,
        )
        return {"material": {"id": material_id, "filename": "judgment.pdf", "version": version}}

    async def material_pages(library_id, material_id, page_number=None, *, source="", version=""):
        if page_number is None:
            return {
                "pages": [
                    {"number": 1, "status": "available"},
                    {"number": 2, "status": "available"},
                ]
            }
        text = {
            1: "The approved judgment states the facts and issue.",
            2: "The reasons connect the statute to those facts.",
        }[page_number]
        return {"page": {"number": page_number, "status": "available", "text": text}}

    monkeypatch.setattr(phase01_digest.study_library, "resolve_library_access", resolve_library)
    monkeypatch.setattr(phase01_digest.study_library, "library_material_detail", material_detail)
    monkeypatch.setattr(phase01_digest.study_library, "library_material_pages", material_pages)

    collection = await collect_digest_sources(
        project,
        sample_reader=lambda sample: bytes_by_id[sample.id],
        supplementary_materials=[
            SupplementaryMaterialInput(
                label="Teacher correction sheet", text="Use the trial judgment first."
            )
        ],
    )

    ids = [row.source_id for row in collection.source_manifest]
    assert len(ids) == len(set(ids))
    types = {row.source_type for row in collection.source_manifest}
    assert DigestSourceType.ASSIGNMENT_PROMPT in types
    assert DigestSourceType.COURSE_SOURCE in types
    assert DigestSourceType.CLASS_A_SAMPLE in types
    assert DigestSourceType.CLASS_B_SAMPLE in types
    course_entry = next(
        row
        for row in collection.source_manifest
        if row.source_type == DigestSourceType.COURSE_SOURCE
    )
    assert course_entry.sha256 == version
    assert course_entry.label == "Judgment materials"
    assert course_entry.locator == "course_material:law:mat-1"
    assert len(collection.prompt_sources) == 1
    assert "approved judgment" in collection.prompt_sources[0].text
    assert not collection.prompt_sources[0].truncated
    assert len(collection.supplementary_materials) == 1
    supplementary = collection.supplementary_materials[0]
    assert supplementary.label == "Teacher correction sheet"
    assert supplementary.text == "Use the trial judgment first."
    assert not supplementary.truncated
    assert collection.format_spec_b.body_chinese_font_family == "宋体"


@pytest.mark.asyncio
async def test_zero_class_a_samples_collect_with_none_profile_and_bounded_warning(monkeypatch):
    class_b = _format_docx()
    sample = _sample("sample-b", SampleClassification.CLASS_B_FORMAT_REF, ".docx", class_b)
    project = _project(samples=[sample])

    collection = await collect_digest_sources(
        project,
        sample_reader=_reader({"sample-b": class_b}),
    )

    assert collection.style_profile_a is None
    assert collection.warnings == [MISSING_CLASS_A_SAMPLE_WARNING]
    assert collection.format_spec_b.body_chinese_font_family == "宋体"
    assert not any(
        row.source_type == DigestSourceType.CLASS_A_SAMPLE for row in collection.source_manifest
    )

    seen_style_payloads = []

    async def model(prompt, _instruction):
        seen_style_payloads.append(prompt["deterministic_style_profile_a"])
        source_id = next(
            row["source_id"]
            for row in prompt["source_manifest"]
            if row["source_type"] == "assignment_prompt"
        )
        return _valid_model_output(source_id)

    monkeypatch.setattr(phase01_digest, "_model_json", model)
    digest = await generate_digest(project, sample_reader=_reader({"sample-b": class_b}))

    assert seen_style_payloads == [None]
    assert digest.style_profile_a is None
    assert digest.warnings == [MISSING_CLASS_A_SAMPLE_WARNING]


@pytest.mark.asyncio
async def test_unreadable_existing_class_a_sample_still_errors():
    bad_bytes = b"not a pdf"
    sample = _sample(
        "sample-a",
        SampleClassification.CLASS_A_HANDWRITTEN,
        ".pdf",
        bad_bytes,
    )
    project = _project(samples=[sample])

    with pytest.raises(phase01_digest.DigestSourceError, match="Class-A sample"):
        await collect_digest_sources(project, sample_reader=_reader({"sample-a": bad_bytes}))


@pytest.mark.asyncio
async def test_generate_digest_accepts_scripted_structured_output(monkeypatch):
    samples, bytes_by_id = _samples()
    project = _project(samples=samples)
    prompts = []

    async def model(prompt, instruction):
        prompts.append((prompt, instruction))
        source_id = next(
            row["source_id"]
            for row in prompt["source_manifest"]
            if row["source_type"] == "assignment_prompt"
        )
        return _valid_model_output(source_id)

    monkeypatch.setattr(phase01_digest, "_model_json", model)
    digest = await generate_digest(
        project,
        sample_reader=_reader(bytes_by_id),
        supplementary_materials=[
            SupplementaryMaterialInput(
                label="Teacher correction sheet", text="Use the trial judgment first."
            )
        ],
    )

    assert len(prompts) == 1
    json.dumps(prompts[0][0], ensure_ascii=False)
    supplementary = prompts[0][0]["assignment_prompt"]["supplementary_materials"]
    assert len(supplementary) == 1
    assert supplementary[0]["label"] == "Teacher correction sheet"
    assert supplementary[0]["text"] == "Use the trial judgment first."
    assert supplementary[0]["truncated"] is False
    supplementary_manifest = next(
        row
        for row in digest.source_manifest
        if row.source_type == DigestSourceType.SUPPLEMENTARY_MATERIAL
    )
    assert supplementary_manifest.source_id == supplementary[0]["source_id"]
    assert supplementary_manifest.label == "Teacher correction sheet"
    assert supplementary_manifest.locator == "supplementary_materials/1"
    assert supplementary_manifest.sha256 == supplementary[0]["sha256"]
    assert supplementary_manifest.truncated is False
    assert "Use the trial judgment first." not in digest.model_dump_json()
    assert digest.logic_outline[0].title == "Issue-first structure"
    assert digest.knowledge_outline[0].title == "Statutory elements"
    assert digest.prompt_mapping[0].outline_item_ids == ["logic-1"]
    assert digest.style_profile_a.sentence_length.sample_count == 4
    assert digest.format_spec_b.body_chinese_font_family == "宋体"


@pytest.mark.asyncio
async def test_b_class_canary_never_reaches_initial_or_retry_prompts(monkeypatch):
    samples, bytes_by_id = _samples()
    project = _project(samples=samples)
    captured = []
    reset_tokens = []
    token = object()

    async def fake_complete(*, prompt, system_prompt, max_retries, **kwargs):
        captured.append(
            {
                "prompt": prompt,
                "system_prompt": system_prompt,
                "max_retries": max_retries,
                "kwargs": kwargs,
            }
        )
        if len(captured) == 1:
            return '{"logic_outline":"broken"}'
        payload = json.loads(prompt)
        assert payload["retry_reason"] == "schema_validation_failed"
        source_id = next(
            row["source_id"]
            for row in payload["original_request"]["source_manifest"]
            if row["source_type"] == "assignment_prompt"
        )
        return json.dumps(_valid_model_output(source_id), ensure_ascii=False)

    monkeypatch.setattr(phase01_digest, "_selection_for_request", lambda: None)
    monkeypatch.setattr(
        phase01_digest,
        "activate_llm_selection",
        lambda selection: (SimpleNamespace(model="scripted-model"), token),
    )
    monkeypatch.setattr(
        phase01_digest,
        "reset_llm_selection",
        lambda received: reset_tokens.append(received),
    )
    monkeypatch.setattr("deeptutor.services.llm.complete", fake_complete)

    digest = await generate_digest(project, sample_reader=_reader(bytes_by_id))

    assert len(captured) == 2
    assert all(call["max_retries"] == 0 for call in captured)
    assert reset_tokens == [token, token]
    for call in captured:
        assert CANARY not in call["system_prompt"]
        assert CANARY not in call["prompt"]
        assert CANARY not in json.dumps(call["kwargs"], ensure_ascii=False)
    assert digest.format_spec_b.heading_styles


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload_factory",
    [
        lambda source_id: {
            **_valid_model_output(source_id),
            "logic_outline": [
                {
                    **_valid_model_output(source_id)["logic_outline"][0],
                    "summary": (
                        "This paper opens with a polished introduction. It then writes several "
                        "connected body sentences as final prose. Therefore the discussion becomes "
                        "a finished passage rather than a concise structural note. In conclusion, "
                        "the writing is already drafted."
                    ),
                }
            ],
        },
        lambda source_id: {**_valid_model_output(source_id), "正文": "已经写好的正文。"},
    ],
)
async def test_backend_rejects_prose_or_forbidden_zhengwen_without_returning_a_digest(
    monkeypatch, payload_factory
):
    samples, bytes_by_id = _samples()
    project = _project(samples=samples)
    calls = 0

    async def model(prompt, _instruction):
        nonlocal calls
        calls += 1
        source_id = next(
            row["source_id"]
            for row in prompt["source_manifest"]
            if row["source_type"] == "assignment_prompt"
        )
        return copy.deepcopy(payload_factory(source_id))

    monkeypatch.setattr(phase01_digest, "_model_json", model)
    with pytest.raises(DigestProseError):
        await generate_digest(project, sample_reader=_reader(bytes_by_id))
    assert calls == 1


@pytest.mark.asyncio
async def test_schema_correction_happens_at_most_once_and_bad_correction_is_an_error(monkeypatch):
    samples, bytes_by_id = _samples()
    project = _project(samples=samples)
    prompts = []

    async def model(prompt, _instruction):
        prompts.append(prompt)
        return {"logic_outline": "still-not-a-list"}

    monkeypatch.setattr(phase01_digest, "_model_json", model)
    with pytest.raises(ValidationError):
        await generate_digest(project, sample_reader=_reader(bytes_by_id))

    assert len(prompts) == 2
    assert prompts[1]["retry_reason"] == "schema_validation_failed"


@pytest.mark.asyncio
async def test_exact_prompt_quote_is_allowed_but_retry_prose_is_rejected(monkeypatch):
    samples, bytes_by_id = _samples()
    long_quote = (
        "Analyse the approved case and use current primary sources. "
        "This quoted instruction has several sentences. It remains an exact bounded prompt excerpt."
    )
    project = _project(samples=samples, assignment_prompt=long_quote)
    calls = 0

    async def quoted_model(prompt, _instruction):
        source_id = next(
            row["source_id"]
            for row in prompt["source_manifest"]
            if row["source_type"] == "assignment_prompt"
        )
        output = _valid_model_output(source_id)
        output["prompt_mapping"][0]["prompt_excerpt"] = long_quote
        return output

    monkeypatch.setattr(phase01_digest, "_model_json", quoted_model)
    digest = await generate_digest(project, sample_reader=_reader(bytes_by_id))
    assert digest.prompt_mapping[0].prompt_excerpt == long_quote

    async def retry_prose_model(prompt, _instruction):
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"logic_outline": "not-a-list"}
        source_id = next(
            row["source_id"]
            for row in prompt["original_request"]["source_manifest"]
            if row["source_type"] == "assignment_prompt"
        )
        output = _valid_model_output(source_id)
        output["prompt_mapping"][0]["prompt_excerpt"] = (
            "This is generated prose rather than an exact quote. It adds another sentence. "
            "It continues with a third sentence so the backend must reject it."
        )
        return output

    monkeypatch.setattr(phase01_digest, "_model_json", retry_prose_model)
    with pytest.raises(DigestProseError):
        await generate_digest(project, sample_reader=_reader(bytes_by_id))
    assert calls == 2


def test_docx_archive_ratio_is_rejected_before_parsing():
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as package:
        package.writestr("word/document.xml", "0" * 400_000)
    with pytest.raises(ValueError, match="compression ratio|not a valid ZIP|could not be opened"):
        extract_format_spec_b(output.getvalue(), filename="abnormal.docx")


def test_docx_dominant_run_format_uses_character_weights():
    document = Document()
    paragraph = document.add_paragraph()
    dominant = paragraph.add_run("dominant formatting " * 20)
    dominant.font.name = "Arial"
    dominant.font.size = Pt(14)
    short = paragraph.add_run("x")
    short.font.name = "Times New Roman"
    short.font.size = Pt(20)
    data = io.BytesIO()
    document.save(data)
    spec = extract_format_spec_b(data.getvalue(), filename="weighted.docx")
    assert spec.body_western_font_family == "Arial"
    assert spec.body_font_size_pt == pytest.approx(14)


@pytest.mark.asyncio
async def test_explicit_source_kind_mismatch_is_not_silently_skipped(monkeypatch):
    samples, bytes_by_id = _samples()
    ref = WritingSourceRef(
        kind="course_material",
        library_id="library-law",
        source_key="web_link:law:link-1",
        label="Link",
    )
    project = _project(samples=samples, selected_sources=[ref], library_id="library-law")

    async def resolve_library(library_id):
        return {
            "sources": [
                {
                    "key": "web_link:law:link-1",
                    "kind": "web_link",
                    "available": True,
                    "qa_ready": True,
                }
            ]
        }

    monkeypatch.setattr(phase01_digest.study_library, "resolve_library_access", resolve_library)
    with pytest.raises(phase01_digest.DigestSourceError, match="kind"):
        await collect_digest_sources(project, sample_reader=_reader(bytes_by_id))


@pytest.mark.asyncio
async def test_sample_extraction_and_parsing_use_worker_threads(monkeypatch):
    samples, bytes_by_id = _samples()
    project = _project(samples=samples)
    calls = []
    real_to_thread = phase01_digest.asyncio.to_thread

    async def spy_to_thread(function, /, *args, **kwargs):
        calls.append(getattr(function, "__name__", str(function)))
        return await real_to_thread(function, *args, **kwargs)

    monkeypatch.setattr(phase01_digest.asyncio, "to_thread", spy_to_thread)
    await collect_digest_sources(project, sample_reader=_reader(bytes_by_id))
    assert "extract_sample_text" in calls
    assert "extract_format_spec_b" in calls
    assert "build_style_profile_a" in calls


@pytest.mark.asyncio
async def test_model_json_budget_covers_reasoning_and_retries_starvation(monkeypatch):
    """The digest call no longer starves reasoning models at a hard-coded 3200.

    R-03 evidence: three digest calls in a row ended at exactly
    completion_tokens=3200 with empty content — the whole budget went to hidden
    thinking. The budget now carries the structured headroom on top of the
    visible sizing, and an empty answer retries once with reasoning turned down.
    """
    token = object()
    captured = []

    async def fake_complete(*, prompt, system_prompt, max_retries, **kwargs):
        captured.append(kwargs)
        if len(captured) == 1:
            return ""  # reasoning spent the whole budget: no visible content
        return '{"logic_outline": []}'

    monkeypatch.setattr(phase01_digest, "_selection_for_request", lambda: None)
    monkeypatch.setattr(
        phase01_digest,
        "activate_llm_selection",
        lambda selection: (SimpleNamespace(model="scripted-model", reasoning_effort=None), token),
    )
    resets = []
    monkeypatch.setattr(
        phase01_digest, "reset_llm_selection", lambda received: resets.append(received)
    )
    monkeypatch.setattr("deeptutor.services.llm.complete", fake_complete)

    result = await phase01_digest._model_json({"task": "x"}, "instruction")

    assert result == {"logic_outline": []}
    assert len(captured) == 2
    from deeptutor.services.llm.config import (
        REASONING_OUTPUT_HEADROOM_TOKENS,
        structured_output_token_budget,
    )
    from deeptutor.services.llm.reasoning_params import RETRY_REASONING_EFFORT

    expected = structured_output_token_budget(phase01_digest._DIGEST_VISIBLE_OUTPUT_TOKENS)
    assert expected > 3200 + REASONING_OUTPUT_HEADROOM_TOKENS - 1
    for call in captured:
        limit = call.get("max_tokens") or call.get("max_completion_tokens")
        assert limit == expected
    # First attempt sends no reasoning parameter when the model has none
    # configured; the starvation retry turns thinking down.
    assert captured[0]["reasoning_effort"] == ""
    assert captured[1]["reasoning_effort"] == RETRY_REASONING_EFFORT
    assert resets == [token]


@pytest.mark.asyncio
async def test_model_json_does_not_retry_an_answered_malformed_response(monkeypatch):
    """A visible but malformed answer belongs to schema validation, not retry."""
    monkeypatch.setattr(phase01_digest, "_selection_for_request", lambda: None)
    monkeypatch.setattr(
        phase01_digest,
        "activate_llm_selection",
        lambda selection: (
            SimpleNamespace(model="scripted-model", reasoning_effort=None),
            object(),
        ),
    )
    monkeypatch.setattr(phase01_digest, "reset_llm_selection", lambda received: None)
    calls = 0

    async def fake_complete(*, prompt, system_prompt, max_retries, **kwargs):
        nonlocal calls
        calls += 1
        return "not json at all"

    monkeypatch.setattr("deeptutor.services.llm.complete", fake_complete)

    result = await phase01_digest._model_json({"task": "x"}, "instruction")

    assert result is None
    assert calls == 1
