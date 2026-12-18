"""Every pilot question is original and checked with exact rational arithmetic."""

from __future__ import annotations

from fractions import Fraction
from itertools import product
import re

import pytest

from deeptutor.services.probability_pilot_bank import (
    CONCEPT_IDS,
    CONCEPTS,
    DEMO_CONCEPT_ID,
    DEMO_GROUP_ID,
    GROUPS,
    GROUPS_BY_ID,
    Followup,
    PilotQuestion,
    groups_for_concept,
    question_by_id,
)


def _questions() -> list[PilotQuestion]:
    items: list[PilotQuestion] = []
    for group in GROUPS:
        items.extend([group.first, group.new, group.delayed, *group.variants])
    return items


def _fraction(text: str) -> Fraction:
    return Fraction(text.strip())


_NUMBER = re.compile(r"^\s*(-?\d+(?:\.\d+)?)(?:\s*/\s*(\d+(?:\.\d+)?))?")


def _leading_number(choice_text: str) -> Fraction | None:
    match = _NUMBER.match(choice_text)
    if match is None:
        return None
    numerator = Fraction(match.group(1))
    if match.group(2) is None:
        return numerator
    return numerator / Fraction(match.group(2))


def _equation_ok(choice_text: str) -> tuple[bool, str]:
    parts = choice_text.split("=")
    if len(parts) < 2:
        return True, ""
    try:
        left = _fraction(parts[0])
        right = _fraction(parts[1])
    except (ValueError, ZeroDivisionError):
        return True, ""
    return left == right, f"{choice_text} ({left} != {right})"


#: Hand-checked values for every numeric question.  The check below compares
#: the keyed choice, every numeric distractor and the stated equality with
#: fractions.Fraction rather than trusting the strings written in the bank.
NUMERIC_ANSWERS: dict[str, str] = {
    "c1-g1-first": "5/8",
    "c1-g1-new": "2/3",
    "c1-g1-delayed": "3/4",
    "c1-g1-var-a": "2/5",
    "c1-g1-var-b": "5/8",
    "c1-g2-first": "2/3",
    "c1-g2-new": "4/7",
    "c1-g2-delayed": "3/7",
    "c1-g2-var-a": "11/18",
    "c1-g2-var-b": "9/16",
    "c1-g3-first": "4/5",
    "c1-g3-new": "3/4",
    "c1-g3-delayed": "12/17",
    "c1-g3-var-a": "11/15",
    "c1-g3-var-b": "1/2",
    "c2-g3-first": "3/10",
    "c2-g3-new": "7/25",
    "c2-g3-delayed": "18/25",
    "c2-g3-var-a": "1/10",
    "c2-g3-var-b": "1/4",
}

#: Independence / mutual-exclusivity judgement items choose a claim, not a
#: number; assert the keyed verdict and that the definition arithmetic holds.
JUDGEMENT_ANSWERS: dict[str, bool] = {
    "c2-g1-first": True,
    "c2-g1-new": True,
    "c2-g1-delayed": True,
    "c2-g1-var-a": False,
    "c2-g1-var-b": True,
    "c2-g2-first": False,
    "c2-g2-new": False,
    "c2-g2-delayed": False,
    "c2-g2-var-a": True,
    "c2-g2-var-b": False,
}


def test_each_concept_has_three_reviewed_groups_plus_unseen_variants():
    assert set(CONCEPT_IDS) == set(CONCEPTS)
    for concept_id in CONCEPT_IDS:
        groups = groups_for_concept(concept_id)
        assert len(groups) >= 3
        assert len({group.id for group in groups}) == len(groups)
        for group in groups:
            assert group.concept_id == concept_id
            assert group.first.role == "first"
            assert group.new.role == "new"
            assert group.delayed.role == "delayed"
            assert len(group.variants) >= 2
            assert group.first.followup is not None
            for variant in group.variants:
                assert variant.role == "variant"
                assert variant.id not in {group.first.id, group.new.id, group.delayed.id}
            assert group.delayed.id not in {group.first.id, group.new.id}
            assert group.new.id != group.first.id
            # Delayed recall changes the presentation/direction, not just digits.
            assert group.delayed.delayed_difference.strip()
            assert group.delayed.stem != group.first.stem
            assert group.delayed.stem != group.new.stem
    assert DEMO_CONCEPT_ID in CONCEPT_IDS
    assert DEMO_GROUP_ID in GROUPS_BY_ID
    assert GROUPS_BY_ID[DEMO_GROUP_ID].concept_id == DEMO_CONCEPT_ID


