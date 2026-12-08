"""Scope each review to real local study events and current plan rows."""

from __future__ import annotations

from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any, get_args
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from deeptutor.multi_user.context import get_current_user
from deeptutor.services.course_practice import get_course_practice_store
from deeptutor.services.courses import StudyCourse, get_course_service
from deeptutor.services.file_io import atomic_write_json
from deeptutor.services.path_service import get_path_service
from deeptutor.services.study_backup.locking import study_data_lock
from deeptutor.services.study_methods import MistakeReason, SubjectFamily
from deeptutor.services.study_pages import list_study_page_attempts
from deeptutor.services.task_board import get_task_board_store
from deeptutor.services.workspace.context import current_workspace_id

_REASONS = set(get_args(MistakeReason))
_ADVICE: dict[str, tuple[str, str]] = {
    "concept": (
        "合上资料，用自己的话解释概念，再举一个反例。",
        "Close the notes, explain the concept in your own words, then give a counterexample.",
    ),
    "condition": (
        "先单列已知条件和待求量，再选方法。",
        "List the given conditions and what you need to find before choosing a method.",
    ),
    "calculation": (
        "把运算写成短步骤，最后用另一种方法复核。",
        "Show the calculation in short steps and check the result another way.",
    ),
    "unit": (
        "动笔前先统一单位，在每一步保留量纲。",
        "Convert to consistent units first and carry the units through each step.",
    ),
    "interpretation": (
        "先用一句话重述题意，再和原题逐项核对。",
        "Restate the question in one sentence, then compare it with the original before answering.",
    ),
}


class StudyDay(BaseModel):
    date: date
    answers: int = 0
    reviews: int = 0


class SyllabusCoverage(BaseModel):
    course_id: str
    course_name: str
    covered: int
    total: int


class MistakeTag(BaseModel):
    attempt_key: str
    course_name: str
    date: date
    answer: str
    expected: str
    reason: MistakeReason | None = None


class ReasonCount(BaseModel):
    reason: MistakeReason
    count: int


class StudySuggestion(ReasonCount):
    id: str
    subject_family: SubjectFamily
    text: dict[str, str]


class Retrospective(BaseModel):
    week_start: date
    week_end: date
    timezone: str
    days: list[StudyDay]
    activity_dates: list[date]
    independent_cleared: int
    independent_attempts: int
    assisted_attempts: int
    unknown_conditions: int
    review_count: int
    # A current plan snapshot. Reschedules replace the old date, so do not
    # represent these rows as a historical due-review denominator.
    due_plan_items: int
    completed_plan_items: int
    coverage: list[SyllabusCoverage]
    reasons: list[ReasonCount]
    untagged_mistakes: int
    mistakes: list[MistakeTag] = Field(default_factory=list)
    suggestions: list[StudySuggestion] = Field(default_factory=list)


@dataclass(frozen=True, slots=True)
class _Answer:
    course: StudyCourse
    date: date
    row: dict[str, Any]
    verdict: str
    key: str


def _record_identity(row: dict, point_id: object) -> tuple[str, str, str]:
    return str(point_id or ""), str(row.get("item_id") or ""), str(row.get("attempt_at") or "")


def _calendar_date(value: object, zone: ZoneInfo) -> date | None:
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value, zone).date()
        if isinstance(value, str):
            stamp = datetime.fromisoformat(value)
            return stamp.astimezone(zone).date() if stamp.tzinfo else stamp.date()
    except (ValueError, OverflowError, OSError):
        pass
    return None


def _table_available(conn: sqlite3.Connection, name: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        is not None
    )


