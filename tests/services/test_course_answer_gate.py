"""The gate every course answer passes before a reader sees it."""

from __future__ import annotations

import pytest

from deeptutor.services.course_materials.answer_gate import CourseAnswerGate
from deeptutor.services.course_materials.grounding import Passage, review_answer


def _gate(*, versions: dict[str, str] | None = None, explode: bool = False):
    def current() -> dict[str, str]:
        if explode:
            raise RuntimeError("workspace unavailable")
        return versions if versions is not None else {"cm_1": "v1"}

    return CourseAnswerGate("course-1", versions=current)


def _source(point_id: str = "kp_1", *, version: str = "v1", material_id: str = "cm_1"):
    return {
        "point_id": point_id,
        "material_id": material_id,
        "version": version,
        "page": 2,
        "page_kind": "page",
        "filename": "lecture-03.pdf",
        "title": "Binary search",
        "snippet": "The array must be sorted.",
    }


CITED = "Binary search needs a sorted array. [[kp:kp_1]]"


def test_a_cited_paragraph_is_shown_with_a_server_built_citation() -> None:
    gate = _gate()
    gate.record_sources([_source()])

    decision = gate.review(CITED)

    assert decision.ok
    assert "[[kp:" not in decision.text
    assert decision.text == "Binary search needs a sorted array."
    assert [row.point_id for row in decision.citations] == ["kp_1"]
    assert decision.citations[0].filename == "lecture-03.pdf"
    assert decision.citations[0].page == 2
    assert decision.citations[0].quote == "The array must be sorted."


def test_an_answer_with_no_retrieved_passage_keeps_nothing() -> None:
    gate = _gate()

    decision = gate.review(
        "A confident paragraph with no source at all, long enough to be a claim."
    )

    assert decision.text == ""
    assert decision.paragraphs_without_citation == 1
    assert "no_cited_paragraph" in decision.gaps
    assert gate.has_evidence is False


def test_a_long_claim_without_a_marker_is_withheld() -> None:
    gate = _gate()
    gate.record_sources([_source()])

    decision = gate.review(
        "Binary search halves the range on every miss, so the comparison count is logarithmic.\n\n"
        "Duplicates need care. [[kp:kp_1]]"
    )

    assert "halves the range" not in decision.text
    assert decision.text == "Duplicates need care."
    assert decision.paragraphs_without_citation == 1
    assert not decision.ok


def test_a_marker_the_turn_never_read_is_refused() -> None:
    gate = _gate()
    gate.record_sources([_source()])

    decision = gate.review("This came from somewhere else. [[kp:kp_history]]")

    assert decision.text == ""
    assert decision.unknown == ("kp_history",)


def test_a_point_from_another_course_reads_as_unknown() -> None:
    # The only passages a turn may cite are the ones ``course_lookup`` handed
    # it for THIS course; a marker carried over from another course's history
    # is indistinguishable from an invented one, and is refused the same way.
    gate = _gate()
    gate.record_sources([_source()])

    decision = gate.review(CITED + "\n\nAlso true there. [[kp:kp_other_course]]")

    assert "Also true there." not in decision.text
    assert decision.unknown == ("kp_other_course",)


def test_a_file_replaced_while_writing_takes_its_citation_with_it() -> None:
    gate = _gate(versions={"cm_1": "v2"})
    gate.record_sources([_source()])

    decision = gate.review(CITED)

    assert decision.text == ""
    assert decision.stale == ("kp_1",)


def test_a_revoked_material_is_not_citable() -> None:
    gate = _gate(versions={})
    gate.record_sources([_source()])

    decision = gate.review(CITED)

    assert decision.text == ""
    assert decision.stale == ("kp_1",)


def test_a_version_lookup_failure_refuses_rather_than_passes() -> None:
    gate = _gate(explode=True)
    gate.record_sources([_source()])

    decision = gate.review(CITED)

    assert decision.text == ""
    assert decision.stale == ("kp_1",)