def test_ids_are_unique_and_every_item_is_fully_reviewable():
    items = _questions()
    ids = [item.id for item in items]
    assert len(ids) == len(set(ids))
    assert all(question_by_id(item_id) is not None for item_id in ids)
    for item in items:
        assert item.concept_id in CONCEPTS
        assert item.group_id in GROUPS_BY_ID
        assert item.stem.strip()
        assert item.explanation.strip()
        assert item.hint.strip()
        assert item.review_note.strip()
        assert item.evidence_tokens
        assert item.answer in item.choices
        assert set(item.choices) >= {"A", "B"}
        assert set(item.distractor_reasons) == set(item.choices) - {item.answer}
        assert all(reason.strip() for reason in item.distractor_reasons.values())
        assert all(text.strip() for text in item.choices.values())
        # No duplicate choice wording can make two options secretly identical.
        assert len(set(item.choices.values())) == len(item.choices)
        for label, feedback in item.choice_feedback.items():
            assert label in item.choices and label != item.answer
            assert feedback.strip()


def test_followups_separate_concept_scope_from_calculation_and_are_classified():
    followups: list[Followup] = []
    for group in GROUPS:
        followup = group.first.followup
        assert followup is not None
        followups.append(followup)
        assert followup.id not in {item.id for item in _questions()}
        assert followup.answer in followup.choices
        assert followup.explanation_concept.strip()
        assert followup.explanation_calculation.strip()
        assert followup.hint.strip()
        assert followup.review_note.strip()
        concept = set(followup.concept_choices)
        calculation = set(followup.calculation_choices)
        assert concept and calculation
        assert concept.isdisjoint(calculation)
        assert concept | calculation <= set(followup.choices)
        # Choosing the right scope while still getting the first question wrong
        # points to a calculation/reading slip; the keyed answer is that branch.
        assert followup.answer in calculation
        assert followup.answer not in concept
        assert followup.explanation_concept != followup.explanation_calculation
    assert len({item.id for item in followups}) == len(followups)


@pytest.mark.parametrize("item_id", list(NUMERIC_ANSWERS))
def test_numeric_answers_and_distractors_hold_as_exact_fractions(item_id: str):
    question = question_by_id(item_id)
    assert question is not None
    expected = _fraction(NUMERIC_ANSWERS[item_id])
    keyed = question.choices[question.answer]
    keyed_value = _leading_number(keyed)
    assert keyed_value == expected, f"{item_id}: {keyed} != {expected}"
    for label, text in question.choices.items():
        ok, detail = _equation_ok(text)
        assert ok, f"{item_id} {label}: {detail}"
        value = _leading_number(text)
        if value is None:
            continue
        if label == question.answer:
            assert value == expected
        else:
            assert value != expected, f"{item_id} distractor {label} equals the key: {text}"


def test_every_numeric_question_has_a_checked_answer():
    numeric_ids = {
        item.id
        for item in _questions()
        if item.concept_id == "conditional_denominator" or item.group_id == "c2-g3"
    }
    assert numeric_ids == set(NUMERIC_ANSWERS)


def test_judgement_items_state_the_verdict_and_use_independence_arithmetic():
    assert {item.id for item in _questions() if item.group_id in {"c2-g1", "c2-g2"}} == set(
        JUDGEMENT_ANSWERS
    )
    for item_id, independent in JUDGEMENT_ANSWERS.items():
        question = question_by_id(item_id)
        assert question is not None
        keyed = question.choices[question.answer]
        assert keyed.startswith("独立" if independent else "不独立"), (item_id, keyed)
        if independent:
            assert "=" in keyed
            assert "×" in keyed or "P(A∩B)" in keyed
            assert "独立" in question.explanation
            assert "P(A∩B)" in question.explanation or "P(A)×P(B)" in question.explanation
        else:
            assert "互斥" in question.stem or "互斥" in keyed or "P(A∩B)" in keyed
            assert "P(A∩B)" in keyed
            assert "不独立" in question.explanation
        for reason in question.distractor_reasons.values():
            assert re.fullmatch(r"[a-z_]+", reason)


