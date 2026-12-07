"""Read-only agenda for one content workspace, independent of the model."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
from typing import Any

from .courses import get_course_service
from .learner_today import _course_row, _due_date, resolve_zone, workspace_open_cards
from .manual_study.store import get_manual_study_store
from .practice.storage import PracticeStore
from .session import get_sqlite_session_store
from .workspace.context import current_workspace_id

logger = logging.getLogger(__name__)


def build_agenda(tz: str | None = None, *, now: datetime | None = None) -> dict[str, Any]:
    zone = resolve_zone(tz)
    moment = (now or datetime.now(zone)).astimezone(zone)
    today = moment.date()
    sunday = today + timedelta(days=6 - today.weekday())
    courses = tasks = practice = manual = None
    try:
        courses = {row.id: row for row in get_course_service().list_courses()}
    except Exception:
        logger.exception("Could not read agenda courses")
    try:
        cards = workspace_open_cards()
        tasks = []
        for card in cards:
            course_id = card.course_id or ""
            course = courses.get(course_id) if courses is not None else None
            if course is not None and course.status == "archived":
                continue
            when = _due_date(card.due_at, zone)
            tasks.append(
                {
                    "id": card.id,
                    "title": card.title,
                    "course_id": course_id if course is not None else "",
                    "course_name": course.name if course is not None else "",
                    "due": when.isoformat() if when else None,
                    "due_at": card.due_at,
                    "overdue": when is not None and when < today,
                    "due_today": when == today,
                    "this_week": when is not None and today <= when <= sunday,
                    "status": card.status,
                    "next_action": card.next_action,
                    "updated_at": card.updated_at,
                }
            )
        tasks.sort(
            key=lambda row: (
                not row["overdue"],
                row["due"] or "9999",
                row["due_at"] or "",
                row["title"],
                row["id"],
            )
        )
    except Exception:
        logger.exception("Could not read agenda tasks")
        cards = []
        tasks = None
    try:
        summary = PracticeStore(get_sqlite_session_store().db_path).overview(str(zone))
        practice = {key: summary[key] for key in ("due", "total", "reviewed_today")}
    except Exception:
        logger.exception("Could not read native practice agenda")
    try:
        summary = get_manual_study_store().summary(str(zone), now=moment.timestamp())["stats"]
        manual = {"due": summary["due_count"], "total": summary["exercise_count"]}
    except Exception:
        logger.exception("Could not read manual practice agenda")

    course_rows = None if courses is None else []
    if courses is not None:
        for course in courses.values():
            if course.status == "archived":
                continue
            row = _course_row(course, cards, today, zone)
            course_rows.append(
                {
                    "id": course.id,
                    "name": course.name,
                    "points": row["points"],
                    "materials_unavailable": row["materials_unavailable"],
                    "exam": row["exam"],
                    "open_tasks": row["open_tasks"] if tasks is not None else None,
                }
            )
        course_rows.sort(
            key=lambda row: (row["exam"] is None, (row["exam"] or {}).get("date", ""), row["name"])
        )

    return {
        "workspace_id": current_workspace_id(),
        "today": today.isoformat(),
        "week_ends": sunday.isoformat(),
        "timezone": str(zone),
        "courses": course_rows,
        "tasks": tasks,
        "practice": practice,
        "manual_practice": manual,
    }