def test_out_of_course_supplement_is_kept_separate_from_the_course_answer() -> None:
    gate = _gate()
    gate.record_sources([_source()])

    decision = gate.review(
        CITED + "\n\nSupplementary: adaptive variants choose the probe from an interpolation."
    )

    assert decision.text == "Binary search needs a sorted array."
    # The supplement keeps its own display type; the label belongs to the UI,
    # not to the prose.
    assert decision.supplements == ("adaptive variants choose the probe from an interpolation.",)
    assert [row.point_id for row in decision.citations] == ["kp_1"]


def test_a_bare_prefix_is_not_a_supplement() -> None:
    # "Supplementary:" only marks the paragraph when there is prose after it.
    gate = _gate()
    gate.record_sources([_source()])
    decision = gate.review("Supplementary:")
    assert decision.supplements == ()
    assert decision.text == ""
    assert decision.checks[0].kind == "supplementary"


def test_a_short_connector_survives_without_a_marker() -> None:
    gate = _gate()
    gate.record_sources([_source()])

    decision = gate.review("In short:\n\n" + CITED)

    assert decision.text.startswith("In short:")
    assert decision.paragraphs_without_citation == 0


def test_the_decision_for_one_text_is_made_once() -> None:
    calls: list[int] = []

    def current() -> dict[str, str]:
        calls.append(1)
        return {"cm_1": "v1"}

    gate = CourseAnswerGate("course-1", versions=current)
    gate.record_sources([_source()])

    first = gate.review(CITED)
    second = gate.review(CITED)

    assert first is second
    assert len(calls) == 1


def test_an_independent_uncited_assertion_does_not_survive_the_turn_gate() -> None:
    gate = _gate()
    gate.record_sources([{**_source(), "snippet": "质子带正电。"}])

    for answer in (
        "质子带正电。[[kp:kp_1]]\n\n质子带负电。",
        "质子带正电。[[kp:kp_1]]\n质子带负电。",
    ):
        decision = gate.review(answer)
        assert "质子带负电" not in decision.text
        assert "uncited_claim" in decision.gaps


def test_an_unverifiable_counted_probability_does_not_survive_the_turn_gate() -> None:
    gate = _gate()
    gate.record_sources(
        [
            {
                **_source(),
                "snippet": "样本空间为{4,5,6}，三个结果等可能，其中偶数为{4,6}。",
            }
        ]
    )

    decision = gate.review("样本空间有3个结果，偶数有2个，因此概率是2/3。[[kp:kp_1]]")

    assert decision.text == ""
    assert "numeric_mismatch" in decision.gaps


def _review_claim(quote: str, claim: str):
    gate = _gate()
    gate.record_sources([{**_source(), "snippet": quote}])
    return gate.review(claim + "[[kp:kp_1]]", final=True)


@pytest.mark.parametrize(
    "claim",
    [
        "本次考试有30人没有通过。",
        "本次考试有３０人未通过。",
        "本次考试有30人未通过考核。",
        "本次考试没有30人通过。",
        "第2页显示本次考试有３０人未能通过。",
        "本次考试有30人通过。本次考试有30人未通过。",
        "本次考试有３０人并没有通过。本次考试有30人通过。",
    ],
)
def test_a_corrected_negation_never_returns_in_the_displayed_paragraph(claim) -> None:
    quote = "本次考试有30人通过。"
    result = _review_claim(quote, claim)
    assert result.text == "> " + quote
    assert result.checks[0].reason == "source_excerpt"
    assert result.citations[0].quote == quote
    assert all(segment["text"] == result.text for segment in result.answer_segments)


def test_a_negative_source_cannot_be_reversed_by_dropping_the_negation() -> None:
    quote = "本次考试有３０人没有通过。"
    assert _review_claim(quote, "本次考试有30人通过。").text == "> " + quote


@pytest.mark.parametrize(
    ("quote", "claim"),
    [
        ("本次考试有30人通过。", "本次考试有３０％通过。"),
        ("本次考试通过率为３０％。", "本次考试有30人通过。"),
        ("本次考试有1人通过。", "本次考试通过率为１００％。"),
        ("本次考试通过率为100%。", "本次考试有１人通过。"),
        ("本次测量结果是30 kg。", "本次测量结果是３０ g。"),
        ("本次考试有300人通过。", "本次考试有301人通过。"),
    ],
)
def test_a_quantity_must_keep_its_unit_and_count(quote, claim) -> None:
    result = _review_claim(quote, claim)
    assert not result.text and not result.citations
    assert "numeric_mismatch" in result.gaps


