"""Coursework drafts: a skeleton from real material, the student's copy, a gate.

The surface has three parts and they are kept strictly apart:

*The baseline is a proposal.* It is assembled only from data that already
exists — the task's own requirements, the course syllabus, and the quotes the
evidence service copies out of the courseware. A section's material is the
quote the service just re-verified; a point whose original file or quoted bytes
no longer match is reported as stale and its text is left out rather than shown
as if it still belonged to that page. No model, no network, no invented content.

*The gate compares prose, not bytes.* Reformatting, re-wrapping, a different
bullet style or a whitespace shuffle must not pass as work. Both documents are
normalised (CRLF folded, line-leading headings/quotes/bullets and inline
emphasis markers dropped, whitespace collapsed, blank lines dropped) and the
gate answers ``no_change`` until the words themselves differ.

*Nothing here submits for the student.* ``submit`` writes the formal record, and
it only runs when the caller passes an explicit ``confirmed=True`` together with
the draft pointer it was looking at; the pointer is re-checked through the task
board's own conflict path, so a stale tab cannot hand in a version the student
never read. Nothing is sent anywhere; the record says which version the student
confirmed.

Versions live in the task board's existing artifact history. ``start_draft``
writes the baseline (``agent_baseline``) and the working copy (``learner``) as
two numbered versions of the same card. Because those two texts are identical
by construction, this module appends both rows itself instead of going through
``TaskBoardStore._write_card`` (which only appends when the text changes): it
reuses the board's connection, timestamp and row helpers so the numbering stays
the board's, not a second scheme beside it.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import difflib
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import Any, Sequence

from deeptutor.services.course_materials import (
    KP_STALE,
    MATERIAL_PARTIAL,
    MATERIAL_READY,
    MaterialNotFoundError,
    get_course_material_service,
)
from deeptutor.services.course_materials.types import MAX_TITLE_CHARS, sanitise_segment
from deeptutor.services.courses import StudyCourse, SyllabusUnit, get_course_service
from deeptutor.services.file_io import atomic_write_json
from deeptutor.services.study_plan import _matched_unit as _point_unit
from deeptutor.services.task_board import (
    AGENT_BASELINE_ORIGIN,
    TaskArtifactVersion,
    TaskBoardConflict,
    TaskBoardStore,
    TaskCard,
    UpdateCard,
    get_task_board_store,
)
from deeptutor.services.workspace.context import current_workspace_id

__all__ = [
    "BASELINE_ORIGIN",
    "CourseWorkError",
    "export_markdown",
    "history",
    "normalise_prose",
    "outline",
    "rebase_draft",
    "save_draft",
    "start_draft",
    "state",
    "submit",
    "submit_ready",
]

#: The origin of a generated skeleton. It is not ``learner`` (the student did
#: not write it) and not ``agent_confirmed`` (nobody confirmed a suggestion).
#: The task board owns the value because it also stages accepted suggestions.
BASELINE_ORIGIN = AGENT_BASELINE_ORIGIN

#: The task board's artifact column, and therefore the size of one draft.
MAX_DRAFT_CHARS = 80_000

READABLE_MATERIALS = (MATERIAL_READY, MATERIAL_PARTIAL)

#: Gate verdicts. The UI turns each code into one sentence; the service never
#: ships display copy for them.
REASON_NO_BASELINE = "no_baseline"
REASON_EMPTY_DRAFT = "empty_draft"
REASON_NO_CHANGE = "no_change"
REASON_CHANGED = "changed"
REASON_BASELINE_UNVERIFIED = "baseline_unverified"

#: Section headings the renderer writes look like ``## 3. Title``; the number is
#: the only part of a heading that identifies a section, so a student can rename
#: a section without every diff falling apart.
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_NUMBERED = re.compile(r"^(\d+)[.)]?\s*(.*)$")
_QUOTE_MARK = re.compile(r"^\s*>\s?")
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_EMPHASIS = re.compile(r"[*_`~]+")
_CJK = re.compile(r"[\u3400-\u9fff]")


class CourseWorkError(Exception):
    """A draft request that cannot be served, with a stable reason code."""

    def __init__(self, reason: str, *, status: int = 400, gate: dict | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status
        self.gate = gate


# --------------------------------------------------------------------------
# Normalisation and the gate
# --------------------------------------------------------------------------


def normalise_prose(text: str) -> str:
    """One line per non-empty line, with formatting markers removed.

    Nothing about the words changes: only markers a renderer would draw
    differently are dropped, so two spellings of the same prose compare equal.
    """

    lines: list[str] = []
    for raw in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw
        while _QUOTE_MARK.match(line):
            line = _QUOTE_MARK.sub("", line)
        line = _BULLET.sub("", line)
        line = _EMPHASIS.sub("", line)
        line = " ".join(line.split())
        if line:
            lines.append(line)
    return "\n".join(lines)


def _document_prose(text: str) -> str:
    """The prose of a document without its heading lines."""

    return normalise_prose(
        "\n".join(
            line
            for line in (text or "").replace("\r\n", "\n").split("\n")
            if not _HEADING.match(line.strip())
        )
    )


def _parse(text: str) -> dict[str, Any]:
    """Split a rendered draft into its title and numbered sections."""

    title = ""
    sections: list[dict[str, Any]] = []
    preamble: list[str] = []
    current: dict[str, Any] | None = None
    unnumbered = 0
    used: set[str] = set()
    for raw in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        # Indentation is formatting: a line is a heading wherever it starts.
        heading = _HEADING.match(raw.strip())
        if heading is None:
            (preamble if current is None else current["lines"]).append(raw)
            continue
        marks, label = heading.group(1), heading.group(2)
        if len(marks) == 1 and not title and not sections:
            title = label.strip()
            continue
        numbered = _NUMBERED.match(label)
        if numbered is not None:
            section_id, name = f"s{int(numbered.group(1))}", numbered.group(2).strip()
        else:
            unnumbered += 1
            section_id, name = f"x{unnumbered}", label.strip()
        while section_id in used:
            section_id = f"{section_id}-{len(used)}"
        used.add(section_id)
        current = {"id": section_id, "title": name, "lines": []}
        sections.append(current)
    if normalise_prose("\n".join(preamble)):
        sections.insert(0, {"id": "s0", "title": "", "lines": preamble})
    return {
        "title": title,
        "sections": [
            {"id": row["id"], "title": row["title"], "body": "\n".join(row["lines"]).strip()}
            for row in sections
        ],
    }


def _changed_characters(before: str, after: str) -> int:
    """Characters covered by lines that differ, counted on both sides."""

    if before == after:
        return 0
    left, right = before.splitlines(), after.splitlines()
    total = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
        None, left, right, autojunk=False
    ).get_opcodes():
        if tag == "equal":
            continue
        old, new = "\n".join(left[i1:i2]), "\n".join(right[j1:j2])
        if len(old) + len(new) > 8_000:
            total += max(len(old), len(new))
            continue
        inner = difflib.SequenceMatcher(None, old, new, autojunk=False)
        total += sum(
            max(a2 - a1, b2 - b1) for kind, a1, a2, b1, b2 in inner.get_opcodes() if kind != "equal"
        )
    return total


def _gate(baseline: str | None, working: str) -> dict[str, Any]:
    """Decide whether the working copy has to be confirmed before it is saved.

    The document-level comparison decides the verdict; the per-section list only
    names what differs afterwards, because a heading-only reshuffle can move
    lines between sections without changing a word.
    """

    if baseline is None:
        return {
            "reason": REASON_NO_BASELINE,
            "requires_confirmation": False,
            "changed_sections": [],
            "unchanged_sections": [],
            "changed_characters": 0,
        }
    before, after = _document_prose(baseline), _document_prose(working or "")
    before_bodies = {
        row["id"]: normalise_prose(row["body"]) for row in _parse(baseline)["sections"]
    }
    after_bodies = {
        row["id"]: normalise_prose(row["body"]) for row in _parse(working or "")["sections"]
    }
    order = list(before_bodies) + [key for key in after_bodies if key not in before_bodies]
    if not after:
        reason = REASON_EMPTY_DRAFT
    elif before == after:
        reason = REASON_NO_CHANGE
    else:
        reason = REASON_CHANGED
    if reason != REASON_CHANGED:
        return {
            "reason": reason,
            "requires_confirmation": False,
            "changed_sections": [],
            "unchanged_sections": order,
            "changed_characters": 0,
        }
    changed = [key for key in order if before_bodies.get(key, "") != after_bodies.get(key, "")]
    return {
        "reason": reason,
        "requires_confirmation": True,
        "changed_sections": changed,
        "unchanged_sections": [key for key in order if key not in changed],
        "changed_characters": _changed_characters(before, after),
    }


# --------------------------------------------------------------------------
# The skeleton
# --------------------------------------------------------------------------

#: Text that ends up in the student's own draft, so it follows the task's output
#: language rather than the interface language. Interface copy lives in the web
#: locale files and never here.
_DRAFT_TEXT: dict[str, dict[str, str]] = {
    "en": {
        "requirements": "Requirements",
        "requirements_intent": "What this draft has to satisfy.",
        "unit": "Syllabus unit: {unit}",
        "unit_lead": "Use the quoted pages below as the source for this section.",
        "other": "Course material outside the syllabus",
        "other_intent": "Points that are not matched to a syllabus unit: {count}.",
        "no_quote": "No courseware quote is attached to this section.",
        "stale_quote": "The quote for this page no longer matches the material, so it is not shown.",
        "page": "p. {page}",
        "slide": "slide {page}",
        "block": "block {page}",
        "weight": "{weight}% of the course",
        "exam": "exam {date}",
    },
    "zh": {
        "requirements": "要求与背景",
        "requirements_intent": "这份草稿要满足的要求。",
        "unit": "考纲单元：{unit}",
        "unit_lead": "这一节以引用原文为依据。",
        "other": "考纲之外的课件内容",
        "other_intent": "还没有对应到考纲单元的知识点：{count} 个。",
        "no_quote": "这一节没有可引用的原文。",
        "stale_quote": "这一页的引文与课件已经不一致，因此没有展示。",
        "page": "第 {page} 页",
        "slide": "第 {page} 张幻灯片",
        "block": "第 {page} 块",
        "weight": "权重 {weight}%",
        "exam": "考试 {date}",
    },
}


def _text(language: str, key: str, **values: object) -> str:
    table = _DRAFT_TEXT.get(language) or _DRAFT_TEXT["en"]
    return table[key].format(**values)


def _one_line(value: object, *, limit: int = MAX_TITLE_CHARS) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def _language(card: TaskCard, course: StudyCourse) -> str:
    for value in (card.output_language, card.explanation_language):
        if value in _DRAFT_TEXT:
            return value
    sample = " ".join([card.title, course.name] + [unit.title for unit in course.syllabus or []])
    return "zh" if _CJK.search(sample) else "en"


def _page_label(language: str, page_kind: str, page: int) -> str:
    key = page_kind if page_kind in {"page", "slide", "block"} else "page"
    return _text(language, key, page=page)


def _readable_materials(course_id: str) -> list[Any]:
    try:
        materials = get_course_material_service().list_materials(course_id)
    except Exception:  # noqa: BLE001 - an unreadable index is the same as no material
        return []
    return [material for material in materials if material.status in READABLE_MATERIALS]


def _quote_row(course_id: str, material: Any, point: Any) -> dict[str, Any] | None:
    """The evidence row for one point, taken from the evidence service verbatim.

    ``None`` means the point has no quotable page at all, which is different from
    a quote that no longer matches (that one is returned with ``stale`` set and
    without its text).
    """

    try:
        evidence = get_course_material_service().read_evidence(
            course_id, point.id, material_id=material.id
        )
    except MaterialNotFoundError:
        return None
    except Exception:  # noqa: BLE001 - one unreadable page must not hide the rest
        return None
    stale = bool(evidence.get("stale"))
    return {
        "point_id": str(evidence.get("point_id") or point.id),
        "title": _one_line(evidence.get("title") or point.title),
        "filename": str(evidence.get("filename") or material.filename),
        "page": int(evidence.get("page") or 0),
        "page_kind": material.page_kind,
        "quote": "" if stale else str(evidence.get("quote") or ""),
        "stale": stale,
        "reason": str(evidence.get("reason") or ("stale_evidence" if stale else "ok")),
    }


def _outline(course: StudyCourse, card: TaskCard) -> dict[str, Any]:
    language = _language(card, course)
    units: list[SyllabusUnit] = sorted(
        (unit for unit in course.syllabus or []), key=lambda unit: (unit.position, unit.id)
    )
    by_id = {unit.id: unit for unit in units}
    materials = _readable_materials(course.id)
    notes: list[dict[str, Any]] = []

    grouped: dict[str, list[tuple[Any, Any]]] = {unit.id: [] for unit in units}
    unmatched: list[tuple[Any, Any]] = []
    stale_points = 0
    unquoted_points = 0
    stale_quotes = 0
    for material in materials:
        for point in material.knowledge_points:
            if point.status == KP_STALE:
                stale_points += 1
                continue
            if not point.evidence:
                unquoted_points += 1
                continue
            unit = _point_unit(point, material, by_id)
            if unit is None:
                unmatched.append((material, point))
            else:
                grouped[unit.id].append((material, point))

    sections: list[dict[str, Any]] = []
    requirement = (card.note or "").strip() or (card.next_action or "").strip()
    if requirement:
        body = "\n".join(f"> {line}" if line.strip() else ">" for line in requirement.splitlines())
        sections.append(
            {
                "title": _text(language, "requirements"),
                "intent": _text(language, "requirements_intent"),
                "body": body,
                "point_ids": [],
                "evidence": [],
            }
        )
    else:
        notes.append({"code": "no_requirements", "count": None})

    for unit in units:
        rows = grouped[unit.id]
        if not rows:
            continue
        evidence: list[dict[str, Any]] = []
        for material, point in rows:
            row = _quote_row(course.id, material, point)
            if row is not None:
                stale_quotes += row["stale"]
                evidence.append(row)
        qualifiers = []
        if unit.weight is not None:
            qualifiers.append(_text(language, "weight", weight=f"{unit.weight:g}"))
        if unit.exam_date:
            qualifiers.append(_text(language, "exam", date=unit.exam_date))
        head = _text(language, "unit", unit=_one_line(unit.title))
        intent = " · ".join([head] + qualifiers)
        sections.append(
            {
                "title": _one_line(unit.title),
                "intent": f"{intent}。{_text(language, 'unit_lead')}"
                if language == "zh"
                else f"{intent}. {_text(language, 'unit_lead')}",
                "body": "",
                "point_ids": [point.id for _material, point in rows],
                "evidence": evidence,
            }
        )

    if unmatched:
        evidence = []
        for material, point in unmatched:
            row = _quote_row(course.id, material, point)
            if row is not None:
                stale_quotes += row["stale"]
                evidence.append(row)
        sections.append(
            {
                "title": _text(language, "other"),
                "intent": _text(language, "other_intent", count=len(unmatched)),
                "body": "",
                "point_ids": [point.id for _material, point in unmatched],
                "evidence": evidence,
            }
        )

    if not materials:
        notes.append({"code": "no_courseware", "count": None})
    elif not any(section["point_ids"] for section in sections):
        notes.append({"code": "no_points", "count": None})
    if stale_points:
        notes.append({"code": "stale_points", "count": stale_points})
    if unquoted_points:
        notes.append({"code": "unquoted_points", "count": unquoted_points})
    if stale_quotes:
        notes.append({"code": "stale_quotes", "count": stale_quotes})

    numbered = [{"id": f"s{index}", **section} for index, section in enumerate(sections, start=1)]
    return {
        "course_id": course.id,
        "course_name": course.name,
        "task_id": card.id,
        "task_title": card.title,
        "language": language,
        "sections": numbered,
        "notes": notes,
    }


def _render(outline_payload: dict[str, Any], sections: Sequence[dict[str, Any]]) -> str:
    """Render the selected sections as the draft the student starts from."""

    language = outline_payload["language"]
    lines = [f"# {_one_line(outline_payload['task_title'])}", ""]
    for index, section in enumerate(sections, start=1):
        lines.extend([f"## {index}. {_one_line(section['title'])}", ""])
        if section.get("body"):
            lines.extend(section["body"].splitlines())
            lines.append("")
            continue
        lines.extend([section["intent"], ""])
        if not section["evidence"]:
            lines.extend([_text(language, "no_quote"), ""])
            continue
        for row in section["evidence"]:
            if row["stale"]:
                lines.extend([_text(language, "stale_quote"), ""])
                continue
            lines.extend(
                [f"> {line}" if line.strip() else ">" for line in row["quote"].splitlines()]
            )
            lines.append(
                f"> — {row['filename']}, {_page_label(language, row['page_kind'], row['page'])}"
            )
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# --------------------------------------------------------------------------
# Persistence
# --------------------------------------------------------------------------


def _load(course_id: str, task_id: str) -> tuple[StudyCourse, TaskCard, TaskBoardStore]:
    course = get_course_service().get(course_id)
    store = get_task_board_store()
    try:
        card = store.card(task_id, workspace_id=current_workspace_id() or "")
    except KeyError as exc:
        raise CourseWorkError("task_not_found", status=404) from exc
    if (card.workspace_id or "") != (current_workspace_id() or "") or (
        card.course_id and card.course_id != course_id
    ):
        raise CourseWorkError("task_not_in_course", status=404)
    return course, card, store


def _versions(store: TaskBoardStore, card: TaskCard) -> list[TaskArtifactVersion]:
    """Every artifact version of the card, newest first."""

    return store.artifact_versions(card.id, limit=-1, offset=0).items


#: How the baseline row relates to the working copy the student started from.
BASELINE_CURRENT = "current"
BASELINE_RECOVERED = "recovered"
BASELINE_UNVERIFIED = "unverified"


def _baseline_choice(
    versions: Sequence[TaskArtifactVersion],
) -> tuple[TaskArtifactVersion | None, str]:
    """The row the student's copy is compared against, and how it was found.

    The current contract writes the whole post-acceptance copy as the baseline,
    so the next newer version is identical. The earlier acceptance path wrote
    only the appended suggestion and then the full working copy; that pair is
    recoverable when the newer row is exactly ``older + "\n\n" + baseline``.
    Anything else is left as it is and reported as unverified rather than
    silently measured against the wrong starting point.
    """

    for index, row in enumerate(versions):
        if row.origin != BASELINE_ORIGIN:
            continue
        newer = versions[index - 1] if index else None
        if newer is None or newer.artifact == row.artifact:
            return row, BASELINE_CURRENT
        older = versions[index + 1] if index + 1 < len(versions) else None
        prefix = older.artifact if older is not None and older.artifact.strip() else ""
        expected = f"{prefix}\n\n{row.artifact}" if prefix else row.artifact
        if newer.artifact == expected:
            return newer, BASELINE_RECOVERED
        return row, BASELINE_UNVERIFIED
    return None, BASELINE_CURRENT


def _baseline(versions: Sequence[TaskArtifactVersion]) -> TaskArtifactVersion | None:
    return _baseline_choice(versions)[0]


def _append_versions(
    store: TaskBoardStore,
    connection: Any,
    card: TaskCard,
    entries: Sequence[tuple[str, str]],
) -> list[TaskArtifactVersion]:
    """Append artifact rows the board's writer would skip, and move the card on."""

    return store.append_versions(connection, card, list(entries))


