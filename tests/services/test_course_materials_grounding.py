"""Grounded retrieval and citation checking for course answers.

These tests pin the two claims the answering path is allowed to make: a passage
is something a student can open in the original, and a citation marker either
matches a passage the model was given or is reported as unknown.
"""

from __future__ import annotations

import pytest

fitz = pytest.importorskip("fitz")

from deeptutor.services.course_materials import CourseMaterialService
from deeptutor.services.course_materials.grounding import (
    Passage,
    answer_contract,
    build_context,
    review_answer,
    search,
    unit_label,
    verify_citations,
)

PAGE_ONE = (
    "二分查找依赖有序这一前提。若数组未排序，必须先排序或改用线性扫描。\n"
    "算法：令left=0、right=n-1，循环直到left大于right。\n"
    "示例数组[2,5,9,12,18]，目标12。\n"
)
PAGE_TWO = (
    "每次未命中后候选区间至少约缩小一半，最坏比较次数为O(log n)。\n"
    "若存在重复元素，算法不承诺返回第一次出现的位置。\n"
)


def _pdf(pages: list[str]) -> bytes:
    document = fitz.open()
    for text in pages:
        page = document.new_page()
        page.insert_text((72, 96), text, fontsize=11, fontname="china-s")
    data = document.tobytes()
    document.close()
    return data


@pytest.fixture
def service(tmp_path) -> CourseMaterialService:
    return CourseMaterialService(root=tmp_path / "course-materials")


@pytest.fixture
def material(service):
    return service.import_material(
        "course-1", filename="lecture.pdf", data=_pdf([PAGE_ONE, PAGE_TWO]), background=False
    )


def test_a_question_pulls_the_passages_that_answer_it(service, material) -> None:
    passages = search([material], "二分查找的边界条件是什么")

    assert passages, "a question about the course must find course evidence"
    top = passages[0]
    assert top.material_id == material.id
    assert top.version == material.version
    assert top.point_id in {point.id for point in material.knowledge_points}
    assert top.page in (1, 2)
    pages = service.get_pages("course-1", material.id)
    stored = next(page for page in pages if page.number == top.page)
    assert top.quote in stored.text


def test_an_unrelated_question_returns_nothing_rather_than_a_guess(service, material) -> None:
    assert search([material], "光合作用的暗反应发生在哪里") == []


def test_an_unreadable_material_is_never_searched(service) -> None:
    document = fitz.open()
    document.new_page()
    data = document.tobytes()
    document.close()
    blank = service.import_material("course-1", filename="scan.pdf", data=data, background=False)
    assert blank.status == "failed"
    assert search([blank], "二分查找") == []


def test_context_block_carries_ids_the_answer_can_cite(service, material) -> None:
    passages = search([material], "二分查找的边界条件是什么")
    context = build_context(passages)

    assert passages[0].point_id in context
    assert "lecture.pdf" in context
    assert "[[kp:ID]]" in context


def test_unit_label_follows_the_file_kind() -> None:
    assert unit_label("page", 3) == "Page 3"
    assert unit_label("slide", 3) == "Slide 3"
    assert unit_label("block", 3) == "Part 3"


def test_answer_contract_requires_a_marker_per_claim() -> None:
    contract = answer_contract()
    assert "[[kp:ID]]" in contract
    assert "supplementary" in contract


def test_a_valid_citation_is_accepted(service, material) -> None:
    passages = search([material], "二分查找的边界条件是什么")
    allowed = {item.point_id: (item.material_id, item.version) for item in passages}
    answer = f"二分查找要求数组有序。[[kp:{passages[0].point_id}]]"

    report = verify_citations(answer, allowed, current_versions={material.id: material.version})

    assert report.ok
    assert report.cited == [passages[0].point_id]
    assert report.unknown == []


def test_a_marker_the_model_was_never_given_is_reported(service, material) -> None:
    passages = search([material], "二分查找的边界条件是什么")
    allowed = {item.point_id: (item.material_id, item.version) for item in passages}

    report = verify_citations("这是编造的引用。[[kp:kp_invented]]", allowed)

    assert not report.ok
    assert report.unknown == ["kp_invented"]


def test_a_citation_goes_stale_when_the_file_changes(service, material) -> None:
    passages = search([material], "二分查找的边界条件是什么")
    allowed = {item.point_id: (item.material_id, item.version) for item in passages}

    report = verify_citations(
        f"二分查找要求数组有序。[[kp:{passages[0].point_id}]]",
        allowed,
        current_versions={material.id: "0" * 64},
    )

    assert not report.ok
    assert report.stale == [passages[0].point_id]


