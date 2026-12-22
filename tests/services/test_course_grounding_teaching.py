"""G3-BUG-01: model teaching derived from a cited handout rule is labelled and
kept, while source claims, citations and concatenated output stay honest."""

from __future__ import annotations

import pytest

from deeptutor.services.course_materials.grounding import (
    Passage,
    answer_contract,
    review_answer,
)


def _passage(
    quote: str,
    point_id: str = "kp_1",
    *,
    page: int = 2,
    material_id: str = "cm_1",
    version: str = "v1",
) -> Passage:
    return Passage(point_id, material_id, "probability.pdf", version, page, "page", "T", quote, 0.0)


def _versions(material_id: str = "cm_1", version: str = "v1") -> dict[str, str]:
    return {material_id: version}


FORMULA = "条件概率公式为 P(B|A) = P(AB) / P(A)，其中 P(A) > 0。"
PRODUCT_RULE = "独立事件满足乘法公式 P(A and B) = P(A) × P(B)。"
TABLE = "数据表显示 Grounded 组平均准确率为 0.782。"


def test_answer_contract_separates_source_claims_from_model_teaching() -> None:
    contract = answer_contract()
    assert "[[kp:ID]]" in contract
    assert "supplementary" in contract
    assert "模型演算" in contract and "随堂测验" in contract
    assert "Worked example" in contract and "Practice quiz" in contract
    assert "非讲义原文" in contract.replace("而非", "非")


def test_new_number_worked_example_is_kept_with_steps_and_answer() -> None:
    passages = {"kp_1": _passage(FORMULA)}
    answer = (
        f"{FORMULA}[[kp:kp_1]]\n\n"
        "模型演算：3 个红球 2 个白球，不放回连续抽两次。已知第一次抽到红球后，"
        "剩下 2 个红球和 2 个白球，共 4 个球；第二次也抽到红球的概率为 "
        "2/4 = 1/2，即 0.5。[[kp:kp_1]]"
    )
    decision = review_answer(answer, passages, current_versions=_versions())

    assert decision.ok
    assert "2/4 = 1/2" in decision.text and "0.5" in decision.text
    teaching = [check for check in decision.checks if check.kind == "derivation"]
    assert teaching and teaching[0].reason == "model_derivation"
    assert any(
        row["basis"] == "model_derivation" and "1/2" in row["text"]
        for row in decision.answer_segments
    )
    assert decision.content_metadata["course_grounding"] == "source_anchored"
    assert [row.point_id for row in decision.citations] == ["kp_1"]


def test_self_written_three_question_quiz_keeps_stems_options_and_answers() -> None:
    passages = {"kp_2": _passage(PRODUCT_RULE, "kp_2", page=3)}
    answer = (
        "随堂测验：\n"
        "1. 同时抛两枚公平硬币，两次都是正面的概率是多少？A. 1/4 B. 1/2 C. 3/4 D. 1（答案：A，1/4，第 3 页）\n"
        "2. 已知第一次掷出偶数，第二次掷出偶数的概率是多少？A. 1/6 B. 1/3 C. 1/2 D. 2/3（答案：C，1/2，第 3 页）\n"
        "3. 独立事件同时发生的概率如何计算？A. 相加 B. 相乘 C. 相减 D. 相除（答案：B，概率之积，第 3 页）"
        "[[kp:kp_2]]"
    )
    decision = review_answer(answer, passages, current_versions=_versions())

    assert decision.ok
    for expected in ("同时抛两枚公平硬币", "A. 1/4", "已知第一次掷出偶数", "C. 1/2", "概率之积"):
        assert expected in decision.text
    practice = [check for check in decision.checks if check.kind == "practice"]
    assert practice and practice[0].reason == "practice_exercise"
    assert any(row["basis"] == "practice_exercise" for row in decision.answer_segments)
    assert [row.point_id for row in decision.citations] == ["kp_2"]


def test_fabricated_citation_inside_labelled_derivation_is_still_refused() -> None:
    passages = {"kp_1": _passage(FORMULA)}
    decision = review_answer(
        "模型演算：3 个红球 2 个白球，第二次抽到红球的概率 2/4 = 1/2。[[kp:kp_invented]]",
        passages,
        current_versions=_versions(),
    )
    assert not decision.ok
    assert decision.unknown == ("kp_invented",)
    assert "1/2" not in decision.text
    assert decision.checks[0].reason == "unknown_point"


def test_stale_handout_version_refuses_a_labelled_derivation() -> None:
    passages = {"kp_1": _passage(FORMULA)}
    decision = review_answer(
        "模型演算：第二次抽到红球的概率 2/4 = 1/2。[[kp:kp_1]]",
        passages,
        current_versions=_versions(version="v2"),
    )
    assert not decision.ok
    assert decision.stale == ("kp_1",)
    assert "1/2" not in decision.text
    assert decision.checks[0].reason == "stale_point"


