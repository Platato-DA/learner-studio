"""Original, deterministically gradable probability questions for the local pilot.

Every item is hand-written for this pilot (no third-party question bank and no
model output), so each one can be reviewed line by line.  Each concept carries
three groups of ``first + new + delayed`` questions plus unseen variants:

* ``first`` is the diagnostic question (with a follow-up that separates a
  conceptual misunderstanding from a calculation/reading slip);
* ``new`` is a different context for independent practice;
* ``delayed`` is asked at least 24 hours later in a changed representation or
  with the conditioning direction reversed;
* ``variant`` items are kept in a pool for retry and are never shown with
  answers.

``tests/services/test_probability_pilot_bank.py`` checks every item with
``fractions.Fraction``: the keyed answer is arithmetically right, every
distractor is wrong, and every distractor names the misconception it tests.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Literal

Role = Literal["first", "new", "delayed", "variant"]
ConceptId = Literal["conditional_denominator", "independence_mutually_exclusive"]

CONCEPT_IDS: tuple[ConceptId, ...] = (
    "conditional_denominator",
    "independence_mutually_exclusive",
)

CONCEPTS: dict[str, dict[str, str]] = {
    "conditional_denominator": {
        "title_zh": "条件概率：分母由已知条件决定",
        "title_en": "Conditional probability: the condition sets the denominator",
        "summary_zh": "已知某条件发生时，候选范围缩小到条件内的结果；分母不是无条件总数。",
        "summary_en": "Once a condition holds, the candidates shrink to the outcomes inside it; the denominator is not the unconditional total.",
        "concept_tokens": "条件概率|conditional probability|分母|已知",
    },
    "independence_mutually_exclusive": {
        "title_zh": "独立与互斥不是一回事",
        "title_en": "Independence is not mutual exclusivity",
        "summary_zh": "独立要求 P(A∩B)=P(A)P(B)。互斥表示不能同时发生。",
        "summary_en": "Independence requires P(A∩B)=P(A)P(B). Mutually exclusive events cannot occur together.",
        "concept_tokens": "独立|independent|互斥|mutually exclusive",
    },
}

#: Fixed teaching branch opened by the built-in probability example.
DEMO_CONCEPT_ID: ConceptId = "conditional_denominator"
DEMO_GROUP_ID = "c1-g1"


@dataclass(frozen=True, slots=True)
class Followup:
    """One short question that tells a concept error from a calculation slip."""

    id: str
    stem: str
    choices: dict[str, str]
    answer: str
    #: Choices that show the condition was not used (conceptual).
    concept_choices: tuple[str, ...]
    #: Choices that show the condition was understood; likely arithmetic/input.
    calculation_choices: tuple[str, ...]
    explanation_concept: str
    explanation_calculation: str
    hint: str
    evidence_tokens: tuple[str, ...] = ()
    review_note: str = ""


@dataclass(frozen=True, slots=True)
class PilotQuestion:
    id: str
    concept_id: str
    group_id: str
    role: Role
    stem: str
    choices: dict[str, str]
    answer: str
    #: Wrong choice label -> short machine name of the misconception it exposes.
    distractor_reasons: dict[str, str]
    explanation: str
    hint: str
    #: Vocabulary for review. Token hits alone never certify a quotation.
    evidence_tokens: tuple[str, ...]
    review_note: str
    followup: Followup | None = None
    #: What makes this delayed item different from the first/new item.
    delayed_difference: str = ""
    #: Optional per-choice feedback shown after an attempt.
    choice_feedback: dict[str, str] = field(default_factory=dict)
    # Aliases of (target, given) for checking a worked conditional example.
    events: tuple[tuple[str, ...], tuple[str, ...]] | None = None


@dataclass(frozen=True, slots=True)
class PilotGroup:
    id: str
    concept_id: str
    first: PilotQuestion
    new: PilotQuestion
    delayed: PilotQuestion
    variants: tuple[PilotQuestion, ...]


def _q(
    *,
    id: str,
    concept_id: str,
    group_id: str,
    role: Role,
    stem: str,
    choices: dict[str, str],
    answer: str,
    distractor_reasons: dict[str, str],
    explanation: str,
    hint: str,
    evidence_tokens: tuple[str, ...],
    review_note: str,
    followup: Followup | None = None,
    delayed_difference: str = "",
    choice_feedback: dict[str, str] | None = None,
    events: tuple[tuple[str, ...], tuple[str, ...]] | None = None,
) -> PilotQuestion:
    return PilotQuestion(
        id=id,
        concept_id=concept_id,
        group_id=group_id,
        role=role,
        stem=stem,
        choices=dict(choices),
        answer=answer,
        distractor_reasons=dict(distractor_reasons),
        explanation=explanation,
        hint=hint,
        evidence_tokens=tuple(evidence_tokens),
        review_note=review_note,
        followup=followup,
        delayed_difference=delayed_difference,
        choice_feedback=dict(choice_feedback or {}),
        events=events,
    )


# ---------------------------------------------------------------------------
# Concept 1: conditional probability denominators
# ---------------------------------------------------------------------------

_C1_G1_FOLLOWUP = Followup(
    id="c1-g1-followup",
    stem="这次从全班抽，还是从社团成员里抽？",
    choices={
        "A": "从全班同学 40 人中抽",
        "B": "从社团成员 16 人中抽",
    },
    answer="B",
    concept_choices=("A",),
    calculation_choices=("B",),
    explanation_concept="只从社团成员中抽取。16 名成员中有 10 人打球，所以概率是 10/16 = 5/8。",
    explanation_calculation="条件范围选对了。16 名社团成员中有 10 人也打球，所以概率是 10/16 = 5/8。再核对分子和分母。",
    hint="看题目里「从……中选一人」说的是哪一组人。",
    evidence_tokens=("10/16", "社团成员"),
    review_note="同一题先问范围；选 A 回看条件范围，选 B 再核算，避免凭一次错答下概念结论。",
)

_C1_G1 = PilotGroup(
    id="c1-g1",
    concept_id="conditional_denominator",
    first=_q(
        id="c1-g1-first",
        concept_id="conditional_denominator",
        group_id="c1-g1",
        role="first",
        stem="40 人中 16 人参加社团，10 人既参加社团又打球。从社团成员中等可能地随机选一人，打球概率是多少？",
        choices={"A": "10/40 = 1/4", "B": "10/16 = 5/8", "C": "6/16 = 3/8", "D": "30/40 = 3/4"},
        answer="B",
        distractor_reasons={
            "A": "denominator_unconditional",
            "C": "complement_count",
            "D": "complement_joint",
        },
        explanation="已知选到的是社团成员，候选人只剩 16 人；其中既参加社团又打球的 10 人。所以 P(打球 | 社团) = 10/16 = 5/8。",
        hint="先问：已知是社团成员后，候选范围剩下多少人？",
        evidence_tokens=("10/16", "社团成员"),
        review_note="社团内有 10/16 打球。A 用全班作分母，C 数了社团内不打球的学生，D 求了全班中不同时满足两项条件的比例。",
        followup=_C1_G1_FOLLOWUP,
        events=(("ball", "plays ball", "打球"), ("club", "club member", "社团", "参加社团")),
        choice_feedback={
            "A": "10/40 是把全班当作候选范围，先确认题目给的条件是什么。",
            "C": "你算的是未打球的人数占比，请核对题目要求的事件。",
            "D": "你在全班中排除了同时满足两个条件的学生。请核对目标事件和抽取范围。",
        },
    ),
    new=_q(
        id="c1-g1-new",
        concept_id="conditional_denominator",
        group_id="c1-g1",
        role="new",
        stem="50 份作业中 20 份用英文写，12 份获优秀，其中 8 份既获优秀又用英文写。等可能地抽一份，已知它获优秀，它用英文写的概率是多少？",
        choices={"A": "8/20 = 2/5", "B": "8/12 = 2/3", "C": "38/50 = 19/25", "D": "42/50 = 21/25"},
        answer="B",
        distractor_reasons={
            "A": "reverse_condition",
            "C": "complement_condition",
            "D": "complement_joint",
        },
        explanation="已知获优秀，范围是 12 份优秀作业；其中 8 份用英文写，所以 P(英文 | 优秀) = 8/12 = 2/3。",
        hint="先圈出「已知……」里的那一组，它才是分母。",
        evidence_tokens=("8/12", "优秀"),
        events=(
            ("english", "英文", "用英文写"),
            ("excellent", "excellent homework", "优秀", "获优秀"),
        ),
        review_note="优秀中有 8/12 用英文写。A 颠倒条件，C 求全体中未获优秀的比例，D 求全体中不同时满足两项条件的比例。",
        choice_feedback={
            "A": "8/20 把条件反过来了：已知优秀，分母应是 12 份优秀作业，不是 20 份英文作业。",
            "C": "38/50 算的是所有作业中未获优秀的比例。请先圈出已知获优秀的作业。",
            "D": "42/50 从所有作业中排除了既优秀又用英文写的作业。请核对抽取范围和目标事件。",
        },
    ),
    delayed=_q(
        id="c1-g1-delayed",
        concept_id="conditional_denominator",
        group_id="c1-g1",
        role="delayed",
        stem=(
            "从表格中的 60 人里等可能地抽一人。已知这名学生打球，参加社团的概率是多少？\n"
            "学生 | 打球 | 不打球\n参加社团 | 15 | 9\n不参加社团 | 5 | 31"
        ),
        choices={"A": "15/20 = 3/4", "B": "5/20 = 1/4", "C": "15/24 = 5/8", "D": "9/24 = 3/8"},
        answer="A",
        distractor_reasons={
            "B": "complement_count",
            "C": "reverse_condition",
            "D": "reverse_complement",
        },
        explanation="打球的学生共有 15 + 5 = 20 人，其中 15 人参加社团。所求概率是 15/20 = 3/4。15/24 求的是反方向。",
        hint="先确定已知信息限定的是表格的一行还是一列。",
        evidence_tokens=("条件概率", "打球"),
        review_note="打球的 20 人中有 15 人参加社团。B 为其余 5 人，C 反向，D 求社团中不打球的比例。",
        delayed_difference="从单组计数改成 2×2 表格，并把条件方向反转。",
    ),
    variants=(
        _q(
            id="c1-g1-var-a",
            concept_id="conditional_denominator",
            group_id="c1-g1",
            role="variant",
            stem="80 本杂志中 30 本用中文写，18 本有插图，其中 12 本既用中文写又有插图。等可能地抽一本，已知它是中文杂志，它有插图的概率是多少？",
            choices={
                "A": "12/30 = 2/5",
                "B": "12/18 = 2/3",
                "C": "12/80 = 3/20",
                "D": "18/80 = 9/40",
            },
            answer="A",
            distractor_reasons={
                "B": "reverse_condition",
                "C": "unconditional_joint",
                "D": "unconditional_target",
            },
            explanation="已知中文杂志，范围是 30 本中文杂志；其中有插图的 12 本，所以 12/30 = 2/5。",
            hint="已知「中文杂志」后，分母是多少？",
            evidence_tokens=("条件概率", "分母"),
            review_note="中文杂志中 12/30 有插图。B 反向，C 未限定中文，D 为所有杂志中有插图的比例。",
        ),
        _q(
            id="c1-g1-var-b",
            concept_id="conditional_denominator",
            group_id="c1-g1",
            role="variant",
            stem="200 名乘客中 80 人办理托运，70 人订餐，50 人既办理托运又订餐。等可能地抽一人，已知该乘客办理了托运，他订餐的概率是多少？",
            choices={
                "A": "50/80 = 5/8",
                "B": "130/200 = 13/20",
                "C": "50/70 = 5/7",
                "D": "150/200 = 3/4",
            },
            answer="A",
            distractor_reasons={
                "B": "complement_target",
                "C": "reverse_condition",
                "D": "complement_joint",
            },
            explanation="已知办理托运，候选人是 80 名托运乘客；其中订餐的 50 人，所以 50/80 = 5/8。",
            hint="把筛选乘客和统计订餐人数分成两步。",
            evidence_tokens=("条件概率", "分母"),
            review_note="托运乘客中 50/80 订餐。B 求所有乘客中未订餐的比例，C 反向，D 从全体中排除同时办理两项的乘客。",
        ),
    ),
)

_C1_G2_FOLLOWUP = Followup(
    id="c1-g2-followup",
    stem="已知「会骑车」后，候选人共有多少名？",
    choices={
        "A": "45 名（全班）",
        "B": "25 名（会游泳）",
        "C": "12 名（会骑车）",
        "D": "8 名（两样都会）",
    },
    answer="C",
    concept_choices=("A", "B", "D"),
    calculation_choices=("C",),
    explanation_concept="已知会骑车，候选范围是 12 名会骑车的学生。25 人会游泳，8 人两样都会，所以为 8/12 = 2/3。",
    explanation_calculation="范围选对了，会骑车的有 12 人；其中两样都会的有 8 名，所以概率是 8/12 = 2/3。",
    hint="把「已知会骑车」翻译成候选人的集合。",
    evidence_tokens=("条件概率", "分母"),
    review_note="全班、游泳者、两者交集都不是给定的骑车者集合。",
)

_C1_G2 = PilotGroup(
    id="c1-g2",
    concept_id="conditional_denominator",
    first=_q(
        id="c1-g2-first",
        concept_id="conditional_denominator",
        group_id="c1-g2",
        role="first",
        stem="某班 45 人中 25 人会游泳，12 人会骑车，8 人两样都会。从全班等可能地抽一人，已知该生会骑车，他会游泳的概率是多少？",
        choices={"A": "8/12", "B": "17/25", "C": "8/11", "D": "33/45"},
        answer="A",
        distractor_reasons={
            "B": "reverse_complement",
            "C": "one_too_few",
            "D": "complement_condition",
        },
        explanation="已知会骑车，候选人是 12 名会骑车的学生；其中两样都会的 8 人，所以 8/12 = 2/3。",
        hint="先看「已知会骑车」把范围缩到哪一组。",
        evidence_tokens=("条件概率", "分母"),
        review_note="骑车者中 8/12 会游泳。B 求游泳者中不会骑车的比例，C 错把已选的 1 人从分母扣除，D 从全班中扣除会骑车者。",
        followup=_C1_G2_FOLLOWUP,
    ),
    new=_q(
        id="c1-g2-new",
        concept_id="conditional_denominator",
        group_id="c1-g2",
        role="new",
        stem="100 台笔记本电脑中 40 台是银色，28 台是轻薄款，其中 16 台既银色又轻薄。等可能地抽一台，已知它是轻薄款，它是银色的概率是多少？",
        choices={"A": "16/28 = 4/7", "B": "16/40 = 2/5", "C": "16/100 = 4/25", "D": "12/28 = 3/7"},
        answer="A",
        distractor_reasons={
            "B": "reverse_condition",
            "C": "unconditional_joint",
            "D": "complement_count",
        },
        explanation="已知轻薄款，范围是 28 台轻薄款；其中银色的 16 台，所以 16/28 = 4/7。",
        hint="先区分已知的属性和要判断的属性。",
        evidence_tokens=("条件概率", "分母"),
        review_note="轻薄款中 16/28 是银色。B 反向，C 未限定轻薄款，D 求轻薄款中非银色比例。",
    ),
    delayed=_q(
        id="c1-g2-delayed",
        concept_id="conditional_denominator",
        group_id="c1-g2",
        role="delayed",
        stem=(
            "按下面的订单分布，从所有加急订单中等可能地抽取一份，它来自线上的概率是多少？\n"
            "全部订单 → 线上 60% → 加急 25%，普通 75%\n"
            "全部订单 → 门店 40% → 加急 50%，普通 50%"
        ),
        choices={"A": "3/7", "B": "1/2", "C": "4/7", "D": "3/5"},
        answer="A",
        distractor_reasons={
            "B": "other_rush_rate",
            "C": "complement_count",
            "D": "unconditional_origin",
        },
        explanation=(
            "线上且加急：0.6×0.25=0.15=3/20；门店且加急：0.4×0.5=0.20=4/20；"
            "加急订单占比为 7/20。已知加急，来自线上的概率 = (3/20)/(7/20)=3/7。"
        ),
        hint="从树的末端找出符合观察结果的路径，再比较它们的权重。",
        evidence_tokens=("条件概率", "分母"),
        review_note="线上加急占全部的 3/20，门店加急占 4/20，故为 3/7。B 为门店的加急率，C 为加急中来自门店的比例，D 未限定加急。",
        delayed_difference="改为树状图加权情境并反转条件方向（已知加急求来源），不是首题换数字。",
    ),
    variants=(
        _q(
            id="c1-g2-var-a",
            concept_id="conditional_denominator",
            group_id="c1-g2",
            role="variant",
            stem="某角色 30 次攻击中 18 次命中，其中 11 次暴击。等可能地抽取一次记录，已知该次命中，它是暴击的概率是多少？",
            choices={"A": "11/18", "B": "11/30", "C": "19/30", "D": "23/30"},
            answer="A",
            distractor_reasons={
                "B": "unconditional_joint",
                "C": "complement_joint",
                "D": "complement_other_joint",
            },
            explanation="已知命中，范围是 18 次命中；其中暴击 11 次，所以概率是 11/18。",
            hint="先找出哪些记录还符合已知条件。",
            evidence_tokens=("条件概率", "分母"),
            review_note="命中记录中 11/18 为暴击。B、C 对全体求暴击与非暴击比例，D 从全体中扣除命中且未暴击的 7 次。",
        ),
        _q(
            id="c1-g2-var-b",
            concept_id="conditional_denominator",
            group_id="c1-g2",
            role="variant",
            stem="120 份问卷中 48 份来自新生，50 份填写了社团意向，其中 27 份来自新生且填写了意向。等可能地抽一份，已知它来自新生，它填写意向的概率是多少？",
            choices={"A": "27/48", "B": "27/50", "C": "72/120", "D": "93/120"},
            answer="A",
            distractor_reasons={
                "B": "reverse_condition",
                "C": "complement_condition",
                "D": "complement_joint",
            },
            explanation="已知来自新生，范围是 48 份新生问卷；其中填写意向的 27 份，所以 27/48 = 9/16。",
            hint="先区分题目给定的群体和问卷填写的结果。",
            evidence_tokens=("条件概率", "分母"),
            review_note="新生问卷中 27/48 填了意向。B 反向，C 求非新生占比，D 从全部问卷中扣除新生且已填的问卷。",
        ),
    ),
)

_C1_G3_FOLLOWUP = Followup(
    id="c1-g3-followup",
    stem="已知「是一级品」后，抽取范围里共有多少件？",
    choices={
        "A": "50 件（总件数）",
        "B": "40 件（一级品）",
        "C": "32 件（一级品中尺寸合格）",
        "D": "10 件（非一级品）",
    },
    answer="B",
    concept_choices=("A", "C", "D"),
    calculation_choices=("B",),
    explanation_concept="一级品共 40 件，其中 32 件尺寸合格，所以是 32/40 = 4/5。其余 10 件不是一级品。",
    explanation_calculation="范围选对了：一级品 40 件中有 32 件尺寸合格，所以 32/40 = 4/5。",
    hint="「已知是一级品」把范围限定在哪一组？",
    evidence_tokens=("条件概率", "分母"),
    review_note="只有一级品总数是给定条件下的分母。",
)

_C1_G3 = PilotGroup(
    id="c1-g3",
    concept_id="conditional_denominator",
    first=_q(
        id="c1-g3-first",
        concept_id="conditional_denominator",
        group_id="c1-g3",
        role="first",
        stem="一批零件 50 件中 40 件是一级品，其中 32 件尺寸合格。等可能地抽一件，已知它是一级品，它尺寸合格的概率是多少？",
        choices={"A": "32/40", "B": "32/50", "C": "8/40", "D": "8/50"},
        answer="A",
        distractor_reasons={
            "B": "unconditional_joint",
            "C": "complement_count",
            "D": "other_joint",
        },
        explanation="已知是一级品，范围是 40 件一级品；其中尺寸合格的 32 件，所以 32/40 = 4/5。",
        hint="先圈出抽样范围，再数合格件数。",
        evidence_tokens=("条件概率", "分母"),
        review_note="一级品中 32/40 尺寸合格。B 用全部作分母，C 数一级品中尺寸不合格的零件，D 对这 8 件求其占全部零件的比例。",
        followup=_C1_G3_FOLLOWUP,
    ),
    new=_q(
        id="c1-g3-new",
        concept_id="conditional_denominator",
        group_id="c1-g3",
        role="new",
        stem="80 份简历中 30 份有实习经历，24 份有项目经历，其中 18 份两者都有。等可能地抽一份，已知它有项目经历，它有实习经历的概率是多少？",
        choices={"A": "18/24 = 3/4", "B": "18/30 = 3/5", "C": "6/18 = 1/3", "D": "62/80 = 31/40"},
        answer="A",
        distractor_reasons={
            "B": "reverse_condition",
            "C": "inverse_odds",
            "D": "complement_joint",
        },
        explanation="已知有项目经历，范围是 24 份项目经历简历；其中两者都有的 18 份，所以 18/24 = 3/4。",
        hint="先把已知条件对应的简历筛出来。",
        evidence_tokens=("条件概率", "分母"),
        review_note="有项目经历者中 18/24 有实习经历。B 反向，C 把只有项目的 6 份与两者都有的 18 份相比，D 从全体中扣除两者都有的简历。",
    ),
    delayed=_q(
        id="c1-g3-delayed",
        concept_id="conditional_denominator",
        group_id="c1-g3",
        role="delayed",
        stem=(
            "甲盒有 3 红 2 蓝，乙盒有 1 红 3 蓝。先等可能地选一个盒子，"
            "再从该盒等可能地取一球。已知取到红球，它来自甲盒的概率是多少？"
        ),
        choices={"A": "12/17", "B": "5/17", "C": "3/4", "D": "35/40"},
        answer="A",
        distractor_reasons={
            "B": "complement_count",
            "C": "other_box_blue",
            "D": "complement_other_joint",
        },
        explanation="甲且红的概率为 1/2×3/5=3/10，乙且红为 1/2×1/4=1/8。已知红球，来自甲盒的概率为 (3/10)/(17/40)=12/17。",
        hint="画出两条能得到所观察结果的路径，分别标出概率。",
        evidence_tokens=("条件概率", "分母"),
        review_note="甲红和乙红分别占 12/40 和 5/40，故为 12/17。B 是乙盒的后验，C 是乙盒取蓝的概率，D 是乙盒且红球的补事件概率。",
        delayed_difference="两阶段盒子抽取，已知结果反推来源。",
    ),
    variants=(
        _q(
            id="c1-g3-var-a",
            concept_id="conditional_denominator",
            group_id="c1-g3",
            role="variant",
            stem="60 张卡片中 20 张是红色，15 张带图案，其中 11 张既红色又带图案。等可能地抽一张，已知它带图案，它是红色的概率是多少？",
            choices={"A": "11/15", "B": "11/20", "C": "4/11", "D": "11/60"},
            answer="A",
            distractor_reasons={
                "B": "reverse_condition",
                "C": "inverse_odds",
                "D": "unconditional_joint",
            },
            explanation="已知带图案，范围是 15 张带图案卡片；其中红色 11 张，所以概率是 11/15。",
            hint="把两个属性分别记作条件和目标，再检查方向。",
            evidence_tokens=("条件概率", "分母"),
            review_note="图案卡中 11/15 为红色。B 反向，C 把图案卡中非红色的 4 张与红色的 11 张相比，D 未限定有图案。",
        ),
        _q(
            id="c1-g3-var-b",
            concept_id="conditional_denominator",
            group_id="c1-g3",
            role="variant",
            stem="200 名学生中 60 人会西班牙语，50 人会法语，25 人两门都会。等可能地抽一人，已知此人会法语，他会西班牙语的概率是多少？",
            choices={"A": "25/50", "B": "25/60", "C": "25/200", "D": "25/49"},
            answer="A",
            distractor_reasons={
                "B": "reverse_condition",
                "C": "unconditional_joint",
                "D": "one_too_few",
            },
            explanation="已知会法语，候选人是 50 名会法语的学生；其中两门都会的 25 人，所以 25/50 = 1/2。",
            hint="先写清给定哪种语言，再找两者都满足的人。",
            evidence_tokens=("条件概率", "分母"),
            review_note="会法语者中 25/50 会西班牙语。B 反向，C 未限定法语，D 在只抽一次时误把已抽的 1 人从分母扣除。",
        ),
    ),
)

# ---------------------------------------------------------------------------
# Concept 2: independence vs mutual exclusivity
# ---------------------------------------------------------------------------


def _comparisons(*pairs: tuple[str, str]) -> dict[str, str]:
    """Give each claim the same evidence and notation, including wrong claims."""
    options = {}
    for key, (joint, product) in zip("ABCD", pairs, strict=True):
        verdict = "独立" if Fraction(joint) == Fraction(product) else "不独立"
        options[key] = f"{verdict} · P(A∩B)={joint}, P(A)×P(B)={product}"
    return options


_C2_G1_FOLLOWUP = Followup(
    id="c2-g1-followup",
    stem="判断两个事件是否独立，需要比较哪两个量？",
    choices={
        "A": "P(A∩B) 与 P(A)×P(B)",
        "B": "P(A∪B) 与 P(A)+P(B)",
        "C": "P(A∪B) 与 P(A)×P(B)",
        "D": "P(A∩B) 与 P(A)+P(B)",
    },
    answer="A",
    concept_choices=("B", "C", "D"),
    calculation_choices=("A",),
    explanation_concept="独立要求交集概率等于两概率的乘积。互斥时并集概率等于两概率之和，这是另一个条件。",
    explanation_calculation="公式选对了：P(A∩B)=1/6，P(A)×P(B)=1/2×1/3=1/6，两者相等，所以独立。再检查数值计算。",
    hint="回想知道一个事件发生后，另一个事件的概率应怎样变化。",
    evidence_tokens=("独立", "P(A∩B)"),
    review_note="用交集与乘积检验独立。B 是互斥时成立的加法公式，C、D 混淆并集、交集或运算。",
)

_C2_G1 = PilotGroup(
    id="c2-g1",
    concept_id="independence_mutually_exclusive",
    first=_q(
        id="c2-g1-first",
        concept_id="independence_mutually_exclusive",
        group_id="c2-g1",
        role="first",
        stem="掷一枚公平六面骰子。A = 点数为偶数，B = 点数大于 4。关于 A 与 B 的独立性，哪项结论和理由都正确？",
        choices=_comparisons(("1/6", "1/6"), ("0", "1/2"), ("0", "1/9"), ("1/3", "1/3")),
        answer="A",
        distractor_reasons={
            "B": "mutual_exclusive_confusion",
            "C": "intersection_and_product",
            "D": "intersection_and_product",
        },
        explanation="A={2,4,6}，B={5,6}，A∩B={6}。P(A∩B)=1/6，P(A)×P(B)=1/2×1/3=1/6，所以独立。独立不要求互斥。",
        hint="先列出两个事件各自和共同包含的点数。",
        evidence_tokens=("独立事件满足", "独立"),
        review_note="交集是 {6}。B、C 当成互斥，乘积分别错用了偶数概率和大于 4 的概率的平方。D 把两项都算成 P(B)。",
        followup=_C2_G1_FOLLOWUP,
    ),
    new=_q(
        id="c2-g1-new",
        concept_id="independence_mutually_exclusive",
        group_id="c2-g1",
        role="new",
        stem="从 1 到 10 的整数中等可能地取一个。A = 取到偶数，B = 取到 5 的倍数。关于 A 与 B 的独立性，哪项结论和理由都正确？",
        choices=_comparisons(("1/10", "1/10"), ("0", "1/20"), ("0", "1/4"), ("2/10", "2/10")),
        answer="A",
        distractor_reasons={
            "B": "mutual_exclusive_confusion",
            "C": "intersection_and_product",
            "D": "intersection_and_product",
        },
        explanation="A={2,4,6,8,10}，P(A)=1/2；B={5,10}，P(B)=1/5；A∩B={10}，P(A∩B)=1/10=1/2×1/5，所以独立。",
        hint="先分别算出 P(A)、P(B) 和 P(A∩B)。",
        evidence_tokens=("独立事件满足", "独立"),
        review_note="公共结果只有 10。B、C 错设交集为空，乘积分别多乘一次 P(A) 或把 P(A) 自乘。D 把 P(B) 当作交集和乘积。",
    ),
    delayed=_q(
        id="c2-g1-delayed",
        concept_id="independence_mutually_exclusive",
        group_id="c2-g1",
        role="delayed",
        stem="某路口统计 100 辆车：40 辆是电动车，25 辆是白色，10 辆既是电动车又是白色。等可能地抽一辆，A = 电动车，B = 白色。关于 A 与 B 的独立性，哪项结论和理由都正确？",
        choices=_comparisons(("0.10", "0.10"), ("0", "0.25"), ("0", "0.40"), ("0.16", "0.16")),
        answer="A",
        distractor_reasons={
            "B": "mutual_exclusive_confusion",
            "C": "intersection_and_product",
            "D": "intersection_and_product",
        },
        explanation="P(A)=40/100=0.4，P(B)=25/100=0.25，P(A∩B)=10/100=0.10；0.4×0.25=0.10，等于交事件概率，所以独立。",
        hint="把三项计数换算成概率，再检验独立性。",
        evidence_tokens=("独立事件满足", "独立"),
        review_note="交集和乘积均为 0.10。B、C 忽略交集并只算一个边际概率，D 把电动车比例自乘。",
        delayed_difference="从骰子/取整数改为 2×2 实际计数并用小数比例判断，检验定义迁移而非记原题。",
    ),
    variants=(
        _q(
            id="c2-g1-var-a",
            concept_id="independence_mutually_exclusive",
            group_id="c2-g1",
            role="variant",
            stem="已知 P(A)=1/2，P(B)=1/4，P(A∪B)=3/4。关于 A 与 B 的独立性，哪项结论和理由都正确？",
            choices=_comparisons(("0", "2/16"), ("4/16", "4/16"), ("1/32", "1/32"), ("0", "1/16")),
            answer="A",
            distractor_reasons={
                "B": "intersection_and_product",
                "C": "intersection_and_product",
                "D": "incorrect_product",
            },
            explanation="P(A∩B)=P(A)+P(B)−P(A∪B)=1/2+1/4−3/4=0。P(A)×P(B)=1/8=2/16，与 0 不相等，所以不独立。",
            hint="两个概率直接相加时，共同部分被算了几次？",
            evidence_tokens=("交集概率", "独立"),
            review_note="由并集反推交集得 0。B 用 P(B)，C 多乘一次 P(B)，均误作交集和乘积。D 把 P(B) 自乘。",
        ),
        _q(
            id="c2-g1-var-b",
            concept_id="independence_mutually_exclusive",
            group_id="c2-g1",
            role="variant",
            stem="公平转盘有 12 个等可能的编号格。A = 指针落在 4 个红色格之一，B = 指针落在 6 个偶数编号格之一，两个集合有 2 个公共格。关于 A 与 B 的独立性，哪项结论和理由都正确？",
            choices=_comparisons(("2/12", "2/12"), ("0", "4/12"), ("0", "6/12"), ("1/12", "1/12")),
            answer="A",
            distractor_reasons={
                "B": "mutual_exclusive_confusion",
                "C": "intersection_and_product",
                "D": "intersection_and_product",
            },
            explanation="P(A)=4/12，P(B)=6/12，P(A∩B)=2/12；乘积 24/144=2/12，所以独立。",
            hint="分别写出三个概率，再比较交事件概率和乘积。",
            evidence_tokens=("独立事件满足", "独立"),
            review_note="两个公共格对应 2/12。B、C 忽略交集并只算一个边际概率，D 只算一个公共格。",
        ),
    ),
)

_C2_G2_FOLLOWUP = Followup(
    id="c2-g2-followup",
    stem="若 A、B 互斥且 P(A)>0、P(B)>0，那么 P(A∩B) 与 P(A)×P(B) 各是什么？",
    choices={
        "A": "P(A∩B)=0, P(A)×P(B)>0",
        "B": "P(A∩B)=0, P(A)×P(B)=0",
        "C": "P(A∩B)>0, P(A)×P(B)>0",
        "D": "P(A∩B)>0, P(A)×P(B)=0",
    },
    answer="A",
    concept_choices=("B", "C", "D"),
    calculation_choices=("A",),
    explanation_concept="互斥只说明 P(A∩B)=0；两个概率都大于 0 时 P(A)×P(B)>0，与 0 不相等，所以互斥事件不独立。",
    explanation_calculation="关系判断对了：P(A∩B)=0，P(A)×P(B)=1/36>0，不相等；再核对「独立」要求两者相等。",
    hint="分开考虑两件事能否同时发生，以及每件事单独发生的可能。",
    evidence_tokens=("互斥", "P(A∩B)"),
    review_note="区分「互斥=独立」误解与公式比较中的疏漏。",
)

_C2_G2 = PilotGroup(
    id="c2-g2",
    concept_id="independence_mutually_exclusive",
    first=_q(
        id="c2-g2-first",
        concept_id="independence_mutually_exclusive",
        group_id="c2-g2",
        role="first",
        stem="掷一枚公平六面骰子。A = 点数为 1，B = 点数为 2。A 与 B 互斥。哪项结论和理由都正确？",
        choices=_comparisons(("0", "1/36"), ("1/6", "1/6"), ("1/3", "1/3"), ("0", "1/12")),
        answer="A",
        distractor_reasons={
            "B": "mutual_exclusive_means_independent",
            "C": "intersection_and_product",
            "D": "incorrect_product",
        },
        explanation="互斥只表示 P(A∩B)=0；独立要求 P(A∩B)=P(A)×P(B)=1/36，两者不相等，所以不独立。",
        hint="先写出 P(A∩B)，再乘 P(A)×P(B) 比较。",
        evidence_tokens=("互斥", "P(A∩B)"),
        review_note="交集为 0，乘积为 1/36。B、C 用单个事件概率和两概率之和判断独立，D 把分母相加。",
        followup=_C2_G2_FOLLOWUP,
    ),
    new=_q(
        id="c2-g2-new",
        concept_id="independence_mutually_exclusive",
        group_id="c2-g2",
        role="new",
        stem="盒中有 5 个红球和 5 个蓝球，等可能地摸一个。A = 摸到红球，B = 摸到蓝球。关于 A 与 B 的独立性，哪项结论和理由都正确？",
        choices=_comparisons(("0", "1/4"), ("1/10", "1/10"), ("1/2", "1/2"), ("0", "1/5")),
        answer="A",
        distractor_reasons={
            "B": "mutual_exclusive_means_independent",
            "C": "intersection_and_product",
            "D": "incorrect_product",
        },
        explanation="摸到红球和摸到蓝球不能同时发生，P(A∩B)=0；但 P(A)×P(B)=1/4≠0，所以不独立。",
        hint="想想只抽一个球时有哪些可能的结果，再检验独立性。",
        evidence_tokens=("互斥", "P(A∩B)"),
        review_note="一球不能同时为红蓝两色。B、C 分别用一颗球和一种颜色的概率替代交集与乘积。D 用了单个球在同色球中的占比。",
    ),
    delayed=_q(
        id="c2-g2-delayed",
        concept_id="independence_mutually_exclusive",
        group_id="c2-g2",
        role="delayed",
        stem="抽奖箱有 100 张券，其中有 1 张一等奖券和 3 张二等奖券，两类奖不重复。等可能地抽一张券，A = 中一等奖，B = 中二等奖。关于 A 与 B 的独立性，哪项结论和理由都正确？",
        choices=_comparisons(
            ("0", "0.0003"), ("0.0009", "0.0009"), ("0.0100", "0.0100"), ("0", "0.0001")
        ),
        answer="A",
        distractor_reasons={
            "B": "mutual_exclusive_means_independent",
            "C": "intersection_and_product",
            "D": "incorrect_product",
        },
        explanation="一张券不能同时中一等奖和二等奖，P(A∩B)=0；P(A)×P(B)=0.01×0.03=0.0003≠0，所以不独立。",
        hint="分开考虑同时中奖和各自中奖的可能性。",
        evidence_tokens=("互斥", "P(A∩B)"),
        review_note="一券不能同时中两奖。B、C 用二等奖概率的平方或一等奖概率判断独立，D 只计一张二等奖券。",
        delayed_difference="从骰子/摸球改为百分数抽奖情境并使用小数概率，避免仅记原题结论。",
    ),
    variants=(
        _q(
            id="c2-g2-var-a",
            concept_id="independence_mutually_exclusive",
            group_id="c2-g2",
            role="variant",
            stem="已知 P(A)=0.3，P(B)=0.4，P(A∪B)=0.58。关于 A 与 B 的独立性，哪项结论和理由都正确？",
            choices=_comparisons(("0.12", "0.12"), ("0", "0.10"), ("0", "0.16"), ("0.09", "0.09")),
            answer="A",
            distractor_reasons={
                "B": "mutual_exclusive_confusion",
                "C": "intersection_and_product",
                "D": "intersection_and_product",
            },
            explanation="P(A∩B)=P(A)+P(B)−P(A∪B)=0.3+0.4−0.58=0.12。P(A)×P(B)=0.3×0.4=0.12，两者相等，所以独立。",
            hint="用集合图表示两个事件和并集，找出被重复计入的部分。",
            evidence_tokens=("交集概率", "独立"),
            review_note="交集和乘积均为 0.12。B、C 把交集当成 0，分别求了概率之差和 P(B) 的平方。D 把 P(A) 自乘。",
        ),
        _q(
            id="c2-g2-var-b",
            concept_id="independence_mutually_exclusive",
            group_id="c2-g2",
            role="variant",
            stem="今天从全班 30 人（含小明和小红）中等可能地随机抽取 1 人值日。A = 小明值日，B = 小红值日。关于 A 与 B 的独立性，哪项结论和理由都正确？",
            choices=_comparisons(
                ("0", "1/900"), ("1/30", "1/30"), ("1/15", "1/15"), ("0", "1/870")
            ),
            answer="A",
            distractor_reasons={
                "B": "mutual_exclusive_means_independent",
                "C": "intersection_and_product",
                "D": "incorrect_product",
            },
            explanation="30 人等可能，每人被抽中的概率为 1/30。只抽 1 人，两人不可能同时值日，P(A∩B)=0；P(A)×P(B)=1/900≠0，所以不独立。",
            hint="先看两人能否同时被抽中。",
            evidence_tokens=("互斥", "P(A∩B)"),
            review_note="只抽一人，交集为 0。B、C 用单人或两人合计的机会判断独立，D 对应不放回依次抽两名指定学生。",
        ),
    ),
)

_C2_G3_FOLLOWUP = Followup(
    id="c2-g3-followup",
    stem="求两个独立事件同时发生的概率，哪条公式普遍成立？",
    choices={
        "A": "P(A∩B)=P(A)×P(B)",
        "B": "P(A∩B)=P(A)+P(B)",
        "C": "P(A∪B)=P(A)×P(B)",
        "D": "P(A∪B)=P(A)+P(B)",
    },
    answer="A",
    concept_choices=("B", "C", "D"),
    calculation_choices=("A",),
    explanation_concept="同时命中且两次投篮独立，命中概率相乘得 0.6×0.5=0.3。",
    explanation_calculation="公式选对了：0.6×0.5=0.3。再检查乘法或输入是否准确。",
    hint="先区分两人都命中和至少一人命中。",
    evidence_tokens=("独立", "P(A∩B)"),
    review_note="区分公式选择错误与计算错误。",
)

_C2_G3 = PilotGroup(
    id="c2-g3",
    concept_id="independence_mutually_exclusive",
    first=_q(
        id="c2-g3-first",
        concept_id="independence_mutually_exclusive",
        group_id="c2-g3",
        role="first",
        stem="甲、乙两人各投篮一次，命中事件独立，命中率分别为 0.6 和 0.5。两人都命中的概率是多少？",
        choices={"A": "0.3", "B": "0.2", "C": "0.4", "D": "0.8"},
        answer="A",
        distractor_reasons={
            "B": "neither_event",
            "C": "complement_marginal",
            "D": "union_instead_of_intersection",
        },
        explanation="独立事件同时发生：P(甲中且乙中)=0.6×0.5=0.3。",
        hint="「都命中」对应同时发生，先区分同时命中和至少一人命中。",
        evidence_tokens=("独立", "P(A∩B)"),
        review_note="两人都命中为 0.3。B 两人都未命中，C 甲未命中，D 至少一人命中。",
        followup=_C2_G3_FOLLOWUP,
    ),
    new=_q(
        id="c2-g3-new",
        concept_id="independence_mutually_exclusive",
        group_id="c2-g3",
        role="new",
        stem="已知事件 A、B 相互独立，P(A)=0.4，P(B)=0.7。A 与 B 同时发生的概率是多少？",
        choices={"A": "0.28", "B": "0.42", "C": "0.82", "D": "0.30"},
        answer="A",
        distractor_reasons={
            "B": "only_second_event",
            "C": "union_instead_of_intersection",
            "D": "probability_difference",
        },
        explanation="独立事件同时发生：P(A∩B)=P(A)×P(B)=0.4×0.7=0.28。",
        hint="先把同时发生写成事件符号，再利用独立性。",
        evidence_tokens=("独立", "P(A∩B)"),
        review_note="交集为 0.28。B 仅 B 事件发生，C 至少发生一个，D 为两概率之差。",
    ),
    delayed=_q(
        id="c2-g3-delayed",
        concept_id="independence_mutually_exclusive",
        group_id="c2-g3",
        role="delayed",
        stem="理想串联电路只有两个开关，闭合事件相互独立，概率分别为 0.8 和 0.9。电路导通当且仅当两个开关都闭合，导通概率是多少？",
        choices={"A": "0.72", "B": "0.02", "C": "0.98", "D": "0.10"},
        answer="A",
        distractor_reasons={
            "B": "neither_event",
            "C": "union_instead_of_intersection",
            "D": "complement_marginal",
        },
        explanation="串联需要两个独立开关同时闭合：0.8×0.9=0.72。",
        hint="串联导通要求两个开关都闭合，对应独立事件同时发生。",
        evidence_tokens=("独立", "P(A∩B)"),
        review_note="两个都闭合为 0.72。B 两个都断开，C 至少一个闭合，D 为第二个开关断开的概率。",
        delayed_difference="从投篮/抽象概率改为串联电路情境，要求把「都闭合才导通」转成独立事件交事件。",
    ),
    variants=(
        _q(
            id="c2-g3-var-a",
            concept_id="independence_mutually_exclusive",
            group_id="c2-g3",
            role="variant",
            stem="事件 A、B 独立，P(A)=0.5，P(B)=0.2。A 与 B 同时发生的概率是多少？",
            choices={"A": "0.10", "B": "0.40", "C": "0.60", "D": "0.30"},
            answer="A",
            distractor_reasons={
                "B": "neither_event",
                "C": "union_instead_of_intersection",
                "D": "probability_difference",
            },
            explanation="P(A∩B)=0.5×0.2=0.1。",
            hint="先明确所求是交集还是并集。",
            evidence_tokens=("独立", "P(A∩B)"),
            review_note="交集为 0.10。B 两者都未发生，C 至少发生一个，D 为两概率之差。",
        ),
        _q(
            id="c2-g3-var-b",
            concept_id="independence_mutually_exclusive",
            group_id="c2-g3",
            role="variant",
            stem="事件 A、B 独立，P(A)=1/3，P(B)=3/4。A 与 B 同时发生的概率是多少？",
            choices={"A": "1/4", "B": "1/6", "C": "1/9", "D": "1/12"},
            answer="A",
            distractor_reasons={
                "B": "neither_event",
                "C": "squared_marginal",
                "D": "only_first_event",
            },
            explanation="P(A∩B)=1/3×3/4=1/4。",
            hint="先把两个事件同时发生写成集合关系。",
            evidence_tokens=("独立", "P(A∩B)"),
            review_note="交集为 1/4。B 两者都未发生，C 重复乘 P(A)，D 仅 A 事件发生。",
        ),
    ),
)

GROUPS: tuple[PilotGroup, ...] = (
    _C1_G1,
    _C1_G2,
    _C1_G3,
    _C2_G1,
    _C2_G2,
    _C2_G3,
)

GROUPS_BY_ID: dict[str, PilotGroup] = {group.id: group for group in GROUPS}


def groups_for_concept(concept_id: str) -> list[PilotGroup]:
    return [group for group in GROUPS if group.concept_id == concept_id]


def question_by_id(question_id: str) -> PilotQuestion | None:
    for group in GROUPS:
        for item in (group.first, group.new, group.delayed, *group.variants):
            if item.id == question_id:
                return item
    return None


def group_for_question(question_id: str) -> PilotGroup | None:
    for group in GROUPS:
        if question_id in {
            group.first.id,
            group.new.id,
            group.delayed.id,
            *(variant.id for variant in group.variants),
        }:
            return group
    return None


def concept_question_ids(concept_id: str) -> set[str]:
    ids: set[str] = set()
    for group in groups_for_concept(concept_id):
        ids.update({group.first.id, group.new.id, group.delayed.id})
        ids.update(variant.id for variant in group.variants)
        if group.first.followup is not None:
            ids.add(group.first.followup.id)
    return ids


__all__ = [
    "CONCEPTS",
    "CONCEPT_IDS",
    "DEMO_CONCEPT_ID",
    "DEMO_GROUP_ID",
    "GROUPS",
    "GROUPS_BY_ID",
    "Followup",
    "PilotGroup",
    "PilotQuestion",
    "concept_question_ids",
    "group_for_question",
    "groups_for_concept",
    "question_by_id",
]
