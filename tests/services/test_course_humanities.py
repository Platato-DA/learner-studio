"""Selected original passages and rubric comments remain independently verifiable."""

from __future__ import annotations

import json
from types import SimpleNamespace

from pydantic import ValidationError
import pytest

from deeptutor.services import course_humanities
from deeptutor.services.course_materials import (
    CourseMaterialService,
    MaterialConflictError,
    MaterialNotFoundError,
)
from deeptutor.services.course_source_spans import (
    read_focused_passages,
    read_source_page,
    read_span_evidence,
)
from deeptutor.tools import course_lookup

fitz = pytest.importorskip("fitz")

COURSE_ID = "reading-space"
TAIL = "Final conclusion: an acceptance without the agreed approval remains ineffective."


def _book(*, tail: str = TAIL) -> bytes:
    with fitz.open() as document:
        for index in range(15):
            page = document.new_page(width=600, height=1700)
            page.insert_text((40, 45), f"Teaching case, page {index + 1}: facts and limits.")
            if index == 14:
                paragraph = (
                    "The board requires written approval before an acceptance becomes effective."
                )
                page.insert_text((40, 60), "\n".join([paragraph] * 125 + [tail]), fontsize=8)
        document.set_toc([[1, "Opening", 1], [1, "Decision", 15]])
        return document.tobytes()


@pytest.fixture()
def material(tmp_path, monkeypatch):
    service = CourseMaterialService(tmp_path / "materials")
    material = service.import_material(
        COURSE_ID, filename="teaching-case.pdf", data=_book(), background=False
    )
    monkeypatch.setattr(course_lookup, "get_course_material_service", lambda: service)
    monkeypatch.setattr(
        "deeptutor.services.course_source_spans.get_course_material_service", lambda: service
    )
    monkeypatch.setattr(
        course_humanities,
        "get_course_service",
        lambda: SimpleNamespace(get=lambda _: SimpleNamespace(subject_family="humanities")),
    )
    return service, material


def test_analysis_cell_treats_missing_or_null_source_ids_as_an_empty_list():
    missing = course_humanities._AnalysisCell.model_validate({"key": "claim", "text": "x"})
    null = course_humanities._AnalysisCell.model_validate(
        {"key": "claim", "text": None, "source_ids": None}
    )

    assert missing.source_ids == []
    assert null.source_ids == []


@pytest.mark.asyncio
async def test_late_chapter_and_long_page_open_the_original_with_current_version(material):
    service, original = material
    tool = course_lookup.CourseLookupTool()
    contents = json.loads((await tool.execute(_course_id=COURSE_ID, action="contents")).content)
    chapter = next(
        row for row in contents["materials"][0]["chapters"] if row["title"] == "Decision"
    )
    assert chapter["first"] == 15

    source = read_source_page(
        COURSE_ID, original.id, version=original.version, page=15, service=service
    )
    assert len(source["text"]) == 4500 and source["next_offset"] == 4500
    raw = source["text"]
    while source["next_offset"] is not None:
        source = read_source_page(
            COURSE_ID,
            original.id,
            version=original.version,
            page=15,
            offset=source["next_offset"],
            service=service,
        )
        raw += source["text"]
    assert len(raw) > 9_000
    assert TAIL in raw

    focused = await tool.execute(
        _course_id=COURSE_ID,
        action="read",
        material_id=original.id,
        version=original.version,
        chapter_id=chapter["id"],
        offset=raw.index(TAIL),
    )
    assert focused.success and focused.sources[0]["snippet"] == TAIL
    point_id = focused.sources[0]["point_id"]
    assert (
        read_span_evidence(COURSE_ID, point_id, version=original.version, service=service)["quote"]
        == TAIL
    )
    with pytest.raises(MaterialNotFoundError):
        read_span_evidence("another-space", point_id, version=original.version, service=service)

    service.replace_original(
        COURSE_ID,
        original.id,
        filename=original.filename,
        data=_book(tail="Replacement text."),
        background=False,
    )
    stale = read_span_evidence(COURSE_ID, point_id, version=original.version, service=service)
    assert stale["stale"] and stale["quote"] == ""
    with pytest.raises(MaterialConflictError):
        read_source_page(COURSE_ID, original.id, version=original.version, page=15, service=service)