def test_altered_handout_table_value_is_refused_even_under_a_teaching_label() -> None:
    passages = {"kp_1": _passage(TABLE)}
    decision = review_answer(
        "模型演算：讲义第 2 页的数据表显示 Grounded 组平均准确率为 0.999，因此可以外推。[[kp:kp_1]]",
        passages,
        current_versions=_versions(),
    )
    assert not decision.ok
    assert decision.checks[0].reason == "numeric_mismatch"
    assert "0.900" not in decision.text
    assert decision.partial


def test_fabricated_source_quotation_under_a_teaching_label_is_refused() -> None:
    passages = {"kp_1": _passage(FORMULA)}
    decision = review_answer(
        "模型演算：讲义原文“所有事件都相互独立”，据此计算 2/4 = 1/2。[[kp:kp_1]]",
        passages,
        current_versions=_versions(),
    )
    assert not decision.ok
    assert decision.checks[0].reason == "quotation_mismatch"
    assert "1/2" not in decision.text


def test_withheld_substantive_paragraph_is_reported_honestly_not_silently_dropped() -> None:
    passages = {"kp_1": _passage(FORMULA)}
    answer = (
        f"{FORMULA}[[kp:kp_1]]\n\n"
        "这里另起一段没有任何引用标记，却给出了新的计算结果 2/4 = 1/2，"
        "还假设 3 个红球 2 个白球不放回抽球也能直接套用公式。"
    )
    decision = review_answer(answer, passages, current_versions=_versions())

    assert FORMULA in decision.text
    assert "2/4" not in decision.text
    assert decision.partial
    assert len(decision.withheld) == 1
    assert decision.withheld[0].reason == "uncited_claim"
    payload = decision.to_dict()
    assert payload["partial"] is True
    assert payload["withheld"] == 1
    assert payload["notice"] == "withheld_content"
    assert decision.content_metadata["grounding_notice"] == "withheld_content"
    assert decision.content_metadata["withheld"] == 1


def test_teaching_label_without_any_citation_is_withheld_and_announced() -> None:
    passages = {"kp_1": _passage(FORMULA)}
    decision = review_answer(
        "模型演算：3 个红球 2 个白球，不放回连续抽两次，第二次抽到红球的概率为 2/4 = 1/2。",
        passages,
        current_versions=_versions(),
    )
    assert decision.text == ""
    assert decision.partial
    assert decision.withheld[0].reason == "uncited_claim"
    assert "uncited_claim" in decision.gaps


def test_clean_answer_has_no_withheld_notice() -> None:
    passages = {"kp_1": _passage(FORMULA)}
    decision = review_answer(f"{FORMULA}[[kp:kp_1]]", passages, current_versions=_versions())
    assert decision.ok
    assert not decision.partial
    assert decision.to_dict()["notice"] == ""
    assert "grounding_notice" not in decision.content_metadata


def test_standalone_bold_or_heading_quiz_label_keeps_the_whole_labelled_block() -> None:
    passages = {"kp_2": _passage(PRODUCT_RULE, "kp_2", page=3)}
    for heading in ("**随堂测验：**", "### 随堂测验："):
        answer = (
            f"{heading}\n\n"
            "1. 掷一枚公平骰子，出现奇数的概率是多少？A. 1/2 B. 1/3 C. 1/6 D. 2/3（答案：A，1/2）\n"
            "2. 同时抛两枚公平硬币，至少一枚正面的概率是多少？A. 1/4 B. 1/2 C. 3/4 D. 1（答案：C，3/4）\n"
            "3. 独立事件同时发生的概率如何计算？A. 相加 B. 相乘 C. 相减 D. 相除（答案：B）"
            "[[kp:kp_2]]"
        )
        decision = review_answer(answer, passages, current_versions=_versions())
        assert decision.ok, heading
        assert "出现奇数的概率" in decision.text and "至少一枚正面" in decision.text
        assert any(check.kind == "practice" for check in decision.checks)


def test_altered_english_table_figure_in_a_labelled_block_is_refused() -> None:
    passages = {"kp_1": _passage("Table 1 reports mean accuracy Grounded 0.782, Ungrounded 0.668.")}
    decision = review_answer(
        "Worked example: Table 1 reports mean accuracy Grounded 0.900, so grounded always wins. "
        "[[kp:kp_1]]",
        passages,
        current_versions=_versions(),
    )
    assert not decision.ok
    assert decision.checks[0].reason == "numeric_mismatch"
    assert "0.900" not in decision.text


