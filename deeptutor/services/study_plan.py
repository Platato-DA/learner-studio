"""An explainable review plan for one course — a proposal, never a schedule.

The plan answers the one question a student actually asks before an exam: *what
do I do first, and why that?* Every item therefore carries the inputs its rank
was computed from — the syllabus weight, whether anything has measured mastery,
and the page the point came from — so a card can say "考纲权重 40%，掌握度未知，
先做诊断" instead of showing a number nobody can check.

Three rules shape the module:

*Nothing is inferred.* A point without a syllabus weight keeps ``weight``
``None``. A point nobody measured keeps ``mastery`` ``None``. Unknown weights
rank below every known weight rather than being quietly averaged in, because
"equal weight" and "no weight" lead to different study orders and only one of
them is honest.

*Self-report is not measurement.* Confirming a knowledge point records that the
student believes it matters; it does not record that they can do it. The two
facts stay in separate fields: ``diagnosis`` says ``claimed``, ``mastery``
stays ``None`` until exercises produce a number.

*The plan never writes.* It is built from what is already stored, returns plain
data, and is safe to call on every page load: no network, no model, no file
touched.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
import json
from typing import Any

from .course_materials import get_course_material_service
from .course_materials.types import KP_CONFIRMED, KP_STALE, MATERIAL_PARTIAL, MATERIAL_READY
from .courses import get_course_service
from .learner_today import resolve_zone

#: A material is only readable when its pages were actually parsed. ``partial``
#: counts: most real decks lose a few pages and hiding the rest would punish the
#: student for the parser's limits.
READABLE_MATERIALS = (MATERIAL_READY, MATERIAL_PARTIAL)

#: How a point's mastery is known, if at all.
DIAGNOSIS_UNDIAGNOSED = "undiagnosed"
DIAGNOSIS_CLAIMED = "claimed"
DIAGNOSIS_EVIDENCED = "evidenced"

#: The one sentence a course with nothing parsed can honestly say.
NO_MATERIAL_NOTE = "还没有可读的课件"

DEFAULT_DAILY_MINUTES = 25
MIN_DAILY_MINUTES = 5
MAX_DAILY_MINUTES = 240

#: Sort sentinel for "this point's unit has no upcoming exam". Any real day
#: count is smaller, so undated units tie-break after dated ones.
EXAM_FAR_AWAY = 10**6

#: The fields a plan item exposes. Fixed order so the JSON reads the same way on
#: every call and diffing two plans stays trivial.
ITEM_FIELDS: tuple[str, ...] = (
    "point_id",
    "material_id",
    "title",
    "page",
    "page_kind",
    "unit_id",
    "unit_title",
    "weight",
    "mastery",
    "priority",
    "reason",
    "diagnosis",
    "minutes",
    "due",
    "sources",
)


# -- inputs ---------------------------------------------------------------


#: Verdicts that measure a point. ``needs_review`` is deliberately absent: a
#: prose answer no model graded is the student's work, not a measurement.
MEASURED_VERDICTS = frozenset({"correct", "incorrect"})


def mastery_evidence(course_id: str) -> dict[str, Any]:
    """What the practice log measured, per knowledge point, and what it did not.

    The log is append-only and one card can be submitted many times, so entries
    are folded per ``item_id``: the last *independent* verdict for a card is the
    one that counts. Otherwise retrying until the answer is right would look
    like mastery instead of practice.

    Only points that are readable *now* are measured, and only against the
    material version on disk *now*. A point whose file was replaced keeps its
    id but not its evidence: the old attempts describe a page that no longer
    exists, so they are dropped rather than averaged in. A record that carries
    no version predates the binding and is treated as unmeasured.

    An attempt is independent only when the server recorded no answer or hint
    for that card and version before the submission. Revealed practice stays in
    the log and is never folded into mastery, and it never displaces an earlier
    independent verdict.

    Returns ``{"mastery": {point_id: 0..1}, "pending_review": int,
    "measured_points": int, "dropped_stale": [point_id, ...]}``.
    """

    empty = {"mastery": {}, "pending_review": 0, "measured_points": 0, "dropped_stale": []}
    try:
        course = get_course_service().get(str(course_id or "").strip())
    except Exception:
        return empty
    materials = _readable_materials(course.id)
    if not materials:
        return empty
    try:
        from .course_practice import get_course_practice_store

        attempts = get_course_practice_store().list_attempts(course.id)
    except Exception:
        return empty

    current: dict[str, str] = {}
    versions: dict[str, str] = {}
    stale: set[str] = set()
    for material in materials:
        for point in getattr(material, "knowledge_points", None) or []:
            point_id = str(getattr(point, "id", "") or "")
            if not point_id:
                continue
            if str(getattr(point, "status", "")) == KP_STALE:
                stale.add(point_id)
                continue
            current[point_id] = str(getattr(material, "id", "") or "")
            # The material id survives an in-place re-upload; the version is
            # what tells the old text apart from the new one.
            versions[point_id] = str(getattr(material, "version", "") or "")

    graded: dict[str, dict[str, str]] = {}
    pending: dict[tuple[str, str], bool] = {}
    dropped: set[str] = set()
    for row in attempts:
        if not isinstance(row, dict):
            continue
        point_id = str(row.get("point_id") or "")
        item_id = str(row.get("item_id") or "")
        if not point_id or not item_id:
            continue
        if point_id not in current:
            if point_id in stale:
                dropped.add(point_id)
            continue
        material_id = str(row.get("material_id") or "")
        if material_id and material_id != current[point_id]:
            # The attempt was graded against a file this point no longer
            # belongs to.
            dropped.add(point_id)
            continue
        version = str(row.get("version") or "")
        if not version:
            # A record from before cards were version-bound stays readable in
            # the attempt log, but it cannot say which text it measured. It is
            # treated as unmeasured instead of being back-filled from the
            # current version.
            continue
        if version != versions.get(point_id, ""):
            # Same material id and same knowledge point, replaced text: the
            # attempt describes a page that is no longer there.
            dropped.add(point_id)
            continue
        verdict = str(row.get("verdict") or "")
        attempt_key = (point_id, item_id)
        if row.get("review") is True:
            # A human review settles the verdict. It cannot remove help the
            # learner received. Read that from the original row as well, since
            # older review records always claimed their answer was independent.
            if verdict in MEASURED_VERDICTS:
                originally_assisted = pending.pop(attempt_key, False)
                if not originally_assisted and row.get("assisted") is not True:
                    graded.setdefault(point_id, {})[item_id] = verdict
            continue
        if verdict not in MEASURED_VERDICTS:
            pending[attempt_key] = row.get("assisted") is True or row.get("independent") is False
            continue
        if row.get("independent") is not True:
            # Practice after an answer or hint was shown keeps its history, but
            # it neither adds mastery nor overwrites the independent verdict
            # already folded for this card.
            continue
        graded.setdefault(point_id, {})[item_id] = verdict

    mastery: dict[str, float] = {}
    for point_id, verdicts in graded.items():
        if not verdicts:
            continue
        correct = sum(1 for verdict in verdicts.values() if verdict == "correct")
        mastery[point_id] = _clamp_mastery(correct / len(verdicts)) or 0.0
    return {
        "mastery": mastery,
        "pending_review": len(pending),
        "measured_points": len(mastery),
        "dropped_stale": sorted(dropped),
    }


def load_mastery(course_id: str) -> dict[str, float]:
    """Measured mastery per knowledge point, when exercises have produced any.

    A point nobody measured stays out of the mapping, so the plan keeps
    ``mastery`` ``None`` and says "先做诊断" instead of inventing a figure.
    """

    return dict(mastery_evidence(course_id)["mastery"])


def _clamp_minutes(value: object) -> int:
    try:
        minutes = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        minutes = DEFAULT_DAILY_MINUTES
    return max(MIN_DAILY_MINUTES, min(MAX_DAILY_MINUTES, minutes))


def _clamp_weight(value: object) -> float | None:
    """A syllabus weight on the student's 0-100 scale, or ``None`` when unset."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return round(max(0.0, min(100.0, number)), 2)


