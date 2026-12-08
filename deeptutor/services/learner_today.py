"""What today looks like for one student, across all their courses.

The page aggregates only what the student can act on: work still in progress,
deadlines that exist, and review progress that is backed by confirmed courseware
points. Nothing is inferred from silence — a course with no syllabus date shows
no date, and a course with no parsed material shows no progress figure.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .course_materials import get_course_material_service
from .course_materials.types import (
    KP_CONFIRMED,
    MATERIAL_FAILED,
    MATERIAL_INTERRUPTED,
    MATERIAL_PARSING,
    MATERIAL_PARTIAL,
    MATERIAL_QUEUED,
    MATERIAL_READY,
)
from .courses import get_course_service
from .task_board import get_task_board_store
from .workspace.context import current_workspace_id

READABLE_MATERIALS = (MATERIAL_READY, MATERIAL_PARTIAL)
PROCESSING_MATERIALS = (MATERIAL_QUEUED, MATERIAL_PARSING)
UNREADABLE_MATERIALS = (MATERIAL_FAILED, MATERIAL_INTERRUPTED)


def resolve_zone(name: str | None) -> ZoneInfo:
    """The student's zone, falling back to the machine's own."""

    if name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    local = datetime.now().astimezone().tzinfo
    return local if isinstance(local, ZoneInfo) else ZoneInfo("UTC")


def _due_date(value: str | None, zone: Any | None = None) -> date | None:
    """The calendar day a stored deadline falls on, in the student's zone.

    A deadline is stored in UTC; ``23:59`` in New York is the next UTC day, and
    taking the UTC date would show it one day late. Date-only values (exam
    dates) have no zone and are read as written.
    """

    if not value:
        return None
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    if parsed.tzinfo is not None and zone is not None:
        parsed = parsed.astimezone(zone)
    return parsed.date()


def _field(unit: Any, name: str) -> Any:
    """Syllabus units arrive as dataclasses from the course service and as plain
    rows from tests and exports; read either without caring which."""

    if isinstance(unit, dict):
        return unit.get(name)
    return getattr(unit, name, None)


def _upcoming_exam(units: list[Any], today: date) -> dict[str, Any] | None:
    dated = []
    for unit in units or []:
        when = _due_date(str(_field(unit, "exam_date") or ""))
        if when is not None and when >= today:
            dated.append((when, unit))
    if not dated:
        return None
    when, unit = min(dated, key=lambda row: row[0])
    weight = _field(unit, "weight")
    return {
        "unit_id": str(_field(unit, "id") or ""),
        "title": str(_field(unit, "title") or ""),
        "date": when.isoformat(),
        "days": (when - today).days,
        "weight": float(weight)
        if isinstance(weight, (int, float)) and not isinstance(weight, bool)
        else None,
    }


def _point_progress(materials: list[Any]) -> dict[str, int] | None:
    total = confirmed = 0
    for material in materials:
        if material.status not in READABLE_MATERIALS:
            continue
        for point in material.knowledge_points:
            total += 1
            if point.status == KP_CONFIRMED:
                confirmed += 1
    if total == 0:
        return None
    return {"total": total, "confirmed": confirmed, "to_review": total - confirmed}


def _material_state(materials: list[Any]) -> dict[str, int]:
    """The whole upload set, not only the readable slice — an upload that is
    still parsing or that never yielded text is a state the student can act on,
    and hiding it next to a readable count reads as "nothing to fix"."""

    return {
        "total": len(materials),
        "readable": len([m for m in materials if m.status in READABLE_MATERIALS]),
        "processing": len([m for m in materials if m.status in PROCESSING_MATERIALS]),
        "unreadable": len([m for m in materials if m.status in UNREADABLE_MATERIALS]),
    }


def _course_row(course, cards: list[Any], today: date, zone: Any) -> dict[str, Any]:
    materials_unavailable = False
    try:
        materials = get_course_material_service().list_materials(course.id)
    except Exception:  # pragma: no cover - a broken course must not hide the rest
        materials = []
        materials_unavailable = True
    mine = [
        card
        for card in cards
        if str(getattr(card, "course_id", "") or "") == course.id
        and str(getattr(card, "kind", "")) != "idea"
        and not getattr(card, "archived", False)
        and not getattr(card, "skipped", False)
        and str(getattr(card, "status", "")) != "done"
    ]
    dated = []
    for card in mine:
        when = _due_date(getattr(card, "due_at", None), zone)
        if when is not None:
            dated.append((when, card))
    dated.sort(key=lambda row: row[0])
    due_today = [card.title for when, card in dated if when <= today]
    return {
        "course_id": course.id,
        "name": course.name,
        "color": course.color,
        "status": course.status,
        "points": _point_progress(materials),
        "materials": len([m for m in materials if m.status in READABLE_MATERIALS]),
        "material_state": _material_state(materials),
        "materials_unavailable": materials_unavailable,
        "exam": _upcoming_exam(course.syllabus, today),
        "open_tasks": len(mine),
        "due": [
            {
                "task_id": str(getattr(card, "id", "") or ""),
                "title": card.title,
                "due_at": when.isoformat(),
                "overdue": when < today,
                # The card's version, so Today can reschedule or skip without a
                # second read — and without overwriting an edit made elsewhere.
                "updated_at": str(getattr(card, "updated_at", "") or ""),
            }
            for when, card in dated[:3]
        ],
        "due_today": due_today,
    }


def workspace_open_cards() -> list[Any]:
    """Return the full, actionable task set in the active content workspace."""
    workspace_id = current_workspace_id()
    return [
        card
        for card in get_task_board_store().read().cards
        if (getattr(card, "workspace_id", "") or "") == workspace_id
        and getattr(card, "kind", "") != "idea"
        and not getattr(card, "archived", False)
        and not getattr(card, "skipped", False)
        and getattr(card, "status", "") != "done"
    ]


def build_today(tz: str | None = None, *, now: datetime | None = None) -> dict[str, Any]:
    """Aggregate the student's own courses for the calendar day in their zone."""

    zone = resolve_zone(tz)
    moment = (now or datetime.now(zone)).astimezone(zone)
    today = moment.date()
    courses = [
        course for course in get_course_service().list_courses() if course.status != "archived"
    ]
    cards = workspace_open_cards()
    rows = [_course_row(course, cards, today, zone) for course in courses]
    rows.sort(
        key=lambda row: (
            row["exam"] is None,
            row["exam"]["date"] if row["exam"] else "",
            row["name"],
        )
    )
    return {
        "today": today.isoformat(),
        "timezone": str(zone),
        "courses": rows,
        "totals": {
            "courses": len(rows),
            "open_tasks": sum(row["open_tasks"] for row in rows),
            "due_today": sum(len(row["due_today"]) for row in rows),
            "to_review": sum((row["points"] or {}).get("to_review", 0) for row in rows),
            "exams_this_week": sum(1 for row in rows if row["exam"] and row["exam"]["days"] <= 7),
        },
        "window": {
            "starts": today.isoformat(),
            "ends": (today + timedelta(days=7)).isoformat(),
        },
    }
