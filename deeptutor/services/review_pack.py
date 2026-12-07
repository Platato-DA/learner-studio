"""A portable review pack: what the student studied, in files they own.

Everything here is read-only and account-scoped — the pack is assembled from the
same records the surfaces show, so an export can never reveal a page the student
could not already open. Two formats, because they answer different questions:

* Markdown — a human reads it on a phone between classes.
* CSV — a student pastes it into a spreadsheet to sort their own mistakes.

The pack states the evidence identity of every quote (file, version, location)
so a printed copy still says where a claim came from. A quote that no longer
verifies is listed as stale rather than silently reprinted: a review pack that
lies is worse than one with a hole.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import io

from .course_materials import get_course_material_service
from .course_materials.types import KP_CONFIRMED
from .course_practice import list_attempts
from .courses import get_course_service
from .study_plan import load_mastery

PACK_VERSION = "review-pack-v1"

FORMAT_MARKDOWN = "md"
FORMAT_CSV = "csv"
FORMATS = (FORMAT_MARKDOWN, FORMAT_CSV)

#: Attempts that belong in the mistake book. ``needs_review`` is not a mistake —
#: it is an answer no rule could grade, and filing it as wrong would teach the
#: student to distrust the pack.
MISTAKE_VERDICTS = ("incorrect",)


PAGE_KINDS = ("page", "slide", "block")


def _unit_label(page_kind: str, page: int) -> str:
    kind = page_kind if page_kind in PAGE_KINDS else "page"
    return {"slide": f"Slide {page}", "block": f"Part {page}"}.get(kind, f"Page {page}")


def _unit_row(unit: object) -> dict[str, object]:
    """Normalise a syllabus row, which is a dataclass on the live course.

    The pack is also assembled from stored rows in tests and scripts, so both a
    ``SyllabusUnit`` and a plain mapping have to read the same way. Anything
    else keeps its identity and drops the rest rather than crashing a panel.
    """

    if isinstance(unit, dict):
        return unit
    dump = getattr(unit, "to_dict", None)
    if callable(dump):
        try:
            row = dump()
        except Exception:
            row = None
        if isinstance(row, dict):
            return row
    return {
        "id": getattr(unit, "id", ""),
        "title": getattr(unit, "title", ""),
        "weight": getattr(unit, "weight", None),
    }


def _status_sentence(material) -> str:
    counts = material.counts
    parts = [f"{counts.get('available', 0)} readable"]
    if counts.get("partial"):
        parts.append(f"{counts['partial']} partly readable")
    if counts.get("unavailable"):
        parts.append(f"{counts['unavailable']} not readable")
    return ", ".join(parts)


def build_pack(course_id: str, *, now: datetime | None = None) -> dict[str, object]:
    """Assemble the pack for one course: materials, points, attempts, mistakes."""
    course = get_course_service().get(course_id)
    materials_service = get_course_material_service()
    materials = materials_service.list_materials(course_id)
    mastery = load_mastery(course_id)
    units = {str(row.get("id") or ""): row for row in map(_unit_row, course.syllabus or [])}

    material_rows: list[dict[str, object]] = []
    points: list[dict[str, object]] = []
    for material in materials:
        if material.status not in ("ready", "partial"):
            continue
        material_rows.append(
            {
                "material_id": material.id,
                "filename": material.filename,
                "version": material.version,
                "page_kind": material.page_kind,
                "status": material.status,
                "page_count": material.page_count,
                "coverage": _status_sentence(material),
            }
        )
        for point in material.knowledge_points:
            reading = materials_service.read_evidence(course_id, point.id, material_id=material.id)
            # A point belongs to a unit only when a match was confirmed for it —
            # a candidate is a guess, and a guess must not print a weight.
            match = next(
                (
                    row
                    for row in point.syllabus_matches
                    if row.unit_id and point.status == KP_CONFIRMED and row.unit_id in units
                ),
                None,
            )
            unit = units.get(match.unit_id) if match else None
            unit = unit or {}
            points.append(
                {
                    "point_id": point.id,
                    "title": point.title,
                    "summary": point.summary,
                    "material_id": material.id,
                    "filename": material.filename,
                    "version": material.version,
                    "page": point.page,
                    "page_kind": material.page_kind,
                    "unit_title": str(unit.get("title") or ""),
                    "weight": unit.get("weight"),
                    "mastery": mastery.get(point.id),
                    "status": point.status,
                    "stale": bool(reading.get("stale")),
                    "quote": str(reading.get("quote") or ""),
                    "reason": str(reading.get("reason") or ""),
                }
            )

    attempts = list_attempts(course_id)
    titles = {str(point["point_id"]): str(point["title"]) for point in points}
    bound = {
        str(point["point_id"]): {
            "material_id": str(point["material_id"]),
            "version": str(point["version"]),
        }
        for point in points
    }
    attempt_rows: list[dict[str, object]] = []
    for attempt in attempts:
        point_id = str(attempt.get("point_id") or "")
        ref = bound.get(point_id)
        attempt_material_id = str(attempt.get("material_id") or "")
        attempt_version = str(attempt.get("version") or "")
        stale_version = (
            ref is None
            or (bool(attempt_material_id) and attempt_material_id != ref["material_id"])
            or (bool(attempt_version) and attempt_version != ref["version"])
        )
        attempt_rows.append(
            {
                "point_id": point_id,
                "title": titles.get(point_id, ""),
                "kind": str(attempt.get("kind") or ""),
                "verdict": str(attempt.get("verdict") or ""),
                "answer": str(attempt.get("answer") or ""),
                "expected": str(attempt.get("expected") or ""),
                "mastery_evidence": bool(attempt.get("mastery_evidence")),
                "review": bool(attempt.get("review")),
                "stale_version": stale_version,
                "attempt_at": str(attempt.get("attempt_at") or ""),
            }
        )
    mistakes = [
        row
        for row in attempt_rows
        if row["verdict"] in MISTAKE_VERDICTS and not row["stale_version"]
    ]

    sprint = _sprint(points, units)
    stamp = (now or datetime.now(timezone.utc)).astimezone()
    return {
        "pack_version": PACK_VERSION,
        "course_id": course_id,
        "course_name": course.name,
        "exported_at": stamp.isoformat(timespec="seconds"),
        "timezone": str(stamp.tzinfo or ""),
        "materials": material_rows,
        "points": points,
        "attempts": attempt_rows,
        "mistakes": mistakes,
        "sprint": sprint,
        "counts": {
            "materials": len(material_rows),
            "points": len(points),
            "attempts": len(attempt_rows),
            "mistakes": len(mistakes),
            "stale_points": sum(1 for point in points if point["stale"]),
            "dropped_stale_attempts": sum(1 for row in attempt_rows if row["stale_version"]),
            "uncovered_units": len(sprint["uncovered_units"]),
            "weak_points": len(sprint["weak_points"]),
            "diagnosis_points": len(sprint["diagnosis_points"]),
        },
    }


#: How many rows each sprint list carries. A pre-exam page that lists every
#: point is a second copy of the pack, not a decision aid.
SPRINT_LIMIT = 5


def _sprint(
    points: list[dict[str, object]], units: dict[str, dict[str, object]]
) -> dict[str, object]:
    """The pre-exam shortlist, from the same confirmed rows the pack prints.

    Only a confirmed point with a confirmed unit match can carry a weight, and
    only a live (non-stale) point can carry mastery. Everything unknown stays
    in its own list with the reason stated — the page never turns a missing
    measurement into a zero.
    """

    confirmed = [
        point
        for point in points
        if str(point.get("status") or "") == KP_CONFIRMED and not point.get("stale")
    ]
    covered = {str(point.get("unit_title") or "") for point in confirmed if point.get("unit_title")}
    uncovered = [
        {
            "unit_id": str(unit_id),
            "title": str(row.get("title") or ""),
            "weight": row.get("weight"),
            "exam_date": str(row.get("exam_date") or ""),
        }
        for unit_id, row in units.items()
        if str(row.get("title") or "") and str(row.get("title") or "") not in covered
    ]
    uncovered.sort(key=lambda row: (-_number(row.get("weight")), str(row["title"])))

    measured: list[dict[str, object]] = []
    diagnosis: list[dict[str, object]] = []
    unweighted = 0
    for point in confirmed:
        weight = point.get("weight")
        mastery = point.get("mastery")
        if not isinstance(weight, (int, float)):
            unweighted += 1
            continue
        row = {
            "point_id": point.get("point_id"),
            "title": point.get("title"),
            "unit_title": point.get("unit_title"),
            "weight": weight,
            "mastery": mastery,
            "page": point.get("page"),
            "page_kind": point.get("page_kind"),
            "material_id": point.get("material_id"),
            "filename": point.get("filename"),
            "version": point.get("version"),
        }
        if isinstance(mastery, (int, float)):
            row["priority"] = round(float(weight) * (1.0 - float(mastery)), 4)
            measured.append(row)
        else:
            diagnosis.append(row)
    measured.sort(key=lambda row: (-float(row["priority"]), -float(row["weight"])))
    diagnosis.sort(key=lambda row: (-float(row["weight"]), str(row["title"])))

    today = [{**row, "reason": "weak"} for row in measured] + [
        {**row, "reason": "diagnose"} for row in diagnosis
    ]
    notes: list[str] = []
    if not measured and not diagnosis:
        notes.append("还没有测过掌握度；先做一张练习卡，冲刺清单才有排序依据。")
    if unweighted:
        notes.append(f"另有 {unweighted} 个已确认知识点没有考纲权重，未进入冲刺排序。")
    return {
        "uncovered_units": uncovered[:SPRINT_LIMIT],
        "weak_points": measured[:SPRINT_LIMIT],
        "diagnosis_points": diagnosis[:SPRINT_LIMIT],
        "today_practice": today[:3],
        "unweighted_points": unweighted,
        "notes": notes,
    }


def _number(value: object) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def _quote_line(point: dict[str, object]) -> str:
    if point["stale"]:
        return "> 这一处的原文已变更，引文未导出（重新打开可核对）"
    if not point["quote"]:
        return "> 没有可用的引文"
    return f"> {point['quote']}"


def render_markdown(pack: dict[str, object]) -> str:
    counts = pack["counts"]
    lines: list[str] = [
        f"# {pack['course_name']} · 复习包",
        "",
        f"导出时间：{pack['exported_at']}（{pack['timezone'] or 'local'}）",
        f"范围：{counts['materials']} 份课件 · {counts['points']} 个知识点 · "
        f"{counts['attempts']} 次作答 · {counts['mistakes']} 道错题",
    ]
    if counts["stale_points"]:
        lines.append(f"其中 {counts['stale_points']} 个知识点的原文已变更，引文按缺口处理。")
    sprint = pack.get("sprint") or {}
    if sprint:
        lines += ["", "## 考前冲刺", ""]
        uncovered = sprint.get("uncovered_units") or []
        weak = sprint.get("weak_points") or []
        diagnosis = sprint.get("diagnosis_points") or []
        practice = sprint.get("today_practice") or []
        if uncovered:
            rows = [
                f"{row['title']}（权重 {row['weight']}%）"
                if isinstance(row.get("weight"), (int, float))
                else f"{row['title']}（权重未知）"
                for row in uncovered
            ]
            lines.append("- 未覆盖考纲单元：" + "、".join(rows))
        if weak:
            rows = [
                f"{row['title']}（权重 {row['weight']}% · 掌握 {round(float(row['mastery']) * 100)}% · 优先级 {row['priority']}）"
                for row in weak
            ]
            lines.append("- 高优先级薄弱点：" + "、".join(rows))
        if diagnosis:
            rows = [f"{row['title']}（权重 {row['weight']}% · 尚未测过）" for row in diagnosis]
            lines.append("- 待诊断：" + "、".join(rows))
        if practice:
            lines.append("- 今日练习：" + "、".join(str(row["title"]) for row in practice))
        for note in sprint.get("notes") or []:
            lines.append(f"- {note}")
        if not (uncovered or weak or diagnosis):
            lines.append("- 还没有可用的冲刺条目。")
    lines += ["", "## 课件与版本", ""]
    if not pack["materials"]:
        lines.append("没有可读的课件。")
    for material in pack["materials"]:
        lines.append(
            f"- {material['filename']} · v{material['version'][:12]} · "
            f"{material['page_count']} 页（{material['coverage']}）"
        )

    lines += ["", "## 知识点清单", ""]
    if not pack["points"]:
        lines.append("没有可导出的知识点。")
    for point in pack["points"]:
        where = _unit_label(str(point["page_kind"]), int(point["page"]))
        weight = (
            f" · 考纲权重 {point['weight']}%" if isinstance(point["weight"], (int, float)) else ""
        )
        mastery = (
            f" · 掌握度 {round(float(point['mastery']) * 100)}%"
            if isinstance(point["mastery"], (int, float))
            else " · 掌握度未测评"
        )
        lines += [
            f"### {point['title']}",
            f"{point['filename']} · v{str(point['version'])[:12]} · {where}{weight}{mastery}",
            "",
            str(point["summary"]),
            "",
            _quote_line(point),
            "",
        ]

    lines += ["## 错题本", ""]
    if not pack["mistakes"]:
        lines.append("这一次导出里还没有错题。")
    for row in pack["mistakes"]:
        lines += [
            f"- {row['attempt_at']} · {row['title'] or row['point_id']}",
            f"  你写的：{row['answer']}",
            f"  原文：{row['expected']}",
        ]

    lines += ["## 闪卡", ""]
    for point in pack["points"]:
        if not point["quote"] or point["stale"]:
            continue
        lines += [f"**{point['title']}**", "", f"答：{point['quote']}", ""]

    lines += ["---", "", "这份复习包只包含你在本账号中本来就能打开的内容。"]
    return "\n".join(lines).rstrip() + "\n"


def render_points_csv(pack: dict[str, object]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "point_id",
            "title",
            "unit",
            "weight",
            "mastery",
            "material",
            "version",
            "location",
            "quote",
            "stale",
        ]
    )
    for point in pack["points"]:
        writer.writerow(
            [
                point["point_id"],
                point["title"],
                point["unit_title"],
                "" if point["weight"] is None else point["weight"],
                "" if point["mastery"] is None else point["mastery"],
                point["filename"],
                point["version"],
                _unit_label(str(point["page_kind"]), int(point["page"])),
                "" if point["stale"] else point["quote"],
                "yes" if point["stale"] else "no",
            ]
        )
    return buffer.getvalue()


def render_attempts_csv(pack: dict[str, object]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "attempt_at",
            "point_id",
            "title",
            "kind",
            "verdict",
            "mastery_evidence",
            "answer",
            "expected",
            "stale_version",
        ]
    )
    for row in pack["attempts"]:
        writer.writerow(
            [
                row["attempt_at"],
                row["point_id"],
                row["title"],
                row["kind"],
                row["verdict"],
                "yes" if row["mastery_evidence"] else "no",
                row["answer"],
                row["expected"],
                "yes" if row["stale_version"] else "no",
            ]
        )
    return buffer.getvalue()


def render_pack(pack: dict[str, object], fmt: str) -> tuple[str, str, str]:
    """Return (content, media_type, filename) for one course pack."""
    name = str(pack["course_name"]).replace("/", "-").strip() or "course"
    stamp = str(pack["exported_at"])[:10]
    if fmt == FORMAT_CSV:
        return (
            render_points_csv(pack) + "\n" + render_attempts_csv(pack),
            "text/csv; charset=utf-8",
            f"{name}-review-{stamp}.csv",
        )
    return (
        render_markdown(pack),
        "text/markdown; charset=utf-8",
        f"{name}-review-{stamp}.md",
    )


__all__ = [
    "FORMATS",
    "FORMAT_CSV",
    "FORMAT_MARKDOWN",
    "PACK_VERSION",
    "build_pack",
    "render_attempts_csv",
    "render_markdown",
    "render_pack",
    "render_points_csv",
]
