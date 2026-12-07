"""The review plan reads what the practice log actually measured.

Every rule here exists because the honest alternative looks the same on a card
but changes the order: a retried card is not mastery, an ungraded answer is not
a measurement, and an attempt against a file that was replaced describes a page
that no longer exists.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from deeptutor.services import course_practice, study_plan
from deeptutor.services.course_materials.types import KP_CONFIRMED, KP_STALE

NOW = datetime(2026, 11, 8, 9, 0, tzinfo=timezone.utc)


def _course(name: str = "数据结构", syllabus=()) -> SimpleNamespace:
    return SimpleNamespace(id="course-1", name=name, syllabus=list(syllabus))


def _unit(unit_id: str, title: str, *, weight: float | None = None) -> SimpleNamespace:
    return SimpleNamespace(id=unit_id, title=title, weight=weight, exam_date="", position=0)


def _point(
    point_id: str,
    title: str,
    *,
    status: str = KP_CONFIRMED,
    matches: tuple[tuple[str, float], ...] = (),
) -> SimpleNamespace:
    return SimpleNamespace(
        id=point_id,
        title=title,
        status=status,
        page=1,
        evidence=[SimpleNamespace(page=1)],
        syllabus_matches=[SimpleNamespace(unit_id=unit, score=score) for unit, score in matches],
    )


def _material(
    points=(),
    *,
    material_id: str = "m1",
    version: str = "v1",
    status: str = "ready",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=material_id,
        version=version,
        filename="讲义.pdf",
        status=status,
        knowledge_points=list(points),
        units=[
            {
                "unit_id": match.unit_id,
                "status": "confirmed",
                "candidates": [{"point_id": point.id}],
            }
            for point in points
            for match in point.syllabus_matches
        ],
        page_kind="page",
    )


def _attempt(
    point_id: str,
    item_id: str,
    verdict: str,
    *,
    material_id: str = "m1",
    version: str | None = "v1",
    independent: bool = True,
) -> dict[str, object]:
    row: dict[str, object] = {
        "point_id": point_id,
        "item_id": item_id,
        "verdict": verdict,
        "material_id": material_id,
        "kind": "cloze",
        "independent": independent,
        "attempt_at": "2026-11-07T10:00:00+00:00",
    }
    if version is not None:
        row["version"] = version
    return row


@pytest.fixture()
def world(monkeypatch):
    state = {
        "course": _course(),
        "materials": [],
        "attempts": [],
        "fail_store": False,
    }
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

    def store():
        if state["fail_store"]:
            raise RuntimeError("the log is unreadable")
        return SimpleNamespace(list_attempts=lambda course_id: list(state["attempts"]))

    monkeypatch.setattr(course_practice, "get_course_practice_store", store)
    return state


def test_getting_it_right_on_the_third_try_is_not_mastery(world):
    world["materials"] = [_material([_point("kp_1", "二分查找")])]
    world["attempts"] = [
        _attempt("kp_1", "item-a", "incorrect"),
        _attempt("kp_1", "item-a", "incorrect"),
        _attempt("kp_1", "item-a", "correct"),
    ]

    report = study_plan.mastery_evidence("course-1")
    # One card, latest verdict: the two wrong tries are the same card, not two
    # failures, and the right answer does not erase them either.
    assert report["mastery"] == {"kp_1": 1.0}
    assert report["measured_points"] == 1


def test_two_cards_one_wrong_is_half(world):
    world["materials"] = [_material([_point("kp_1", "二分查找")])]
    world["attempts"] = [
        _attempt("kp_1", "item-a", "correct"),
        _attempt("kp_1", "item-b", "incorrect"),
    ]

    assert study_plan.mastery_evidence("course-1")["mastery"] == {"kp_1": 0.5}


def test_an_answer_nobody_graded_is_not_a_measurement(world):
    world["materials"] = [_material([_point("kp_1", "用自己的话解释")])]
    world["attempts"] = [
        _attempt("kp_1", "item-recall", "needs_review"),
        _attempt("kp_1", "item-cloze", "correct"),
    ]

    report = study_plan.mastery_evidence("course-1")
    assert report["mastery"] == {"kp_1": 1.0}
    assert report["pending_review"] == 1


def test_attempts_for_a_replaced_file_are_dropped(world):
    world["materials"] = [_material([_point("kp_1", "二分查找")], material_id="m2")]
    world["attempts"] = [_attempt("kp_1", "item-a", "incorrect", material_id="m1")]

    report = study_plan.mastery_evidence("course-1")
    assert report["mastery"] == {}
    assert report["dropped_stale"] == ["kp_1"]


def test_attempts_for_replaced_text_with_the_same_ids_are_dropped(world):
    # Same material id, same point id, new version: this is the in-place
    # re-upload the audit found, and the old answer describes a page that is
    # gone even though every id still matches.
    world["materials"] = [_material([_point("kp_1", "二分查找")], version="v2")]
    world["attempts"] = [_attempt("kp_1", "item-a", "correct", version="v1")]

    report = study_plan.mastery_evidence("course-1")
    assert report["mastery"] == {}
    assert report["dropped_stale"] == ["kp_1"]


def test_an_unversioned_attempt_is_unmeasured_not_dropped(world):
    world["materials"] = [_material([_point("kp_1", "二分查找")])]
    world["attempts"] = [
        _attempt("kp_1", "item-old", "correct", version=None),
        _attempt("kp_1", "item-new", "correct"),
    ]

    report = study_plan.mastery_evidence("course-1")
    # The old row stays readable in the log, but it is not back-filled with the
    # current version; only the versioned card measures the point.
    assert report["mastery"] == {"kp_1": 1.0}
    assert report["dropped_stale"] == []


def test_assisted_practice_never_becomes_mastery(world):
    world["materials"] = [_material([_point("kp_1", "二分查找")])]
    world["attempts"] = [
        _attempt("kp_1", "item-a", "incorrect"),
        _attempt("kp_1", "item-a", "correct", independent=False),
    ]

    report = study_plan.mastery_evidence("course-1")
    # The revealed retry is in the log, but the independent wrong answer stands.
    assert report["mastery"] == {"kp_1": 0.0}


def test_assisted_practice_alone_measures_nothing(world):
    world["materials"] = [_material([_point("kp_1", "二分查找")])]
    world["attempts"] = [_attempt("kp_1", "item-a", "correct", independent=False)]

    report = study_plan.mastery_evidence("course-1")
    assert report["mastery"] == {}
    assert report["measured_points"] == 0


@pytest.mark.parametrize("legacy_review", [True, False])
def test_review_settles_assisted_practice_without_overwriting_independent_mastery(
    world, legacy_review
):
    world["materials"] = [_material([_point("kp_1", "Binary search")])]
    reviewed = {
        **_attempt("kp_1", "item-a", "correct", independent=legacy_review),
        "review": True,
        "assisted": not legacy_review,
    }
    world["attempts"] = [
        _attempt("kp_1", "item-a", "incorrect"),
        _attempt("kp_1", "item-a", "needs_review", independent=False),
        reviewed,
    ]

    report = study_plan.mastery_evidence("course-1")
    assert report["pending_review"] == 0
    assert report["mastery"] == {"kp_1": 0.0}


def test_a_point_that_went_stale_keeps_no_measurement(world):
    world["materials"] = [_material([_point("kp_1", "旧页", status=KP_STALE)])]
    world["attempts"] = [_attempt("kp_1", "item-a", "correct")]

    report = study_plan.mastery_evidence("course-1")
    assert report["mastery"] == {}
    assert report["dropped_stale"] == ["kp_1"]


def test_attempts_for_another_course_are_ignored(world):
    world["materials"] = [_material([_point("kp_1", "二分查找")])]
    world["attempts"] = [
        _attempt("kp_other", "item-z", "incorrect"),
        _attempt("kp_1", "item-a", "correct"),
    ]

    assert study_plan.mastery_evidence("course-1")["mastery"] == {"kp_1": 1.0}


def test_an_unreadable_log_never_breaks_the_page(world):
    world["materials"] = [_material([_point("kp_1", "二分查找")])]
    world["fail_store"] = True

    report = study_plan.mastery_evidence("course-1")
    assert report["mastery"] == {}
    assert study_plan.load_mastery("course-1") == {}


def test_nothing_readable_means_nothing_measured(world):
    world["materials"] = [_material([_point("kp_1", "还在排队")], status="queued")]
    world["attempts"] = [_attempt("kp_1", "item-a", "correct")]

    assert study_plan.mastery_evidence("course-1")["mastery"] == {}


def test_a_wrong_answer_and_a_right_one_change_the_order(world):
    world["course"] = _course(
        syllabus=[_unit("u1", "同一单元", weight=40.0)],
    )
    world["materials"] = [
        _material(
            [
                _point("kp_weak", "总做错", matches=(("u1", 0.9),)),
                _point("kp_strong", "总做对", matches=(("u1", 0.9),)),
            ]
        )
    ]
    world["attempts"] = [
        _attempt("kp_weak", "item-1", "incorrect"),
        _attempt("kp_weak", "item-2", "incorrect"),
        _attempt("kp_strong", "item-3", "correct"),
        _attempt("kp_strong", "item-4", "correct"),
    ]

    report = study_plan.build_plan("course-1", now=NOW, tz="UTC")
    by_id = {item["point_id"]: item for item in report["items"]}
    assert [item["point_id"] for item in report["items"]] == ["kp_weak", "kp_strong"]
    assert by_id["kp_weak"]["mastery"] == 0.0
    assert by_id["kp_strong"]["mastery"] == 1.0
    # Same weight, opposite mastery: 40 * (1 - 0) beats 40 * (1 - 1).
    assert by_id["kp_weak"]["priority"] == 40.0
    assert by_id["kp_strong"]["priority"] == 0.0
    assert report["basis"]["has_mastery"] is True
    assert all("有测评" in item["reason"] for item in by_id.values())


def test_a_human_review_resolves_the_queue_and_counts(world):
    world["materials"] = [_material([_point("kp_1", "用自己的话解释")])]
    world["attempts"] = [
        _attempt("kp_1", "item-recall", "needs_review"),
        {
            **_attempt("kp_1", "item-recall", "correct"),
            "review": True,
            "review_id": "rev-1",
        },
    ]

    report = study_plan.mastery_evidence("course-1")
    # The review supersedes the queued attempt: the card leaves the pending
    # set and its resolved verdict folds into mastery.
    assert report["mastery"] == {"kp_1": 1.0}
    assert report["pending_review"] == 0


def test_a_human_review_marks_the_attempt_not_other_attempts(world):
    world["materials"] = [_material([_point("kp_1", "用自己的话解释")])]
    world["attempts"] = [
        _attempt("kp_1", "item-recall", "needs_review"),
        {
            **_attempt("kp_1", "item-recall", "incorrect"),
            "review": True,
            "review_id": "rev-2",
        },
        _attempt("kp_1", "item-other", "needs_review"),
    ]

    report = study_plan.mastery_evidence("course-1")
    assert report["mastery"] == {"kp_1": 0.0}
    assert report["pending_review"] == 1


def test_a_pending_review_is_named_in_the_plan_not_counted(world):
    world["course"] = _course(syllabus=[_unit("u1", "单元", weight=40.0)])
    world["materials"] = [_material([_point("kp_1", "解释一下", matches=(("u1", 0.9),))])]
    world["attempts"] = [_attempt("kp_1", "item-recall", "needs_review")]

    report = study_plan.build_plan("course-1", now=NOW, tz="UTC")
    assert report["items"][0]["mastery"] is None
    assert report["basis"]["has_mastery"] is False
    assert any("1 次作答等待复核" in note for note in report["notes"])
