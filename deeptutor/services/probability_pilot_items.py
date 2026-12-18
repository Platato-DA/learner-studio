"""Versioned option identities and the saved presentation of a pilot question."""

from __future__ import annotations

from dataclasses import replace
import hashlib
from secrets import SystemRandom, token_hex
from typing import Any

from deeptutor.services.probability_pilot_bank import (
    GROUPS,
    Followup,
    PilotGroup,
    PilotQuestion,
    groups_for_concept,
    question_by_id,
)
from deeptutor.services.probability_pilot_english import ENGLISH, English

BANK_VERSION = 2
# These v1 questions lacked a sampling or circuit assumption, had a changed
# answer, or admitted a misleading second verdict. Retain the original receipt
# but never treat it as new evidence, or grade a pending v1 answer against v2.
RETIRED_V1 = frozenset(
    {
        "c1-g1-delayed",
        "c1-g3-delayed",
        "c2-g1-var-b",
        "c2-g2-var-b",
        "c2-g2-first",
        "c2-g2-new",
        "c2-g2-delayed",
        "c2-g3-delayed",
        "c1-g2-followup",
        "c1-g3-followup",
    }
)
# Continue the original example in its saved order, including the three
# distractors whose meanings changed. Elsewhere, preserve completed receipts
# but never grade a pending old label against replacement choices.
_V1_OPTIONS = {
    "c1-g1-first": {"D": "16/40 = 2/5"},
    "c1-g1-new": {"C": "12/50 = 6/25", "D": "8/50 = 4/25"},
}
_V1_FEEDBACK = {
    "c1-g1-first": {"D": "你算的是全班参加社团的比例，请核对题目要求的事件。"},
    "c1-g1-new": {
        "C": "12/50 是全部作业中获优秀的比例，请先限定抽取范围。",
        "D": "8/50 没有用「已知获优秀」缩小范围。",
    },
}
_V1_FEEDBACK_EN = {
    "c1-g1-first": {
        "D": "That is the proportion of the class in the club. Check the event being asked about."
    },
    "c1-g1-new": {
        "C": "12/50 gives the proportion of excellent work among all assignments.",
        "D": "8/50 uses the whole set without applying the condition.",
    },
}
Item = PilotQuestion | Followup
_FOLLOWUPS = {g.first.followup.id: g.first.followup for g in GROUPS if g.first.followup}


def bank_item(item_id: str, version: int = BANK_VERSION) -> Item | None:
    question = question_by_id(item_id)
    if question is None:
        return _FOLLOWUPS.get(item_id)
    if version == 1 and item_id in _V1_OPTIONS:
        return replace(
            question,
            choices={**question.choices, **_V1_OPTIONS[item_id]},
            choice_feedback={**question.choice_feedback, **_V1_FEEDBACK[item_id]},
        )
    return question


def english_item(item_id: str, version: int) -> English:
    english = ENGLISH[item_id]
    if version == 1 and item_id in _V1_FEEDBACK_EN:
        return replace(english, feedback={**english.feedback, **_V1_FEEDBACK_EN[item_id]})
    return english


def retired(record: dict[str, Any]) -> bool:
    version = record.get("question_version", 1)
    if version == BANK_VERSION:
        return False
    if version != 1 or record.get("item_id") in RETIRED_V1:
        return True
    if record.get("stage") in {"diagnostic", "followup", "new", "delayed"}:
        item_id = record.get("item_id")
        return item_id not in _V1_OPTIONS and item_id != "c1-g1-followup"
    return False


def choice_id(item: Item, key: str) -> str:
    # Stable across shuffles and translations. Do not expose a canonical
    # letter (the authoring order is deliberately not a student-facing key).
    return hashlib.sha256(f"{item.id}/{key}/{item.choices[key]}".encode()).hexdigest()[:24]


def new_orders(doc: dict[str, Any], group: PilotGroup) -> dict[str, str]:
    """Balance positions across groups without predicting or penalising guesses.

    Each group draws its fresh exercises from two positions. The delayed
    problem uses a different position. Randomize the four positions once per
    course/concept, and persist every permutation, including distractors.
    """
    rng = SystemRandom()
    if "positions" not in doc:
        doc["positions"] = rng.sample(range(4), 4)
    positions = doc["positions"]
    index = groups_for_concept(group.concept_id).index(group)
    practice = [positions[index], positions[(index + 1) % 4]]
    practice.extend(rng.choices(practice, k=len(group.variants) - 1))
    rng.shuffle(practice)
    orders = {}

    def add(item: Item, position: int) -> None:
        others = [key for key in item.choices if key != item.answer]
        rng.shuffle(others)
        others.insert(position, item.answer)
        orders[item.id] = "".join(others)

    add(group.first, positions[(index + 3) % 4])
    if group.first.followup:
        add(group.first.followup, rng.randrange(len(group.first.followup.choices)))
    for item, position in zip((group.new, *group.variants), practice, strict=True):
        add(item, position)
    add(group.delayed, positions[(index + 2) % 4])
    return orders


def order_for(active: dict[str, Any], item: Item) -> dict[str, str]:
    order = active.get("orders", {}).get(item.id)
    if order is None and active.get("question_version", 1) == 1:
        order = "".join(item.choices)  # A v1 tab already saw this order.
    if not isinstance(order, str) or sorted(order) != sorted(item.choices):
        raise ValueError("Invalid stored option order")
    return dict(zip(item.choices, order, strict=True))


def reset_input(active: dict[str, Any]) -> None:
    """Invalidate in-flight saves even when revocation returns to the same id."""
    active.update(
        presentation_id=token_hex(12),
        draft="",
        selected_choice=None,
        draft_revision=0,
        draft_writer=None,
        draft_sequence=0,
        writer_base=0,
    )


def present_item(active: dict[str, Any], item: Item, hint_mode: str | None) -> dict[str, object]:
    order = order_for(active, item)
    english = english_item(item.id, active.get("question_version", 1))
    shown = hint_mode == "answer"
    choices_en = english.choices or item.choices
    answer = next(label for label, key in order.items() if key == item.answer)
    explanation = item.explanation if isinstance(item, PilotQuestion) else item.explanation_concept
    return {
        "id": item.id,
        "kind": "choice",
        "role": active["stage"],
        "concept_id": active["concept_id"],
        "group_id": active["group_id"],
        "version": active.get("question_version", 1),
        "stem": item.stem,
        "stem_en": english.stem,
        "choices": [
            {
                "id": choice_id(item, key),
                "label": label,
                "text": item.choices[key],
                "text_en": choices_en[key],
            }
            for label, key in order.items()
        ],
        "allows_uncertain": True,
        "hint": item.hint if hint_mode else None,
        "hint_en": english.hint if hint_mode else None,
        "answer_revealed": shown,
        "answer": answer if shown else None,
        "answer_text": item.choices[item.answer] if shown else None,
        "answer_text_en": choices_en[item.answer] if shown else None,
        "explanation": explanation if shown else None,
        "explanation_en": english.explanation if shown else None,
    }