@pytest.mark.parametrize(
    ("source", "value"), [("30%", "３０％"), ("30%", "０．３"), ("０．３", "30%")]
)
def test_equivalent_rates_keep_the_printed_source_and_answer(source, value) -> None:
    quote = f"本次考试通过率为{source}。"
    claim = f"本次考试通过率为{value}。"
    result = _review_claim(quote, claim)
    assert result.ok and result.text == claim
    assert result.citations[0].quote == quote


_CLASS_TABLE = "|班级|人数|\n|---|---|\n|甲班|30|\n|乙班|10|"


@pytest.mark.parametrize(
    "claim",
    [
        "|班级|人数|\n|---|---|\n|甲班|10|\n|乙班|30|",
        "甲班有10人，乙班有30人。",
        "乙班有３０人。",
        "乙班 | ３０",
        "甲班和乙班分别有10人和30人。",
    ],
)
@pytest.mark.parametrize(
    "quote", [_CLASS_TABLE, "班级 | 人数\n甲班 | 30\n乙班 | 10", "甲班 30\n乙班 10"]
)
def test_a_cited_table_cannot_lend_one_rows_values_to_another(quote, claim) -> None:
    result = _review_claim(quote, claim)
    assert not result.text and not result.citations
    assert "numeric_mismatch" in result.gaps


@pytest.mark.parametrize(
    "claim", [_CLASS_TABLE, "乙班有１０人，甲班有30人。", "甲班和乙班分别有30人和10人。"]
)
def test_correct_table_values_survive_reordering_and_rewording(claim) -> None:
    result = _review_claim(_CLASS_TABLE, claim)
    assert result.ok and result.text == claim
    assert result.citations[0].quote == _CLASS_TABLE


def test_matching_columns_cannot_exchange_counts_even_when_both_rows_have_both_values() -> None:
    quote = "|组|人数|编号|\n|---|---|---|\n|甲|300|301|\n|乙|301|300|"
    swapped = "|组|人数|编号|\n|---|---|---|\n|甲|301|301|\n|乙|300|300|"
    reordered = "|组|编号|人数|\n|---|---|---|\n|甲|301|300|\n|乙|300|301|"
    assert "numeric_mismatch" in _review_claim(quote, swapped).gaps
    assert _review_claim(quote, reordered).text == reordered


def test_a_numeric_row_label_does_not_relabel_numbers_inside_cells() -> None:
    quote = "|条目|测量|样本|\n|---|---|---|\n|1|2|10|\n|2|3|4|"
    assert _review_claim(quote, quote).text == quote


@pytest.mark.parametrize("locator", ["第{}页", "第2、{}页", "pages 2 and {}", "slide {}"])
def test_an_oversize_page_is_withheld_even_if_its_value_matches_the_quote(locator) -> None:
    quote = "本次考试有30人通过。"
    for digits in ("9" * 4301, "0" * 4301 + "30"):
        result = _review_claim(quote, locator.format(digits) + "显示" + quote)
        assert not result.text and not result.citations
        assert "numeric_mismatch" in result.gaps


def test_a_source_without_a_version_is_not_citable() -> None:
    gate = _gate()
    gate.record_sources([{**_source(), "version": ""}])

    assert gate.has_evidence is False
    assert gate.review(CITED).text == ""


def test_review_without_the_gate_still_withholds_unmarked_claims() -> None:
    # The function is usable on its own; the gate only supplies the passages.
    decision = review_answer(
        "An unmarked claim that is long enough to count.",
        {"kp_1": Passage("kp_1", "cm_1", "f.pdf", "v1", 1, "page", "T", "q", 0.0)},
        current_versions={"cm_1": "v1"},
    )
    assert decision.text == ""
    assert decision.gaps


@pytest.mark.parametrize("prefix", ["Supplementary:", "课外补充：", "Beyond the courseware:"])
def test_every_declared_supplement_prefix_is_honoured(prefix: str) -> None:
    gate = _gate()
    gate.record_sources([_source()])

    decision = gate.review(f"{prefix} a wider remark that is not in the course")

    assert decision.text == ""
    assert decision.supplements