def test_exact_definition_arithmetic_for_key_independence_items():
    # c2-g1-first: die even (3/6) and >4 (2/6) -> intersection {6} = 1/6.
    assert Fraction(3, 6) * Fraction(2, 6) == Fraction(1, 6)
    # c2-g2-first: rolling 1 and rolling 2 are disjoint: 0 != 1/6 * 1/6.
    assert Fraction(0, 1) != Fraction(1, 6) * Fraction(1, 6)
    # c2-g3-first: two independent shooters both hit: 0.6 * 0.5 = 0.3.
    assert _fraction("0.6") * _fraction("0.5") == Fraction(3, 10)
    # c1-g2-delayed tree: P(online and rush)=3/20, P(rush)=7/20 -> 3/7.
    online_rush = Fraction(6, 10) * Fraction(25, 100)
    store_rush = Fraction(4, 10) * Fraction(50, 100)
    assert online_rush == Fraction(3, 20)
    assert store_rush == Fraction(1, 5)
    assert online_rush / (online_rush + store_rush) == Fraction(3, 7)
    assert Fraction(15, 15 + 5) == Fraction(3, 4) != Fraction(15, 15 + 9)
    # c1-g3-delayed two boxes: the reverse conditional must give a different value.
    from_a = Fraction(1, 2) * Fraction(3, 5)
    from_b = Fraction(1, 2) * Fraction(1, 4)
    assert from_a / (from_a + from_b) == Fraction(12, 17) != Fraction(3, 5)


def test_required_originals_carry_the_specific_misconception_distractors():
    first = question_by_id("c1-g1-first")
    assert first is not None
    assert "10/40" in first.choices["A"]
    assert first.distractor_reasons["A"] == "denominator_unconditional"
    assert first.choices[first.answer].startswith("10/16 = 5/8")
    assert first.followup is not None and "全班" in first.followup.stem

    new = question_by_id("c1-g1-new")
    assert new is not None
    assert "8/20" in new.choices["A"]
    assert new.distractor_reasons["A"] == "reverse_condition"
    assert new.choices[new.answer].startswith("8/12 = 2/3")
    assert new.choice_feedback["A"].strip()

    independent = question_by_id("c2-g1-first")
    assert independent is not None
    assert independent.answer == "A" and independent.choices["A"].startswith("独立")
    assert independent.distractor_reasons["B"] == "mutual_exclusive_confusion"

    exclusive = question_by_id("c2-g2-first")
    assert exclusive is not None
    assert exclusive.answer == "A" and exclusive.choices["A"].startswith("不独立")
    assert exclusive.distractor_reasons["B"] == "mutual_exclusive_means_independent"

    # The 50-homework item is the new question for the demo group.
    assert GROUPS_BY_ID[DEMO_GROUP_ID].new.id == "c1-g1-new"
    assert "50 份作业" in GROUPS_BY_ID[DEMO_GROUP_ID].new.stem


def test_english_and_chinese_share_complete_options_and_exact_values():
    from deeptutor.services.probability_pilot_english import ENGLISH

    items = [*_questions(), *(group.first.followup for group in GROUPS)]
    assert set(ENGLISH) == {item.id for item in items}
    for item in items:
        english = ENGLISH[item.id]
        assert english.stem and english.hint and english.explanation
        if isinstance(item, Followup):
            assert english.check
            assert set(item.calculation_choices) == {item.answer}
            assert set(item.concept_choices) == set(item.choices) - {item.answer}
        else:
            assert set(english.feedback) == set(item.choice_feedback)
        choices = english.choices or item.choices
        assert choices.keys() == item.choices.keys()
        assert len(set(choices.values())) == len(choices)
        assert not re.search(r"[\u4e00-\u9fff]", repr(english) + repr(choices))
        if item.id in NUMERIC_ANSWERS:
            assert [_leading_number(value) for value in choices.values()].count(
                Fraction(NUMERIC_ANSWERS[item.id])
            ) == 1
            assert len(set(map(_leading_number, choices.values()))) == len(choices)
    assert "等可能" in question_by_id("c2-g2-var-b").stem
    assert "等可能" in question_by_id("c2-g1-var-b").stem
    assert "当且仅当" in question_by_id("c2-g3-delayed").stem