def _submission_file(store: TaskBoardStore, course_id: str, task_id: str) -> Path:
    return (
        store.path.parent
        / "course-work"
        / sanitise_segment(course_id, fallback="course")
        / f"{sanitise_segment(task_id, fallback='task')}.json"
    )


def _read_submissions(store: TaskBoardStore, course_id: str, task_id: str) -> dict[str, Any]:
    path = _submission_file(store, course_id, task_id)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raw = {}
    rows = raw.get("submissions") if isinstance(raw, dict) else None
    return {
        "course_id": course_id,
        "task_id": task_id,
        "submissions": [row for row in rows if isinstance(row, dict)]
        if isinstance(rows, list)
        else [],
    }


def _latest_submission(
    store: TaskBoardStore, course_id: str, task_id: str
) -> dict[str, Any] | None:
    rows = _read_submissions(store, course_id, task_id)["submissions"]
    return rows[-1] if rows else None


# --------------------------------------------------------------------------
# Public surface
# --------------------------------------------------------------------------


def outline(course_id: str, task_id: str) -> dict[str, Any]:
    """The section skeleton this task's course material can actually support."""

    course, card, _store = _load(course_id, task_id)
    return _outline(course, card)


def _version_reference(row: TaskArtifactVersion) -> dict[str, Any]:
    """The lineage shape the first screen needs, without duplicating every artifact."""

    return {"version": row.version, "created_at": row.created_at, "origin": row.origin}


