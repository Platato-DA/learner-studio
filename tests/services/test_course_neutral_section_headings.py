"""A course answer may label verified sections without making its headings citations."""

from hypothesis import given
from hypothesis import strategies as st
import pytest

from deeptutor.services.course_materials.answer_gate import CourseAnswerGate

QUESTION = (
    "为什么要换新纸条？先用自己的话说清楚，再引用讲义里的一句话，接着解释它跟实验比较有什么关系。"
)
QUOTE = "用相同的纸裁新条，是为了只比较本轮的折法。"
EXPLANATION = "每次都用相同的纸裁新条，方便比较本轮的折法。"


def course(question=QUESTION):
    gate = CourseAnswerGate("lesson", question=question, versions=lambda: {"handout": "v1"})
    gate.record_sources(
        [
            {
                "point_id": "p",
                "material_id": "handout",
                "version": "v1",
                "page": 1,
                "snippet": f"每轮都换新纸条。{QUOTE}",
            },
            {
                "point_id": "q",
                "material_id": "handout",
                "version": "v1",
                "page": 2,
                "snippet": "上课开始前，请在记录表上写下日期。",
            },
        ]
    )
    return gate


@pytest.mark.parametrize("separator", ["\n\n", "\n"])
def test_heading_hierarchy_is_visible_and_the_markers_belong_only_to_its_evidence(separator):
    titles = [
        "# 为什么要换新纸条",
        "**先用自己的话说清楚**",
        "**讲义原话**",
        "**这和实验比较有什么关系**",
    ]
    answer = separator.join(
        (
            titles[0],
            titles[1],
            f"{EXPLANATION}[[kp:p]]",
            titles[2],
            f"> {QUOTE}[[kp:p]]",
            titles[3],
            f"{EXPLANATION}[[kp:p]]",
        )
    )
    book = course()
    for decision in (book.review(answer), book.review(answer, final=True)):
        assert [line for line in decision.text.splitlines() if line in titles] == titles
        assert [s["basis"] for s in decision.answer_segments] == [
            "model_interpretation",
            "verbatim",
            "model_interpretation",
        ]
        assert all(s["citations"] == ["p"] for s in decision.answer_segments)
        assert decision.ok


def test_empty_or_mislabeled_sections_do_not_borrow_another_sections_citations():
    top, explanation, quotation, relation = (
        "# 为什么要换新纸条",
        "**先用自己的话说清楚**",
        "**讲义原话**",
        "**这和实验比较有什么关系**",
    )
    answer = "\n\n".join(
        (
            top,
            explanation,
            "纸条承重提高了300克。",
            quotation,
            f"> {QUOTE}[[kp:p]]",
            relation,
            "上课开始前，请在记录表上写下日期。[[kp:q]]",
        )
    )
    result = course().review(answer, final=True)
    assert top in result.text and quotation in result.text and QUOTE in result.text
    assert explanation not in result.text and relation not in result.text
    assert "300" not in result.text and [row.point_id for row in result.citations] == ["p", "q"]
    for answer in (f"{quotation}\n\n{EXPLANATION}[[kp:p]]", f"{QUOTE}[[kp:p]]\n\n{quotation}"):
        assert quotation not in course().review(answer, final=True).text


@pytest.mark.parametrize(
    ("label", "body"),
    [("**教材原文**", QUOTE), ("### 用自己的话解释", EXPLANATION), ("**Source quotation**", QUOTE)],
)
def test_neutral_section_roles_apply_outside_the_recorded_wording(label, body):
    decision = course().review(f"{label}\n\n{body}[[kp:p]]", final=True)
    assert label in decision.text.splitlines()
    assert decision.answer_segments[0]["text"] == body


@given(
    template=st.sampled_from(["**{}**", "__{}__", "# {}", "###### **{}**"]),
    assertion=st.sampled_from(
        ["纸条纤维记忆增强", "承重增加了99克", "升温让纸条更硬", "讲义原话证明纸条更硬"]
    ),
)
def test_heading_formatting_and_even_the_learners_words_do_not_authorize_an_assertion(
    template, assertion
):
    for text in (
        assertion,
        f"讲义原话：{assertion}",
        f"先用自己的话说清楚{assertion}",
        f"这和{assertion}比较有什么关系",
    ):
        heading = template.format(text)
        question = f"请说明它跟{assertion}比较有什么关系。{QUESTION}"
        result = course(question).review(f"{heading}\n\n{QUOTE}[[kp:p]]", final=True)
        assert assertion not in result.text and result.text == QUOTE
        assert result.answer_segments == [{"text": QUOTE, "basis": "verbatim", "citations": ["p"]}]


def test_a_question_cannot_introduce_a_mechanism_by_ending_in_an_existing_subject():
    false_premise = "为什么纤维记忆纸条"
    result = course(false_premise + "？").review(
        f"**{false_premise}**\n\n{QUOTE}[[kp:p]]", final=True
    )
    assert result.text == QUOTE


def test_an_emphasized_sentence_keeps_its_own_citation_on_the_next_line():
    decision = course().review(f"**{QUOTE}**\n[[kp:p]]", final=True)
    assert decision.ok
    assert len(decision.answer_segments) == 1 and QUOTE in decision.answer_segments[0]["text"]
    assert decision.answer_segments[0]["citations"] == ["p"]