@pytest.mark.parametrize(
    "text",
    [
        "Wrong example\nP(ball | club) = 10/16 = 5/8.",
        "This is not a valid example.\nP(ball | club) = 10/16 = 5/8.",
        "P(打球 | 参加社团) = 10/16.\n以上是有问题的式子。",
        "P(ball | club) = 10/16.\nP(ball | club) = 7/16.",
        "For P(X)>0, P(X|Y)=P(X and Y)/P(Y).",
        "For P(B)>0, P(A|B)=P(A and B)/P(B).\nP(A|B) = P(A and B) / P(A).",
        "Independent events satisfy the product rule.\nP(A and B) = P(A)*P(A).",
        "Independent events satisfy P(A and B) = P(A)*P(B).\nP(A and B) = P(A)+P(B).",
        "条件概率的分母是已知事件内的总数。\n以下结论有待确认。\nP(打球|社团)=10/16。",
        "P(ball | club) = 10/16 = 5/8.\nP(ball | club) = 0.4 according to the register.",
        "Do not use this example.\nP(ball | club) = 10/16 = 5/8.",
        "P(A|B) = P(A and B) / P(B).\nP(B)=0.",
        "Independent events satisfy the product rule.",
        "P(ball|club)=10/16.\nThis calculation was done incorrectly.",
        "Conditional probability still narrows the denominator.",
        "Independent events satisfy P(A and B) = P(A) times P(A).",
        "A and B may be mutually exclusive.\nP(A∩B)=P(A)P(B).",
        "下列等式不成立\nP(ball | club) = 10/16 = 5/8.",
        "P(ball | club) = 10/16 = 5/8.\nThis is false.",
        "P(lab | physics) = 10/16 = 5/8.",
        "P(club | ball) = 10/16 = 5/8.",
        "P(ball | club) = 10/16 = 0.4.",
        "P(ball | club) = 10/16 of the semester.",
        "The club meets for a ball game on 10/16.",
        "独立书店与独立学习。已知今天下雨。",
        "Independent study: English literature.",
        "相互独立必然互斥。\nP(A and B)=P(A)*P(B).",
        "P(C | B) = P(B and C)/P(C), for P(C)>0.",
    ],
)
def test_lexical_and_contradictory_matches_are_not_sources(text):
    from deeptutor.services.course_materials.types import PageRecord
    from deeptutor.services.probability_pilot_evidence import find_support

    pages = [PageRecord(1, "available", "text_layer", len(text), text=text)]
    for concept in CONCEPT_IDS:
        assert find_support(pages, concept, groups_for_concept(concept)[0].first) is None


def test_positive_evidence_requires_direction_scope_and_readable_page():
    from deeptutor.services.course_materials.types import PageRecord
    from deeptutor.services.probability_pilot_evidence import find_support

    group = GROUPS_BY_ID["c1-g1"]
    line = "P(English | excellent) = 8/12 = 2/3."
    scan = PageRecord(1, "unavailable", "image_only", len(line), text=line)
    valid = PageRecord(2, "available", "text_layer", len(line), text=line)
    assert not find_support([scan], group.concept_id, group.new)
    assert not find_support([valid], group.concept_id, group.first)
    assert find_support([scan, valid], group.concept_id, group.new) == (2, line, "example")


def test_numeric_blind_guess_does_not_repeat_across_practice_or_retest():
    """A constant answer must not work across sets or its own delayed test."""
    values = []
    for group in groups_for_concept(DEMO_CONCEPT_ID):
        practice = [
            _leading_number(item.choices[item.answer]) for item in (group.new, *group.variants)
        ]
        delayed = _leading_number(group.delayed.choices[group.delayed.answer])
        assert delayed not in practice
        assert delayed != _leading_number(group.first.choices[group.first.answer])
        values.extend(practice)
    assert len(set(values)) == len(values)


@pytest.mark.parametrize("concept", CONCEPT_IDS)
def test_each_fixed_position_misses_a_whole_set_and_cannot_pass_its_retest(concept):
    from deeptutor.services.probability_pilot_items import new_orders, order_for

    for _ in range(20):
        doc = {}
        shared = set("ABCD")
        for group in groups_for_concept(concept):
            active = {"orders": new_orders(doc, group), "question_version": 2}
            practice_positions = set()
            for question in (group.new, *group.variants, group.delayed):
                order = order_for(active, question)
                label = next(k for k, v in order.items() if v == question.answer)
                if question is group.delayed:
                    assert label not in practice_positions
                else:
                    practice_positions.add(label)
            assert len(practice_positions) >= 2
            shared &= practice_positions
        assert not shared