def _draft_payload(card: TaskCard, versions: Sequence[TaskArtifactVersion]) -> dict[str, Any]:
    """The current working copy, or a stable empty version when none was ever written.

    Blank pre-existing cards legitimately have no artifact rows: the task-board
    writer has nothing to lazily preserve while ``card.artifact`` is empty.  The
    coursework surface still has to render that first screen, so version ``0``
    and ``origin=None`` mean precisely "no stored version yet"; they are never
    written back to the board, which numbers real versions from one.
    """

    if not versions:
        return {
            "version": 0,
            "artifact": card.artifact,
            "created_at": card.updated_at,
            "origin": None,
        }
    draft = versions[0]
    return {
        "version": draft.version,
        "artifact": card.artifact,
        "created_at": draft.created_at,
        "origin": draft.origin,
    }


def state(course_id: str, task_id: str) -> dict[str, Any]:
    """One read of the whole surface: baseline, working copy, gate, lineage."""

    course, card, store = _load(course_id, task_id)
    versions = _versions(store, card)
    baseline, baseline_state = _baseline_choice(versions)
    payload: dict[str, Any] = {
        "course_id": course.id,
        "course_name": course.name,
        "task_id": card.id,
        "task_title": card.title,
        "task_updated_at": card.updated_at,
        "language": _language(card, course),
        "baseline": None
        if baseline is None
        else {
            "version": baseline.version,
            "artifact": baseline.artifact,
            "created_at": baseline.created_at,
            "origin": baseline.origin,
        },
        "draft": _draft_payload(card, versions),
        "versions": [_version_reference(row) for row in versions],
        "baseline_state": baseline_state,
        "sections": _parse(card.artifact)["sections"],
        "gate": _gate(baseline.artifact if baseline is not None else None, card.artifact),
        "submission": _latest_submission(store, course_id, card.id),
        "outline": None,
    }
    if baseline is None:
        # The skeleton is only needed while it is still being chosen; afterwards
        # the saved baseline is the reference and no courseware is re-read.
        payload["outline"] = _outline(course, card)
    return payload


