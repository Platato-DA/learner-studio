"""Regressions for Chinese course answers rejected or clipped by the source gate.

The passages mirror a real eight-page probability handout: page 2 defines
conditional probability, page 6 independence, page 8 holds the summary and an
exercise. A model told which page each passage came from naturally writes
「第 6 页」; that locator is a citation of the passage's page, not a quantity
the quote has to repeat. Partial withholding must leave whole sentences.
"""

from __future__ import annotations

from itertools import product
import re

from deeptutor.services.course_materials.grounding import (
    Passage,
    numeric_claims_supported,
    review_answer,
)

QUESTION = "先用一句话讲清条件概率和独立性的区别，并指出讲义第几页。"
QUOTES = {
    "kp_p2def": (
        2,
        "定义：设 A、B 为两个事件，且 P(B) > 0，称 P(A|B) = P(AB) / P(B) "
        "为在事件 B 发生的条件下事件 A 发生的条件概率。",
    ),
    "kp_p2int": (2, "直观理解：条件概率把样本空间缩小到事件 B，再在 B 中考察 A 所占的比例。"),
    "kp_p6def": (
        6,
        "定义：若 P(AB) = P(A) P(B)，则称事件 A 与 B 相互独立。"
        "当 P(B) > 0 时，A 与 B 独立等价于 P(A|B) = P(A)。",
    ),
    "kp_p6note": (6, "注意：两两独立不一定推出相互独立；互斥事件（且概率均为正）一定不独立。"),
    "kp_p7ex": (7, "例 1：袋中有 3 个红球 2 个白球，不放回取两次，求第二次取到红球的概率。"),
    "kp_p8sum": (8, "条件概率：P(A|B) = P(AB) / P(B)；独立性：P(AB) = P(A) P(B)。"),
    "kp_p8ex": (8, "习题 1：掷两枚骰子，已知点数和为 7，求其中一枚为 1 点的概率。"),
}
PASSAGES = {
    key: Passage(key, "cm_1", "F1_prob_lecture.pdf", "v1", page, "page", "第3章讲义", quote, 0.0)
    for key, (page, quote) in QUOTES.items()
}
_CONTENT = re.compile(r"[0-9A-Za-z\u3400-\u9fff]")


def _review(answer: str):
    return review_answer(answer, PASSAGES, question=QUESTION)


def _shown_units(decision) -> list[str]:
    return [part for part in decision.text.split("\n\n") if part]


def test_page_locators_of_the_cited_pages_keep_a_cross_page_comparison() -> None:
    answer = (
        "条件概率 P(A|B) 是在已知事件 B 发生的前提下 A 发生的概率，定义为 "
        "P(A|B)=P(AB)/P(B)（第 2 页）[[kp:kp_p2def]]；独立性则是在说这种“已知”不改变结果，"
        "即 P(A|B)=P(A)，等价于 P(AB)=P(A)P(B)（第 6 页）[[kp:kp_p6def]]。"
    )

    decision = _review(answer)

    assert "numeric_mismatch" not in decision.gaps
    assert decision.ok
    assert "（第 2 页）" in decision.text and "（第 6 页）" in decision.text
    assert decision.cited == ["kp_p2def", "kp_p6def"]


def test_an_exercise_with_its_page_and_numbers_from_the_quote_is_shown() -> None:
    answer = (
        "顺带一个直观例子：掷两枚骰子，已知点数和为 7，求其中一枚是 1 点——"
        "这正是第 8 页的习题 1[[kp:kp_p8ex]]"
    )

    decision = _review(answer)

    assert decision.ok
    assert "第 8 页的习题 1" in decision.text


def test_linking_an_exercise_to_another_page_needs_that_page_cited_too() -> None:
    claim = (
        "掷两枚骰子，已知点数和为 7，求其中一枚是 1 点——这正是第 8 页的习题 1，属于条件概率的用法"
    )

    alone = _review(claim + "[[kp:kp_p8ex]]")
    joint = _review(claim + "[[kp:kp_p8ex]][[kp:kp_p2def]]")

    assert alone.text == "" and "different_source_or_subject" in alone.gaps
    assert joint.ok and "属于条件概率的用法" in joint.text


def test_page_lists_and_english_locators_resolve_against_every_cited_page() -> None:
    assert numeric_claims_supported("见第 2、6 页", [], pages={2, 6})
    assert numeric_claims_supported("see page 6 and p. 2", [], pages={2, 6})
    assert not numeric_claims_supported("见第 2、7 页", [], pages={2, 6})


def test_a_locator_naming_a_page_the_citation_does_not_come_from_is_still_rejected() -> None:
    # The quote happens to contain the digit 3, but the passage is on page 7:
    # 「第 3 页」 is a wrong source locator, not a number the quote vouches for.
    decision = _review("袋中摸球的例 1 在讲义第 3 页[[kp:kp_p7ex]]。")

    assert not decision.ok
    assert decision.text == ""
    assert "numeric_mismatch" in decision.gaps


