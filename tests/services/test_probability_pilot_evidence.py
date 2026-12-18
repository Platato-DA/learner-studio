"""Only affirmative, unambiguous statements can ground a pilot explanation."""

from __future__ import annotations

import pytest

from deeptutor.services.course_materials.types import MAX_QUOTE_CHARS, PageRecord
from deeptutor.services.probability_pilot_bank import GROUPS_BY_ID
from deeptutor.services.probability_pilot_evidence import find_support

GROUP = GROUPS_BY_ID["c1-g1"]
ZH = "P(打球|社团)=10/16"
EN = "P(ball | club) = 10/16 = 5/8."
DEFINITION = "条件概率的分母是已知事件内的总数。"


def _page(text: str, number: int = 1) -> PageRecord:
    return PageRecord(number, "available", "", len(text), text=text)


@pytest.mark.parametrize("ending", ["", "。"])
@pytest.mark.parametrize(
    "text",
    [
        f"这道题的干扰选项如下\n{ZH}\n正确答案是 1/4",
        f"{ZH}\n最终答案：P(打球|社团)=1/4",
        f"{ZH}\nP(打球|社团)=-1/4",
    ],
)
def test_distractor_and_contradictory_pages_are_not_sources(text, ending):
    assert find_support([_page(text + ending)], GROUP.concept_id, GROUP.first) is None


@pytest.mark.parametrize(
    "context",
    [
        "下列为备选答案：\n\n（A）",
        "候选项\n请比较每个分母。",
        "上式只是干扰项。",
        "请选出正确答案：",
        "请判断下列说法是否正确",
        "以下哪一项正确",
        "下列各式中选一个",
        "可能的\n答\n案",
        "A.P(打球|社团)=10/16",
        "（B）P(打球|社团)=10/16",
        "C：P(ball|club)=10/16",
        "Here are the candidates",
        "（错）",
        "这个解法错了",
        "Please don't use this.",
        "P(打球|社团)=10/16\n+1/4",
        "选项：\nP(社团|打球)=1/4",
        "Wrong example:\nP(club | ball) = 1/4.",
        "Options:\nP(English | excellent) = 8/12.",
        "下列等式为假。",
        "上面的计算有误，应改用 P(社团|打球)=1/4。",
        "备 选 答 案 如 下：",
        "正确答案是\n1/4",
        "更正：0.25",
        "选项 B：",
        "请从下列选项中选择正确的一项。",
        "正确答案是 1/4。",
        "最终结果：待定",
        "此式并非正确结论。",
        "该式是错的。",
        "Multiple choice\n(A)",
        "Here are the possible answers:\n\nA.",
        "The formula is a distractor.",
        "This is only a proposed answer.",
        "Option C:",
        "Choose from these alternatives:",
        "Choice A",
        "Which of the following is true",
        "The previous equation is wrong. Use P(club|ball) = 1/4.",
        "The correct answer is\n1/4.",
        "Correction: 1/4.",
        "The answer is 0.625 or 1/4.",
        "Final answer: 5/8 or x.",
        "正确答案：1/4，P(打球|社团)=10/16。",
        "Answer A: P(ball | club) = 10/16.",
        "The correct answer is 0.25.",
        "Final answer: unknown",
        "Do not use this result.",
        "This is a counterexample.",
        "(2) P(打球 | 参加社团) = 1/4。",
        "答案：Ｐ（打球｜社团）＝－１／４",
        "结论：P(打球∣社团)≈0.25",
        "P(打球|社团) 为四分之一。",
        "已知参加社团，P(打球)=0.25。",
        "P(打球|\n社团)\n= -1/4",
        "P(打球|社团)=\n1/4",
        "P(打球|社团) = ",
        "P(打球|社团)=1/0",
        "P(打球|社团)=20/32",
        "P(打 球 | 社 团)=1/4",
        "P(打球|社团成员)=1/4",
        "P[打球|社团]=1/4",
        "P(打球 / 社团)=1/4",
        "P(打球|参加社团的学生)=1/4",
        "条件为社团时，打球的概率是 1/4",
        "打球的概率（已知参加社团）为1/4",
        "P(打球在参加社团的条件下)=1/4",
        "Given club membership, P(ball) = 1/4.",
        "P(playing ball | member of the club) = unknown.",
        "The probability of playing ball given club membership is 1/4.",
        "P(打球│社团)=1/4",
        r"P(打球\mid 社团)=1/4",
        "P(打球|社团)=10/16=0.25。",
        "P(打球|社团)=10/16，另一个答案为 1/4",
        "P(plays ball | club member) = pending",
        "P(playing ball | club members) = 0.25.",
        "Given a club\nmember, P(ball) = 1/4.",
        "Conditional probability narrows the denominator to the given condition.\n"
        "Given a club member, P(ball) = 1/4.",
        "Final answer: Given a club member, P(ball) = -1/4.",
        "ii) Given a club member,\nP(plays ball) = 25%.",
        "P(ball | club) = √x",
        "P(ball | club) = 10/16\n= 0.25",
        "Example: P(lab|physics) = 0.2; P(ball|club) = .25.",
        "x" * (MAX_QUOTE_CHARS + 1) + "：P(ball | club) = 1/4",
    ],
)
def test_page_context_applies_on_both_sides_of_a_match(context):
    for text in (f"{context}\n{ZH}", f"{EN}\n{context}"):
        # A definition on the same disputed page must not silently replace the example.
        for page in (_page(text), _page(f"{DEFINITION}\n{text}")):
            assert find_support([page], GROUP.concept_id, GROUP.first) is None