def feedback_draft(course_id: str, task_id: str, *, revision: str, section_id: str) -> str:
    """Read the learner's saved draft, without touching its version history."""
    _course, card, _store = _load(course_id, task_id)
    if card.course_id != course_id:
        raise CourseWorkError("task_not_in_course", status=404)
    if card.updated_at != revision:
        raise TaskBoardConflict("The draft changed. Refresh it before requesting feedback.")
    if not section_id:
        return card.artifact
    selected = next(
        (section for section in _parse(card.artifact)["sections"] if section["id"] == section_id),
        None,
    )
    if selected is None:
        raise CourseWorkError("draft_section_not_found", status=404)
    return selected["body"]


def start_draft(
    course_id: str,
    task_id: str,
    sections: Sequence[str] | None = None,
    *,
    expected_updated_at: str | None = None,
) -> dict[str, Any]:
    """Write the baseline and the student's copy as two numbered versions."""

    course, card, store = _load(course_id, task_id)
    existing, existing_state = _baseline_choice(_versions(store, card))
    if existing is not None:
        # Rebuilding would replace work the student may already have written.
        current = state(course_id, card.id)
        return {
            **current,
            "baseline_version": existing.version,
            "baseline_state": existing_state,
            "working_version": current["draft"]["version"],
            "replayed": True,
        }
    payload = _outline(course, card)
    available = payload["sections"]
    wanted = [str(value) for value in (sections or []) if str(value)]
    if wanted:
        unknown = [value for value in wanted if value not in {row["id"] for row in available}]
        if unknown:
            raise CourseWorkError("unknown_section")
        chosen = [row for row in available if row["id"] in set(wanted)]
    else:
        chosen = available
    if not chosen:
        raise CourseWorkError("nothing_to_outline")
    baseline_text = _render(payload, chosen)
    if len(baseline_text) > MAX_DRAFT_CHARS:
        raise CourseWorkError("outline_too_large")
    with closing(store._connect()) as connection, connection:  # noqa: SLF001
        connection.execute("BEGIN IMMEDIATE")
        current = store._get_card(connection, card.id)  # noqa: SLF001
        store._require_version(current, expected_updated_at)  # noqa: SLF001
        rows = _append_versions(
            store,
            connection,
            current,
            [(BASELINE_ORIGIN, baseline_text), ("learner", baseline_text)],
        )
    result = state(course_id, card.id)
    result["baseline_version"] = rows[0].version
    result["working_version"] = rows[1].version
    result["replayed"] = False
    return result


