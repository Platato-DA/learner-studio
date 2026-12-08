"""The review pack is a copy of what the student can already read."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from pathlib import Path

from deeptutor.services import review_pack
from deeptutor.services.course_materials.service import (
    CourseMaterialService,
    reset_course_material_service,
)
from deeptutor.services.course_materials.types import (
    MATERIAL_READY,
    CourseMaterial,
    Evidence,
    KnowledgePoint,
)
from deeptutor.services.course_practice import CoursePracticeStore
from deeptutor.services.courses import CourseService

MATERIALS = Path(__file__).resolve().parents[2] / "evaluation" / "materials"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr("deeptutor.services.course_materials.service._SERVICES", {})
    courses = CourseService(root=tmp_path / "courses")
    materials = CourseMaterialService(root=tmp_path / "materials")
    practice = CoursePracticeStore(root=tmp_path / "practice", material_service=materials)
    # review_pack binds these names at import time, so patch the names it uses.
    monkeypatch.setattr(review_pack, "get_course_service", lambda: courses)
    monkeypatch.setattr(review_pack, "get_course_material_service", lambda: materials)
    monkeypatch.setattr(
        "deeptutor.services.course_practice.get_course_practice_store", lambda: practice
    )
    monkeypatch.setattr(review_pack, "list_attempts", practice.list_attempts)
    course = courses.create(name="Linear structures", description="")
    data = (MATERIALS / "stem-a.pdf").read_bytes()
    material = materials.import_material(
        course.id, filename="stem-a.pdf", data=data, background=False
    )
    yield courses, materials, practice, course, material
    reset_course_material_service()


def test_the_pack_lists_only_points_it_can_still_quote(env):
    _courses, _materials, _practice, course, material = env
    pack = review_pack.build_pack(course.id)

    assert pack["counts"]["materials"] == 1
    assert pack["counts"]["points"] == len(material.knowledge_points) > 0
    assert pack["counts"]["stale_points"] == 0
    first = pack["points"][0]
    assert first["quote"] and first["quote"] in _page_text(
        _materials, course.id, material.id, first["page"]
    )
    assert first["version"] == material.version
    assert first["filename"] == "stem-a.pdf"


def test_a_changed_file_turns_the_quote_into_a_stated_gap(env):
    _courses, materials, _practice, course, material = env
    # Replacing the original changes its digest; the old quotes can no longer
    # be proven, so the pack must say so rather than reprint them.
    _original(materials, course.id, material.id).write_bytes(b"%PDF-1.4 not the same file")
    pack = review_pack.build_pack(course.id)

    assert pack["counts"]["stale_points"] == len(pack["points"])
    assert all(point["quote"] == "" for point in pack["points"])
    markdown = review_pack.render_markdown(pack)
    assert "引文未导出" in markdown
    rows = review_pack.render_points_csv(pack).splitlines()
    assert rows[1].split(",")[-1] == "yes"


def test_mistakes_and_needs_review_stay_separate(env):
    _courses, _materials, practice, course, material = env
    point = material.knowledge_points[0]
    cards = practice.build_practice_set(course.id, point.id)
    cloze = next(item for item in cards["items"] if item["kind"] == "cloze")
    recall = next(item for item in cards["items"] if item["kind"] == "recall")
    versioned = {"material_id": cards["material_id"], "version": cards["source"]["version"]}
    practice.record_attempt(
        course.id,
        point.id,
        {"item_id": cloze["item_id"], "answer": "definitely wrong", **versioned},
    )
    practice.record_attempt(
        course.id, point.id, {"item_id": recall["item_id"], "answer": "my own words", **versioned}
    )

    pack = review_pack.build_pack(course.id)
    assert pack["counts"]["attempts"] == 2
    assert pack["counts"]["mistakes"] == 1
    assert pack["mistakes"][0]["verdict"] == "incorrect"
    markdown = review_pack.render_markdown(pack)
    assert "你写的：definitely wrong" in markdown
    assert "my own words" not in markdown.split("## 错题本")[1].split("## 闪卡")[0]


def test_an_attempt_against_a_replaced_text_is_not_a_current_mistake(env):
    _courses, _materials, practice, course, material = env
    point = material.knowledge_points[0]
    cards = practice.build_practice_set(course.id, point.id)
    cloze = next(item for item in cards["items"] if item["kind"] == "cloze")
    practice.record_attempt(
        course.id,
        point.id,
        {
            "item_id": cloze["item_id"],
            "answer": "still wrong",
            "material_id": cards["material_id"],
            "version": cards["source"]["version"],
        },
    )
    # This row describes a page the file no longer holds: ids and version both
    # diverge from the material the pack binds this point to.
    practice._append_event(
        practice.attempts_file(course.id),
        {
            "point_id": point.id,
            "item_id": "old-item",
            "verdict": "incorrect",
            "answer": "old answer",
            "expected": "old passage",
            "material_id": "older-material",
            "version": "older-version",
            "kind": "cloze",
            "attempt_at": "2026-11-01T08:00:00+00:00",
        },
    )

    pack = review_pack.build_pack(course.id)

    assert pack["counts"]["attempts"] == 2
    # Only the current-version wrong answer is a mistake; the stale row stays
    # visible in attempts and in the dropped count, not in the mistake book.
    assert pack["counts"]["mistakes"] == 1
    assert pack["counts"]["dropped_stale_attempts"] == 1
    assert pack["mistakes"][0]["answer"] == "still wrong"
    stale = next(row for row in pack["attempts"] if row["stale_version"])
    assert stale["answer"] == "old answer"
    attempts_csv = review_pack.render_attempts_csv(pack)
    assert attempts_csv.splitlines()[0].endswith("stale_version")


def test_the_pack_carries_the_evidence_identity_into_both_formats(env):
    _courses, _materials, _practice, course, material = env
    pack = review_pack.build_pack(course.id)
    content, media, filename = review_pack.render_pack(pack, "md")
    assert media.startswith("text/markdown") and filename.endswith(".md")
    assert material.version[:12] in content
    assert "复习包" in content

    content, media, filename = review_pack.render_pack(pack, "csv")
    assert media.startswith("text/csv") and filename.endswith(".csv")
    header = content.splitlines()[0]
    assert header == "point_id,title,unit,weight,mastery,material,version,location,quote,stale"
    assert material.version[:12] in content


def test_a_course_without_readable_material_says_so(env):
    courses, _materials, _practice, _course, _material = env
    empty = courses.create(name="Empty", description="")
    pack = review_pack.build_pack(empty.id)
    assert pack["counts"] == {
        "materials": 0,
        "points": 0,
        "attempts": 0,
        "mistakes": 0,
        "stale_points": 0,
        "dropped_stale_attempts": 0,
        "uncovered_units": 0,
        "weak_points": 0,
        "diagnosis_points": 0,
    }
    assert "没有可读的课件。" in review_pack.render_markdown(pack)


def test_a_course_with_an_outline_keeps_its_unit_rows(env):
    """The live course stores units as dataclasses, not mappings.

    Reading the pack must survive that shape: an outline with weights is the
    whole reason a pack can say how much a point is worth, so a pack that
    crashes on it would take the course page's panel down with it.
    """

    courses, _materials, _practice, course, material = env
    courses.set_syllabus(
        course.id,
        [
            {"title": "Layers of the atmosphere", "topics": ["atmosphere"], "weight": 40},
            {"title": "Light and colour", "topics": ["light"], "weight": 60},
        ],
    )

    pack = review_pack.build_pack(course.id)

    assert pack["counts"]["points"] == len(material.knowledge_points) > 0
    assert pack["counts"]["materials"] == 1
    content, _media, _filename = review_pack.render_pack(pack, "md")
    assert material.version[:12] in content


def _original(materials: CourseMaterialService, course_id: str, material_id: str) -> Path:
    return materials._original_path(course_id, material_id, "stem-a.pdf")


def _page_text(
    materials: CourseMaterialService, course_id: str, material_id: str, page: int
) -> str:
    return str(materials.page_text(course_id, material_id, page)["page"]["text"])


def _point(point_id, title, *, unit="", weight=None, mastery=None, status="confirmed", stale=False):
    return {
        "point_id": point_id,
        "title": title,
        "unit_title": unit,
        "weight": weight,
        "mastery": mastery,
        "status": status,
        "stale": stale,
        "page": 1,
        "page_kind": "page",
        "material_id": "material-1",
        "filename": "notes.pdf",
        "version": "v" * 64,
    }


def test_the_sprint_ranks_measured_weak_points_and_keeps_unknowns_separate():
    units = {
        "u1": {"title": "相关与因果", "weight": 40, "exam_date": "2026-12-01"},
        "u2": {"title": "概率", "weight": 60, "exam_date": ""},
    }
    sprint = review_pack._sprint(
        [
            _point("p1", "相关不等于因果", unit="相关与因果", weight=40, mastery=0.2),
            _point("p2", "条件概率", unit="相关与因果", weight=40, mastery=None),
            _point("p3", "未对齐点", weight=None, mastery=0.9),
            _point("p4", "失效点", unit="概率", weight=60, mastery=0.1, stale=True),
            _point("p5", "候选点", unit="概率", weight=60, mastery=0.1, status="candidate"),
        ],
        units,
    )

    assert [row["point_id"] for row in sprint["weak_points"]] == ["p1"]
    assert sprint["weak_points"][0]["priority"] == 32.0
    assert [row["point_id"] for row in sprint["diagnosis_points"]] == ["p2"]
    assert [row["unit_id"] for row in sprint["uncovered_units"]] == ["u2"]
    assert sprint["unweighted_points"] == 1
    assert [row["point_id"] for row in sprint["today_practice"]] == ["p1", "p2"]
    assert [row["reason"] for row in sprint["today_practice"]] == ["weak", "diagnose"]


def test_the_markdown_pack_prints_the_sprint_and_its_gaps():
    pack = {
        "course_name": "统计",
        "exported_at": "2026-11-13T10:00:00",
        "timezone": "UTC",
        "counts": {
            "materials": 0,
            "points": 2,
            "attempts": 0,
            "mistakes": 0,
            "stale_points": 0,
            "dropped_stale_attempts": 0,
        },
        "materials": [],
        "points": [],
        "attempts": [],
        "mistakes": [],
        "sprint": {
            "uncovered_units": [{"title": "概率", "weight": 60}],
            "weak_points": [
                {"title": "相关不等于因果", "weight": 40, "mastery": 0.2, "priority": 32.0}
            ],
            "diagnosis_points": [{"title": "条件概率", "weight": 60}],
            "today_practice": [{"title": "相关不等于因果"}, {"title": "条件概率"}],
            "notes": ["另有 1 个已确认知识点没有考纲权重，未进入冲刺排序。"],
        },
    }

    markdown = review_pack.render_markdown(pack)

    assert "## 考前冲刺" in markdown
    assert "未覆盖考纲单元：概率（权重 60%）" in markdown
    assert "相关不等于因果（权重 40% · 掌握 20% · 优先级 32.0）" in markdown
    assert "待诊断：条件概率（权重 60% · 尚未测过）" in markdown
    assert "今日练习：相关不等于因果、条件概率" in markdown
    assert "另有 1 个已确认知识点没有考纲权重" in markdown