def test_blank_line_separated_three_question_quiz_keeps_all_three_questions() -> None:
    passages = {"kp_2": _passage(PRODUCT_RULE, "kp_2", page=3)}
    answer = (
        "随堂测验：\n\n"
        "1. 盒子里有 3 个红球 2 个白球，随机取一个球，取到红球的概率是多少？A. 2/5 B. 3/5 C. 1/2 D. 1/3（答案：B，3/5）[[kp:kp_2]]\n\n"
        "2. 同时抛两枚公平硬币，两枚都是正面的概率是多少？A. 1/4 B. 1/2 C. 3/4 D. 1（答案：A，1/4）[[kp:kp_2]]\n\n"
        "3. 掷一枚公平骰子，出现偶数的概率是多少？A. 1/6 B. 1/3 C. 1/2 D. 2/3（答案：C，1/2）[[kp:kp_2]]"
    )
    decision = review_answer(answer, passages, current_versions=_versions())

    assert decision.ok
    assert not decision.partial
    assert "盒子里有 3 个红球" in decision.text
    assert "同时抛两枚公平硬币" in decision.text
    assert "掷一枚公平骰子" in decision.text
    for expected in ("B. 3/5", "A. 1/4", "C. 1/2"):
        assert expected in decision.text
    practice = [check for check in decision.checks if check.kind == "practice"]
    assert len(practice) == 3
    assert all(check.reason == "practice_exercise" for check in practice)
    assert decision.withheld == ()


def test_blank_line_separated_worked_example_keeps_every_step_and_final_half() -> None:
    passages = {"kp_1": _passage(FORMULA)}
    answer = (
        "模型演算：\n\n"
        "设事件 A 为第一次抽到红球，事件 B 为第二次抽到红球。盒中有 3 个红球和 2 个白球，不放回连续抽取两次。[[kp:kp_1]]\n\n"
        "第一次抽到红球后，剩余 2 个红球和 2 个白球，共 4 个球；所以 P(B|A) = 2/4 = 1/2。[[kp:kp_1]]"
    )
    decision = review_answer(answer, passages, current_versions=_versions())

    assert decision.ok
    assert not decision.partial
    assert "设事件 A 为第一次抽到红球" in decision.text
    assert "P(B|A) = 2/4 = 1/2" in decision.text
    derivations = [check for check in decision.checks if check.kind == "derivation"]
    assert len(derivations) == 2
    assert all(check.reason == "model_derivation" for check in derivations)


def test_tampered_table_value_in_second_teaching_block_paragraph_is_refused() -> None:
    passages = {"kp_1": _passage(TABLE, page=2)}
    answer = (
        "模型演算：\n\n"
        "先依据条件概率公式计算中间结果 2/4 = 1/2。[[kp:kp_1]]\n\n"
        "讲义第 2 页的数据表显示 Grounded 组平均准确率为 0.900，因此可以外推。[[kp:kp_1]]"
    )
    decision = review_answer(answer, passages, current_versions=_versions())

    assert "2/4 = 1/2" in decision.text
    assert "0.900" not in decision.text
    assert not decision.ok and decision.partial
    assert any(
        check.kind == "unsupported" and check.reason == "numeric_mismatch"
        for check in decision.checks
    )
    assert len(decision.withheld) == 1


def test_fabricated_citation_in_second_teaching_block_paragraph_is_refused() -> None:
    passages = {
        "kp_1": _passage(FORMULA),
        "kp_2": _passage(PRODUCT_RULE, "kp_2", page=3),
    }
    answer = (
        "随堂测验：\n\n"
        "1. 盒子里有 3 个红球 2 个白球，取到红球的概率是多少？A. 3/5 B. 2/5（答案：A）[[kp:kp_1]]\n\n"
        "2. 抛两枚硬币，两枚都是正面的概率是多少？A. 1/4 B. 1/2（答案：A）[[kp:kp_invented]]"
    )
    decision = review_answer(answer, passages, current_versions=_versions())

    assert "盒子里有 3 个红球" in decision.text
    assert "抛两枚硬币" not in decision.text
    assert decision.unknown == ("kp_invented",)
    assert not decision.ok and decision.partial
    assert any(check.reason == "unknown_point" for check in decision.checks)


def test_new_non_teaching_heading_switches_following_paragraphs_back_to_strict_review() -> None:
    passages = {"kp_2": _passage(PRODUCT_RULE, "kp_2", page=3)}
    answer = (
        "随堂测验：\n\n"
        "1. 掷一枚公平骰子，出现偶数的概率是多少？A. 1/2 B. 1/3（答案：A，1/2）[[kp:kp_2]]\n\n"
        "### 结论\n\n"
        "独立事件满足乘法公式 P(A and B) = P(A) × P(B)，因此概率是 3/4。[[kp:kp_2]]"
    )
    decision = review_answer(answer, passages, current_versions=_versions())

    assert "掷一枚公平骰子" in decision.text
    assert "3/4" not in decision.text
    assert not decision.ok and decision.partial
    assert any(
        check.kind == "unsupported" and check.reason == "numeric_mismatch"
        for check in decision.checks
    )