def rebase_draft(
    course_id: str,
    task_id: str,
    *,
    expected_updated_at: str | None = None,
) -> dict[str, Any]:
    """Make the current copy the starting point for the student's next edits.

    Only a draft whose starting point cannot be verified needs this. The copy
    itself is not changed and nothing is submitted: the gate still requires a
    real edit after this point before the draft can be handed in.
    """

    _course, card, store = _load(course_id, task_id)
    _baseline_row, baseline_state = _baseline_choice(_versions(store, card))
    if baseline_state != BASELINE_UNVERIFIED:
        return {**state(course_id, card.id), "replayed": True}
    with closing(store._connect()) as connection, connection:  # noqa: SLF001
        connection.execute("BEGIN IMMEDIATE")
        current = store._get_card(connection, card.id)  # noqa: SLF001
        store._require_version(current, expected_updated_at)  # noqa: SLF001
        if not current.artifact.strip():
            raise CourseWorkError(REASON_EMPTY_DRAFT)
        rows = _append_versions(
            store,
            connection,
            current,
            [(BASELINE_ORIGIN, current.artifact), ("learner", current.artifact)],
        )
    result = state(course_id, card.id)
    result["baseline_version"] = rows[0].version
    result["baseline_state"] = BASELINE_CURRENT
    result["working_version"] = rows[-1].version
    result["replayed"] = False
    return result


