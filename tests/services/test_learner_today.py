"""Today's agenda is the student's own day, in their own zone."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from deeptutor.services import learner_today
from deeptutor.services.course_materials.types import KP_CANDIDATE, KP_CONFIRMED

TODAY = datetime(2026, 11, 8, 9, 0, tzinfo=timezone.utc)


def _course(**overrides):
    base = dict(
        id="course-1",
        name="数据结构",
        color="#C65D2E",
        status="active",
        syllabus=[
            {
                "id": "u1",
                "title": "线性表",
                "topics": [],
                "covered": False,
                "weight": None,
                "exam_date": "",
            },
            {
                "id": "u2",
                "title": "树与二叉树",
                "topics": [],
                "covered": False,
                "weight": 40.0,
                "exam_date": "2026-12-15",
            },
        ],
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _material(points=(), status="ready"):
    return SimpleNamespace(
        status=status,
        knowledge_points=[
            SimpleNamespace(id=point_id, status=point_status) for point_id, point_status in points
        ],
    )


def _card(title, *, course_id="course-1", due=None, status="todo", archived=False, skipped=False):
    return SimpleNamespace(
        title=title,
        course_id=course_id,
        due_at=due,
        status=status,
        archived=archived,
        skipped=skipped,
        updated_at="2026-11-01T09:00:00+00:00",
    )


@pytest.fixture()
def agenda(monkeypatch):
    state = {
        "courses": [_course()],
        "materials": {"course-1": [_material([("kp_1", KP_CONFIRMED), ("kp_2", KP_CANDIDATE)])]},
        "cards": [],
    }
    monkeypatch.setattr(
        learner_today,
        "get_course_service",
        lambda: SimpleNamespace(list_courses=lambda: state["courses"]),
    )
    monkeypatch.setattr(
        learner_today,
        "get_course_material_service",
        lambda: SimpleNamespace(
            list_materials=lambda course_id: state["materials"].get(course_id, [])
        ),
    )
    monkeypatch.setattr(
        learner_today,
        "get_task_board_store",
        lambda: SimpleNamespace(read=lambda: SimpleNamespace(cards=state["cards"])),
    )
    return state


def test_the_next_exam_and_the_review_gap_are_reported(agenda):
    report = learner_today.build_today("Asia/Shanghai", now=TODAY)
    course = report["courses"][0]
    assert report["today"] == "2026-11-08"
    assert report["timezone"] == "Asia/Shanghai"
    assert course["exam"] == {
        "unit_id": "u2",
        "title": "树与二叉树",
        "date": "2026-12-15",
        "days": 37,
        "weight": 40.0,
    }
    assert course["points"] == {"total": 2, "confirmed": 1, "to_review": 1}
    assert report["totals"]["to_review"] == 1
    assert report["totals"]["exams_this_week"] == 0


def test_the_day_follows_the_students_zone(agenda):
    late = datetime(2026, 11, 8, 23, 30, tzinfo=timezone.utc)
    assert learner_today.build_today("Asia/Shanghai", now=late)["today"] == "2026-11-09"
    assert learner_today.build_today("UTC", now=late)["today"] == "2026-11-08"
    assert learner_today.build_today("Not/AZone", now=late)["today"] == "2026-11-08"


def test_open_work_and_overdue_deadlines_are_separated(agenda):
    agenda["cards"] = [
        _card("读完二叉树的定义", due="2026-11-08"),
        _card("做十道遍历题", due="2026-11-06"),
        _card("写周记", due="2026-11-20"),
        _card("已完成的事", due="2026-11-07", status="done"),
        _card("别人的课", course_id="course-2", due="2026-11-09"),
        _card("归档的", due="2026-11-09", archived=True),
    ]
    course = learner_today.build_today("Asia/Shanghai", now=TODAY)["courses"][0]
    assert course["open_tasks"] == 3
    assert [row["title"] for row in course["due"]] == ["做十道遍历题", "读完二叉树的定义", "写周记"]
    assert course["due"][0]["overdue"] is True
    assert course["due_today"] == ["做十道遍历题", "读完二叉树的定义"]


def test_a_skipped_card_is_not_open_work(agenda):
    agenda["cards"] = [
        _card("读完二叉树的定义", due="2026-11-08"),
        _card("跳过的复习项", due="2026-11-08", skipped=True),
    ]
    course = learner_today.build_today("Asia/Shanghai", now=TODAY)["courses"][0]
    assert course["open_tasks"] == 1
    assert course["due_today"] == ["读完二叉树的定义"]


def test_a_course_number_reused_by_a_restore_does_not_mix_workspace_tasks(agenda, monkeypatch):
    original = _card("Original task", due="2026-11-08")
    restored = _card("Restored task", due="2026-11-08")
    restored.workspace_id = "recovered"
    agenda["cards"] = [original, restored]
    monkeypatch.setattr(learner_today, "current_workspace_id", lambda: "recovered")

    course = learner_today.build_today("UTC", now=TODAY)["courses"][0]
    assert course["open_tasks"] == 1
    assert course["due_today"] == ["Restored task"]


def test_a_course_without_material_or_dates_says_nothing_it_cannot_prove(agenda):
    agenda["materials"] = {}
    agenda["courses"] = [_course(syllabus=[])]
    report = learner_today.build_today("Asia/Shanghai", now=TODAY)
    course = report["courses"][0]
    assert course["exam"] is None
    assert course["points"] is None
    assert course["materials"] == 0
    assert report["totals"]["to_review"] == 0


def test_unreadable_material_does_not_count_as_review_progress(agenda):
    agenda["materials"] = {
        "course-1": [
            _material([("kp_1", KP_CONFIRMED)], status="failed"),
            _material([("kp_2", KP_CANDIDATE)], status="ready"),
        ]
    }
    course = learner_today.build_today("Asia/Shanghai", now=TODAY)["courses"][0]
    assert course["points"] == {"total": 1, "confirmed": 0, "to_review": 1}
    assert course["materials"] == 1


def test_the_whole_upload_set_is_reported_alongside_the_readable_slice(agenda):
    agenda["materials"] = {
        "course-1": [
            _material([("kp_1", KP_CONFIRMED)], status="ready"),
            _material([("kp_2", KP_CANDIDATE)], status="partial"),
            _material(status="parsing"),
            _material(status="failed"),
            _material(status="interrupted"),
        ]
    }
    course = learner_today.build_today("Asia/Shanghai", now=TODAY)["courses"][0]
    assert course["materials"] == 2
    assert course["material_state"] == {
        "total": 5,
        "readable": 2,
        "processing": 1,
        "unreadable": 2,
    }


def test_due_items_carry_the_task_they_came_from(agenda):
    agenda["cards"] = [_card("读完二叉树的定义", due="2026-11-08")]
    card_row = agenda["cards"][0]
    card_row.id = "task-9"
    course = learner_today.build_today("Asia/Shanghai", now=TODAY)["courses"][0]
    assert course["due"] == [
        {
            "task_id": "task-9",
            "title": "读完二叉树的定义",
            "due_at": "2026-11-08",
            "overdue": False,
            "updated_at": "2026-11-01T09:00:00+00:00",
        }
    ]


def test_archived_courses_stay_out_of_today(agenda):
    agenda["courses"] = [
        _course(id="c1", name="进行中"),
        _course(id="c2", name="旧课", status="archived"),
    ]
    report = learner_today.build_today("Asia/Shanghai", now=TODAY)
    assert [row["name"] for row in report["courses"]] == ["进行中"]


def test_courses_with_exams_come_before_courses_without(agenda):
    agenda["courses"] = [
        _course(id="c1", name="没有日期", syllabus=[]),
        _course(
            id="c2",
            name="有日期",
            syllabus=[{"id": "u1", "title": "期中", "exam_date": "2026-11-12"}],
        ),
    ]
    report = learner_today.build_today("Asia/Shanghai", now=TODAY)
    assert [row["name"] for row in report["courses"]] == ["有日期", "没有日期"]
    assert report["totals"]["exams_this_week"] == 1


def test_real_syllabus_units_are_read_like_the_service_returns_them(agenda):
    """The course service hands back dataclasses, not the dicts used above."""

    from deeptutor.services.courses import SyllabusUnit

    agenda["courses"] = [
        _course(
            syllabus=[
                SyllabusUnit(
                    id="u1",
                    position=0,
                    title="期中范围",
                    topics=[],
                    covered=False,
                    weight=50.0,
                    exam_date="2026-12-01",
                )
            ]
        )
    ]
    course = learner_today.build_today("Asia/Shanghai", now=TODAY)["courses"][0]
    assert course["exam"] == {
        "unit_id": "u1",
        "title": "期中范围",
        "date": "2026-12-01",
        "days": 23,
        "weight": 50.0,
    }


def test_a_late_local_deadline_keeps_the_day_the_student_chose(agenda):
    # 23:59 in New York is the next UTC day; Today must show the local day.
    agenda["cards"] = [_card("晚间截止", due="2026-11-09T04:59:00+00:00")]

    course = learner_today.build_today("America/New_York", now=TODAY)["courses"][0]

    assert course["due"][0]["due_at"] == "2026-11-08"
    assert course["due"][0]["overdue"] is False
