"""Original bilingual source material for the built-in learning spaces."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

SampleSpaceKey = Literal["probability", "contract-law"]


@dataclass(frozen=True, slots=True)
class SampleSpaceSource:
    family: Literal["stem", "humanities"]
    title: dict[str, str]
    description: dict[str, str]
    filename: str
    pages: tuple[tuple[str, str, tuple[str, ...]], ...]
    syllabus: tuple[tuple[str, str, tuple[str, ...]], ...]


SAMPLE_SPACES: dict[SampleSpaceKey, SampleSpaceSource] = {
    "probability": SampleSpaceSource(
        family="stem",
        title={"zh": "概率论入门", "en": "Introduction to Probability"},
        description={
            "zh": "用骰子理解等可能结果、条件概率与独立性。",
            "en": "Use dice to understand equally likely outcomes, conditional probability, and independence.",
        },
        filename="sample-introduction-to-probability.pdf",
        pages=(
            (
                "en",
                "Outcomes and events",
                (
                    "A sample space lists every possible outcome of an experiment.",
                    "An event is a set of outcomes, such as rolling an even number.",
                    "On a fair six-sided die, the even event has probability 3/6 = 1/2.",
                ),
            ),
            (
                "en",
                "Conditioning and independence",
                (
                    "Conditional probability restricts the sample space to outcomes that satisfy the given condition.",
                    "Given a roll above 3, an even roll has probability 2/3 because 4 and 6 qualify.",
                    "Independent events satisfy P(A and B) = P(A) times P(B).",
                ),
            ),
            (
                "zh",
                "样本空间与事件",
                (
                    "「样本空间」列出一个随机试验的所有可能结果。",
                    "「事件」是一组结果，例如公平六面骰子掷出偶数。",
                    "掷出偶数包含三个等可能的结果，所以概率为 3/6 = 1/2。",
                ),
            ),
            (
                "zh",
                "条件概率与独立性",
                (
                    "「条件概率」把样本空间缩小到满足已知条件的结果。",
                    "已知点数大于 3，符合偶数条件的是 4 和 6，概率为 2/3。",
                    "若两次试验独立，则一个事件的发生不会改变另一个事件的概率。",
                ),
            ),
        ),
        syllabus=(
            (
                "sample-probability-outcomes",
                "样本空间与事件 · Outcomes and events",
                ("样本空间", "等可能结果", "sample space", "fair die"),
            ),
            (
                "sample-probability-conditional",
                "条件概率与独立性 · Conditioning and independence",
                ("条件概率", "独立性", "conditional probability", "independent events"),
            ),
        ),
    ),
    "contract-law": SampleSpaceSource(
        family="humanities",
        title={"zh": "合同法基础", "en": "Contract Law Foundations"},
        description={
            "zh": "按事实、争点和规则分析虚构交易，区分合同成立与生效。",
            "en": "Separate facts, issues, and rules in a fictional transaction about formation and effectiveness.",
        },
        filename="sample-contract-law-foundations.pdf",
        pages=(
            (
                "en",
                "Fictional classroom rules",
                (
                    "These invented classroom rules are for study and do not state any jurisdiction's law.",
                    "An offer under the classroom rules identifies the item, quantity, and price.",
                    "Matching acceptance forms the agreement when the sender delivers it to the offeror.",
                    "A stated condition delays effectiveness until the agreed event occurs.",
                ),
            ),
            (
                "zh",
                "虚构案例 · 校园印刷订单",
                (
                    "学生社团提出以 180 元印 30 份手册，当天收到了印刷店的同意回复。",
                    "双方写明只有社团预算获批后才开始印刷，预算次日仍未获批。",
                    "本案争点是双方达成一致后，开始印刷的义务是否已经生效。",
                    "按虚构课堂规则，社团收到内容一致的承诺时，合同成立。",
                    "预算尚未获批，因此约定的印刷义务尚未生效。",
                ),
            ),
            (
                "en",
                "Worked example: campus print order",
                (
                    "A student club offers 180 yuan for 30 handbooks and receives the shop's acceptance that day.",
                    "They agree that printing will start once the club's budget is approved.",
                    "The issue is whether the duty to print is already effective.",
                    "The agreement was formed on delivery of acceptance but the budget is still unapproved.",
                    "Applying the classroom rules, the duty to print is not yet effective.",
                ),
            ),
            (
                "zh",
                "虚构课堂规则",
                (
                    "本页规则为课堂练习而虚构，不代表任何司法辖区的法律。",
                    "按课堂规则，「要约」要明确标的、数量和价格。",
                    "「承诺」与要约内容一致并送达要约人时，合同成立。",
                    "当事人附有条件时，履行义务待该约定事件发生后生效。",
                ),
            ),
        ),
        syllabus=(
            (
                "sample-contract-formation",
                "要约与承诺 · Offer and acceptance",
                ("要约", "承诺", "合同成立", "offer", "acceptance"),
            ),
            (
                "sample-contract-analysis",
                "区分成立与生效 · Formation and effectiveness",
                ("争点", "生效", "附条件", "issue", "effective"),
            ),
        ),
    ),
}