def save_draft(
    course_id: str,
    task_id: str,
    artifact: str,
    *,
    expected_updated_at: str | None = None,
) -> dict[str, Any]:
    """Save the student's copy as the next learner version of the same card."""

    _course, card, store = _load(course_id, task_id)
    store.update(
        card.id,
        UpdateCard(artifact=artifact),
        expected_updated_at=expected_updated_at,
    )
    return state(course_id, card.id)


def _require_sources(store: TaskBoardStore, card: TaskCard) -> None:
    """A draft may only be handed in while the originals it cites still match."""

    if not card.sources:
        return
    try:
        store._source_status(card, card.sources, writing=True)  # noqa: SLF001
    except TaskBoardConflict as exc:
        raise CourseWorkError("sources_changed", status=409) from exc


def submit_ready(course_id: str, task_id: str) -> dict[str, Any]:
    """Whether the working copy differs enough to be confirmed and handed in."""

    _course, card, store = _load(course_id, task_id)
    versions = _versions(store, card)
    baseline, baseline_state = _baseline_choice(versions)
    gate = _gate(baseline.artifact if baseline is not None else None, card.artifact)
    if baseline_state == BASELINE_UNVERIFIED:
        gate = {
            **gate,
            "reason": REASON_BASELINE_UNVERIFIED,
            "requires_confirmation": False,
            "changed_sections": [],
            "changed_characters": 0,
        }
    return {
        **gate,
        "task_updated_at": card.updated_at,
        "baseline_version": None if baseline is None else baseline.version,
        "baseline_state": baseline_state,
        "working_version": versions[0].version if versions else 0,
    }


