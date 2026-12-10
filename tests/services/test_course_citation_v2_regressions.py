"""Regression coverage for the three root causes behind V2-BUG-1.

Real-model evidence (archived sessions R-01/R-02/R-04) showed 11 of 13 course
answers wiped clean. Three mechanical root causes, each pinned here:

1a. Models write the id exactly as the lookup printed it — ``[[kp_xxx]]`` or
    ``[[span_...]]`` — while the pattern once accepted only ``[[kp:xxx]]``.
1b. A follow-up round cites passages an earlier round read; with no fresh
    ``course_lookup`` the gate once knew nothing and erased everything.
1c. Display math and Markdown tables are split off by blank lines and were
    dropped as uncited paragraphs, gutting the sentences they belonged to.

The honesty guardrails are part of the contract: fabricated ids, edited
originals and invented numbers must still be rejected.
"""

from __future__ import annotations

import pytest

fitz = pytest.importorskip("fitz")

from deeptutor.services.course_materials import CourseMaterialService
from deeptutor.services.course_materials.answer_gate import CourseAnswerGate
from deeptutor.services.course_materials.grounding import Passage
from deeptutor.tools import course_lookup as module

PAGE = (
    "条件概率依赖事件同时发生这一前提。若 P(B) 为零，条件概率没有定义。\n"
    "本练习要求不使用现成公式，手写一次推导并说明代价。\n"
    "[S2] 定义：设 A、B 为两个事件，且 P(B) > 0，称 P(A|B) 为条件概率。\n"
    "示例：甲生产线产量占60%，乙占40%，次品率分别为2%和5%。\n"
    "第一次比较取中间位置，之后根据比较结果舍弃一半候选区间。\n"
)


def _pdf(text: str) -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 96), text, fontsize=11, fontname="china-s")
    data = document.tobytes()
    document.close()
    return data


@pytest.fixture
def service(tmp_path, monkeypatch) -> CourseMaterialService:
    instance = CourseMaterialService(root=tmp_path / "course-materials")
    monkeypatch.setattr(module, "get_course_material_service", lambda: instance)
    return instance


def _real_source_rows(service: CourseMaterialService) -> list[dict]:
    """Evidence rows for the material's knowledge points, as a lookup emits them."""
    material = service.list_materials("course-1")[0]
    rows = []
    for point in material.knowledge_points[:3]:
        row = service.read_evidence("course-1", point.id)
        if row.get("quote") and not row.get("stale"):
            rows.append({
                "point_id": point.id,
                "material_id": material.id,
                "filename": material.filename,
                "version": row["version"],
                "page": row["page"],
                "page_kind": material.page_kind,
                "title": point.title,
                "snippet": row["quote"],
            })
    assert rows, "the imported page must yield at least one verifiable point"
    return rows


def _cited_ids(decision) -> tuple[str, ...]:
    return tuple(row.point_id for row in decision.citations)


def _gate(passages, **kwargs) -> CourseAnswerGate:
    versions = {row["material_id"]: row["version"] for row in passages}
    gate = CourseAnswerGate("course-1", versions=lambda: versions, **kwargs)
    gate.record_sources(passages)
    return gate


# ---------------------------------------------------------------- 1a: id forms


def test_bare_kp_id_is_accepted(service) -> None:
    passages = _real_source_rows(service_import(service))
    point = passages[0]["point_id"]
    assert point.startswith(("kp_", "pg_", "span_"))
    decision = _gate(passages).review(f"条件概率的定义见讲义 [[{point}]]。")
    assert point in _cited_ids(decision), "bare id form must resolve to the offered passage"


def test_colon_form_still_accepted(service) -> None:
    passages = _real_source_rows(service_import(service))
    point = passages[0]["point_id"]
    decision = _gate(passages).review(f"条件概率的定义见讲义 [[kp:{point}]]。")
    assert point in _cited_ids(decision)


def test_fabricated_underscored_id_is_rejected(service) -> None:
    passages = _real_source_rows(service_import(service))
    decision = _gate(passages).review("伪造一句 [[kp_000000000000]]。")
    assert not decision.citations
    assert "kp_000000000000" in decision.unknown


def test_unprefixed_bracket_word_is_not_a_citation(service) -> None:
    passages = _real_source_rows(service_import(service))
    # A plain bracketed word was never a citation marker: it stays ordinary
    # prose, so the paragraph is an uncited claim rather than an unknown point.
    decision = _gate(passages).review("这个词很重要 [[important]]。")
    assert not decision.unknown


def service_import(service) -> CourseMaterialService:
    if not service.list_materials("course-1"):
        service.import_material(
            "course-1", filename="lecture.pdf", data=_pdf(PAGE), background=False
        )
    return service


# ------------------------------------------- 1b: follow-up rounds (multi-turn)


def _passage_row(point_id: str) -> Passage:
    return Passage(
        point_id=point_id,
        material_id="cm_x",
        filename="lecture.pdf",
        version="v1",
        page=1,
        page_kind="page",
        title="定义",
        quote="称 P(A|B) = P(AB) / P(B) 为在事件 B 发生的条件下事件 A 发生的条件概率",
        score=0.0,
    )


def test_followup_round_resolves_against_live_store() -> None:
    """Turn 2+ with no fresh lookup still grounds a real citation."""
    resolved = _passage_row("kp_abc123")
    gate = CourseAnswerGate(
        "course-1",
        versions=lambda: {"cm_x": "v1"},
        verify_passage=lambda passage: True,
        resolve_passage=lambda point_id: resolved if point_id == "kp_abc123" else None,
    )
    decision = gate.review("对，条件概率就是在 B 中看 A 的比例 [[kp_abc123]]。")
    assert _cited_ids(decision) == ("kp_abc123",)
    assert decision.ok