def test_plain_text_oversized_line_is_reachable_beyond_import_excerpt(tmp_path):
    service = CourseMaterialService(tmp_path / "materials")
    text = "# Decision\n\n" + ("Written approval is required. " * 430) + TAIL
    original = service.import_material(
        COURSE_ID,
        filename="decision.md",
        data=text.encode(),
        background=False,
    )
    cached = service.get_pages(COURSE_ID, original.id)[0].text
    assert len(cached) == 6000 and TAIL not in cached
    offset = 0
    collected = ""
    while offset is not None:
        response = read_source_page(
            COURSE_ID,
            original.id,
            version=original.version,
            page=1,
            offset=offset,
            service=service,
        )
        collected += response["text"]
        offset = response["next_offset"]
    assert len(collected) > 12_000 and collected.endswith(TAIL)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode,concepts,keys",
    [
        ("argument", [], "claim evidence reasoning rebuttal"),
        ("legal_case", [], "facts issue rule application conclusion"),
        ("business_case", [], "background problem framework options risk"),
        (
            "compare",
            ["Approval", "Acceptance"],
            "definition_1 definition_2 distinction_1 distinction_2 application_1 application_2",
        ),
    ],
)
async def test_analysis_reopens_only_real_references_per_field(
    material, monkeypatch, mode, concepts, keys
):
    service, original = material
    names = keys.split()

    async def model(prompt, _instruction, _language):
        assert prompt["field_order"] == names
        assert all(TAIL not in text for text in prompt["read_passages"].values())
        return {
            "fields": [
                {
                    "key": names[0],
                    "text": "The case sets out a written approval condition.",
                    "source_ids": ["S1"],
                },
                {"key": names[1], "text": "Fabricated evidence.", "source_ids": ["S999"]},
                {"key": names[2], "text": "See https://invented.example", "source_ids": ["S1"]},
            ]
        }

    monkeypatch.setattr(course_humanities, "_model_json", model)
    result = await course_humanities.analyze_source(
        COURSE_ID,
        course_humanities.HumanitiesAnalysisRequest(
            mode=mode,
            concepts=concepts,
            material_id=original.id,
            version=original.version,
            page=15,
        ),
    )
    checked, *gaps = result["fields"]
    proof = checked["references"][0]
    assert "written approval" in checked["text"]
    assert (
        read_span_evidence(COURSE_ID, proof["point_id"], version=proof["version"], service=service)[
            "quote"
        ]
        == proof["quote"]
    )
    assert all(row["text"] is None and row["references"] == [] for row in gaps)
    assert result["next"]["offset"] > 0 and result["external_literature"] == "unverified"


@pytest.mark.asyncio
async def test_analysis_accepts_null_or_missing_source_ids_without_a_retry(material, monkeypatch):
    _service, original = material
    calls = 0

    async def model(_prompt, _instruction, _language):
        nonlocal calls
        calls += 1
        return {
            "fields": [
                {"key": "claim", "text": None, "source_ids": None},
                {"key": "evidence", "text": None},
            ]
        }

    monkeypatch.setattr(course_humanities, "_model_json", model)
    result = await course_humanities.analyze_source(
        COURSE_ID,
        course_humanities.HumanitiesAnalysisRequest(
            mode="argument",
            material_id=original.id,
            version=original.version,
            page=15,
        ),
    )

    assert calls == 1
    assert all(field["text"] is None and field["references"] == [] for field in result["fields"])


@pytest.mark.asyncio
async def test_analysis_schema_error_is_retried_once_with_a_compact_error(material, monkeypatch):
    _service, original = material
    prompts = []

    async def model(prompt, _instruction, _language):
        prompts.append(prompt)
        if len(prompts) == 1:
            return {"fields": [{"text": "The key is missing.", "source_ids": []}]}
        assert prompt["retry_reason"] == "schema_validation_failed"
        assert prompt["original_request"]["field_order"][0] == "claim"
        assert prompt["validation_errors"][0]["loc"] == "fields.0.key"
        assert "input" not in json.dumps(prompt["validation_errors"])
        return {
            "fields": [
                {
                    "key": "claim",
                    "text": "The case sets out a written approval condition.",
                    "source_ids": ["S1"],
                }
            ]
        }

    monkeypatch.setattr(course_humanities, "_model_json", model)
    result = await course_humanities.analyze_source(
        COURSE_ID,
        course_humanities.HumanitiesAnalysisRequest(
            mode="argument",
            material_id=original.id,
            version=original.version,
            page=15,
        ),
    )

    assert len(prompts) == 2
    assert result["fields"][0]["text"] == "The case sets out a written approval condition."
    assert result["fields"][0]["references"]


@pytest.mark.asyncio
async def test_analysis_schema_error_after_the_retry_is_a_validation_error(material, monkeypatch):
    _service, original = material
    calls = 0

    async def model(_prompt, _instruction, _language):
        nonlocal calls
        calls += 1
        return {"fields": "not-a-list"}

    monkeypatch.setattr(course_humanities, "_model_json", model)
    with pytest.raises(ValidationError):
        await course_humanities.analyze_source(
            COURSE_ID,
            course_humanities.HumanitiesAnalysisRequest(
                mode="argument",
                material_id=original.id,
                version=original.version,
                page=15,
            ),
        )
    assert calls == 2


@pytest.mark.asyncio
async def test_analysis_refuses_a_source_replaced_while_model_is_running(material, monkeypatch):
    service, original = material

    async def model(_prompt, _instruction, _language):
        service.replace_original(
            COURSE_ID,
            original.id,
            filename=original.filename,
            data=_book(tail="Changed decision."),
            background=False,
        )
        return {"fields": [{"key": "claim", "text": "The previous finding.", "source_ids": ["S1"]}]}

    monkeypatch.setattr(course_humanities, "_model_json", model)
    with pytest.raises(MaterialConflictError):
        await course_humanities.analyze_source(
            COURSE_ID,
            course_humanities.HumanitiesAnalysisRequest(
                mode="argument",
                material_id=original.id,
                version=original.version,
                page=15,
            ),
        )