@pytest.mark.parametrize(
    "other",
    [
        "P(社团|打球)=1/4。",
        "最终答案：P(参加社团 | 打球) = 1/4。",
        "P(英文|优秀)=8/12。",
        "Option B: P(club | ball) = 1/4.",
        "A. P(社团|打球)=1/4",
        "A.P(社团|打球)=1/4",
        "P(社团|打球)=?",
        "P(社团|打球) ≠ 10/16",
        "P(社团|打球)=1/4 是错误的。",
        "P[社团|打球]=-1/4",
        "P(社团|不打球)=-1/4",
        "P(不打球|参加社团)=6/16",
        "The probability of club membership given playing ball is 1/4.",
        "(B) P(社团|打球)=1/4",
        "A.\nP(社团|打球)=1/4",
        "选项 B：\nP(社团|打球)=1/4。",
        "Wrong example: P(club | ball) = 1/4.",
        "Final answer: Given a ball, P(club) = 1/4.",
        "P(chess | club) = 0.25.",
        "P(ball | orchestra) = unknown.",
        "P(plays ball | club member) = 10/16 = 0.625.",
        "正确答案是 5/8。",
        "这是本题的正确答案。",
        "The answer is 5/8 or 0.625.",
        "The solution uses the club as the sample space.",
    ],
)
def test_other_events_and_consistent_restatements_do_not_erase_the_example(other):
    for quote in (ZH, EN):
        for page in (_page(f"{other}\n{quote}"), _page(f"{quote}\n{other}")):
            result = find_support([page], GROUP.concept_id, GROUP.first)
            assert result is not None
            assert result[0] == 1 and result[2] == "example"
            assert result[1] in page.text.splitlines()
            assert result[1] in {quote, "P(plays ball | club member) = 10/16 = 0.625."}


@pytest.mark.parametrize(
    "line",
    [
        ZH,
        ZH + "。",
        EN,
        "P(打球∣参加社团)=10/16=5/8。",
        "P(plays ball | club member) = 10 / 16 = 0.625.",
        "Given a club member, P(ball) = 10 divided by 16 = 5/8 (updated edition).",
        "最终答案：P(打球|社团)=10/16。",
        "Worked example: P(ball | club) = 10/16.",
        "Worked example 2: P(ball | club) = 10/16.",
        "例 1：P(打球|社团)=10/16。",
    ],
)
def test_a_fresh_lookup_can_use_a_separate_clean_page_verbatim(line):
    pages = [_page(f"Possible answers:\n{ZH}"), _page(f"  {line}  ", 2)]
    assert find_support(pages, GROUP.concept_id, GROUP.first) == (2, line, "example")


def test_only_verified_counts_ground_an_example_and_the_direction_matters():
    for expr in ("P(ball|club)=5/8", "P(club|ball)=10/16", "P(ball|club)=20/32"):
        assert find_support([_page(expr)], GROUP.concept_id, GROUP.first) is None
    new = "Given excellent homework, P(English) = 8/12 = 2/3."
    body = _page(f"{new}\n答案：P(用英文写|获优秀)=-1/2\n{ZH}")
    assert find_support([body], GROUP.concept_id, GROUP.new) is None
    assert find_support([body], GROUP.concept_id, GROUP.first) == (1, ZH, "example")


@pytest.mark.parametrize(
    ("group", "quote"),
    [
        (GROUP, DEFINITION),
        (GROUP, "For P(B)>0, P(A|B)=P(A and B)/P(B)."),
        (GROUPS_BY_ID["c2-g1"], "Independent events satisfy P(A and B) = P(A)*P(B)."),
    ],
)
def test_candidate_definitions_do_not_ground_a_claim(group, quote):
    bad = _page(f"请判断以下备选项：\n（A）\n{quote}")
    assert find_support([bad], group.concept_id, group.first) is None
    assert find_support([bad, _page(quote, 2)], group.concept_id, group.first) == (
        2,
        quote,
        "concept",
    )


@pytest.mark.parametrize(
    ("group", "definition", "conflict"),
    [
        (GROUP, "For P(B)>0, P(A|B)=P(A and B)/P(B).", "P(A|B) = unknown."),
        (GROUP, "For P(B)>0, P(A|B)=P(A and B)/P(B).", "P(A|B) = -1/4."),
        (GROUP, "For P(B)>0, P(A|B)=P(A and B)/P(B).", "P(B) = 0.0."),
        (GROUP, "For P(B)>0, P(A|B)=P(A and B)/P(B).", "P(A|B) = P(A and B)/P(B)+1."),
        (
            GROUPS_BY_ID["c2-g1"],
            "Independent events satisfy P(A and B) = P(A)*P(B).",
            "P(A and B) = NaN.",
        ),
    ],
)
def test_symbolic_definition_cannot_hide_an_unusable_claim(group, definition, conflict):
    for page in (_page(f"{definition}\n{conflict}"), _page(f"{conflict}\n{definition}")):
        assert find_support([page], group.concept_id, group.first) is None