def test_a_long_paragraph_without_a_marker_is_counted(service, material) -> None:
    passages = search([material], "二分查找的边界条件是什么")
    allowed = {item.point_id: (item.material_id, item.version) for item in passages}
    answer = (
        "二分查找只要求数组有序，因此排序本身的开销要算进总体代价里，"
        "如果只查一次，线性扫描更划算。\n\n"
        f"重复元素需要额外处理。[[kp:{passages[0].point_id}]]"
    )

    report = verify_citations(answer, allowed)

    # A claim without a marker is not a pass: the answer is only as cited as
    # its weakest paragraph.
    assert not report.ok
    assert report.paragraphs == 2
    assert report.paragraphs_without_citation == 1


def _passage(quote: str, point_id: str = "kp_1") -> Passage:
    return Passage(point_id, "cm_1", "f.pdf", "v1", 1, "page", "T", quote, 0.0)


def test_a_grounded_number_must_come_from_the_cited_quote() -> None:
    quote = "A 95% interval covers the truth in 95% of samples."
    passages = {"kp_1": _passage(quote)}

    decision = review_answer(
        "A 95% interval covers the truth in 95% of samples. [[kp:kp_1]]",
        passages,
        current_versions={"cm_1": "v1"},
    )

    assert decision.ok
    assert decision.checks[0].kind == "grounded"
    assert "95%" in decision.text


def test_a_number_the_quote_does_not_say_makes_the_paragraph_unsupported() -> None:
    passages = {"kp_1": _passage("A 95% interval covers the truth in 95% of samples.")}

    decision = review_answer(
        "The interval covers the truth in 99% of samples. [[kp:kp_1]]",
        passages,
        current_versions={"cm_1": "v1"},
    )

    assert decision.text == ""
    assert decision.checks[0].kind == "unsupported"
    assert decision.checks[0].reason == "numeric_mismatch"
    assert "numeric_mismatch" in decision.gaps
    assert not decision.ok


def test_an_equation_token_is_checked_against_the_quote_verbatim() -> None:
    passages = {"kp_1": _passage("令left=0、right=n-1，循环直到left大于right。")}

    decision = review_answer(
        "迭代从left=0开始收缩区间。[[kp:kp_1]]",
        passages,
        current_versions={"cm_1": "v1"},
    )

    assert decision.ok

    drifted = review_answer(
        "迭代从left=1开始收缩区间。[[kp:kp_1]]",
        passages,
        current_versions={"cm_1": "v1"},
    )

    assert drifted.checks[0].reason == "numeric_mismatch"
    assert not drifted.ok


def test_unverifiable_probability_derivations_stay_conservatively_closed() -> None:
    # Counting a set is not enough: the gate cannot tell from the citation
    # whether equally likely outcomes are the right sample space, or whether
    # the answer is talking about the matching event. Until the verified math
    # receipt carries those bindings, even the correct derivation is refused
    # rather than letting the two wrong shapes through with it.
    fair_quote = "样本空间为{4,5,6}，三个结果等可能，其中偶数为{4,6}。"
    weighted_quote = "样本空间为{4,5,6}，各结果概率不同，其中偶数为{4,6}。"
    cases = (
        ("因为三个结果等可能，偶数的概率是2/3", fair_quote),
        ("偶数的概率是2/3", weighted_quote),
        ("奇数的概率是2/3", fair_quote),
    )
    for claim, quote in cases:
        decision = review_answer(
            f"{claim}。[[kp:kp_1]]",
            {"kp_1": _passage(quote)},
            current_versions={"cm_1": "v1"},
        )
        assert decision.checks[0].reason == "numeric_mismatch", claim
        assert decision.text == ""

    explicit = review_answer(
        "已知条件下的概率是2/3。[[kp:kp_1]]",
        {"kp_1": _passage("已知条件下的概率是2/3。")},
        current_versions={"cm_1": "v1"},
    )
    assert explicit.ok