def _practice_event_dates(start: date, end: date, zone: ZoneInfo) -> tuple[list[date], list[date]]:
    """Read manual attempts and archived notebook review events without creating stores."""
    paths = get_path_service()
    after = datetime.combine(start, datetime.min.time(), zone).timestamp()
    before = datetime.combine(end + timedelta(days=1), datetime.min.time(), zone).timestamp()
    manual: list[date] = []
    reviews: list[date] = []
    manual_db = paths.get_workspace_dir() / "manual-study" / "manual-study.sqlite3"
    if manual_db.is_file():
        with closing(sqlite3.connect(f"{manual_db.as_uri()}?mode=ro", uri=True)) as conn:
            if _table_available(conn, "attempts"):
                manual.extend(
                    datetime.fromtimestamp(row[0], zone).date()
                    for row in conn.execute(
                        "SELECT created_at FROM attempts WHERE created_at>=? AND created_at<?",
                        (after, before),
                    )
                )
    notebook_db = paths.get_chat_history_db()
    if notebook_db.is_file():
        with closing(sqlite3.connect(f"{notebook_db.as_uri()}?mode=ro", uri=True)) as conn:
            if all(
                _table_available(conn, table)
                for table in ("practice_review_events", "notebook_entries", "sessions")
            ):
                reviews.extend(
                    datetime.fromtimestamp(row[0], zone).date()
                    for row in conn.execute(
                        """SELECT e.reviewed_at FROM practice_review_events e
                    JOIN notebook_entries n ON n.id=e.entry_id LEFT JOIN sessions s ON s.id=n.session_id
                    WHERE e.reviewed_at>=? AND e.reviewed_at<?
                      AND (n.session_id IS NULL OR (s.id IS NOT NULL AND s.deleted_at IS NULL))""",
                        (after, before),
                    )
                )
    return manual, reviews


def _collect(
    start: date,
    end: date,
    zone: ZoneInfo,
) -> tuple[list[StudyDay], list[StudyCourse], list[_Answer], int]:
    days = {
        start + timedelta(days=i): StudyDay(date=start + timedelta(days=i))
        for i in range((end - start).days + 1)
    }
    courses = get_course_service().list_courses()
    courses_by_id = {course.id: course for course in courses}
    store = get_course_practice_store()
    answers: list[_Answer] = []
    for course in courses:
        # Restores may retain course IDs. Scoped logs are the sole authority
        # even when the same ID also exists in an account's original store.
        rows = store.list_attempts(course.id)
        latest: dict[tuple[str, str, str], int] = {}
        amended: dict[int, str] = {}
        for index, row in enumerate(rows):
            if row.get("review") is not True:
                latest[_record_identity(row, row.get("point_id"))] = index
                continue
            when = _calendar_date(row.get("attempt_at"), zone)
            if when in days:
                days[when].reviews += 1
            previous = row.get("supersedes")
            if isinstance(previous, dict) and row.get("verdict") in ("correct", "incorrect"):
                superseded = latest.get(_record_identity(previous, row.get("point_id")))
                if superseded is not None:
                    amended[superseded] = row["verdict"]
        for index, row in enumerate(rows):
            if row.get("review") is True:
                continue
            when = _calendar_date(row.get("attempt_at"), zone)
            if when not in days:
                continue
            identity = _record_identity(row, row.get("point_id"))
            if not all(identity[1:]):
                continue
            key = hashlib.sha256(
                json.dumps([course.id, *identity, row.get("attempt_id") or index]).encode()
            ).hexdigest()[:32]
            verdict = amended.get(index, str(row.get("verdict") or ""))
            answers.append(_Answer(course, when, row, verdict, key))
            days[when].answers += 1
    for attempt in list_study_page_attempts():
        course = courses_by_id.get(attempt["course_id"])
        when = _calendar_date(attempt["logged_at"], zone)
        if course is None or when not in days:
            continue
        key = hashlib.sha256(
            f"{attempt['study_page_id']}:{attempt['item_id']}".encode()
        ).hexdigest()[:32]
        row = {"assisted": attempt["assisted"], "independent": not attempt["assisted"]}
        answers.append(_Answer(course, when, row, attempt["verdict"], key))
        days[when].answers += 1
    manual, reviews = _practice_event_dates(start, end, zone)
    for when in manual:
        days[when].answers += 1
    for when in reviews:
        days[when].reviews += 1
    return list(days.values()), courses, answers, len(manual)


def _validate_range(start: date, end: date) -> None:
    if (end - start).days not in range(366) or end >= date.max:
        raise ValueError("Choose an ordered date range of at most 366 days.")


def activity_dates(start: date, end: date, zone: ZoneInfo) -> list[date]:
    _validate_range(start, end)
    days, _, _, _ = _collect(start, end, zone)
    return [row.date for row in days if row.answers or row.reviews]


def _tag_file() -> Path:
    return get_path_service().get_workspace_dir() / "study-reflection" / "reasons.json"


def _tags(path: Path) -> dict[str, MistakeReason]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(raw, dict):
        raise RuntimeError("Mistake labels must be stored as an object.")
    return {
        str(key): value
        for key, value in raw.items()
        if isinstance(value, str) and value in _REASONS
    }


