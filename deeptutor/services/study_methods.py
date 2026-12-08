"""Account-owned learning preferences, separate from materials and mastery evidence."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, StringConstraints
from typing_extensions import Annotated

from deeptutor.multi_user.paths import get_account_path_service
from deeptutor.services.file_io import atomic_write_json
from deeptutor.services.study_backup.locking import study_data_lock

SubjectFamily = Literal["general", "stem", "humanities"]
TeachingStyle = Literal["explain", "hint", "independent", "socratic", "exam", "feynman"]
MistakeReason = Literal["concept", "condition", "calculation", "unit", "interpretation"]
MethodText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
STUDY_METHODS_SETTINGS = "studio-study-methods"


class ReflectionEvidence(BaseModel):
    suggestion_id: str
    week_start: date
    reason: MistakeReason
    count: int = Field(ge=1)


class StudyMethodCard(BaseModel):
    id: str
    text: MethodText
    subject_family: SubjectFamily
    created_at: datetime
    updated_at: datetime
    revision: int = 1
    evidence: ReflectionEvidence | None = None


class StudyMethods(BaseModel):
    teaching_style: TeachingStyle = "explain"
    cards: list[StudyMethodCard] = Field(default_factory=list)


class StudyMethodConflict(ValueError):
    pass


def _methods_file() -> Path:
    return get_account_path_service().get_settings_file(STUDY_METHODS_SETTINGS)


def _load(path: Path) -> StudyMethods:
    try:
        return StudyMethods.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return StudyMethods()


def get_study_methods() -> StudyMethods:
    return _load(_methods_file())


def change_teaching_style(style: TeachingStyle) -> StudyMethods:
    path = _methods_file()
    with study_data_lock(path.parent):
        methods = _load(path)
        methods.teaching_style = style
        atomic_write_json(path, methods.model_dump(mode="json"))
    return methods


def create_method_card(
    text: str, subject_family: SubjectFamily, *, evidence: ReflectionEvidence | None = None
) -> StudyMethodCard:
    path = _methods_file()
    with study_data_lock(path.parent):
        methods = _load(path)
        card_id = f"review-{evidence.suggestion_id}" if evidence else uuid4().hex
        for saved in methods.cards:
            if saved.id == card_id:
                return saved
        if len(methods.cards) >= 100:
            raise StudyMethodConflict("Remove a method card before adding another.")
        now = datetime.now(timezone.utc)
        card = StudyMethodCard(
            id=card_id,
            text=text,
            subject_family=subject_family,
            created_at=now,
            updated_at=now,
            evidence=evidence,
        )
        methods.cards.insert(0, card)
        atomic_write_json(path, methods.model_dump(mode="json"))
        return card


def _card_at(methods: StudyMethods, card_id: str, revision: int) -> tuple[int, StudyMethodCard]:
    for position, card in enumerate(methods.cards):
        if card.id == card_id:
            if card.revision != revision:
                raise StudyMethodConflict("This card changed. Reload it before saving.")
            return position, card
    raise LookupError("This method card was not found.")


def update_method_card(
    card_id: str,
    revision: int,
    text: str,
    subject_family: SubjectFamily,
) -> StudyMethodCard:
    path = _methods_file()
    with study_data_lock(path.parent):
        methods = _load(path)
        position, old = _card_at(methods, card_id, revision)
        card = StudyMethodCard.model_validate(
            {
                **old.model_dump(),
                "text": text,
                "subject_family": subject_family,
                "revision": revision + 1,
                "updated_at": datetime.now(timezone.utc),
            }
        )
        methods.cards[position] = card
        atomic_write_json(path, methods.model_dump(mode="json"))
        return card


def delete_method_card(card_id: str, revision: int) -> None:
    path = _methods_file()
    with study_data_lock(path.parent):
        methods = _load(path)
        position, _ = _card_at(methods, card_id, revision)
        del methods.cards[position]
        atomic_write_json(path, methods.model_dump(mode="json"))


def method_preferences_for_subject(
    subject_family: str, *, limit: int = 4, methods: StudyMethods | None = None
) -> list[str]:
    """A few learner-authored rules for this subject, followed by general rules."""
    cards = [
        card
        for card in (methods or get_study_methods()).cards
        if card.subject_family in {subject_family, "general"}
    ]
    cards.sort(
        key=lambda card: (card.subject_family == subject_family, card.updated_at), reverse=True
    )
    return [card.text for card in cards[: max(0, min(limit, 8))]]


def export_study_methods(*, skill: bool) -> str:
    methods = get_study_methods()
    contents = [
        "# My study methods",
        "",
        f"Preferred teaching style: `{methods.teaching_style}`",
        "",
    ]
    families = {
        "general": "General",
        "stem": "STEM",
        "humanities": "Humanities and social sciences",
    }
    for family, title in families.items():
        matching = [
            "- " + " ".join(card.text.splitlines())
            for card in methods.cards
            if card.subject_family == family
        ]
        if matching:
            contents.extend([f"## {title}", "", *matching, ""])
    header = (
        "---\nname: my-study-methods\ndescription: Learner-confirmed preferences for tutoring and review.\n---\n\n"
        if skill
        else ""
    )
    return header + "\n".join(contents).rstrip() + "\n"