def _clamp_mastery(value: object) -> float | None:
    """A mastery in 0-1, or ``None`` when nothing measured it."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return round(max(0.0, min(1.0, number)), 4)


def _exam_moment(unit: object) -> tuple[date | None, bool, str]:
    """The date a unit is assessed, whether it was month-only, and the raw text.

    ``exam_date`` may be ``YYYY-MM`` when the student only knows the month. That
    is read as the first day of the month, so the plan lands *before* the exam
    period opens rather than somewhere inside it.
    """

    raw = str(getattr(unit, "exam_date", "") or "").strip()
    if not raw:
        return None, False, raw
    try:
        return date.fromisoformat(raw[:10]), False, raw
    except ValueError:
        pass
    try:
        year, month = raw[:7].split("-")
        return date(int(year), int(month), 1), True, raw
    except (TypeError, ValueError):
        return None, False, raw


def _upcoming_exam(units: list[Any], today: date) -> tuple[dict[str, Any] | None, list[str]]:
    """The nearest exam that has not happened yet, plus any caveat worth stating."""

    dated: list[tuple[date, int, Any, bool, str]] = []
    for unit in units:
        when, month_only, raw = _exam_moment(unit)
        if when is None or when < today:
            continue
        dated.append((when, int(getattr(unit, "position", 0) or 0), unit, month_only, raw))
    if not dated:
        return None, []
    when, _, unit, month_only, raw = min(dated, key=lambda row: (row[0], row[1]))
    exam = {
        "unit_id": str(getattr(unit, "id", "") or ""),
        "title": str(getattr(unit, "title", "") or ""),
        "date": when.isoformat(),
        "days": (when - today).days,
    }
    notes = [f"考试只填到月份（{raw}），按 {when.isoformat()} 计算"] if month_only else []
    return exam, notes


def _readable_materials(course_id: str) -> list[Any]:
    try:
        materials = get_course_material_service().list_materials(course_id)
    except Exception:  # pragma: no cover - a broken material store must not hide the plan
        return []
    return [
        material
        for material in materials
        if str(getattr(material, "status", "")) in READABLE_MATERIALS
    ]


def _matched_unit(point: object, material: object, units: dict[str, Any]) -> Any | None:
    """The syllabus unit this point belongs to, or ``None`` when nothing fits.

    Only the alignment row the student already confirmed counts. A guessed
    unit would silently borrow someone else's weight, so an unmatched point
    is left unmatched instead of being attached to the nearest suggestion.
    """

    point_id = str(getattr(point, "id", "") or "")
    rows = [
        row
        for row in (getattr(material, "units", None) or [])
        if isinstance(row, dict) and str(row.get("unit_id") or "") in units
    ]
    best: tuple[float, Any] | None = None
    for row in rows:
        if str(row.get("status") or "") != "confirmed":
            continue
        score = 0.0
        hit = False
        for candidate in row.get("candidates") or []:
            if not isinstance(candidate, dict):
                continue
            if str(candidate.get("point_id") or "") != point_id:
                continue
            hit = True
            try:
                score = float(candidate.get("score") or 0.0)
            except (TypeError, ValueError):
                score = 0.0
        # A point can lead more than one confirmed row; the row it scored
        # highest against is the one its weight honestly belongs to — not
        # whichever row happens to sit first in syllabus order.
        if hit and (best is None or score > best[0]):
            best = (score, row)
    if best is not None:
        return units[str(best[1]["unit_id"])]
    return None


def _sources(point: object, material: object) -> list[dict[str, Any]]:
    """Where this point can be read, one row per page actually cited."""

    material_id = str(getattr(material, "id", "") or "")
    filename = str(getattr(material, "filename", "") or "") or material_id
    page_kind = str(getattr(material, "page_kind", "") or "page")
    fallback_page = int(getattr(point, "page", 1) or 1)
    rows: list[dict[str, Any]] = []
    seen: set[tuple[int, str]] = set()
    for evidence in getattr(point, "evidence", None) or []:
        page = int(getattr(evidence, "page", fallback_page) or fallback_page)
        if (page, page_kind) in seen:
            continue
        seen.add((page, page_kind))
        rows.append(
            {
                "material_id": material_id,
                "filename": filename,
                "page": page,
                "page_kind": page_kind,
            }
        )
    if not rows:
        rows.append(
            {
                "material_id": material_id,
                "filename": filename,
                "page": fallback_page,
                "page_kind": page_kind,
            }
        )
    return rows


# -- ranking --------------------------------------------------------------


def _diagnosis(point: object, mastery: float | None) -> str:
    if mastery is not None:
        return DIAGNOSIS_EVIDENCED
    if str(getattr(point, "status", "")) == KP_CONFIRMED:
        return DIAGNOSIS_CLAIMED
    return DIAGNOSIS_UNDIAGNOSED


def _priority(weight: float | None, mastery: float | None) -> float:
    """``weight * (1 - mastery)`` when both are known; weight alone otherwise."""
    if weight is not None and mastery is not None:
        return round(weight * (1.0 - mastery), 2)
    if weight is not None:
        return round(weight, 2)
    # Unknown weight ranks last: 0.0 is a floor for the *order*, never a claim
    # that this point is worth nothing. The ``weight`` field stays None.
    return 0.0


def _reason(weight: float | None, mastery: float | None, priority: float, diagnosis: str) -> str:
    head = "考纲没有权重" if weight is None else f"考纲权重 {weight:g}%"
    if mastery is not None:
        if weight is None:
            tail = f"掌握度 {mastery:.0%}（有测评），但权重未知，按考试时间排"
        else:
            tail = f"掌握度 {mastery:.0%}（有测评），权重×（1−掌握度）= {priority:g}"
    elif diagnosis == DIAGNOSIS_CLAIMED:
        tail = "已确认但还没有测评，掌握度未知"
    else:
        tail = "掌握度未知，先做诊断"
    return f"{head}，{tail}"


def _point_row(
    point: object,
    material: object,
    units: dict[str, Any],
    evidence: dict[str, float],
    today: date,
) -> dict[str, Any]:
    unit = _matched_unit(point, material, units)
    weight = None
    unit_id: str | None = None
    unit_title: str | None = None
    exam_days = EXAM_FAR_AWAY
    if unit is not None:
        unit_id = str(getattr(unit, "id", "") or "") or None
        unit_title = str(getattr(unit, "title", "") or "") or None
        raw_weight = getattr(unit, "weight", None)
        weight = _clamp_weight(raw_weight)
        when, _, _ = _exam_moment(unit)
        if when is not None and when >= today:
            exam_days = (when - today).days
    mastery = _clamp_mastery(evidence.get(str(getattr(point, "id", "") or "")))
    diagnosis = _diagnosis(point, mastery)
    priority = _priority(weight, mastery)
    return {
        "point_id": str(getattr(point, "id", "") or ""),
        "material_id": str(getattr(material, "id", "") or ""),
        "title": str(getattr(point, "title", "") or ""),
        "page": int(getattr(point, "page", 1) or 1),
        "page_kind": str(getattr(material, "page_kind", "") or "page"),
        "unit_id": unit_id,
        "unit_title": unit_title,
        "weight": weight,
        "mastery": mastery,
        "priority": priority,
        "reason": _reason(weight, mastery, priority, diagnosis),
        "diagnosis": diagnosis,
        "minutes": 0,
        "due": "",
        "sources": _sources(point, material),
        "_weight_known": weight is not None,
        "_exam_days": exam_days,
    }


def _sort_key(row: dict[str, Any]) -> tuple[Any, ...]:
    """Rank by weight (and mastery), then by how soon the exam is, then title.

    A point with no weight comes after every point that has one — sorted by exam
    proximity and title among themselves — because "unknown" must never win a
    tie against a measured 0%. ``point_id`` closes the key so two runs over the
    same course never swap places.
    """

    return (
        0 if row["_weight_known"] else 1,
        -float(row["priority"]),
        int(row["_exam_days"]),
        str(row["title"]).casefold(),
        str(row["point_id"]),
    )


# -- schedule -------------------------------------------------------------


def _schedule(
    rows: list[dict[str, Any]],
    *,
    start: date,
    exam_date: date | None,
    daily_minutes: int,
    notes: list[str],
) -> None:
    """Hand every item one daily session, compressed to land before the exam.

    One knowledge point is one session: the day's whole budget goes to it. When
    an exam is close there are fewer days than points, so the surplus is stacked
    on the day before the exam *and* announced — a plan that quietly dropped
    those points would look complete while telling the student the opposite of
    the truth.
    """

    last_day = None if exam_date is None else max(start, exam_date - timedelta(days=1))
    if exam_date is not None and exam_date - timedelta(days=1) < start:
        notes.append(
            f"考试日期是 {exam_date.isoformat()}，考前一天已经过去，只能从 {start.isoformat()} 开始排"
        )
    available = None if last_day is None else max(0, (last_day - start).days + 1)
    overflow = 0
    for index, row in enumerate(rows):
        if available is None or index < available:
            row["due"] = (start + timedelta(days=index)).isoformat()
        else:
            overflow += 1
            row["due"] = last_day.isoformat() if last_day is not None else row["due"]
        row["minutes"] = daily_minutes
    if overflow:
        unplaced = overflow * daily_minutes
        notes.append(
            f"考前只有 {available} 天空档，还有 {overflow} 个知识点（{unplaced} 分钟）排不进，"
            f"已全部压到 {last_day.isoformat()}（当天会超出每日预算）"
        )


# -- entry point ----------------------------------------------------------


def _with_version(plan: dict[str, Any]) -> dict[str, Any]:
    """Attach a stable content hash so a client can confirm the plan it read.

    ``generated_at`` is excluded: the same course data produces the same
    ``plan_version`` no matter when the plan was rendered.
    """

    payload = {key: value for key, value in plan.items() if key != "generated_at"}
    digest = sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[
        :16
    ]
    return {**plan, "plan_version": digest}


def confirmed_plan_items(
    plan: dict[str, Any], *, limit: int, due_overrides: list[dict[str, str]]
) -> list[dict[str, Any]]:
    """Apply explicit date choices to the items the learner reviewed."""
    items = plan["items"][:limit]
    if not due_overrides:
        return items

    today = datetime.fromisoformat(plan["generated_at"]).date()
    exam = plan.get("exam")
    last_day = max(today, date.fromisoformat(exam["date"]) - timedelta(days=1)) if exam else None
    selected = {(row["material_id"], row["point_id"]): row for row in items}
    replacements: dict[tuple[str, str], dict[str, Any]] = {}
    for override in due_overrides:
        key = (override["material_id"], override["point_id"])
        if key not in selected or key in replacements:
            raise ValueError("invalid_plan_selection")
        try:
            due = date.fromisoformat(override["due"])
        except ValueError as exc:
            raise ValueError("invalid_plan_date") from exc
        if due < today or (last_day is not None and due > last_day):
            raise ValueError("invalid_plan_date")
        item = selected[key]
        replacements[key] = {**item, "plan_due": item["due"], "due": due.isoformat()}
    return [replacements.get((item["material_id"], item["point_id"]), item) for item in items]


# -- calendar export ------------------------------------------------------


def _ics_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def _ics_fold(line: str) -> str:
    """One content line must stay under 75 octets; continuation lines
    begin with a space and count toward the same budget."""
    encoded = line.encode("utf-8")
    if len(encoded) <= 75:
        return line
    out: list[str] = []
    while len(encoded) > 75:
        cut = encoded[:75]
        # Never split inside a multi-byte character.
        while True:
            try:
                out.append(cut.decode("utf-8"))
                break
            except UnicodeDecodeError:
                cut = cut[:-1]
        encoded = b" " + encoded[len(cut) :]
    out.append(encoded.decode("utf-8"))
    return "\r\n".join(out)


def _card_field(card: object, name: str, default: object = None) -> object:
    if isinstance(card, dict):
        return card.get(name, default)
    return getattr(card, name, default)


def _due_day(value: object, zone: Any) -> date | None:
    text = str(value or "")
    if not text:
        return None
    try:
        if len(text) == 10:
            return date.fromisoformat(text)
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None or moment.utcoffset() is None:
        moment = moment.replace(tzinfo=zone)
    return moment.astimezone(zone).date()


def _ics_timestamp(value: object) -> str:
    try:
        moment = datetime.fromisoformat(str(value or ""))
        if moment.tzinfo is None or moment.utcoffset() is None:
            moment = moment.replace(tzinfo=UTC)
        return moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    except ValueError:
        return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def confirmed_tasks_ics(
    cards: list[object],
    *,
    course_id: str,
    course_name: str,
    workspace_id: str = "",
    tz: str | None = None,
) -> str:
    """Serialize the confirmed, open task-board cards for one course.

    The export is not a re-rendered proposal: task identity, title and due date
    come from the board row itself, so a rescheduled card keeps one UID and its
    new day. Done, skipped, archived and idea cards are outside the open study
    schedule and do not export.
    """

    zone = resolve_zone(tz)
    scoped_workspace = str(workspace_id or "")
    selected: list[tuple[date, str, str, object]] = []
    for card in cards or []:
        card_course = str(_card_field(card, "course_id", "") or "")
        card_workspace_value = _card_field(card, "workspace_id", "")
        card_workspace = "" if card_workspace_value is None else str(card_workspace_value)
        if card_course != str(course_id or "") or card_workspace != scoped_workspace:
            continue
        if _card_field(card, "archived", False) or _card_field(card, "skipped", False):
            continue
        if str(_card_field(card, "status", "todo") or "") == "done":
            continue
        if str(_card_field(card, "kind", "exam") or "") == "idea":
            continue
        day = _due_day(_card_field(card, "due_at", ""), zone)
        if day is None:
            continue
        title = str(_card_field(card, "title", "") or "").strip() or "学习任务"
        card_id = str(_card_field(card, "id", "") or f"{course_id}-{len(selected)}")
        selected.append((day, title, card_id, card))
    selected.sort(key=lambda row: (row[0], row[1].casefold(), row[2]))

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//learner studio//study plan//CN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    for day, title, card_id, card in selected:
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{card_id}@learner-studio",
                f"DTSTAMP:{_ics_timestamp(_card_field(card, 'updated_at', ''))}",
                f"DTSTART;VALUE=DATE:{day.strftime('%Y%m%d')}",
                f"DTEND;VALUE=DATE:{(day + timedelta(days=1)).strftime('%Y%m%d')}",
                f"SUMMARY:{_ics_escape(title)}",
            ]
        )
        note = str(_card_field(card, "note", "") or "").strip()
        description = f"课程：{course_name}" if course_name else ""
        if note:
            description = f"{description}\n\n{note}" if description else note
        if description:
            lines.append(f"DESCRIPTION:{_ics_escape(description)}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(_ics_fold(line) for line in lines) + "\r\n"


def build_plan(
    course_id: str,
    *,
    now: datetime | None = None,
    daily_minutes: int = DEFAULT_DAILY_MINUTES,
    tz: str | None = None,
) -> dict[str, Any]:
    """Propose a review order for one course. Reads only; writes nothing."""

    zone = resolve_zone(tz)
    moment = (now or datetime.now(zone)).astimezone(zone)
    today = moment.date()
    minutes = _clamp_minutes(daily_minutes)
    course = get_course_service().get(str(course_id or "").strip())
    units = {unit.id: unit for unit in course.syllabus}
    exam, exam_notes = _upcoming_exam(list(course.syllabus), today)
    measured = mastery_evidence(course.id)
    evidence = {
        str(point_id): value
        for point_id, value in (measured.get("mastery") or {}).items()
        if value is not None
    }
    materials = _readable_materials(course.id)
    base = {
        "course_id": course.id,
        "course_name": course.name,
        "generated_at": moment.isoformat(),
        "timezone": str(zone),
        "exam": exam,
    }
    if not materials:
        # Nothing parsed means nothing to rank. The empty plan says exactly that
        # and no more; inventing filler items would be worse than an empty list.
        return _with_version(
            {
                **base,
                "basis": {
                    "has_syllabus": bool(course.syllabus),
                    "has_weights": any(
                        getattr(unit, "weight", None) is not None for unit in course.syllabus
                    ),
                    "has_mastery": bool(evidence),
                },
                "items": [],
                "notes": [NO_MATERIAL_NOTE],
            }
        )
    rows: list[dict[str, Any]] = []
    for material in materials:
        for point in getattr(material, "knowledge_points", None) or []:
            if str(getattr(point, "status", "")) == KP_STALE:
                continue
            rows.append(_point_row(point, material, units, evidence, today))
    notes: list[str] = list(exam_notes)
    if measured.get("pending_review"):
        notes.append(f"有 {measured['pending_review']} 次作答等待复核，暂不计入掌握度")
    known = [row for row in rows if row["_weight_known"]]
    if rows and not known:
        notes.append("考纲没有填权重，排序只能看考试时间和标题")
    elif len(known) < len(rows):
        notes.append(f"有 {len(rows) - len(known)} 个知识点没有对应的考纲权重，排在最后")
    if not rows:
        notes.append("课件里还没有可用的知识点")
    rows.sort(key=_sort_key)
    exam_date = date.fromisoformat(exam["date"]) if exam is not None else None
    _schedule(
        rows,
        start=today + timedelta(days=1),
        exam_date=exam_date,
        daily_minutes=minutes,
        notes=notes,
    )
    return _with_version(
        {
            **base,
            "basis": {
                "has_syllabus": bool(course.syllabus),
                "has_weights": any(
                    getattr(unit, "weight", None) is not None for unit in course.syllabus
                ),
                "has_mastery": bool(evidence),
            },
            "items": [{field: row[field] for field in ITEM_FIELDS} for row in rows],
            "notes": notes,
        }
    )


__all__ = [
    "DEFAULT_DAILY_MINUTES",
    "DIAGNOSIS_CLAIMED",
    "DIAGNOSIS_EVIDENCED",
    "DIAGNOSIS_UNDIAGNOSED",
    "ITEM_FIELDS",
    "MAX_DAILY_MINUTES",
    "MEASURED_VERDICTS",
    "MIN_DAILY_MINUTES",
    "NO_MATERIAL_NOTE",
    "READABLE_MATERIALS",
    "build_plan",
    "confirmed_plan_items",
    "confirmed_tasks_ics",
    "load_mastery",
    "mastery_evidence",
]