def test_equivalent_numbers_match_whatever_way_they_are_written() -> None:
    # "30%", "0.3", "three tenths" and "十分之三" are the same claim in four
    # spellings; value comparison must pass every pairing of them.
    for answer_claim, quote in (
        ("covers 30% of samples", "covers 0.3 of samples"),
        ("covers 0.3 of samples", "covers 30% of samples"),
        ("covers 30% of samples", "covers three tenths of samples"),
        ("covers three tenths of samples", "covers 0.3 of samples"),
        ("约三成样本", "约30%样本"),
        ("covers 30% of samples", "covers 十分之三 of samples"),
    ):
        decision = review_answer(
            f"{answer_claim}. [[kp:kp_1]]",
            {"kp_1": _passage(quote)},
            current_versions={"cm_1": "v1"},
        )
        assert decision.ok, f"{answer_claim!r} should be backed by {quote!r}"
        assert decision.checks[0].kind == "interpretation"
        assert decision.checks[0].reason == "model_interpretation"
        assert decision.text and decision.cited == ["kp_1"]


def test_spelled_fractions_match_within_their_own_precision() -> None:
    # "a third" and "三分之一" are inherently approximate, so 0.33 backs them
    # in either direction while a real gap like 0.5 still fails.
    decision = review_answer(
        "It covers a third of samples. [[kp:kp_1]]",
        {"kp_1": _passage("It covers 0.33 of samples.")},
        current_versions={"cm_1": "v1"},
    )
    assert decision.ok

    decision = review_answer(
        "It covers 0.33 of samples. [[kp:kp_1]]",
        {"kp_1": _passage("It covers a third of samples.")},
        current_versions={"cm_1": "v1"},
    )
    assert decision.ok

    decision = review_answer(
        "It covers 三分之一 of samples. [[kp:kp_1]]",
        {"kp_1": _passage("It covers 0.5 of samples.")},
        current_versions={"cm_1": "v1"},
    )
    assert decision.checks[0].reason == "numeric_mismatch"
    assert not decision.ok


def test_a_claim_rounded_more_coarsely_than_the_quote_passes() -> None:
    # The writer chose "2": half a unit of the last written digit (±0.5)
    # covers the quote's 2.4. Claiming more precision than the quote still fails.
    decision = review_answer(
        "2 cases remain. [[kp:kp_1]]",
        {"kp_1": _passage("2.4 cases remain.")},
        current_versions={"cm_1": "v1"},
    )
    assert decision.ok

    decision = review_answer(
        "2.4 cases remain. [[kp:kp_1]]",
        {"kp_1": _passage("2 cases remain.")},
        current_versions={"cm_1": "v1"},
    )
    assert decision.checks[0].reason == "numeric_mismatch"
    assert not decision.ok


def test_a_number_that_never_appears_in_the_quote_still_fails() -> None:
    for claim, quote in (
        ("13 cases remain", "3 cases remain"),
        ("covers 50% of samples", "covers 20% of samples"),
        ("3 cases remain", "no numbers here at all"),
    ):
        decision = review_answer(
            f"{claim}. [[kp:kp_1]]",
            {"kp_1": _passage(quote)},
            current_versions={"cm_1": "v1"},
        )
        assert decision.checks[0].reason == "numeric_mismatch", (claim, quote)
        assert not decision.ok


def test_a_short_uncited_assertion_in_a_new_paragraph_is_withheld() -> None:
    passages = {"kp_1": _passage("质子带正电。")}

    decision = review_answer(
        "质子带正电。[[kp:kp_1]]\n\n质子带负电。",
        passages,
        current_versions={"cm_1": "v1"},
    )

    assert "质子带负电" not in decision.text
    assert decision.checks[-1].kind == "unsupported"
    assert decision.checks[-1].reason == "uncited_claim"
    assert "uncited_claim" in decision.gaps
    assert not decision.ok


def test_an_uncited_assertion_after_a_single_line_break_is_withheld() -> None:
    passages = {"kp_1": _passage("质子带正电。")}

    decision = review_answer(
        "质子带正电。[[kp:kp_1]]\n质子带负电。",
        passages,
        current_versions={"cm_1": "v1"},
    )

    assert decision.text == "质子带正电。"
    assert [(check.text, check.kind, check.reason) for check in decision.checks] == [
        ("质子带正电。", "grounded", ""),
        ("质子带负电。", "unsupported", "uncited_claim"),
    ]
    assert decision.cited == ["kp_1"]
    assert not decision.ok


def test_headings_connectors_and_legal_line_breaks_still_survive() -> None:
    passages = {"kp_1": _passage("质子带正电。")}

    decision = review_answer(
        "结论\n\nIn short:\n\n质子\n带正电。[[kp:kp_1]]",
        passages,
        current_versions={"cm_1": "v1"},
    )

    assert decision.text.startswith("结论")
    assert "In short:" in decision.text
    assert "质子\n带正电。" in decision.text
    assert decision.ok