def _week_bounds(anchor: date) -> tuple[date, date]:
    start = anchor - timedelta(days=anchor.weekday())
    if start >= date.max - timedelta(days=7):
        raise ValueError("Choose an earlier week.")
    return start, start + timedelta(days=6)


def build_retrospective(week: date | None, zone: ZoneInfo) -> Retrospective:
    start, end = _week_bounds(week or datetime.now(zone).date())
    days, courses, answers, manual_count = _collect(start, end, zone)
    tags = _tags(_tag_file())
    known_reasons: Counter[MistakeReason] = Counter()
    source_counts: Counter[tuple[SubjectFamily, MistakeReason]] = Counter()
    mistakes = []
    untagged = 0
    independent = independent_cleared = assisted = 0
    for answer in answers:
        if answer.row.get("assisted") is True or bool(answer.row.get("assistance")):
            assisted += 1
        elif answer.row.get("independent") is True and answer.verdict in ("correct", "incorrect"):
            independent += 1
            independent_cleared += int(answer.verdict == "correct")
        if answer.verdict != "incorrect":
            continue
        recorded = answer.row.get("mistake_reason")
        reason = tags.get(answer.key) or (
            recorded if isinstance(recorded, str) and recorded in _REASONS else None
        )
        if reason:
            known_reasons[reason] += 1
            source_counts[(answer.course.subject_family, reason)] += 1
        else:
            untagged += 1
        mistakes.append(
            MistakeTag(
                attempt_key=answer.key,
                course_name=answer.course.name,
                date=answer.date,
                answer=str(answer.row.get("answer") or "")[:160],
                expected=str(answer.row.get("expected") or "")[:160],
                reason=reason,
            )
        )

    suggestions = []
    scope = f"{get_current_user().id}:{current_workspace_id()}"
    for (family, reason), count in sorted(
        source_counts.items(), key=lambda item: (-item[1], item[0])
    )[:3]:
        key = hashlib.sha256(
            f"{start}:{end}:{zone}:{family}:{reason}:{count}:{scope}".encode()
        ).hexdigest()[:24]
        zh, en = _ADVICE[reason]
        suggestions.append(
            StudySuggestion(
                id=key, subject_family=family, reason=reason, count=count, text={"en": en, "zh": zh}
            )
        )

    cards = get_task_board_store(migrate_legacy=False).read().cards
    due_now = []
    today = datetime.now(zone).date()
    for card in cards:
        due = _calendar_date(card.due_at, zone)
        if (
            (card.workspace_id or "") == current_workspace_id()
            and card.kind == "exam"
            and due is not None
            and start <= due <= min(end, today)
            and not (card.archived or card.skipped)
        ):
            due_now.append(card)

    return Retrospective(
        week_start=start,
        week_end=end,
        timezone=str(zone),
        days=days,
        activity_dates=[row.date for row in days if row.answers or row.reviews],
        independent_cleared=independent_cleared,
        independent_attempts=independent,
        assisted_attempts=assisted,
        unknown_conditions=len(answers) + manual_count - independent - assisted,
        review_count=sum(day.reviews for day in days),
        due_plan_items=len(due_now),
        completed_plan_items=sum(card.status == "done" for card in due_now),
        coverage=[
            SyllabusCoverage(
                course_id=course.id,
                course_name=course.name,
                covered=sum(unit.covered for unit in course.syllabus),
                total=len(course.syllabus),
            )
            for course in courses
            if course.syllabus and course.status != "archived"
        ],
        reasons=[
            ReasonCount(reason=reason, count=count)
            for reason, count in sorted(known_reasons.items(), key=lambda item: (-item[1], item[0]))
        ],
        untagged_mistakes=untagged,
        mistakes=sorted(mistakes, key=lambda row: (row.reason is not None, -row.date.toordinal()))[
            :30
        ],
        suggestions=suggestions,
    )


def set_mistake_reason(week: date, zone: ZoneInfo, attempt_key: str, reason: MistakeReason) -> None:
    start, end = _week_bounds(week)
    path = _tag_file()
    with study_data_lock(path.parent.parent):
        _, _, answers, _ = _collect(start, end, zone)
        if not any(
            answer.key == attempt_key and answer.verdict == "incorrect" for answer in answers
        ):
            raise LookupError("This practice mistake is no longer in view.")
        tags = _tags(path)
        tags[attempt_key] = reason
        atomic_write_json(path, tags)
