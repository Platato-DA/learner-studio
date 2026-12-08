"""The review plan ranks what is known, and says so about what is not."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from deeptutor.services import study_plan
from deeptutor.services.course_materials.types import KP_CANDIDATE, KP_CONFIRMED, KP_STALE

NOW = datetime(2026, 11, 8, 9, 0, tzinfo=timezone.utc)


def _course(*, name: str = "数据结构", syllabus=()) -> SimpleNamespace:
    return SimpleNamespace(id="course-1", name=name, syllabus=list(syllabus))


def _unit(
    unit_id: str,
    title: str,
    *,
    weight: float | None = None,
    exam_date: str = "",
    position: int = 0,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=unit_id,
        title=title,
        weight=weight,
        exam_date=exam_date,
        position=position,
    )


def _point(
    point_id: str,
    title: str,
    *,
    status: str = KP_CONFIRMED,
    page: int = 1,
    evidence: tuple[int, ...] = (),
    matches: tuple[tuple[str, float], ...] = (),
) -> SimpleNamespace:
    return SimpleNamespace(
        id=point_id,
        title=title,
        status=status,
        page=page,
        evidence=[SimpleNamespace(page=number) for number in evidence],
        syllabus_matches=[
            SimpleNamespace(unit_id=unit_id, score=score) for unit_id, score in matches
        ],
    )


def _material(
    material_id: str = "m1",
    *,
    filename: str = "讲义.pdf",
    status: str = "ready",
    points=(),
    units=None,
    page_kind: str = "page",
) -> SimpleNamespace:
    if units is None:
        units = [
            {
                "unit_id": match.unit_id,
                "status": "confirmed",
                "candidates": [{"point_id": point.id}],
            }
            for point in points
            for match in point.syllabus_matches
        ]
    return SimpleNamespace(
        id=material_id,
        filename=filename,
        status=status,
        knowledge_points=list(points),
        units=list(units),
        page_kind=page_kind,
    )


@pytest.fixture()
def plan(monkeypatch):
    state = {"course": _course(), "materials": []}
    monkeypatch.setattr(
        study_plan,
        "get_course_service",
        lambda: SimpleNamespace(get=lambda course_id: state["course"]),
    )
    monkeypatch.setattr(
        study_plan,
        "get_course_material_service",
        lambda: SimpleNamespace(list_materials=lambda course_id: state["materials"]),
    )
    monkeypatch.setattr(
        study_plan,
        "mastery_evidence",
        lambda course_id: {
            "mastery": {},
            "pending_review": 0,
            "measured_points": 0,
            "dropped_stale": [],
        },
    )
    return state


def test_weight_and_mastery_together_decide_the_order(plan, monkeypatch):
    plan["course"] = _course(
        syllabus=[
            _unit("u_light", "小分单元", weight=40.0),
            _unit("u_heavy", "大分单元", weight=80.0, position=1),
        ]
    )
    plan["materials"] = [
        _material(
            points=[
                _point("kp_light", "线性表", matches=(("u_light", 0.9),)),
                _point("kp_heavy", "红黑树", matches=(("u_heavy", 0.9),)),
            ]
        )
    ]
    monkeypatch.setattr(
        study_plan,
        "mastery_evidence",
        lambda course_id: {
            "mastery": {"kp_light": 0.0, "kp_heavy": 0.75},
            "pending_review": 0,
            "measured_points": 2,
            "dropped_stale": [],
        },
    )

    report = study_plan.build_plan("course-1", now=NOW, tz="UTC")
    items = report["items"]
    # 40 * (1 - 0) = 40 beats 80 * (1 - 0.75) = 20; weighting alone would invert this.
    assert [item["point_id"] for item in items] == ["kp_light", "kp_heavy"]
    assert [item["priority"] for item in items] == [40.0, 20.0]
    assert [item["mastery"] for item in items] == [0.0, 0.75]
    assert {item["diagnosis"] for item in items} == {study_plan.DIAGNOSIS_EVIDENCED}
    assert all("有测评" in item["reason"] for item in items)
    assert report["basis"] == {"has_syllabus": True, "has_weights": True, "has_mastery": True}

    # Same inputs, same plan — nothing here depends on a clock or a random order.
    assert study_plan.build_plan("course-1", now=NOW, tz="UTC") == report


def test_an_unknown_weight_stays_unknown_and_ranks_last(plan):
    plan["course"] = _course(syllabus=[_unit("u_weighted", "有分数", weight=40.0)])
    plan["materials"] = [
        _material(
            points=[
                _point("kp_free", "没有归属的知识点"),
                _point("kp_weighted", "有归属的知识点", matches=(("u_weighted", 0.9),)),
            ]
        )
    ]

    report = study_plan.build_plan("course-1", now=NOW, tz="UTC")
    items = report["items"]
    assert [item["point_id"] for item in items] == ["kp_weighted", "kp_free"]
    assert items[0]["weight"] == 40.0
    # Not 0, not the average of the others — still nothing.
    assert items[1]["weight"] is None
    assert items[1]["priority"] == 0.0
    assert "考纲没有权重" in items[1]["reason"]
    assert any("没有对应的考纲权重" in note for note in report["notes"])


def test_a_course_without_any_weight_says_so_instead_of_guessing(plan):
    plan["course"] = _course(
        syllabus=[_unit("u1", "第一单元"), _unit("u2", "第二单元", position=1)]
    )
    plan["materials"] = [
        _material(
            points=[
                _point("kp_a", "第一点", matches=(("u1", 0.9),)),
                _point("kp_b", "第二点", matches=(("u2", 0.9),)),
            ]
        )
    ]

    report = study_plan.build_plan("course-1", now=NOW, tz="UTC")
    assert {item["weight"] for item in report["items"]} == {None}
    assert report["basis"]["has_weights"] is False
    assert any("考纲没有填权重" in note for note in report["notes"])


def test_claimed_and_undiagnosed_are_kept_apart(plan):
    plan["course"] = _course(syllabus=[_unit("u1", "树", weight=40.0)])
    plan["materials"] = [
        _material(
            points=[
                _point("kp_candidate", "凸包", status=KP_CANDIDATE, matches=(("u1", 0.9),)),
                _point("kp_confirmed", "二叉树", status=KP_CONFIRMED, matches=(("u1", 0.9),)),
            ]
        )
    ]

    report = study_plan.build_plan("course-1", now=NOW, tz="UTC")
    by_id = {item["point_id"]: item for item in report["items"]}
    assert by_id["kp_candidate"]["diagnosis"] == study_plan.DIAGNOSIS_UNDIAGNOSED
    assert by_id["kp_candidate"]["mastery"] is None
    assert "先做诊断" in by_id["kp_candidate"]["reason"]
    # A confirmation is the student's claim, not a measurement.
    assert by_id["kp_confirmed"]["diagnosis"] == study_plan.DIAGNOSIS_CLAIMED
    assert by_id["kp_confirmed"]["mastery"] is None
    assert "还没有测评" in by_id["kp_confirmed"]["reason"]
    assert report["basis"]["has_mastery"] is False


def test_unreadable_material_and_stale_points_are_left_out(plan):
    plan["course"] = _course(syllabus=[])
    plan["materials"] = [
        _material("m_ready", points=[_point("kp_keep", "可读的课件", evidence=(3,))]),
        _material("m_failed", status="failed", points=[_point("kp_failed", "没解析完")]),
        _material("m_partial", status="partial", points=[_point("kp_partial", "部分可读")]),
        _material("m_ready2", points=[_point("kp_stale", "过期的点", status=KP_STALE)]),
    ]

    report = study_plan.build_plan("course-1", now=NOW, tz="UTC")
    ids = [item["point_id"] for item in report["items"]]
    assert set(ids) == {"kp_keep", "kp_partial"}
    assert "kp_failed" not in ids
    assert "kp_stale" not in ids
    kept = next(item for item in report["items"] if item["point_id"] == "kp_keep")
    assert kept["sources"] == [
        {"material_id": "m_ready", "filename": "讲义.pdf", "page": 3, "page_kind": "page"}
    ]


def test_a_close_exam_compresses_the_schedule_and_admits_the_overflow(plan):
    plan["course"] = _course(syllabus=[_unit("u_exam", "期中考试", exam_date="2026-11-11")])
    plan["materials"] = [
        _material(points=[_point(f"kp_{index}", f"知识点{index}") for index in range(1, 6)])
    ]

    report = study_plan.build_plan("course-1", now=NOW, tz="UTC", daily_minutes=25)
    assert report["exam"] == {
        "unit_id": "u_exam",
        "title": "期中考试",
        "date": "2026-11-11",
        "days": 3,
    }
    # Two free days before the exam (11-09, 11-10): the rest stacks on the last one.
    assert [item["due"] for item in report["items"]] == [
        "2026-11-09",
        "2026-11-10",
        "2026-11-10",
        "2026-11-10",
        "2026-11-10",
    ]
    assert [item["minutes"] for item in report["items"]] == [25, 25, 25, 25, 25]
    note = next(note for note in report["notes"] if "排不进" in note)
    assert "3 个知识点" in note
    assert "75 分钟" in note


def test_a_month_only_exam_date_is_read_as_the_first_of_that_month(plan):
    plan["course"] = _course(syllabus=[_unit("u_final", "期末考试", exam_date="2026-12")])
    plan["materials"] = [_material(points=[_point("kp_1", "绪论")])]

    report = study_plan.build_plan("course-1", now=NOW, tz="UTC")
    assert report["exam"]["date"] == "2026-12-01"
    assert any("按 2026-12-01 计算" in note for note in report["notes"])


def test_an_unconfirmed_match_never_borrows_the_units_weight(plan):
    # A suggested alignment is a guess, not the student's word: until they
    # confirm the row, the point keeps weight None instead of silently
    # inheriting the unit's 40.
    plan["course"] = _course(syllabus=[_unit("u1", "树", weight=40.0)])
    plan["materials"] = [
        _material(
            points=[_point("kp_guess", "只被建议过的点", matches=(("u1", 0.9),))],
            units=[
                {
                    "unit_id": "u1",
                    "status": "suggested",
                    "candidates": [{"point_id": "kp_guess"}],
                }
            ],
        )
    ]

    report = study_plan.build_plan("course-1", now=NOW, tz="UTC")
    item = report["items"][0]
    assert item["unit_id"] is None
    assert item["weight"] is None


def test_the_plan_version_identifies_the_plan_not_the_clock(plan):
    plan["course"] = _course(syllabus=[_unit("u1", "树", weight=40.0)])
    plan["materials"] = [_material(points=[_point("kp_1", "二叉树", matches=(("u1", 0.9),))])]

    morning = study_plan.build_plan("course-1", now=NOW, tz="UTC")
    evening = study_plan.build_plan(
        "course-1",
        now=NOW.replace(hour=18),
        tz="UTC",
    )
    assert morning["plan_version"] == evening["plan_version"]
    assert morning["generated_at"] != evening["generated_at"]

    plan["materials"] = [_material(points=[_point("kp_1", "平衡二叉树", matches=(("u1", 0.9),))])]
    changed = study_plan.build_plan("course-1", now=NOW, tz="UTC")
    assert changed["plan_version"] != morning["plan_version"]


def test_a_course_without_readable_material_returns_an_empty_plan(plan):
    plan["course"] = _course(syllabus=[])
    plan["materials"] = [_material(status="queued", points=[_point("kp_1", "还在排队")])]

    report = study_plan.build_plan("course-1", now=NOW, tz="UTC")
    assert report["items"] == []
    assert report["notes"] == [study_plan.NO_MATERIAL_NOTE]
    assert report["basis"] == {"has_syllabus": False, "has_weights": False, "has_mastery": False}
    assert report["timezone"] == "UTC"


def test_a_point_in_two_confirmed_rows_picks_the_higher_scored_unit(plan):
    # The same point can sit in two confirmed alignment rows; its weight comes
    # from the row it scored highest against, not from whichever row happens
    # to be listed first.
    plan["course"] = _course(
        syllabus=[
            _unit("u_low", "低分单元", weight=10.0),
            _unit("u_high", "高分单元", weight=90.0, position=1),
        ]
    )
    plan["materials"] = [
        _material(
            points=[_point("kp_shared", "共享知识点")],
            units=[
                {
                    "unit_id": "u_low",
                    "status": "confirmed",
                    "candidates": [{"point_id": "kp_shared", "score": 0.4}],
                },
                {
                    "unit_id": "u_high",
                    "status": "confirmed",
                    "candidates": [{"point_id": "kp_shared", "score": 0.9}],
                },
            ],
        )
    ]

    report = study_plan.build_plan("course-1", now=NOW, tz="UTC")
    item = report["items"][0]
    assert item["unit_id"] == "u_high"
    assert item["unit_title"] == "高分单元"
    assert item["weight"] == 90.0


def _calendar_card(card_id: str, title: str, due_at: str, **changes):
    return {
        "id": card_id,
        "title": title,
        "note": "",
        "status": "todo",
        "archived": False,
        "skipped": False,
        "workspace_id": "study",
        "kind": "exam",
        "course_id": "c1",
        "due_at": due_at,
        "created_at": "2026-11-18T10:00:00+00:00",
        "updated_at": "2026-11-18T10:00:00+00:00",
        **changes,
    }


def test_confirmed_tasks_ics_writes_open_board_cards_and_rescheduled_dates():
    first = _calendar_card(
        "card-1",
        "极限的定义与运算法则，含夹逼准则与单调有界收敛准则在考试中的典型应用",
        "2026-11-19T15:59:59+00:00",
        note="先看书\n再做题; 例题, 1",
    )
    second = _calendar_card("card-2", "中值定理; 罗尔, 拉格朗日", "2026-11-20T15:59:59+00:00")

    ics = study_plan.confirmed_tasks_ics(
        [first, second],
        course_id="c1",
        course_name="数据结构",
        workspace_id="study",
        tz="Asia/Shanghai",
    )
    assert ics.startswith("BEGIN:VCALENDAR\r\n")
    assert ics.endswith("END:VCALENDAR\r\n")
    assert ics.count("BEGIN:VEVENT") == 2
    assert "UID:card-1@learner-studio" in ics
    assert "DTSTART;VALUE=DATE:20261119" in ics
    assert "中值定理\\; 罗尔\\, 拉格朗日" in ics
    assert "课程：数据结构" in ics
    assert "先看书\\n再做题\\; 例题\\, 1" in ics
    assert "考纲没有权重" not in ics
    assert "掌握度未知" not in ics
    assert "先做诊断" not in ics
    for line in ics.split("\r\n"):
        assert len(line.encode("utf-8")) <= 75

    moved = study_plan.confirmed_tasks_ics(
        [{**first, "due_at": "2026-11-21T15:59:59+00:00"}, second],
        course_id="c1",
        course_name="数据结构",
        workspace_id="study",
        tz="Asia/Shanghai",
    )
    assert "UID:card-1@learner-studio" in moved
    assert "DTSTART;VALUE=DATE:20261121" in moved
    assert "DTSTART;VALUE=DATE:20261119" not in moved


def test_confirmed_tasks_ics_exports_a_valid_empty_calendar_and_excludes_closed_cards():
    open_card = _calendar_card("open", "Open", "2026-11-19T15:59:59+00:00")
    excluded = [
        {**open_card, "id": "done", "status": "done"},
        {**open_card, "id": "skipped", "skipped": True},
        {**open_card, "id": "archived", "archived": True},
        {**open_card, "id": "idea", "kind": "idea"},
        {**open_card, "id": "other-course", "course_id": "other"},
        {**open_card, "id": "other-workspace", "workspace_id": "other"},
        {**open_card, "id": "undated", "due_at": None},
    ]
    ics = study_plan.confirmed_tasks_ics(
        excluded, course_id="c1", course_name="数据结构", workspace_id="study", tz="UTC"
    )
    assert ics.startswith("BEGIN:VCALENDAR\r\n")
    assert ics.endswith("END:VCALENDAR\r\n")
    assert "BEGIN:VEVENT" not in ics