def submit(
    course_id: str,
    task_id: str,
    *,
    expected_updated_at: str,
    confirmed: bool,
) -> dict[str, Any]:
    """Record the version the student explicitly confirmed as their submission."""

    _course, card, store = _load(course_id, task_id)
    store._require_version(card, expected_updated_at)  # noqa: SLF001 - the board's conflict path
    versions = _versions(store, card)
    baseline, baseline_state = _baseline_choice(versions)
    gate = _gate(baseline.artifact if baseline is not None else None, card.artifact)
    if baseline_state == BASELINE_UNVERIFIED:
        # The old acceptance path cannot prove which copy the student started
        # from. Keep the draft and its history, but do not measure it against
        # a starting point that would turn earlier prose into an edit.
        raise CourseWorkError(
            REASON_BASELINE_UNVERIFIED,
            status=409,
            gate={**gate, "reason": REASON_BASELINE_UNVERIFIED, "requires_confirmation": False},
        )
    if not confirmed:
        raise CourseWorkError("confirmation_required", gate=gate)
    if not gate["requires_confirmation"]:
        raise CourseWorkError(gate["reason"], gate=gate)
    _require_sources(store, card)
    draft = versions[0]
    digest = sha256(card.artifact.encode("utf-8")).hexdigest()
    payload = _read_submissions(store, course_id, card.id)
    for row in payload["submissions"]:
        if row.get("version") == draft.version and row.get("artifact_digest") == digest:
            return {"submission": row, "replayed": True, "gate": gate}
    record = {
        "version": draft.version,
        "artifact_digest": digest,
        "submitted_at": datetime.now(timezone.utc).isoformat(),
        "baseline_version": None if baseline is None else baseline.version,
        "baseline_state": baseline_state,
        "changed_sections": list(gate["changed_sections"]),
        "changed_characters": gate["changed_characters"],
        "task_updated_at": expected_updated_at,
    }
    payload["submissions"].append(record)
    atomic_write_json(_submission_file(store, course_id, card.id), payload)
    return {"submission": record, "replayed": False, "gate": gate}