# Joint probability and product computed from the sample spaces in the stems.
# Keep these independent of the option generator and the bank's answer keys.
COMPARISONS = {
    "c2-g1-first": (Fraction(1, 6), Fraction(3, 6) * Fraction(2, 6)),
    "c2-g1-new": (Fraction(1, 10), Fraction(5, 10) * Fraction(2, 10)),
    "c2-g1-var-a": (
        Fraction(1, 2) + Fraction(1, 4) - Fraction(3, 4),
        Fraction(1, 2) * Fraction(1, 4),
    ),
    "c2-g1-var-b": (Fraction(2, 12), Fraction(4, 12) * Fraction(6, 12)),
    "c2-g1-delayed": (Fraction(10, 100), Fraction(40, 100) * Fraction(25, 100)),
    "c2-g2-first": (0, Fraction(1, 6) ** 2),
    "c2-g2-new": (0, Fraction(5, 10) ** 2),
    "c2-g2-var-a": (
        Fraction(3, 10) + Fraction(4, 10) - Fraction(58, 100),
        Fraction(3, 10) * Fraction(4, 10),
    ),
    "c2-g2-var-b": (0, Fraction(1, 30) ** 2),
    "c2-g2-delayed": (0, Fraction(1, 100) * Fraction(3, 100)),
}


@pytest.mark.parametrize("item_id", list(NUMERIC_ANSWERS))
def test_numeric_options_are_plausible_and_consistent_in_both_languages(item_id):
    from deeptutor.services.probability_pilot_english import ENGLISH

    item = question_by_id(item_id)
    for choices in (item.choices, ENGLISH[item_id].choices or item.choices):
        values = [_leading_number(text) for text in choices.values()]
        assert len(set(values)) == 4
        assert all(0 < value < 1 for value in values)
        assert _leading_number(choices[item.answer]) == Fraction(NUMERIC_ANSWERS[item_id])
        formats = [(text.count("/"), text.count("="), text.count(".")) for text in choices.values()]
        assert len(set(formats)) == 1
        assert sum(len(value) == len(choices[item.answer]) for value in choices.values()) >= 2


@pytest.mark.parametrize("item_id", list(COMPARISONS))
def test_check_every_joint_and_product_pair_in_both_languages(item_id):
    from deeptutor.services.probability_pilot_english import ENGLISH

    item = question_by_id(item_id)
    expected = COMPARISONS[item_id]
    for choices, yes, no in (
        (item.choices, "独立", "不独立"),
        (ENGLISH[item_id].choices, "Independent", "Dependent"),
    ):
        pairs = {}
        for key, text in choices.items():
            verdict, joint, product = re.fullmatch(
                r"(\S+) · P\(A∩B\)=([\d./]+), P\(A\)×P\(B\)=([\d./]+)", text
            ).groups()
            pair = Fraction(joint), Fraction(product)
            assert verdict == (yes if pair[0] == pair[1] else no)
            assert all(0 <= value <= 1 for value in pair)
            pairs[key] = pair
        assert len(set(pairs.values())) == 4
        assert [key for key, value in pairs.items() if value == expected] == [item.answer]
        assert sum(left == right for left, right in pairs.values()) == 2
        assert sum(left == 0 for left, _ in pairs.values()) == 2
        assert len({right for _, right in pairs.values()}) == 4
        assert sum(len(value) == len(choices[item.answer]) for value in choices.values()) >= 2


def test_unique_multiplication_sign_and_fixed_rank_do_not_unlock_a_set():
    from deeptutor.services.probability_pilot_english import ENGLISH

    def rank(item):
        if item.id in COMPARISONS:
            values = {key: Fraction(text.rsplit("=", 1)[1]) for key, text in item.choices.items()}
        else:
            values = {key: _leading_number(text) for key, text in item.choices.items()}
        return sorted(set(values.values())).index(values[item.answer])

    assert set(COMPARISONS) == set(JUDGEMENT_ANSWERS)
    for group in GROUPS:
        for item in (group.first, group.first.followup, group.new, *group.variants, group.delayed):
            for choices in (item.choices, ENGLISH[item.id].choices or item.choices):
                assert sum("×" in value for value in choices.values()) != 1, item.id
                assert sum(len(v) == len(choices[item.answer]) for v in choices.values()) >= 2, (
                    item.id
                )
        # A fixed rank among numbers or among candidate products should
        # fail either practice or delayed recall.
        assert rank(group.delayed) not in {rank(item) for item in (group.new, *group.variants)}