def test_a_fabricated_quantity_beside_a_correct_locator_is_still_rejected() -> None:
    decision = _review("第 2 页规定条件概率要求 P(B) > 0.5[[kp:kp_p2def]]。")

    assert not decision.ok
    assert decision.text == ""
    assert "numeric_mismatch" in decision.gaps


def test_unknown_citations_still_withdraw_the_claim() -> None:
    decision = _review("独立性的定义在第 6 页[[kp:kp_invented]]。")

    assert decision.text == ""
    assert decision.unknown == ("kp_invented",)


def test_a_joint_citation_after_a_full_stop_never_doubles_the_full_stop() -> None:
    answer = (
        "条件概率是在已知 B 发生后重新衡量 A 的概率，即 P(A|B)=P(AB)/P(B)；"
        "独立性则是在说这种“已知”不改变结果，即 P(A|B)=P(A)，等价于 P(AB)=P(A)P(B)。"
        "[[kp:kp_p2def]]。[[kp:kp_p6def]]"
    )

    decision = _review(answer)

    assert decision.ok
    assert "。。" not in decision.text
    assert decision.text.endswith("P(AB)=P(A)P(B)。")


def test_clipping_a_cross_page_sentence_leaves_no_lone_stop_or_dangling_continuation() -> None:
    # Observed in a real round: the conditional-probability half was cited
    # against the independence page only and withheld; the reader then saw
    # 「独立性则是在说这种“已知”…」 followed by a line holding just 「。」.
    answer = (
        "条件概率是在已知事件 B 发生、把样本空间缩小到 B 之后再考察 A 所占的比例；"
        "独立性则是在说这种“已知”不改变结果，B 发生与否都不影响 A 的概率，即 P(A|B)=P(A)，"
        "等价于 P(AB)=P(A)P(B)。[[kp:kp_p6def]]。[[kp:kp_p6note]]\n\n"
        "讲义还提醒：互斥事件（概率均为正时）一定不独立，两两独立也推不出相互独立[[kp:kp_p6note]]。"
    )

    decision = _review(answer)
    shown = _shown_units(decision)

    assert all(_CONTENT.search(part) for part in shown), shown
    assert not any(part.startswith("独立性则是在说这种") for part in shown), shown
    assert "条件概率是在已知事件 B 发生" not in decision.text
    assert shown == ["讲义还提醒：互斥事件（概率均为正时）一定不独立，两两独立也推不出相互独立。"]
    assert not decision.ok


def test_a_demonstrative_naming_only_the_withheld_sentence_is_withheld_with_it() -> None:
    withheld = "条件概率是在已知事件 B 发生、把样本空间缩小到 B 之后再考察 A 所占的比例；"
    leaning = "事件 A 与 B 相互独立时这种“已知”不改变 A 的概率，P(A|B) = P(A)。"

    alone = _review(leaning + "[[kp:kp_p6def]]")
    after = _review(withheld + leaning + "[[kp:kp_p6def]]")

    assert alone.text == leaning
    assert after.text == ""
    assert not after.ok


def test_a_self_contained_sentence_after_a_withheld_one_is_still_shown() -> None:
    answer = (
        "条件概率是在已知事件 B 发生、把样本空间缩小到 B 之后再考察 A 所占的比例；"
        "事件 A 与 B 相互独立当且仅当 P(AB)=P(A)P(B)。[[kp:kp_p6def]]"
    )

    decision = _review(answer)

    assert decision.text == "事件 A 与 B 相互独立当且仅当 P(AB)=P(A)P(B)。"


_SENTENCES = (
    "条件概率是在已知事件 B 发生、把样本空间缩小到 B 之后再考察 A 所占的比例",
    "独立性则是在说这种“已知”不改变结果，即 P(A|B)=P(A)",
    "事件 A 与 B 相互独立当且仅当 P(AB)=P(A)P(B)",
    "互斥事件一定不独立",
    "这正是第 6 页的定义",
    "两两独立不一定推出相互独立",
)
_STOPS = ("。", "；", "")
_MARKERS = (("kp_p6def",), ("kp_p6note",), ("kp_p2def",), ("kp_p6def", "kp_p6note"))


def _answers():
    """Every one- and two-sentence draft over a small Chinese vocabulary."""
    clauses = list(product(_SENTENCES, _STOPS))
    drafts = [[one] for one in clauses] + [list(pair) for pair in product(clauses, repeat=2)]
    for draft, markers, trailing in product(drafts, _MARKERS, ("。", "")):
        body = "".join(text + stop for text, stop in draft)
        yield body + trailing.join(f"[[kp:{key}]]" for key in markers) + trailing


def test_no_shown_part_is_bare_punctuation() -> None:
    for answer in _answers():
        decision = _review(answer)
        for part in _shown_units(decision):
            assert _CONTENT.search(part), (answer, decision.text)
        for segment in decision.answer_segments:
            assert _CONTENT.search(str(segment["text"])), (answer, segment)