def history(course_id: str, task_id: str) -> dict[str, Any]:
    """Proposal, edits and confirmation, newest first, each diffed to the last."""

    _course, card, store = _load(course_id, task_id)
    versions = _versions(store, card)
    ascending = list(reversed(versions))
    items: list[dict[str, Any]] = []
    for index, version in enumerate(ascending):
        previous = ascending[index - 1] if index else None
        gate = None if previous is None else _gate(previous.artifact, version.artifact)
        if version.origin == BASELINE_ORIGIN:
            summary = "baseline"
        elif version.origin == "agent_confirmed":
            summary = "confirmed_suggestion"
        elif version.origin == "legacy":
            summary = "legacy"
        elif (
            previous is not None
            and previous.origin == BASELINE_ORIGIN
            and version.artifact == previous.artifact
        ):
            summary = "working_copy"
        elif gate is not None and gate["reason"] == REASON_NO_CHANGE:
            summary = "formatting_only"
        elif gate is not None and gate["reason"] == REASON_EMPTY_DRAFT:
            summary = "cleared"
        else:
            summary = "edited"
        items.append(
            {
                "version": version.version,
                "origin": version.origin,
                "created_at": version.created_at,
                "summary": summary,
                "sections_changed": [] if gate is None else gate["changed_sections"],
                "changed_characters": 0 if gate is None else gate["changed_characters"],
            }
        )
    baseline, baseline_state = _baseline_choice(versions)
    submission = _latest_submission(store, course_id, card.id)
    submitted_version = None if submission is None else submission.get("version")
    for item in items:
        item["submitted"] = item["version"] == submitted_version
    return {
        "course_id": course_id,
        "task_id": card.id,
        "baseline_version": None if baseline is None else baseline.version,
        "baseline_state": baseline_state,
        "working_version": versions[0].version if versions else 0,
        "submission_version": submitted_version,
        "items": list(reversed(items)),
    }


def _yaml(value: object) -> str:
    """A JSON scalar is a valid YAML scalar, and JSON never leaves a quote open."""

    return json.dumps(value, ensure_ascii=False)


def export_markdown(course_id: str, task_id: str) -> tuple[str, str]:
    """The student's own copy of the lineage, as ``(filename, markdown)``."""

    course, card, store = _load(course_id, task_id)
    lineage = history(course_id, card.id)
    submission = _latest_submission(store, course_id, card.id)
    lines = [
        "---",
        f"course: {_yaml(course.name)}",
        f"course_id: {_yaml(course.id)}",
        f"task: {_yaml(card.title)}",
        f"task_id: {_yaml(card.id)}",
        f"exported_at: {_yaml(datetime.now(timezone.utc).isoformat())}",
        f"draft_version: {lineage['working_version']}",
        f"baseline_version: {lineage['baseline_version']}",
        f"baseline_state: {lineage['baseline_state']}",
        "versions:",
    ]
    for item in reversed(lineage["items"]):
        lines.extend(
            [
                f"  - version: {item['version']}",
                f"    origin: {item['origin']}",
                f"    created_at: {_yaml(item['created_at'])}",
                f"    summary: {item['summary']}",
                "    sections_changed: [" + ", ".join(item["sections_changed"]) + "]",
                f"    changed_characters: {item['changed_characters']}",
                f"    submitted: {str(item['submitted']).lower()}",
            ]
        )
    if submission is not None:
        lines.extend(
            [
                "submission:",
                f"  version: {submission.get('version')}",
                f"  baseline_version: {submission.get('baseline_version')}",
                f"  submitted_at: {_yaml(submission.get('submitted_at'))}",
            ]
        )
    lines.extend(["---", ""])
    lines.append(card.artifact.rstrip("\n"))
    return f"{_export_filename(card.title)}.md", "\n".join(lines).rstrip("\n") + "\n"


def _export_filename(title: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", title or "").strip(" .-")
    return cleaned[:80] or "coursework-draft"