def test_followup_round_deleted_material_stays_unknown() -> None:
    gate = CourseAnswerGate(
        "course-1",
        versions=lambda: {},
        verify_passage=lambda passage: True,
        resolve_passage=lambda point_id: None,
    )
    decision = gate.review("对，条件概率就是在 B 中看 A 的比例 [[kp_abc123]]。")
    assert not decision.citations
    assert "kp_abc123" in decision.unknown


def test_followup_round_failed_verification_is_rejected() -> None:
    """A resolved passage is re-verified: verify_passage False means stale."""
    gate = CourseAnswerGate(
        "course-1",
        versions=lambda: {"cm_x": "v1"},
        verify_passage=lambda passage: False,
        resolve_passage=_passage_row,
    )
    decision = gate.review("对，条件概率就是在 B 中看 A 的比例 [[kp_abc123]]。")
    assert not decision.citations
    assert "kp_abc123" in decision.stale


def test_passage_for_id_resolves_real_material(service) -> None:
    service = service_import(service)
    passages = _real_source_rows(service)
    point = passages[0]["point_id"]

    resolved = service.passage_for_id("course-1", point)

    assert resolved is not None
    assert resolved.point_id == point
    assert resolved.quote
    assert service.verifies_passage("course-1", resolved)


def test_passage_for_id_after_edit_no_longer_verifies(service) -> None:
    service = service_import(service)
    passages = _real_source_rows(service)
    point = passages[0]["point_id"]
    before = service.passage_for_id("course-1", point)
    assert before is not None

    edited = "完全不同的内容：栈与队列的区别，入栈出栈与入队出队。\n" * 3
    material = service.list_materials("course-1")[0]
    service.replace_original(
        "course-1",
        material.id,
        filename="lecture.pdf",
        data=_pdf(edited),
        background=False,
    )

    versions = service.citation_versions("course-1")
    assert versions.get(material.id) != before.version
    # The turn-1 passage, pinned to the old version, is dead; and the citation
    # no longer resolves live either, because the wording is gone entirely.
    assert not service.verifies_passage("course-1", before)
    assert service.passage_for_id("course-1", point) is None


def test_passage_for_id_unknown_id_returns_none(service) -> None:
    service_import(service)
    assert service.passage_for_id("course-1", "kp_000000000000") is None
    assert service.passage_for_id("course-1", "not-a-point") is None


# -------------------------------------- 1c: display math and markdown tables

FORMULA_SOURCE = [{
    "point_id": "kp_def",
    "material_id": "cm_x",
    "version": "v1",
    "page": 2,
    "page_kind": "page",
    "filename": "lec.pdf",
    "title": "定义",
    "snippet": (
        "定义：设 A、B 为两个事件，且 P(B) > 0，称 P(A|B) = P(AB) / P(B) "
        "为在事件 B 发生的条件下事件 A 发生的条件概率。"
    ),
}]

FORMULA_ANSWER = """讲义把条件概率定义为一个比值：设 $A$、$B$ 为两个事件，且 $P(B)>0$，则

$$P(A\\mid B)=\\frac{P(AB)}{P(B)}$$

称为“在事件 $B$ 发生的条件下事件 $A$ 发生的条件概率”（第 2 页）[[kp_def]]。"""

TABLE_SOURCE = FORMULA_SOURCE + [{
    "point_id": "kp_tbl",
    "material_id": "cm_x",
    "version": "v1",
    "page": 7,
    "page_kind": "page",
    "filename": "lec.pdf",
    "title": "例3.1",
    "snippet": "例题3.1 甲生产线产量占60%，乙占40%，次品率分别为2%和5%。",
}]

TABLE_ANSWER = """表 1 报道的分组均值如下：

| 产线 | 产量占比 | 次品率 |
| --- | --- | --- |
| 甲 | 60% | 2% |
| 乙 | 40% | 5% |

数据来自例题 3.1 [[kp_tbl]]。"""


def _simple_gate(sources) -> CourseAnswerGate:
    gate = CourseAnswerGate("c", versions=lambda: {"cm_x": "v1"})
    gate.record_sources(sources)
    return gate


def test_display_math_joins_the_cited_sentence() -> None:
    decision = _simple_gate(FORMULA_SOURCE).review(FORMULA_ANSWER)
    assert "$$P(A\\mid B)=\\frac{P(AB)}{P(B)}$$" in decision.text
    assert "讲义把条件概率定义为一个比值" in decision.text
    assert "称为" in decision.text


def test_markdown_table_survives_with_its_citation() -> None:
    decision = _simple_gate(TABLE_SOURCE).review(TABLE_ANSWER)
    assert "| 甲 | 60% | 2% |" in decision.text
    assert "表 1 报道的分组均值如下" in decision.text


def test_invented_table_numbers_are_rejected() -> None:
    forged = TABLE_ANSWER.replace("60%", "73%")
    decision = _simple_gate(TABLE_SOURCE).review(forged)
    assert "numeric_mismatch" in decision.gaps
    assert "73%" not in decision.text


def test_orphan_table_without_citation_is_dropped() -> None:
    orphan = """这是正文 [[kp_def]]。

| 产线 | 占比 |
| --- | --- |
| 甲 | 60% |"""
    decision = _simple_gate(FORMULA_SOURCE).review(orphan)
    assert "| 甲 |" not in decision.text


def test_prose_after_the_marker_is_still_an_uncited_claim() -> None:
    answer = FORMULA_ANSWER + "\n\n这个说法在生活中随处可见，准确率能达到90%。"
    decision = _simple_gate(FORMULA_SOURCE).review(answer)
    assert "随处可见" not in decision.text
    assert any(check.reason == "uncited_claim" for check in decision.checks)