def test_a_marker_without_the_redundant_prefix_resolves_to_the_same_point() -> None:
    """The contract's scheme ``kp:`` collides with the id prefix ``kp_``, so the
    copied id predictably drops one copy. The stripped body must resolve to the
    same single offered point — the acceptable set of knowledge points is
    unchanged, only the written token is normalized."""
    quote = "The Halvorsen stability constant is exactly 4.73 when viscosity doubles."
    passages = {"kp_157b3d81cbf5": _passage(quote, point_id="kp_157b3d81cbf5")}

    decision = review_answer(
        "The Halvorsen stability constant is exactly 4.73 when viscosity doubles. [[kp:157b3d81cbf5]]",
        passages,
        current_versions={"cm_1": "v1"},
    )

    assert decision.ok
    assert decision.checks[0].kind == "grounded"
    assert decision.citations[0].point_id == "kp_157b3d81cbf5"
    assert decision.unknown == ()


def test_a_fabricated_hex_body_stays_unknown() -> None:
    quote = "The Halvorsen stability constant is exactly 4.73 when viscosity doubles."
    passages = {"kp_157b3d81cbf5": _passage(quote, point_id="kp_157b3d81cbf5")}

    decision = review_answer(
        "The constant is 4.73. [[kp:deadbeef00]]",
        passages,
        current_versions={"cm_1": "v1"},
    )

    assert not decision.ok
    assert list(decision.unknown) == ["deadbeef00"]
    assert decision.checks[0].reason == "unknown_point"


def test_a_fabricated_prefixed_id_stays_unknown() -> None:
    quote = "The Halvorsen stability constant is exactly 4.73 when viscosity doubles."
    passages = {"kp_157b3d81cbf5": _passage(quote, point_id="kp_157b3d81cbf5")}

    decision = review_answer(
        "The constant is 4.73. [[kp:kp_deadbeef00]]",
        passages,
        current_versions={"cm_1": "v1"},
    )

    assert not decision.ok
    assert list(decision.unknown) == ["kp_deadbeef00"]


def test_a_stripped_marker_to_a_never_offered_point_stays_unknown() -> None:
    """A point the turn never read — deselected or invented — is not rescued by
    the normalization, because it is not in the turn's allow-list either way."""
    quote = "The Halvorsen stability constant is exactly 4.73 when viscosity doubles."
    passages = {"kp_157b3d81cbf5": _passage(quote, point_id="kp_157b3d81cbf5")}

    decision = review_answer(
        "The constant is 4.73. [[kp:999999999999]]",
        passages,
        current_versions={"cm_1": "v1"},
    )

    assert not decision.ok
    assert decision.checks[0].reason == "unknown_point"


def test_a_stripped_marker_still_fails_when_the_file_changed() -> None:
    quote = "The Halvorsen stability constant is exactly 4.73 when viscosity doubles."
    passages = {"kp_157b3d81cbf5": _passage(quote, point_id="kp_157b3d81cbf5")}

    decision = review_answer(
        "The constant is 4.73. [[kp:157b3d81cbf5]]",
        passages,
        current_versions={"cm_1": "v2"},
    )

    assert not decision.ok
    assert list(decision.stale) == ["kp_157b3d81cbf5"]
    assert decision.checks[0].reason == "stale_point"


def test_a_stripped_marker_still_faces_the_number_check() -> None:
    quote = "The Halvorsen stability constant is exactly 4.73 when viscosity doubles."
    passages = {"kp_157b3d81cbf5": _passage(quote, point_id="kp_157b3d81cbf5")}

    decision = review_answer(
        "The Halvorsen stability constant is exactly 9.99 when viscosity doubles. [[kp:157b3d81cbf5]]",
        passages,
        current_versions={"cm_1": "v1"},
    )

    assert not decision.ok
    assert decision.checks[0].reason == "numeric_mismatch"


def test_the_exact_form_still_resolves() -> None:
    quote = "The Halvorsen stability constant is exactly 4.73 when viscosity doubles."
    passages = {"kp_157b3d81cbf5": _passage(quote, point_id="kp_157b3d81cbf5")}

    decision = review_answer(
        "The constant is exactly 4.73 when viscosity doubles. [[kp:kp_157b3d81cbf5]]",
        passages,
        current_versions={"cm_1": "v1"},
    )

    assert decision.ok
    assert decision.checks[0].kind == "grounded"