def test_heading_marked_as_source_basis_also_ends_the_teaching_block() -> None:
    passages = {"kp_2": _passage(PRODUCT_RULE, "kp_2", page=3)}
    answer = (
        "随堂测验：\n\n"
        "1. 掷一枚公平骰子，出现偶数的概率是多少？A. 1/2 B. 1/3（答案：A，1/2）[[kp:kp_2]]\n\n"
        "## 讲义依据\n\n"
        "独立事件满足乘法公式 P(A and B) = P(A) × P(B)，因此概率是 3/4。[[kp:kp_2]]"
    )
    decision = review_answer(answer, passages, current_versions=_versions())

    assert "掷一枚公平骰子" in decision.text
    assert "3/4" not in decision.text
    assert any(
        check.kind == "unsupported" and check.reason == "numeric_mismatch"
        for check in decision.checks
    )


def test_new_non_teaching_heading_returns_to_grounded_source_mode() -> None:
    passages = {"kp_2": _passage(PRODUCT_RULE, "kp_2", page=3)}
    answer = (
        "随堂测验：\n\n"
        "1. 掷一枚公平骰子，出现偶数的概率是多少？A. 1/2 B. 1/3（答案：A，1/2）[[kp:kp_2]]\n\n"
        "### 结论\n\n"
        f"{PRODUCT_RULE}[[kp:kp_2]]"
    )
    decision = review_answer(answer, passages, current_versions=_versions())

    assert decision.ok
    assert not decision.partial
    assert "掷一枚公平骰子" in decision.text
    assert any(check.kind == "grounded" for check in decision.checks)
    assert not any(
        check.kind in {"derivation", "practice"} and PRODUCT_RULE in check.text
        for check in decision.checks
    )


@pytest.mark.parametrize("label", ["模型演算：", "随堂测验："])
@pytest.mark.parametrize(
    "claim",
    [
        "讲义表1原值为97%",
        "讲义表1：通过率97%",
        "讲义原文：“必胜”",
        "讲义中通过率97%",
        "图 1 通过率97%",
        "Source data: 97%",
        "Table 1: 97%",
        "Handout: 97%",
        '原文："win"',
        "按讲义第 2 页公式，表1原值97%",
        "按讲义第 2 页公式，讲义中通过率97%",
        "按讲义第 9 页公式，袋内 3 红 2 白算得 1/2",
    ],
)
def test_teaching_requires_source_values_and_short_quotes(label: str, claim: str) -> None:
    passages = {"kp_1": _passage(FORMULA + "讲义表1显示通过率为62%。")}
    decision = review_answer(
        f"{label}\n\n先取红球，余下 2 红 2 白。[[kp:kp_1]]\n\n{claim}[[kp:kp_1]]",
        passages,
        current_versions=_versions(),
    )
    assert decision.partial and not decision.ok
    assert "先取红球" in decision.text and claim not in decision.text
    assert len(decision.withheld) == 1
    assert decision.content_metadata["grounding_notice"] == "withheld_content"
    receipt = decision.to_dict()
    assert claim not in str(receipt)
    assert receipt["withheld"] == 1 and receipt["notice"] == "withheld_content"
    assert receipt["withheld_reasons"] == [decision.withheld[0].reason]
    assert "先取红球" in str(receipt["answer_segments"])


@pytest.mark.parametrize("label", ["模型演算：", "随堂测验："])
def test_teaching_can_apply_a_cited_formula_and_quote_a_real_short_word(label: str) -> None:
    passages = {"kp_1": _passage(FORMULA + "讲义表1显示通过率为62%。")}
    decision = review_answer(
        f"{label}按讲义第 2 页公式，袋内 3 红 2 白算得 1/2。[[kp:kp_1]]\n\n"
        "讲义原文：“概率”。讲义表1：通过率62%。[[kp:kp_1]]",
        passages,
        current_versions=_versions(),
    )
    assert decision.ok and not decision.partial
    assert "1/2" in decision.text and "“概率”" in decision.text and "62%" in decision.text


@pytest.mark.parametrize("prefix", ["模型演算：", "**模型演算：** ", "**模型演算**："])
def test_teaching_preserves_emphasis_on_first_word(prefix: str) -> None:
    decision = review_answer(
        f"{prefix}**先取红球**。[[kp:kp_1]]",
        {"kp_1": _passage(FORMULA)},
        current_versions=_versions(),
    )
    assert decision.ok and decision.text.startswith("**先取红球**")
    assert decision.checks[0].kind == "derivation"