@pytest.mark.parametrize(
    "text",
    [
        "Independent events in the city include an arts festival and a book fair.",
        "本章讨论近代历史的几个独立事件。",
        "把两个角色的故事写成相互独立的段落。",
    ],
)
def test_non_math_events_do_not_enable_the_pilot(text):
    from deeptutor.services.course_materials.types import PageRecord
    from deeptutor.services.probability_pilot_evidence import is_probability_material

    page = PageRecord(1, "available", "text_layer", len(text), text=text)
    assert not is_probability_material([page])


def test_adaptive_blind_ranking_cannot_pass_the_numeric_sets():
    def rank(item):
        values = sorted(_leading_number(value) for value in item.choices.values())
        return values.index(Fraction(NUMERIC_ANSWERS[item.id])) + 1

    paths = []
    for group in GROUPS:
        if group.new.id in NUMERIC_ANSWERS:
            practice = tuple(rank(item) for item in (group.new, *group.variants))
            assert len(set(practice)) > 1, group.id
            paths.append((rank(group.first), *practice, rank(group.delayed)))

    assert len(paths) == 4
    # An extreme can be correct. Neither an extreme nor a middle rank should
    # regularly identify the key, even if we sort each practice role separately.
    columns = list(zip(*paths, strict=True))
    assert len(set(columns)) == len(columns)
    for column in columns:
        assert sorted(column) == [1, 2, 3, 4]
    for guesses in product(range(1, 5), repeat=3):
        hits = [
            any(guess == key for guess, key in zip(guesses, row[1:4], strict=True)) for row in paths
        ]
        assert not all(hits), guesses
        if len(set(guesses)) == 1:
            assert not all(hits[:3]), guesses

    # A miss can trigger a retry on a different item. Choosing the other
    # middle rank on that retry, then alternating again, used to clear all four.
    for first in (2, 3):
        retained = []
        for _, *practice, delayed in paths:
            won = next(
                (
                    guess
                    for guess, key in zip((first, 5 - first, first), practice, strict=True)
                    if guess == key
                ),
                None,
            )
            retained.append(won is not None and 5 - won == delayed)
        assert sum(retained) <= 1
        if first == 2:
            assert not any(retained)


def test_smallest_denominator_does_not_unlock_conditional_practice():
    """Choose by the written fractions alone, before reducing or reading the stem."""

    def pick(item):
        def key(label):
            ratio = item.choices[label].split("=")[0].strip()
            numerator, denominator = map(int, ratio.split("/"))
            return denominator, -numerator

        return min(item.choices, key=key) == item.answer

    groups = groups_for_concept(DEMO_CONCEPT_ID)
    direct = [pick(group.new) for group in groups]
    practice = [any(pick(item) for item in (group.new, *group.variants)) for group in groups]
    retained = [
        passed and pick(group.delayed) for passed, group in zip(practice, groups, strict=True)
    ]
    assert not all(direct)
    assert not all(practice)
    assert sum(retained) <= 1


def test_no_blind_transfer_by_verdict_and_relative_product():
    """Ignore the stem, choose a verdict and the smaller/larger of its products."""

    def rule(item):
        choice = item.choices[item.answer]
        verdict = choice.split(" · ")[0]
        products = sorted(
            Fraction(text.rsplit("=", 1)[1])
            for text in item.choices.values()
            if text.split(" · ")[0] == verdict
        )
        assert len(products) == 2
        return verdict == "独立", products.index(Fraction(choice.rsplit("=", 1)[1]))

    paths = []
    for group in GROUPS:
        if group.new.id in COMPARISONS:
            practice = [rule(item) for item in (group.new, *group.variants)]
            paths.append((practice, rule(group.delayed)))

    assert len(paths) == 2
    # After the first success, the actual next step is the delayed question.
    # Try all 4×4×4 practice policies and keeping/flipping each cue overnight.
    options = list(product((False, True), (0, 1)))
    for guesses in product(options, repeat=3):
        for flip_verdict, flip_size in options:
            retained = 0
            for practice, delayed in paths:
                for guess, answer in zip(guesses, practice, strict=True):
                    if guess == answer:
                        next_guess = (guess[0] ^ flip_verdict, guess[1] ^ flip_size)
                        retained += next_guess == delayed
                        break
            assert retained < len(paths), (guesses, flip_verdict, flip_size)
    for practice, _ in paths:
        assert len(set(practice)) == 3
        assert {verdict for verdict, _ in practice} == {True, False}
        assert {size for _, size in practice} == {0, 1}
