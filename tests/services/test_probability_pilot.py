"""State, evidence and isolation tests for the local probability pilot.

Every clock-dependent test injects a clock into the store.  Nothing here
changes the system clock; "next day" is explicitly a simulated time boundary.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from deeptutor.services.course_materials.service import CourseMaterialService
from deeptutor.services.courses import CourseService
from deeptutor.services.probability_pilot import (
    DELAYED_SECONDS,
    ENV_FLAG,
    PilotError,
    ProbabilityPilotStore,
    pilot_enabled,
)
from deeptutor.services.probability_pilot_items import bank_item
from deeptutor.services.sample_course import SampleSpaceService

T0 = datetime(2026, 12, 15, 8, 0, tzinfo=timezone.utc)

HANDOUT_PAGES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Conditional Probability Handout",
        (
            "Conditional probability narrows the denominator to the given condition.",
            "Given a club member, P(ball) = 10/16 = 5/8.",
            "Given excellent homework, P(English) = 8/12 = 2/3.",
        ),
    ),
    (
        "Independence",
        (
            "Independent events satisfy the product rule.",
            "Mutually exclusive events are not independent.",
        ),
    ),
)

NO_EVIDENCE_PAGES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Grocery list", ("Apples and bread for the week.", "Milk and rice.")),
)


class Clock:
    def __init__(self, start: datetime = T0) -> None:
        self.current = start

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **kwargs) -> datetime:
        self.current = self.current + timedelta(**kwargs)
        return self.current


def _pdf(pages: tuple[tuple[str, tuple[str, ...]], ...] = HANDOUT_PAGES) -> bytes:
    import fitz

    doc = fitz.open()
    try:
        for title, lines in pages:
            page = doc.new_page()
            page.insert_text((72, 96), title, fontsize=16)
            y = 136.0
            for line in lines:
                page.insert_text((72, y), line, fontsize=10)
                y += 20.0
        buffer = io.BytesIO()
        doc.save(buffer)
        return buffer.getvalue()
    finally:
        doc.close()


def _make_workspace(workspace: Path, clock: Clock | None = None) -> SimpleNamespace:
    clock = clock or Clock()
    courses = CourseService(root=workspace / "courses")
    materials = CourseMaterialService(root=workspace / "course-materials")
    samples = SampleSpaceService(courses, materials)
    store = ProbabilityPilotStore(
        root=workspace / "probability-pilot",
        materials=materials,
        courses=courses,
        sample_spaces=samples,
        now=clock,
    )
    return SimpleNamespace(
        workspace=workspace,
        courses=courses,
        materials=materials,
        samples=samples,
        store=store,
        clock=clock,
    )


@pytest.fixture()
def env(tmp_path):
    return _make_workspace(tmp_path / "workspace")


def _course_with_material(
    env: SimpleNamespace,
    *,
    name: str = "自写概率讲义",
    filename: str = "probability-handout.pdf",
    pages: tuple[tuple[str, tuple[str, ...]], ...] = HANDOUT_PAGES,
) -> tuple[object, object]:
    course = env.courses.create(name=name, subject_family="stem")
    material = env.materials.import_material(
        course.id, filename=filename, data=_pdf(pages), background=False
    )
    assert material.status == "ready"
    return course, material


def _pick(store, course_id, original):
    """Select the same answer text as before shuffling, using the displayed label."""
    item = store.status(course_id)["active"]["item"]
    text = bank_item(item["id"]).choices[original]
    return next(option["label"] for option in item["choices"] if option["text"] == text)


def _reveal_source(env, course_id, active):
    assert active["citation"]["reason"] == "answer_withheld"
    assert active["citation"]["quote"] is None
    return env.store.reveal(
        course_id,
        concept_id=active["concept_id"],
        round_id=active["round_id"],
        item_id=active["item"]["id"],
        mode="answer",
    )["active"]["citation"]


def _assert_raises(code: str, fn, **kwargs) -> PilotError:
    with pytest.raises(PilotError) as caught:
        fn(**kwargs)
    assert caught.value.code == code
    return caught.value


def _quote_in_page(materials: CourseMaterialService, course_id: str, citation: dict) -> str:
    assert citation["status"] == "verified"
    assert citation["quote"]
    stored = materials.page_text(course_id, citation["material_id"], citation["page"])
    assert stored["version"] == citation["version"]
    text = stored["page"]["text"]
    assert citation["quote"] in text
    return text


# ---------------------------------------------------------------------------
# Sample (fixed teaching branch) vs local material
# ---------------------------------------------------------------------------


def test_probability_sample_starts_the_fixed_original_branch_with_real_citation(env):
    opened = env.samples.open("probability")
    course_id = opened["course"]["id"]
    material_id = opened["material"]["id"]

    status = env.store.status(course_id)
    assert status["mode"] == "sample"
    assert status["available"] is True
    assert status["reason"] is None
    assert status["concept_id"] == "conditional_denominator"
    assert status["material"]["id"] == material_id
    assert status["active"] is None
    assert status["history"] == []
    assert len(status["concepts"]) == 2
    # There is no global mastery percentage or profile in the payload.
    assert "mastery" not in json.dumps(status).lower()
    assert all(
        not any(word in key.lower() for key in row for word in ("mastery", "percentage", "profile"))
        for row in status["concepts"]
    )

    started = env.store.start(course_id)
    assert started["mode"] == "sample"
    active = started["active"]
    assert active["stage"] == "diagnostic"
    assert active["item"]["id"] == "c1-g1-first"
    assert "40 人" in active["item"]["stem"]
    assert active["item"]["answer"] is None
    assert active["item"]["answer_revealed"] is False
    assert active["item"]["explanation"] is None
    assert active["can_answer"] is True
    assert active["stale"] is False
    assert active["hint_mode"] is None
    assert active["draft"] == ""
    assert active["feedback"] is None
    assert active["explanation"] is None

    citation = active["citation"]
    assert citation["material_id"] == material_id
    assert citation["version"] == env.materials.get_material(course_id, material_id).version
    assert citation["page_kind"] == "page"
    _quote_in_page(env.materials, course_id, citation)
    # The PDF is the real generated four-page sample.
    assert 1 <= citation["page"] <= 4

    # Re-opening resumes the same round rather than drawing again.
    resumed = env.store.start(course_id)
    assert resumed["active"]["round_id"] == active["round_id"]
    assert resumed["active"]["item"]["id"] == "c1-g1-first"


def test_self_written_material_is_imported_and_citations_are_checked_on_its_pages(env):
    course, material = _course_with_material(env)
    status = env.store.status(course.id)
    assert status["mode"] == "material"
    assert status["available"] is True
    assert status["material"]["id"] == material.id
    assert status["material"]["filename"] == "probability-handout.pdf"
    assert status["material"]["page_count"] == 2

    started = env.store.start(course.id)
    first = started["active"]
    assert first["stage"] == "diagnostic"
    assert first["item"]["id"] == "c1-g1-first"
    citation = _reveal_source(env, course.id, first)
    assert citation["status"] == "verified"
    assert citation["material_id"] == material.id
    assert citation["version"] == material.version
    assert citation["scope"] == "example"
    assert citation["page"] == 1
    assert "10/16" in citation["quote"]
    _quote_in_page(env.materials, course.id, citation)

    # The 50-homework new question cites the real 8/12 line, not the first line.
    answered = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=first["round_id"],
        item_id="c1-g1-first",
        answer=_pick(env.store, course.id, "B"),
        attempt_id="first-ok",
    )
    new_active = answered["active"]
    assert new_active["stage"] == "new"
    assert new_active["item"]["id"] == "c1-g1-new"
    new_citation = _reveal_source(env, course.id, new_active)
    assert new_citation["status"] == "verified"
    assert new_citation["scope"] == "example"
    assert new_citation["page"] == 1
    assert "8/12" in new_citation["quote"]
    _quote_in_page(env.materials, course.id, new_citation)


def test_material_without_any_matching_evidence_reports_unavailable_and_never_invents_a_quote(env):
    course, material = _course_with_material(
        env, name="概率论无关材料", filename="grocery.pdf", pages=NO_EVIDENCE_PAGES
    )
    status = env.store.status(course.id)
    assert status["mode"] == "material"
    assert status["available"] is True
    started = env.store.start(course.id)
    citation = started["active"]["citation"]
    assert citation["status"] == "unavailable"
    assert citation["reason"] == "no_evidence"
    assert citation["quote"] is None
    assert citation["page"] is None
    assert citation["material_id"] == material.id
    assert citation["version"] == material.version

    # The fixed bank question still works locally, but no page is claimed.
    answer = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=started["active"]["round_id"],
        item_id="c1-g1-first",
        answer=_pick(env.store, course.id, "A"),
        attempt_id="no-evidence-1",
    )
    assert answer["attempt"]["verdict"] == "incorrect"
    assert answer["active"]["citation"]["status"] == "unavailable"
    assert answer["active"]["citation"]["quote"] is None


def test_course_without_a_readable_material_is_unavailable_and_cannot_start(env):
    course = env.courses.create(name="概率论空课程", subject_family="stem")
    status = env.store.status(course.id)
    assert status["available"] is False
    assert status["reason"] == "no_readable_material"
    assert status["mode"] == "material"
    assert status["material"] is None
    _assert_raises("no_readable_material", env.store.start, course_id=course.id)
    _assert_raises("unknown_course", env.store.status, course_id="course_missing")


def test_pilot_switch_is_independent_and_off_by_env(monkeypatch):
    monkeypatch.delenv(ENV_FLAG, raising=False)
    assert pilot_enabled() is True
    for value in ("1", "true", "on", "yes"):
        monkeypatch.setenv(ENV_FLAG, value)
        assert pilot_enabled() is True
    for value in ("0", "false", "OFF", "no", " false "):
        monkeypatch.setenv(ENV_FLAG, value)
        assert pilot_enabled() is False


# ---------------------------------------------------------------------------
# Diagnostic, follow-up classification, explanation and skipping repeats
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("second_answer", "expected_cause", "expected_label"),
    [
        ("A", "concept", "建议核对概念"),
        ("B", "calculation", "建议核对计算或输入"),
    ],
)
def test_wrong_first_answer_asks_the_followup_and_classifies_the_cause(
    env, second_answer, expected_cause, expected_label
):
    course, material = _course_with_material(env)
    started = env.store.start(course.id)
    round_id = started["active"]["round_id"]

    first = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-first",
        answer=_pick(env.store, course.id, "A"),
        attempt_id="first-wrong",
    )
    attempt = first["attempt"]
    assert attempt["verdict"] == "incorrect"
    assert attempt["correct"] is False
    assert attempt["role"] == "diagnostic"
    assert attempt["status"] == "not_scored"
    assert attempt["choice_feedback"]
    # The answer stays hidden while the short follow-up asks for the scope.
    assert attempt["answer_withheld"] is True
    assert "expected_answer" not in attempt
    assert "explanation" not in attempt
    active = first["active"]
    assert active["stage"] == "followup"
    assert active["item"]["id"] == "c1-g1-followup"
    assert "全班" in active["item"]["stem"] and "社团成员" in active["item"]["stem"]
    assert active["item"]["answer"] is None
    assert active["feedback"]["answer_withheld"] is True
    assert active["explanation"] is None
    assert active["stage_note"].strip()
    assert active["citation"]["reason"] == "answer_withheld"
    assert "10/16" not in json.dumps(first, ensure_ascii=False)
    assert "grading_basis" not in json.dumps(first, ensure_ascii=False)
    expected_label_in_round = _pick(env.store, course.id, "B")
    # One diagnostic plus at most one follow-up, never an arbitrary quiz chain.
    assert len(first["history"]) == 1

    second = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-followup",
        answer=_pick(env.store, course.id, second_answer),
        attempt_id="followup-1",
    )
    followup_attempt = second["attempt"]
    assert followup_attempt["role"] == "followup"
    assert followup_attempt["status"] == "not_scored"
    assert followup_attempt["cause"] == expected_cause
    active = second["active"]
    assert active["stage"] == "explain"
    assert active["actions"] == ["explain_done"]
    explanation = active["explanation"]
    assert explanation is not None
    assert explanation["cause"] == expected_cause
    assert explanation["cause_label"] == expected_label
    assert explanation["expected_answer"] == expected_label_in_round
    assert explanation["explanation"].strip()
    assert explanation["stage_note"].strip()
    assert explanation["dispute_available"] is True
    assert _quote_in_page(env.materials, course.id, explanation["citation"])
    if expected_cause == "concept":
        assert "16" in explanation["explanation"]
    else:
        assert "16 名社团成员中有 10 人" in explanation["explanation"]
    assert len(second["history"]) == 2

    # Explanation done advances to a different independent new question.
    advanced = env.store.advance(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        action="explain_done",
    )
    new_active = advanced["active"]
    assert new_active["stage"] == "new"
    assert new_active["item"]["id"] == "c1-g1-new"
    assert "50 份作业" in new_active["item"]["stem"]
    assert new_active["item"]["answer"] is None
    assert new_active["explanation"] is None
    assert _reveal_source(env, course.id, new_active)["status"] == "verified"


def test_first_answer_correct_skips_the_explanation_and_moves_to_a_new_question(env):
    course, _ = _course_with_material(env)
    started = env.store.start(course.id)
    round_id = started["active"]["round_id"]
    answered = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-first",
        answer=_pick(env.store, course.id, "B"),
        attempt_id="first-correct",
    )
    attempt = answered["attempt"]
    assert attempt["verdict"] == "correct"
    assert attempt["role"] == "diagnostic"
    assert attempt["status"] == "not_scored"
    active = answered["active"]
    assert active["stage"] == "new"
    assert active["item"]["id"] == "c1-g1-new"
    assert "跳过讲解" in active["stage_note"]
    assert active["explanation"] is None
    assert active["feedback"]["verdict"] == "correct"
    # The source explanation exists for review, but no follow-up is forced.
    assert active["item"]["answer"] is None
    assert answered["history"][0]["explanation"]


# ---------------------------------------------------------------------------
# Assisted vs independent statuses, uncertainty, review status
# ---------------------------------------------------------------------------


def test_hint_and_answer_are_recorded_only_before_submission_as_assisted(env):
    course, material = _course_with_material(env)
    started = env.store.start(course.id)
    round_id = started["active"]["round_id"]
    first_item = started["active"]["item"]["id"]

    # Hint on the diagnostic is enough to make that submission assisted.
    hinted = env.store.reveal(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=first_item,
        mode="hint",
        material_id=material.id,
        version=material.version,
    )
    assert hinted["active"]["hint_mode"] == "hint"
    assert hinted["active"]["item"]["hint"]
    assert hinted["revealed"]["mode"] == "hint"
    assert hinted["revealed"]["hint"]
    assert hinted["revealed"]["answer"] is None
    # Help before submission is persisted across a fresh service instance.
    reopened = ProbabilityPilotStore(
        root=env.store.root,
        materials=env.materials,
        courses=env.courses,
        sample_spaces=env.samples,
        now=env.clock,
    )
    restored = reopened.status(course.id)
    assert restored["active"]["hint_mode"] == "hint"
    assert restored["active"]["hint"]
    env.store = reopened

    answered = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=first_item,
        answer=_pick(env.store, course.id, "B"),
        attempt_id="after-hint",
    )
    assert answered["attempt"]["assisted"] is True
    assert answered["attempt"]["assistance"] == "hint"
    new_item = answered["active"]["item"]["id"]
    assert answered["active"]["stage"] == "new"

    # Reveal answer on the independent question, then answer correctly.
    revealed = env.store.reveal(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=new_item,
        mode="answer",
        material_id=material.id,
        version=material.version,
    )
    assert revealed["active"]["hint_mode"] == "answer"
    assert revealed["active"]["item"]["answer_revealed"] is True
    expected = _pick(env.store, course.id, "B")
    assert revealed["active"]["item"]["answer"] == expected
    assert revealed["revealed"]["answer"] == expected
    assert revealed["active"]["item"]["explanation"].strip()
    after_reveal = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=new_item,
        answer=_pick(env.store, course.id, "B"),
        attempt_id="after-answer",
    )
    attempt = after_reveal["attempt"]
    assert attempt["verdict"] == "correct"
    assert attempt["assisted"] is True
    assert attempt["assistance"] == "answer"
    assert attempt["status"] == "assisted_complete"
    assert after_reveal["active"]["stage"] == "done"
    assert after_reveal["delayed"]["eligible"] is False
    assert after_reveal["delayed"]["first_independent_at"] is None
    assert after_reveal["delayed"]["passed"] is False
    assert "delayed" not in after_reveal["active"]["actions"]

    # Once answered, the same item cannot be revealed retroactively.
    _assert_raises(
        "already_answered",
        env.store.reveal,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=new_item,
        mode="answer",
    )

    # A wrong controlled retry is recorded as needs_review, preserving history.
    retried = env.store.advance(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        action="retry_new",
    )
    variant = retried["active"]["item"]["id"]
    assert variant not in {first_item, new_item}
    assert retried["active"]["item"]["answer"] is None
    wrong = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=variant,
        answer=_pick(env.store, course.id, "B"),
        attempt_id="variant-wrong",
    )
    assert wrong["attempt"]["verdict"] == "incorrect"
    assert wrong["attempt"]["assisted"] is False
    assert wrong["attempt"]["status"] == "needs_review"
    assert wrong["active"]["stage"] == "explain_review"
    assert wrong["active"]["actions"] == ["retry_new"]
    assert wrong["active"]["explanation"]["cause_label"] == "本次做错"
    # Prior assisted evidence is kept in the history.
    assert [row["attempt_id"] for row in wrong["history"]] == [
        "after-hint",
        "after-answer",
        "variant-wrong",
    ]


def test_uncertain_is_not_mastery_and_does_not_unlock_delayed(env):
    course, _ = _course_with_material(env)
    started = env.store.start(course.id)
    round_id = started["active"]["round_id"]
    first_item = started["active"]["item"]["id"]

    unsure = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=first_item,
        answer="uncertain",
        attempt_id="unsure-first",
    )
    assert unsure["attempt"]["verdict"] == "unverified"
    assert unsure["attempt"]["answer_text"] == "不确定"
    assert unsure["attempt"]["status"] == "not_scored"
    assert unsure["active"]["stage"] == "explain"
    assert unsure["active"]["explanation"]["cause"] == "unverified"
    assert unsure["delayed"]["eligible"] is False

    after_explain = env.store.advance(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        action="explain_done",
    )
    new_item = after_explain["active"]["item"]["id"]
    # Viewing the hint and still being unsure scores as unverified, not done.
    env.store.reveal(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=new_item,
        mode="hint",
    )
    unsure_new = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=new_item,
        answer="uncertain",
        attempt_id="unsure-new",
    )
    assert unsure_new["attempt"]["verdict"] == "unverified"
    assert unsure_new["attempt"]["assisted"] is True
    assert unsure_new["attempt"]["status"] == "unverified"
    assert unsure_new["active"]["stage"] == "explain_review"
    assert unsure_new["active"]["explanation"]["cause_label"] == "未确定"
    assert unsure_new["delayed"]["first_independent_at"] is None
    assert unsure_new["delayed"]["eligible"] is False

    retry = env.store.advance(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        action="retry_new",
    )
    variant = retry["active"]["item"]["id"]
    assert variant == "c1-g1-var-a"
    correct = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=variant,
        answer=_pick(env.store, course.id, "A"),
        attempt_id="variant-independent",
    )
    assert correct["attempt"]["status"] == "independent_complete"
    assert correct["active"]["stage"] == "waiting_delayed"
    assert correct["active"]["explanation"] is None  # no repeated lecture
    assert correct["delayed"]["first_independent_at"] == correct["attempt"]["recorded_at"]
    assert correct["delayed"]["eligible"] is False
    assert correct["delayed"]["remaining_seconds"] == DELAYED_SECONDS


# ---------------------------------------------------------------------------
# Delayed retest with an injected clock
# ---------------------------------------------------------------------------


def test_delayed_retest_unlocks_only_after_24h_clock_and_survives_a_wrong_retest(env):
    course, _ = _course_with_material(env)
    started = env.store.start(course.id)
    round_id = started["active"]["round_id"]
    env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-first",
        answer=_pick(env.store, course.id, "B"),
    )
    solved = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-new",
        answer=_pick(env.store, course.id, "B"),
        attempt_id="independent-new",
    )
    assert solved["attempt"]["status"] == "independent_complete"
    assert solved["delayed"]["eligible"] is False
    assert solved["delayed"]["first_independent_at"] == "2026-12-15T08:00:00+00:00"
    assert solved["delayed"]["unlock_at"] == "2026-12-16T08:00:00+00:00"
    assert solved["delayed"]["remaining_seconds"] == 86400
    assert "delayed" not in solved["active"]["actions"]

    # One second short of 24 hours: still locked, and delayed cannot be served.
    env.clock.advance(hours=23, minutes=59, seconds=59)
    before = env.store.status(course.id)
    assert before["delayed"]["eligible"] is False
    assert before["delayed"]["remaining_seconds"] == 1
    error = _assert_raises(
        "delayed_locked",
        env.store.advance,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        action="delayed",
    )
    assert error.extra["unlock_at"] == "2026-12-16T08:00:00+00:00"
    assert error.extra["remaining_seconds"] == 1
    assert before["active"]["stage"] == "waiting_delayed"
    assert before["history"][-1]["role"] == "new"
    # No direct submission can bypass the delayed gate either.
    locked = _assert_raises(
        "stale_item",
        env.store.answer,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-delayed",
        answer="A",
    )
    assert locked.code == "stale_item"

    # Exactly 24 hours later (injected time, not the system clock), it unlocks.
    env.clock.advance(seconds=1)
    now_status = env.store.status(course.id)
    assert now_status["delayed"]["eligible"] is True
    assert now_status["delayed"]["remaining_seconds"] == 0
    assert "delayed" in now_status["active"]["actions"]
    locked_after = _assert_raises(
        "stale_item",
        env.store.answer,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-delayed",
        answer="A",
    )
    assert locked_after.code == "stale_item"  # item is not served until advance

    opened = env.store.advance(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        action="delayed",
    )
    delayed_active = opened["active"]
    assert delayed_active["stage"] == "delayed"
    assert delayed_active["item"]["id"] == "c1-g1-delayed"
    assert "表格" in delayed_active["item"]["stem"]
    assert delayed_active["item"]["answer"] is None
    assert delayed_active["can_answer"] is True
    # Delayed item is a table/reversed direction, not a number-swapped copy.
    assert "不参加社团" in delayed_active["item"]["stem"]

    # A wrong delayed retest records needs_review, preserving the earlier
    # independent-complete evidence and still not claiming delayed retention.
    wrong = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-delayed",
        answer=_pick(env.store, course.id, "B"),
        attempt_id="delayed-wrong",
    )
    assert wrong["attempt"]["verdict"] == "incorrect"
    assert wrong["attempt"]["status"] == "needs_review"
    assert wrong["attempt"]["role"] == "delayed"
    assert wrong["active"]["stage"] == "explain_review"
    assert wrong["delayed"]["passed"] is False
    assert any(row["status"] == "independent_complete" for row in wrong["history"])
    assert wrong["delayed"]["first_independent_at"] == "2026-12-15T08:00:00+00:00"


def test_delayed_correct_without_help_is_retained_but_with_help_is_assisted(env):
    course, _ = _course_with_material(env)
    started = env.store.start(course.id)
    round_id = started["active"]["round_id"]
    env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-first",
        answer=_pick(env.store, course.id, "B"),
    )
    env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-new",
        answer=_pick(env.store, course.id, "B"),
    )
    env.clock.advance(hours=24)
    env.store.advance(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        action="delayed",
    )
    retained = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-delayed",
        answer=_pick(env.store, course.id, "A"),
        attempt_id="delayed-ok",
    )
    assert retained["attempt"]["role"] == "delayed"
    assert retained["attempt"]["status"] == "delayed_retained"
    assert retained["delayed"]["passed"] is True
    assert retained["active"]["stage"] == "done"

    # Second course: a hint before the delayed answer means "assisted", not
    # "delayed retained", even after the same 24-hour boundary.
    other = _make_workspace(env.workspace.parent / "second-workspace", env.clock)
    course2, _ = _course_with_material(other, name="第二份讲义")
    started2 = other.store.start(course2.id)
    round2 = started2["active"]["round_id"]
    other.store.answer(
        course2.id,
        concept_id="conditional_denominator",
        round_id=round2,
        item_id="c1-g1-first",
        answer=_pick(other.store, course2.id, "B"),
    )
    other.store.answer(
        course2.id,
        concept_id="conditional_denominator",
        round_id=round2,
        item_id="c1-g1-new",
        answer=_pick(other.store, course2.id, "B"),
    )
    other.clock.advance(hours=24)
    other.store.advance(
        course2.id,
        concept_id="conditional_denominator",
        round_id=round2,
        action="delayed",
    )
    other.store.reveal(
        course2.id,
        concept_id="conditional_denominator",
        round_id=round2,
        item_id="c1-g1-delayed",
        mode="hint",
    )
    helped = other.store.answer(
        course2.id,
        concept_id="conditional_denominator",
        round_id=round2,
        item_id="c1-g1-delayed",
        answer=_pick(other.store, course2.id, "A"),
        attempt_id="delayed-helped",
    )
    assert helped["attempt"]["assisted"] is True
    assert helped["attempt"]["status"] == "assisted_complete"
    assert helped["delayed"]["passed"] is False


def test_next_round_after_completing_demo_group_moves_to_the_next_review_group(env):
    course, _ = _course_with_material(env)
    first = env.store.start(course.id)
    round1 = first["active"]["round_id"]
    env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round1,
        item_id="c1-g1-first",
        answer=_pick(env.store, course.id, "B"),
    )
    env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round1,
        item_id="c1-g1-new",
        answer=_pick(env.store, course.id, "B"),
    )
    env.clock.advance(hours=24)
    env.store.advance(
        course.id,
        concept_id="conditional_denominator",
        round_id=round1,
        action="delayed",
    )
    done = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round1,
        item_id="c1-g1-delayed",
        answer=_pick(env.store, course.id, "A"),
    )
    assert done["delayed"]["passed"] is True
    assert "retry_new" in done["active"]["actions"]
    assert "next_round" in done["active"]["actions"]
    next_round = env.store.start(course.id, concept_id="conditional_denominator", new_round=True)
    assert next_round["active"]["round_id"] != round1
    assert next_round["active"]["group_id"] == "c1-g2"
    assert next_round["active"]["item"]["id"] == "c1-g2-first"
    assert next_round["history"], "history is retained across rounds"
    # Delayed unlock always references the earliest independent success.
    assert next_round["delayed"]["first_independent_at"] is None
    assert next_round["delayed"]["eligible"] is False
    assert next_round["concepts"][0]["first_independent_at"] == "2026-12-15T08:00:00+00:00"


# ---------------------------------------------------------------------------
# Disputes, revocation, replay / idempotency
# ---------------------------------------------------------------------------


def test_dispute_pauses_scoring_and_accept_or_revoke_restores_state(env):
    course, _ = _course_with_material(env)
    started = env.store.start(course.id)
    round_id = started["active"]["round_id"]
    wrong = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-first",
        answer=_pick(env.store, course.id, "A"),
        attempt_id="dispute-first",
    )
    attempt_id = wrong["attempt"]["attempt_id"]
    assert wrong["active"]["stage"] == "followup"

    opened = env.store.dispute(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-first",
        attempt_id=attempt_id,
        note="我觉得分母是 40",
    )
    assert opened["dispute_attempt"]["disputed"] is True
    assert opened["dispute_attempt"]["status"] == "disputed"
    assert opened["dispute_attempt"]["scoring_paused"] is True
    assert opened["dispute_attempt"]["dispute_note"] == "我觉得分母是 40"
    assert len(opened["active"]["open_disputes"]) == 1
    # Disputing twice is idempotent (one open dispute row, no duplicate write).
    again = env.store.dispute(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-first",
        attempt_id=attempt_id,
    )
    assert len(again["active"]["open_disputes"]) == 1
    assert len(again["history"]) == 1

    accepted = env.store.resolve_dispute(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-first",
        attempt_id=attempt_id,
        action="accept",
    )
    assert accepted["resolved_attempt"]["disputed"] is False
    assert accepted["resolved_attempt"]["dispute_resolution"] == "accept"
    assert accepted["resolved_attempt"]["status"] == "not_scored"
    assert accepted["active"]["open_disputes"] == []
    # Same decision replay is idempotent; reversing a closed dispute is refused.
    replay = env.store.resolve_dispute(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-first",
        attempt_id=attempt_id,
        action="accept",
    )
    assert replay["replayed"] is True
    _assert_raises(
        "dispute_closed",
        env.store.resolve_dispute,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-first",
        attempt_id=attempt_id,
        action="revoke",
    )

    # A revoked judgement re-opens the question and recomputes the next step.
    wrong_new = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-followup",
        answer=_pick(env.store, course.id, "A"),
        attempt_id="dispute-followup",
    )
    followup_id = wrong_new["attempt"]["attempt_id"]
    assert wrong_new["active"]["stage"] == "explain"
    env.store.dispute(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-followup",
        attempt_id=followup_id,
    )
    revoked = env.store.resolve_dispute(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-followup",
        attempt_id=followup_id,
        action="revoke",
    )
    assert revoked["resolved_attempt"]["revoked"] is True
    assert revoked["resolved_attempt"]["status"] == "revoked"
    assert revoked["active"]["stage"] == "followup"
    assert revoked["active"]["item"]["id"] == "c1-g1-followup"
    assert revoked["active"]["can_answer"] is True
    assert revoked["active"]["draft"] == ""
    # Revoked attempt is retained in history but no longer blocks or scores.
    assert any(row["status"] == "revoked" for row in revoked["history"])
    reanswered = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-followup",
        answer=_pick(env.store, course.id, "B"),
        attempt_id="followup-retry",
    )
    assert reanswered["attempt"]["verdict"] == "correct"
    assert reanswered["active"]["stage"] == "explain"
    assert reanswered["active"]["explanation"]["cause"] == "unverified"
    assert reanswered["attempt"]["correction"]


def test_dispute_on_new_independent_question_removes_then_restores_evidence(env):
    course, _ = _course_with_material(env)
    started = env.store.start(course.id)
    round_id = started["active"]["round_id"]
    env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-first",
        answer=_pick(env.store, course.id, "B"),
    )
    solved = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-new",
        answer=_pick(env.store, course.id, "B"),
        attempt_id="new-independent",
    )
    assert solved["delayed"]["eligible"] is False
    assert solved["delayed"]["first_independent_at"] is not None
    attempt_id = solved["attempt"]["attempt_id"]

    disputed = env.store.dispute(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-new",
        attempt_id=attempt_id,
    )
    assert disputed["dispute_attempt"]["status"] == "disputed"
    # While disputed, the independent success cannot feed delayed eligibility.
    assert disputed["history"][-1]["status"] == "disputed"
    assert disputed["delayed"]["first_independent_at"] is None
    assert disputed["delayed"]["eligible"] is False
    assert disputed["delayed"]["unlock_at"] is None
    assert "delayed" not in disputed["active"]["actions"]

    # Accepting restores the original evidence and its original timestamp.
    accepted = env.store.resolve_dispute(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-new",
        attempt_id=attempt_id,
        action="accept",
    )
    assert accepted["resolved_attempt"]["status"] == "independent_complete"
    assert accepted["delayed"]["first_independent_at"] == "2026-12-15T08:00:00+00:00"
    assert accepted["delayed"]["unlock_at"] == "2026-12-16T08:00:00+00:00"

    # Revoke: the question is served again and delayed evidence disappears.
    # A dispute that was already resolved cannot be re-opened.
    _assert_raises(
        "dispute_closed",
        env.store.dispute,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-new",
        attempt_id=attempt_id,
    )

    # Separate fresh course: revoke an independent answer directly.
    other = _make_workspace(env.workspace.parent / "revoke-workspace")
    course2, _ = _course_with_material(other, name="撤销测试")
    start2 = other.store.start(course2.id)
    round2 = start2["active"]["round_id"]
    other.store.answer(
        course2.id,
        concept_id="conditional_denominator",
        round_id=round2,
        item_id="c1-g1-first",
        answer=_pick(other.store, course2.id, "B"),
    )
    solved2 = other.store.answer(
        course2.id,
        concept_id="conditional_denominator",
        round_id=round2,
        item_id="c1-g1-new",
        answer=_pick(other.store, course2.id, "B"),
        attempt_id="new-to-revoke",
    )
    other.store.dispute(
        course2.id,
        concept_id="conditional_denominator",
        round_id=round2,
        item_id="c1-g1-new",
        attempt_id="new-to-revoke",
    )
    revoked = other.store.resolve_dispute(
        course2.id,
        concept_id="conditional_denominator",
        round_id=round2,
        item_id="c1-g1-new",
        attempt_id="new-to-revoke",
        action="revoke",
    )
    assert revoked["resolved_attempt"]["status"] == "revoked"
    assert revoked["delayed"]["first_independent_at"] is None
    assert revoked["delayed"]["eligible"] is False
    assert revoked["active"]["stage"] == "new"
    assert revoked["active"]["item"]["id"] == "c1-g1-new"
    assert revoked["active"]["can_answer"] is True
    redo = other.store.answer(
        course2.id,
        concept_id="conditional_denominator",
        round_id=round2,
        item_id="c1-g1-new",
        answer=_pick(other.store, course2.id, "B"),
        attempt_id="new-redo",
    )
    assert redo["attempt"]["status"] == "correction"
    assert redo["delayed"]["first_independent_at"] is None
    assert redo["delayed"]["eligible"] is False
    assert [row["status"] for row in redo["history"]][-2:] == [
        "revoked",
        "correction",
    ]
    assert solved2["attempt"]["status"] == "independent_complete"


def test_duplicate_submission_replays_without_double_writing(env):
    course, material = _course_with_material(env)
    started = env.store.start(course.id)
    round_id = started["active"]["round_id"]
    first_payload = {
        "course_id": course.id,
        "concept_id": "conditional_denominator",
        "round_id": round_id,
        "item_id": "c1-g1-first",
        "answer": _pick(env.store, course.id, "A"),
        "attempt_id": "click-1",
        "material_id": material.id,
        "version": material.version,
    }
    first = env.store.answer(**first_payload)
    assert first["replayed"] is False
    assert first["attempt"]["attempt_id"] == "click-1"
    assert len(first["history"]) == 1
    round_after = first["active"]["round_id"]

    # Exact retry (lost response) replays the first receipt.
    replay = env.store.answer(**first_payload)
    assert replay["replayed"] is True
    assert replay["attempt"]["attempt_id"] == "click-1"
    assert replay["attempt"]["replayed"] is True
    assert replay["attempt"]["verdict"] == "incorrect"
    assert len(replay["history"]) == 1
    assert replay["active"]["round_id"] == round_after
    assert replay["active"]["stage"] == "followup"

    # Double-click with a fresh attempt id submits the same item: replayed only.
    double_click = env.store.answer(**{**first_payload, "attempt_id": "click-2", "answer": "B"})
    assert double_click["replayed"] is True
    assert double_click["attempt"]["attempt_id"] == "click-1"
    assert double_click["attempt"]["verdict"] == "incorrect"
    assert len(double_click["history"]) == 1

    # Reusing an idempotency key for another item/round is a conflict, not a
    # silent replay of unrelated data.
    _assert_raises(
        "idempotency_conflict",
        env.store.answer,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-followup",
        answer="B",
        attempt_id="click-1",
    )
    followup = env.store.answer(
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-followup",
        answer=_pick(env.store, course.id, "B"),
        attempt_id="click-3",
    )
    assert followup["replayed"] is False
    assert len(followup["history"]) == 2
    advanced = env.store.advance(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        action="explain_done",
    )
    assert advanced["active"]["stage"] == "new"
    new_item = advanced["active"]["item"]["id"]
    new_payload = {
        "course_id": course.id,
        "concept_id": "conditional_denominator",
        "round_id": round_id,
        "item_id": new_item,
        "answer": _pick(env.store, course.id, "B"),
        "attempt_id": "new-click",
        "material_id": material.id,
        "version": material.version,
    }
    solved = env.store.answer(**new_payload)
    assert solved["attempt"]["status"] == "independent_complete"
    assert solved["active"]["stage"] == "waiting_delayed"
    replayed_new = env.store.answer(**new_payload)
    assert replayed_new["replayed"] is True
    assert replayed_new["attempt"]["status"] == "independent_complete"
    assert len(replayed_new["history"]) == 3
    assert (
        replayed_new["delayed"]["first_independent_at"] == solved["delayed"]["first_independent_at"]
    )
    _assert_raises(
        "already_answered",
        env.store.reveal,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=new_item,
        mode="hint",
    )


# ---------------------------------------------------------------------------
# Draft / reopen recovery
# ---------------------------------------------------------------------------


def test_draft_and_position_are_persisted_and_restored_by_a_new_store_instance(env):
    course, material = _course_with_material(env)
    started = env.store.start(course.id)
    round_id = started["active"]["round_id"]
    item_id = started["active"]["item"]["id"]

    saved = env.store.draft(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=item_id,
        draft="先看已知：社团成员 16 人...",
    )
    assert saved["saved"] is True
    saved_again = env.store.draft(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=item_id,
        draft="更新后的草稿 10/16",
        base_revision=saved["draft_revision"],
    )
    assert saved_again["draft"] == "更新后的草稿 10/16"

    doc_path = env.store.root / course.id / "conditional_denominator.json"
    stored = json.loads(doc_path.read_text(encoding="utf-8"))
    active_raw = stored["active"]
    assert active_raw["round_id"] == round_id
    assert active_raw["item_id"] == item_id
    assert active_raw["stage"] == "diagnostic"
    assert active_raw["draft"] == "更新后的草稿 10/16"
    assert active_raw["material_id"] == material.id
    assert active_raw["material_version"] == material.version
    assert active_raw["hint_mode"] is None

    # Simulate closing and reopening the app: a fresh store reads the same disk.
    reopened = ProbabilityPilotStore(
        root=env.store.root,
        materials=env.materials,
        courses=env.courses,
        sample_spaces=env.samples,
        now=env.clock,
    )
    restored = reopened.status(course.id)
    assert restored["active"]["round_id"] == round_id
    assert restored["active"]["item"]["id"] == item_id
    assert restored["active"]["draft"] == "更新后的草稿 10/16"
    assert restored["active"]["can_answer"] is True
    resumed = reopened.start(course.id)
    assert resumed["active"]["round_id"] == round_id
    assert resumed["active"]["draft"] == "更新后的草稿 10/16"

    # A newer draft arrives while an async response is in flight: only explicit
    # saves overwrite the draft, and a stale response is refused by the server.
    newer = reopened.draft(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=item_id,
        draft="最新草稿：10/16",
        base_revision=restored["active"]["draft_revision"],
    )
    assert newer["draft"] == "最新草稿：10/16"
    stale = _assert_raises(
        "stale_state",
        reopened.draft,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-new",
        draft="旧题草稿",
    )
    assert stale.code == "stale_state"
    assert reopened.status(course.id)["active"]["draft"] == "最新草稿：10/16"

    # Answering clears the draft and moves on; old round ids cannot write.
    answer = reopened.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=item_id,
        answer=_pick(reopened, course.id, "B"),
    )
    assert answer["attempt"]["verdict"] == "correct"
    assert answer["active"]["stage"] == "new"
    assert answer["active"]["draft"] == ""
    _assert_raises(
        "stale_state",
        reopened.draft,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=item_id,
        draft="迟到的草稿",
    )
    _assert_raises(
        "draft_too_long",
        reopened.draft,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=answer["active"]["item"]["id"],
        draft="x" * 2001,
    )


# ---------------------------------------------------------------------------
# Material version change / deletion and stale citations
# ---------------------------------------------------------------------------


def test_material_replacement_marks_citations_stale_and_a_new_round_uses_the_new_version(env):
    course, original = _course_with_material(env)
    started = env.store.start(course.id)
    round_id = started["active"]["round_id"]
    first_item = started["active"]["item"]["id"]
    source = _reveal_source(env, course.id, started["active"])
    assert source["status"] == "verified"
    old_quote = source["quote"]

    changed_pages = (
        (
            "Conditional Probability Handout v2",
            (
                "Conditional probability narrows the denominator to the given condition.",
                "Given a club member, P(ball) = 10/16 = 5/8 (updated edition).",
            ),
        ),
    )
    env.clock.advance(minutes=5)
    replaced = env.materials.replace_original(
        course.id,
        original.id,
        filename="probability-handout.pdf",
        data=_pdf(changed_pages),
        background=False,
    )
    assert replaced.id == original.id
    assert replaced.version != original.version

    status = env.store.status(course.id)
    active = status["active"]
    assert active["stale"] is True
    assert active["stale_reason"] == "material_changed"
    assert active["citation"]["status"] == "stale"
    assert active["citation"]["reason"] == "material_version_changed"
    assert active["citation"]["quote"] is None
    assert active["citation"]["page"] is None
    assert active["citation"]["version"] == replaced.version
    assert active["citation"]["previous_version"] == original.version
    assert active["can_answer"] is False
    assert active["actions"] == []
    assert active["explanation"] is None
    assert status["material"]["version"] == replaced.version
    assert old_quote not in json.dumps(status["active"]["citation"], ensure_ascii=False)

    # The old round cannot be answered against the new file.
    _assert_raises(
        "stale_version",
        env.store.answer,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=first_item,
        answer="A",
        material_id=original.id,
        version=original.version,
    )
    _assert_raises(
        "stale_version",
        env.store.answer,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id=first_item,
        answer="A",
        material_id=original.id,
        version=replaced.version,
    )
    # Answering by old history is impossible because no attempt was made yet;
    # the old round is superseded only when a new round starts.
    fresh = env.store.start(course.id)
    fresh_active = fresh["active"]
    assert fresh_active["round_id"] != round_id
    assert fresh_active["material_version"] == replaced.version
    assert fresh_active["stale"] is False
    fresh_active = env.store.status(course.id)["active"]
    fresh_active["citation"] = _reveal_source(env, course.id, fresh_active)
    assert fresh_active["citation"]["status"] == "verified"
    assert fresh_active["citation"]["version"] == replaced.version
    assert "updated edition" in fresh_active["citation"]["quote"]
    _quote_in_page(env.materials, course.id, fresh_active["citation"])
    assert fresh["history"] == []


def test_replaced_original_marks_history_citations_stale_without_quoting_new_text(env):
    course, original = _course_with_material(env)
    started = env.store.start(course.id)
    round_id = started["active"]["round_id"]
    answered = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-first",
        answer=_pick(env.store, course.id, "A"),
        attempt_id="old-answer",
    )
    assert answered["attempt"]["citation"]["reason"] == "answer_withheld"
    explained = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-followup",
        answer="uncertain",
    )
    old_quote = explained["history"][0]["citation"]["quote"]
    assert old_quote and "10/16" in old_quote

    replaced = env.materials.replace_original(
        course.id,
        original.id,
        filename="probability-handout.pdf",
        data=_pdf(
            (
                (
                    "Completely different page",
                    ("Roses are red and violets are blue.",),
                ),
            )
        ),
        background=False,
    )
    assert replaced.version != original.version
    status = env.store.status(course.id)
    historical = status["history"][0]
    assert historical["citation"]["status"] == "stale"
    assert historical["citation"]["reason"] == "material_version_changed"
    assert historical["citation"]["quote"] is None
    assert historical["citation"]["page"] is None
    assert historical["verdict"] == "incorrect"
    assert old_quote not in json.dumps(historical["citation"], ensure_ascii=False)


def test_deleted_source_stops_quoting_and_records_survive_until_cleared(env):
    course, material = _course_with_material(env)
    started = env.store.start(course.id)
    round_id = started["active"]["round_id"]
    answered = env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-first",
        answer=_pick(env.store, course.id, "B"),
        attempt_id="before-delete",
    )
    assert answered["attempt"]["citation"]["status"] == "verified"

    env.materials.delete_material(course.id, material.id)
    status = env.store.status(course.id)
    assert status["material"] is None
    assert status["available"] is True  # records still exist for review/clear
    active = status["active"]
    assert active["stale"] is True
    assert active["stale_reason"] == "source_deleted"
    assert active["citation"]["status"] == "unavailable"
    assert active["citation"]["reason"] == "source_deleted"
    assert active["citation"]["quote"] is None
    assert active["citation"]["page"] is None
    assert active["can_answer"] is False
    history = status["history"]
    assert len(history) == 1
    assert history[0]["citation"]["status"] == "unavailable"
    assert history[0]["citation"]["reason"] == "source_deleted"
    assert history[0]["citation"]["quote"] is None
    assert history[0]["verdict"] == "correct"
    assert history[0]["status"] == "not_scored"

    _assert_raises(
        "source_deleted",
        env.store.answer,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-new",
        answer="B",
        material_id=material.id,
    )
    _assert_raises(
        "source_deleted",
        env.store.advance,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        action="retry_new",
    )
    _assert_raises("no_readable_material", env.store.start, course_id=course.id)

    # The learner can still explicitly clear the preserved pilot records.
    cleared = env.store.clear(course.id, confirm=True)
    assert cleared["cleared"] is True
    after = env.store.status(course.id)
    assert after["active"] is None
    assert after["history"] == []
    assert after["available"] is False


# ---------------------------------------------------------------------------
# Clear, tombstones and no resurrection
# ---------------------------------------------------------------------------


def test_clear_requires_confirmation_removes_only_requested_concept_and_tombstones_rounds(env):
    course, _ = _course_with_material(env)
    started = env.store.start(course.id)
    round_id = started["active"]["round_id"]
    env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-first",
        answer=_pick(env.store, course.id, "B"),
        attempt_id="keep-or-clear",
    )
    other_start = env.store.start(
        course.id,
        concept_id="independence_mutually_exclusive",
        new_round=True,
    )
    other_round = other_start["active"]["round_id"]
    env.store.answer(
        course.id,
        concept_id="independence_mutually_exclusive",
        round_id=other_round,
        item_id="c2-g1-first",
        answer="A",
        attempt_id="other-concept",
    )
    doc_path = env.store.root / course.id / "conditional_denominator.json"
    other_path = env.store.root / course.id / "independence_mutually_exclusive.json"
    assert doc_path.exists() and other_path.exists()

    _assert_raises("confirm_required", env.store.clear, course_id=course.id)
    cleared = env.store.clear(course.id, concept_id="conditional_denominator", confirm=True)
    assert cleared["cleared"] is True
    assert cleared["concepts"] == ["conditional_denominator"]
    assert round_id in cleared["round_ids"]
    assert not doc_path.exists()
    assert other_path.exists()

    status = env.store.status(course.id)
    assert status["active"]["round_id"] == other_round
    assert len(status["history"]) == 1
    assert status["history"][0]["attempt_id"] == "other-concept"
    assert status["concepts"][0]["has_active"] is False
    assert status["concepts"][1]["has_active"] is True

    # Cleared rounds are tombstoned: no old round id can be written back.
    _assert_raises(
        "retired_round",
        env.store.answer,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-new",
        answer="B",
    )
    _assert_raises(
        "retired_round",
        env.store.advance,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        action="explain_done",
    )
    _assert_raises(
        "retired_round",
        env.store.draft,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-new",
        draft="revive",
    )
    _assert_raises(
        "retired_round",
        env.store.dispute,
        course_id=course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-first",
        attempt_id="keep-or-clear",
    )

    # Starting again makes a new round with no resurrected history.
    restarted = env.store.start(
        course_id=course.id,
        concept_id="conditional_denominator",
        new_round=True,
    )
    assert restarted["active"]["round_id"] != round_id
    assert restarted["history"] == []
    assert restarted["delayed"]["first_independent_at"] is None

    # Deleting all concepts clears both and preserves the tombstone file.
    all_cleared = env.store.clear(course.id, confirm=True)
    assert all_cleared["cleared"] is True
    assert set(all_cleared["concepts"]) == {
        "conditional_denominator",
        "independence_mutually_exclusive",
    }
    assert not doc_path.exists() and not other_path.exists()
    assert (env.store.root / course.id / "cleared.json").exists()
    tombstone = json.loads((env.store.root / course.id / "cleared.json").read_text())
    assert round_id in tombstone["cleared_rounds"]
    assert other_round in tombstone["cleared_rounds"]
    empty = env.store.status(course.id)
    assert empty["active"] is None
    assert empty["history"] == []
    cleared_again = env.store.clear(course.id, confirm=True)
    assert cleared_again["cleared"] is True
    assert cleared_again["concepts"] == []


# ---------------------------------------------------------------------------
# Isolation: same filename in different courses; separate workspaces
# ---------------------------------------------------------------------------


def test_two_courses_with_same_material_filename_keep_separate_history_and_citations(env):
    course_a, material_a = _course_with_material(
        env, name="概率练习甲", filename="probability-handout.pdf"
    )
    pages_b = (
        ("Unrelated first page", ("A warm-up list of classroom rules.",)),
        (
            "Conditional Probability Handout",
            (
                "Given a club member, P(ball) = 10/16 = 5/8.",
                "Given excellent homework, P(English) = 8/12 = 2/3.",
            ),
        ),
    )
    course_b, material_b = _course_with_material(
        env,
        name="概率练习乙",
        filename="probability-handout.pdf",
        pages=pages_b,
    )
    assert material_a.filename == material_b.filename
    assert material_a.id != material_b.id
    assert material_a.version != material_b.version

    start_a = env.store.start(course_a.id)
    round_a = start_a["active"]["round_id"]
    assert start_a["active"]["citation"]["material_id"] == material_a.id
    assert _reveal_source(env, course_a.id, start_a["active"])["page"] == 1
    answered_a = env.store.answer(
        course_a.id,
        concept_id="conditional_denominator",
        round_id=round_a,
        item_id="c1-g1-first",
        answer=_pick(env.store, course_a.id, "A"),
        attempt_id="a-1",
    )
    assert answered_a["attempt"]["citation"]["material_id"] == material_a.id

    # Course B has no active round from A, and its citation page is B's page 2.
    status_b = env.store.status(course_b.id)
    assert status_b["active"] is None
    assert status_b["history"] == []
    start_b = env.store.start(course_b.id)
    assert start_b["active"]["citation"]["material_id"] == material_b.id
    assert start_b["active"]["citation"]["version"] == material_b.version
    citation_b = _reveal_source(env, course_b.id, start_b["active"])
    assert citation_b["page"] == 2
    _quote_in_page(env.materials, course_b.id, citation_b)
    round_b = start_b["active"]["round_id"]
    answered_b = env.store.answer(
        course_b.id,
        concept_id="conditional_denominator",
        round_id=round_b,
        item_id="c1-g1-first",
        answer=_pick(env.store, course_b.id, "B"),
        attempt_id="b-1",
    )
    assert answered_b["history"][0]["citation"]["material_id"] == material_b.id
    assert answered_b["history"][0]["citation"]["page"] == 2

    status_a = env.store.status(course_a.id)
    assert [row["attempt_id"] for row in status_a["history"]] == ["a-1"]
    assert status_a["active"]["round_id"] == round_a
    assert status_a["active"]["item"]["id"] == "c1-g1-followup"
    assert status_a["material"]["id"] == material_a.id
    assert (env.store.root / course_a.id / "conditional_denominator.json").exists()
    assert (env.store.root / course_b.id / "conditional_denominator.json").exists()

    # Deleting A's material or clearing A never affects B.
    env.materials.delete_material(course_a.id, material_a.id)
    env.store.clear(course_a.id, confirm=True)
    status_b_after = env.store.status(course_b.id)
    assert [row["attempt_id"] for row in status_b_after["history"]] == ["b-1"]
    assert status_b_after["history"][0]["citation"]["status"] == "verified"
    assert status_b_after["material"]["id"] == material_b.id


def test_workspaces_are_isolated_and_one_workspace_cannot_read_another(tmp_path):
    workspace_a = _make_workspace(tmp_path / "workspace-a")
    workspace_b = _make_workspace(tmp_path / "workspace-b")
    course_a, material_a = _course_with_material(workspace_a, name="空间 A 讲义")
    started = workspace_a.store.start(course_a.id)
    workspace_a.store.answer(
        course_a.id,
        concept_id="conditional_denominator",
        round_id=started["active"]["round_id"],
        item_id="c1-g1-first",
        answer=_pick(workspace_a.store, course_a.id, "B"),
        attempt_id="ws-a-1",
    )
    assert workspace_a.store.status(course_a.id)["history"]

    # A different workspace has no access to A's course, even with its id.
    _assert_raises("unknown_course", workspace_b.store.status, course_id=course_a.id)
    _assert_raises(
        "unknown_course",
        workspace_b.store.start,
        course_id=course_a.id,
    )
    # The pilot directory is rooted in the workspace and has no cross links.
    assert workspace_a.store.root.is_relative_to(workspace_a.workspace)
    assert workspace_b.store.root.is_relative_to(workspace_b.workspace)
    assert workspace_a.store.root != workspace_b.store.root
    assert (workspace_a.store.root / course_a.id / "conditional_denominator.json").exists()
    assert not (workspace_b.store.root / course_a.id).exists()
    assert not (workspace_b.workspace / "probability-pilot").exists()

    # Same filename in workspace B produces independent records and citations.
    course_b, material_b = _course_with_material(workspace_b, name="空间 B 讲义")
    b_started = workspace_b.store.start(course_b.id)
    assert b_started["active"]["citation"]["material_id"] == material_b.id
    assert b_started["active"]["citation"]["version"] == material_b.version
    assert material_a.id != material_b.id


def test_material_mode_uses_current_material_and_stale_state_is_derived_from_disk(env):
    """A stale notice survives process restart because it is derived on read."""
    course, material = _course_with_material(env)
    started = env.store.start(course.id)
    round_id = started["active"]["round_id"]
    env.store.answer(
        course.id,
        concept_id="conditional_denominator",
        round_id=round_id,
        item_id="c1-g1-first",
        answer=_pick(env.store, course.id, "A"),
        attempt_id="stored-attempt",
    )
    changed_pages = (
        (
            "New edition",
            (
                "Conditional probability still narrows the denominator.",
                "Updated page has 10/16 in a new sentence.",
            ),
        ),
    )
    env.materials.replace_original(
        course.id,
        material.id,
        filename="probability-handout.pdf",
        data=_pdf(changed_pages),
        background=False,
    )
    reopened = ProbabilityPilotStore(
        root=env.store.root,
        materials=env.materials,
        courses=env.courses,
        sample_spaces=env.samples,
        now=env.clock,
    )
    status = reopened.status(course.id)
    assert status["active"]["stale"] is True
    assert status["active"]["stale_reason"] == "material_changed"
    assert status["active"]["citation"]["status"] == "stale"
    assert status["active"]["citation"]["quote"] is None
    assert status["history"][0]["citation"]["status"] == "stale"
    assert status["history"][0]["citation"]["quote"] is None
    fresh = reopened.start(course.id)
    assert fresh["active"]["stale"] is False
    # A slogan plus an unrelated fraction no longer proves a definition.
    assert fresh["active"]["citation"]["status"] == "unavailable"
    assert fresh["active"]["citation"]["quote"] is None
    revised = env.materials.replace_original(
        course.id,
        material.id,
        filename="probability-handout.pdf",
        data=_pdf((("Edition 3", ("For P(Y)>0, P(X|Y)=P(X and Y)/P(Y).",)),)),
        background=False,
    )
    verified = reopened.start(course.id)["active"]
    assert not verified["stale"]
    assert verified["material_version"] == revised.version
    assert verified["citation"]["status"] == "verified"
    assert verified["citation"]["scope"] == "concept"
    _quote_in_page(env.materials, course.id, verified["citation"])


# Regression cases use the same material, on-disk store and public mutations
# as the existing scenarios. The clock is injected only into this test store.
def _position(payload):
    active = payload["active"]
    return dict(
        concept_id=payload["concept_id"],
        round_id=active["round_id"],
        item_id=active["item"]["id"],
        presentation_id=active["presentation_id"],
        material_id=active["material_id"],
        version=active["material_version"],
    )


def _answer(env, course, payload, *, correct=True, uncertain=False):
    item = payload["active"]["item"]
    original = bank_item(item["id"])
    expected = original.choices[original.answer]
    choice = next(c for c in item["choices"] if (c["text"] == expected) == correct)
    return env.store.answer(
        course.id,
        **_position(payload),
        answer="uncertain" if uncertain else choice["label"],
        option_id=None if uncertain else choice["id"],
    )


def _advance(env, course, payload, action):
    position = (
        _position(payload)
        if payload["active"]["item"]
        else dict(
            concept_id=payload["concept_id"],
            round_id=payload["active"]["round_id"],
            presentation_id=payload["active"]["presentation_id"],
        )
    )
    position.pop("item_id", None)
    return env.store.advance(course.id, **position, action=action)


def _revoke(env, course, payload):
    last = payload["attempt"]
    target = {k: last[k] for k in ("concept_id", "round_id", "attempt_id", "item_id")}
    disputed = env.store.dispute(course.id, **target)
    assert disputed["active"]["feedback"]["status"] == "disputed"
    assert "独立做对" not in disputed["active"]["stage_note"]
    assert not disputed["active"]["actions"]
    return env.store.resolve_dispute(course.id, **target, action="revoke")


def test_draft_cas_late_post_tab_race_and_reopened_presentation(env):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    course, _ = _course_with_material(env)
    first = env.store.start(course.id)
    initial = _answer(env, course, first)
    position = _position(initial)
    newer = dict(
        **position, writer_id="A", sequence=2, base_revision=0, draft="8/12", selected_choice="C"
    )
    saved = env.store.draft(course.id, **newer)
    assert saved["draft_revision"] == 1
    assert env.store.draft(course.id, **newer) == saved
    for change in [dict(sequence=1, draft="8/20"), dict(writer_id="B"), dict(draft="forged")]:
        _assert_raises(
            "draft_conflict", env.store.draft, course_id=course.id, **{**newer, **change}
        )
    _assert_raises(
        "draft_conflict", env.store.draft, course_id=course.id, **position, draft="old tab"
    )
    assert len(env.store.status(course.id)["history"]) == 1
    later = env.store.draft(course.id, **{**newer, "sequence": 3, "selected_choice": "B"})
    assert later["draft_revision"] == 2
    reopened = _make_workspace(env.workspace, env.clock)
    assert reopened.store.status(course.id)["active"]["selected_choice"] == "B"
    assert reopened.store.status(course.id)["active"]["draft"] == "8/12"

    barrier = Barrier(2)

    def race(store, writer):
        barrier.wait(timeout=5)
        try:
            store.draft(
                course.id,
                **position,
                base_revision=2,
                draft=writer,
                selected_choice=writer,
                writer_id=writer,
                sequence=1,
            )
        except PilotError as exc:
            return exc.code
        return writer

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [
            pool.submit(race, store, writer)
            for store, writer in [(env.store, "C"), (reopened.store, "D")]
        ]
        outcomes = [f.result(timeout=8) for f in results]
    assert outcomes.count("draft_conflict") == 1
    winner = next(value for value in outcomes if value != "draft_conflict")
    snapshot = env.store.status(course.id)
    assert snapshot["active"]["draft"] == snapshot["active"]["selected_choice"] == winner
    _assert_raises(
        "draft_conflict",
        env.store.answer,
        course_id=course.id,
        **position,
        draft_revision=2,
        answer="B",
    )
    _assert_raises(
        "stale_item",
        env.store.answer,
        course_id=course.id,
        **position,
        option_id="unrelated",
        answer="B",
    )
    graded = _answer(env, course, snapshot)
    assert graded["attempt"]["status"] == "independent_complete"
    _assert_raises("stale_item", env.store.draft, course_id=course.id, **newer)
    revoked = _revoke(env, course, graded)
    assert revoked["active"]["presentation_id"] != position["presentation_id"]
    _assert_raises("stale_item", env.store.draft, course_id=course.id, **newer)
    _assert_raises("stale_item", env.store.answer, course_id=course.id, **position, answer="A")
    assert not revoked["active"]["selected_choice"] and not revoked["active"]["draft"]
    assert _answer(env, course, revoked)["attempt"]["status"] == "correction"


@pytest.mark.parametrize("concept", ["conditional_denominator", "independence_mutually_exclusive"])
@pytest.mark.parametrize(
    "elapsed", [10, 86399, 86399.2, 86399.5, 86399.999999, 86400, 86400.000001, 90421]
)
def test_subsecond_recheck_survives_restart_and_revocation(env, concept, elapsed):
    course, _ = _course_with_material(env)
    env.clock.current = T0.replace(hour=23, minute=59, second=55, microsecond=900000)
    initial = env.store.start(course.id, concept_id=concept)
    solved = _answer(env, course, _answer(env, course, initial))
    assert solved["delayed"]["first_independent_at"] == env.clock.current.isoformat()
    env.clock.advance(seconds=elapsed)
    reopened = _make_workspace(env.workspace, env.clock)
    state = reopened.store.status(course.id)
    assert (
        state["delayed"]["eligible"]
        == ("delayed" in state["active"]["actions"])
        == (elapsed >= 86400)
    )
    if elapsed < 86400:
        assert state["delayed"]["remaining_seconds"] >= 1
        with pytest.raises(PilotError, match="delayed_locked"):
            _advance(reopened, course, state, "delayed")
        return
    delayed = _advance(reopened, course, state, "delayed")
    assert delayed["active"]["item"]["id"] != solved["attempt"]["item_id"]
    wrong = _answer(reopened, course, delayed, correct=False)
    assert wrong["attempt"]["status"] == "needs_review"
    revoked = _revoke(reopened, course, wrong)
    copied = _answer(reopened, course, revoked)
    assert copied["attempt"]["status"] == "correction"
    assert not env.store.status(course.id)["delayed"]["passed"]
    assert "隔天仍" not in copied["active"]["stage_note"]


@pytest.mark.parametrize("exposure", ["hint", "answer", "auto", "display"])
def test_reopening_an_exposed_item_cannot_become_independent(env, exposure):
    course, _ = _course_with_material(env)
    initial = env.store.start(course.id)
    question = _answer(env, course, initial)
    if exposure in {"hint", "answer"}:
        env.store.reveal(course.id, **_position(question), mode=exposure)
        helped = _answer(env, course, question)
        assert helped["attempt"]["status"] == "assisted_complete"
    elif exposure == "auto":
        wrong = _answer(env, course, question, correct=False)
        assert wrong["active"]["explanation"]
    restarted = env.store.start(course.id, new_round=True)
    fresh = _answer(env, course, restarted)
    assert fresh["active"]["item"]["id"] != question["active"]["item"]["id"]
    assert not fresh["delayed"]["first_independent_at"]
    assert _answer(env, course, fresh)["attempt"]["status"] == "independent_complete"


def test_scope_changes_and_old_edition_drafts_are_isolated(env):
    course, a = _course_with_material(env)
    b = env.materials.import_material(
        course.id, filename="second.pdf", data=_pdf(), background=False
    )
    first = env.store.start(course.id, material_id=a.id)
    env.store.draft(course.id, **_position(first), draft="from A", selected_choice="C")
    second = env.store.start(course.id, material_id=b.id)
    env.store.draft(course.id, **_position(second), draft="from B", selected_choice="A")
    for material, mark, choice in [(a, "from A", "C"), (b, "from B", "A")]:
        state = env.store.status(course.id, material_id=material.id)
        assert state["active"]["draft"] == mark and state["active"]["selected_choice"] == choice
        assert state["active"]["material_id"] == material.id
    updated = env.materials.replace_original(
        course.id,
        a.id,
        filename=a.filename,
        data=_pdf(NO_EVIDENCE_PAGES),
        background=False,
    )
    assert updated.version != a.version
    _assert_raises(
        "stale_version", env.store.draft, course_id=course.id, **_position(first), draft="late"
    )
    _assert_raises(
        "stale_version", env.store.start, course_id=course.id, material_id=a.id, version=a.version
    )
    env.materials.delete_material(course.id, a.id)
    deleted = env.store.status(course.id, material_id=a.id)
    assert deleted["active"]["stale_reason"] == "source_deleted"
    assert not deleted["material"] and not deleted["active"]["citation"]["quote"]
    assert env.store.status(course.id, material_id=b.id)["active"]["draft"] == "from B"


def test_legacy_citation_is_rechecked_without_relocation_on_every_receipt(env):
    old_line = "P(ball | club) = 10/16."
    valid_line = "Given a club member, P(ball) = 10/16 = 5/8."
    pages = (
        ("Conditional probability", ("Possible answers:", old_line)),
        ("Worked calculation", (valid_line,)),
    )
    course, material = _course_with_material(env, pages=pages)
    first = env.store.start(course.id)
    position = _position(first)
    saved = env.store.answer(course.id, **position, answer="uncertain", attempt_id="original")
    target = {k: saved["attempt"][k] for k in ("concept_id", "round_id", "attempt_id", "item_id")}

    # Simulate the older writer's receipt for page 1. The original remains readable.
    path = env.store.root / course.id / "conditional_denominator.json"
    doc = json.loads(path.read_text())
    doc["attempts"][0]["citation"].update(page=1, quote=old_line, status="verified")
    path.write_text(json.dumps(doc))
    before = path.read_bytes()
    store = _make_workspace(env.workspace, env.clock).store

    def check(payload, *extra):
        active = payload["active"]
        rows = [active, active["feedback"], *payload["history"], *active["open_disputes"]]
        if active["explanation"]:
            rows.append(active["explanation"])
        rows.extend(payload[name] for name in extra)
        for row in rows:
            citation = row["citation"]
            assert citation["status"] == "unavailable"
            assert citation["reason"] == "no_evidence"
            assert citation["quote"] is None and citation["page"] is None
            assert not citation.get("scope")
        assert len(payload["history"]) == 1
        assert payload["history"][0]["attempt_id"] == "original"

    status = store.status(course.id)
    assert status["active"]["explanation"]
    check(status)
    for attempt_id in ("original", "retry"):
        replay = store.answer(course.id, **position, answer="uncertain", attempt_id=attempt_id)
        assert replay["replayed"] and replay["attempt"]["replayed"]
        check(replay, "attempt")
    assert path.read_bytes() == before
    disputed = store.dispute(course.id, **target)
    assert disputed["active"]["open_disputes"]
    check(disputed, "dispute_attempt")
    for repeat in (False, True):
        resolved = store.resolve_dispute(course.id, **target, action="accept")
        assert bool(resolved.get("replayed")) == repeat
        check(resolved, "resolved_attempt")
    assert old_line in env.materials.page_text(course.id, material.id, 1)["page"]["text"]

    # A new round can cite page 2, while history stays bound to page 1.
    fresh = store.start(course.id, new_round=True)
    shown = store.reveal(course.id, **_position(fresh), mode="answer")
    assert shown["active"]["citation"]["page"] == 2
    assert shown["active"]["citation"]["quote"] == valid_line
    _quote_in_page(env.materials, course.id, shown["active"]["citation"])
    assert shown["history"][0]["citation"]["status"] == "unavailable"


def test_recheck_preserves_the_original_line_even_when_other_examples_now_match(env):
    quote = "Given a club member, P(ball) = 10/16."
    pages = (
        ("Earlier page", ("Worked example: P(ball|club)=10/16.",)),
        ("Saved page", (quote, "Example 2: P(ball|club)=10/16.")),
    )
    course, material = _course_with_material(env, pages=pages)
    _answer(env, course, env.store.start(course.id), uncertain=True)
    path = env.store.root / course.id / "conditional_denominator.json"
    doc = json.loads(path.read_text())
    saved = doc["attempts"][0]["citation"]
    for page, line in ((2, quote), (1, quote), (2, quote + "."), (3, quote)):
        saved.update(page=page, quote=line)
        path.write_text(json.dumps(doc))
        before = path.read_bytes()
        status = env.store.status(course.id)
        active = status["active"]
        for row in (active, active["feedback"], active["explanation"], status["history"][0]):
            citation = row["citation"]
            if page == 2 and line == quote:
                assert citation["page"] == 2 and citation["quote"] == quote
                _quote_in_page(env.materials, course.id, citation)
                assert citation["version"] == material.version
            else:
                assert citation["status"] == "unavailable"
                assert citation["page"] is None and citation["quote"] is None
        assert path.read_bytes() == before


def test_old_exposed_answers_and_ambiguous_verdict_are_rechecked_without_rewriting(env):
    course, _ = _course_with_material(env)
    first = env.store.start(course.id)
    solved = _answer(env, course, _answer(env, course, first))
    path = env.store.root / course.id / "conditional_denominator.json"
    doc = json.loads(path.read_text())
    for record in [*doc["attempts"], doc["active"]]:
        for key in ("question_version", "correction", "orders", "presentation_id"):
            record.pop(key, None)
    doc.pop("seen")
    doc["reveals"] = [
        dict(
            item_id=solved["attempt"]["item_id"],
            round_id="older",
            mode="answer",
            revealed_at=(T0 - timedelta(days=1)).isoformat(),
        )
    ]
    path.write_text(json.dumps(doc))
    before = path.read_bytes()
    state = env.store.status(course.id)
    assert state["history"][-1]["status"] == "correction"
    assert "独立做对" not in state["active"]["stage_note"]
    assert not state["delayed"]["first_independent_at"]
    assert path.read_bytes() == before
    doc["attempts"][-1]["item_id"] = doc["active"]["item_id"] = "c2-g2-var-b"
    path.write_text(json.dumps(doc))
    before = path.read_bytes()
    state = env.store.status(course.id)
    assert state["history"][-1]["retired"] and state["history"][-1]["status"] == "unverified"
    assert state["history"][-1]["verdict"] == "unverified"
    assert not state["active"]["can_answer"]
    assert not state["history"][-1].get("grading_basis")
    assert path.read_bytes() == before


def test_no_guessing_loop_or_disabled_dead_end(env):
    course, _ = _course_with_material(env)
    asked = set()
    for _ in range(3):
        state = env.store.start(course.id, new_round=True)
        state = _advance(env, course, state, "skip")
        assert all(row["role"] != "diagnostic" for row in state["history"])
        for index in range(3):
            item = state["active"]["item"]
            assert item["id"] not in asked and state["active"]["can_answer"]
            asked.add(item["id"])
            state = _answer(env, course, state, correct=False)
            if index < 2:
                state = _advance(env, course, state, "retry_new")
        assert state["active"]["exhausted"]
        assert state["active"]["actions"] == ["next_round"]
        end = _advance(env, course, state, "retry_new")
        assert end["active"]["stage"] == "exhausted"
        assert not end["active"]["item"] and end["active"]["actions"] == ["next_round"]
    assert end["active"]["all_exhausted"] and len(asked) == 9


def test_other_material_in_sample_course_does_not_inherit_the_demo_or_its_record(env):
    opened = env.samples.open("probability")
    course = env.courses.get(opened["course"]["id"])
    original = opened["material"]["id"]
    demo = env.store.start(course.id, material_id=original)
    solved = _answer(env, course, _answer(env, course, demo))
    unrelated = env.materials.import_material(
        course.id,
        filename="book.pdf",
        data=_pdf(NO_EVIDENCE_PAGES),
        background=False,
    )
    for get in (env.store.status, env.store.start, env.store.status):
        other = get(course.id, material_id=unrelated.id)
        assert other["mode"] == "material" and not other["relevant"]
        assert not other["history"]
        assert not any(c["independent_complete"] for c in other["concepts"])
        assert not other["delayed"]["first_independent_at"]
    restored = env.store.status(course.id, material_id=original)
    assert restored["mode"] == "sample"
    assert restored["history"] == solved["history"]


def test_withheld_covers_history_concept_summaries_and_replay(env):
    course, _ = _course_with_material(env)
    concept = "independence_mutually_exclusive"
    first = env.store.start(course.id, concept_id=concept)
    mistake = _answer(env, course, first, correct=False)
    follow = _answer(env, course, mistake)
    assert follow["history"][1]["expected_answer"]
    again = env.store.start(course.id, concept_id=concept, new_round=True)
    assert again["active"]["item"]["id"] == first["active"]["item"]["id"]
    repeated = _answer(env, course, again, correct=False)
    replay = _answer(env, course, mistake)
    assert replay["replayed"]
    for payload in (repeated, replay, env.store.status(course.id)):
        assert payload["active"]["stage"] == "followup"
        summary = next(r for r in payload["concepts"] if r["concept_id"] == concept)
        assert not summary["summary_en"] and not summary["summary_zh"]
        assert payload["active"]["explanation"] is None
        for row in [*payload["history"], payload["active"]["feedback"]]:
            assert row["answer_withheld"]
            assert not row["citation"]["quote"]
            assert not any(
                k.startswith(("expected_answer", "explanation", "grading_basis")) for k in row
            )
            if row["attempt_id"] != repeated["attempt"]["attempt_id"]:
                assert not row["answer_text"] and not row["answer_text_en"]
    assert not replay["attempt"]["answer"] and not replay["attempt"]["answer_text"]


def test_delayed_requires_live_same_round_baseline_and_an_unseen_item(env):
    course, _ = _course_with_material(env)
    solved = _answer(env, course, _answer(env, course, env.store.start(course.id)))
    env.clock.advance(days=1)
    pending = _advance(env, course, solved, "delayed")
    assert pending["delayed"]["seen"] and not pending["delayed"]["eligible"]
    draft = _position(pending)
    env.store.draft(course.id, **draft, draft="preserve", selected_choice="D")
    previous = _revoke(env, course, solved)
    assert previous["active"]["correction"] and previous["active"]["draft"] == "preserve"
    assert not previous["delayed"]["first_independent_at"]
    copied = _answer(env, course, previous)
    assert copied["attempt"]["status"] == "correction"
    assert not copied["delayed"]["passed"] and not copied["delayed"]["eligible"]
    assert "delayed" not in copied["active"]["actions"]
    fresh = _answer(env, course, _advance(env, course, copied, "retry_new"))
    assert fresh["attempt"]["status"] == "independent_complete"
    env.clock.advance(days=2)
    latest = env.store.status(course.id)
    assert latest["delayed"]["seen"] and not latest["delayed"]["eligible"]
    assert "delayed" not in latest["active"]["actions"]
    assert "复测题已见过" in latest["active"]["stage_note"]


def test_pending_second_group_does_not_inherit_first_timing(env):
    course, _ = _course_with_material(env)
    solve = _answer(env, course, _answer(env, course, env.store.start(course.id)))
    env.clock.advance(days=2)
    assert env.store.status(course.id)["delayed"]["eligible"]
    second = env.store.start(course.id, new_round=True)
    assert second["active"]["group_id"] != solve["active"]["group_id"]
    assert not second["delayed"]["eligible"]
    solved = _answer(env, course, _answer(env, course, second))
    assert solved["delayed"]["remaining_seconds"] == DELAYED_SECONDS
    assert solved["delayed"]["first_independent_at"] == env.clock.current.isoformat()
    assert not solved["delayed"]["eligible"]
    with pytest.raises(PilotError, match="delayed_locked"):
        _advance(env, course, solved, "delayed")


def test_pending_v1_label_cannot_grade_new_numbers_but_valid_receipt_is_preserved(env):
    course, _ = _course_with_material(env)
    env.store.start(course.id)
    path = env.store.root / course.id / "conditional_denominator.json"
    doc = json.loads(path.read_text())
    active = doc["active"]
    active.update(stage="new", role="new", group_id="c1-g2", item_id="c1-g2-var-a", draft="12/18")
    for key in ("question_version", "orders", "presentation_id"):
        active.pop(key, None)
    path.write_text(json.dumps(doc))
    before = path.read_bytes()
    old = env.store.status(course.id)
    assert old["active"]["stale_reason"] == "question_changed" and not old["active"]["item"]
    assert old["active"]["draft"] == "12/18"
    _assert_raises(
        "stale_item",
        env.store.answer,
        course_id=course.id,
        concept_id=doc["concept_id"],
        round_id=active["round_id"],
        item_id=active["item_id"],
        answer="A",
    )
    assert path.read_bytes() == before
    doc["attempts"].append(
        dict(
            attempt_id="pa_old",
            concept_id=doc["concept_id"],
            round_id=active["round_id"],
            group_id="c1-g2",
            item_id=active["item_id"],
            role="new",
            answer="A",
            answer_text="12/18 = 2/3",
            expected_answer="A",
            expected_answer_text="12/18 = 2/3",
            explanation="12/18 = 2/3",
            material_id=active["material_id"],
            material_version=active["material_version"],
            verdict="correct",
            correct=True,
            recorded_at=T0.isoformat(),
        )
    )
    active.update(stage="waiting_delayed", last_attempt_id="pa_old")
    path.write_text(json.dumps(doc))
    before = path.read_bytes()
    restored = env.store.status(course.id)
    assert restored["history"][0]["status"] == "independent_complete"
    assert restored["history"][0]["explanation"] == "12/18 = 2/3"
    assert restored["delayed"]["unlock_at"] == (T0 + timedelta(days=1, seconds=1)).isoformat()
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "item_id,label,meaning",
    [
        ("c1-g1-first", "D", "16/40 = 2/5"),
        ("c1-g1-new", "C", "12/50 = 6/25"),
        ("c1-g1-new", "D", "8/50 = 4/25"),
    ],
)
def test_example_continues_pending_v1_options_in_the_saved_order(env, item_id, label, meaning):
    course, _ = _course_with_material(env)
    opened = env.store.start(course.id)
    if item_id == "c1-g1-new":
        _answer(env, course, opened)
    path = env.store.root / course.id / "conditional_denominator.json"
    doc = json.loads(path.read_text())
    record = doc["active"]
    assert record["item_id"] == item_id
    for field in ("orders", "question_version", "presentation_id"):
        record.pop(field, None)
    path.write_text(json.dumps(doc))
    before = path.read_bytes()
    old = env.store.status(course.id)
    assert path.read_bytes() == before
    item = old["active"]["item"]
    assert item["version"] == 1
    option = next(choice for choice in item["choices"] if choice["label"] == label)
    assert option["text"] == option["text_en"] == meaning
    assert bank_item(item_id).choices[label] != meaning
    submitted = env.store.answer(course.id, **_position(old), answer=label, option_id=option["id"])
    receipt = submitted["attempt"]
    assert receipt["question_version"] == 1
    assert receipt["answer_text"] == receipt["answer_text_en"] == meaning
    assert not receipt["correct"] and not submitted["delayed"]["first_independent_at"]
    if item_id == "c1-g1-new":
        assert receipt["expected_answer"] == "B"
        for language in ("choice_feedback", "choice_feedback_en"):
            assert meaning.split()[0] in receipt[language]
        reopened = _revoke(env, course, submitted)
        assert reopened["active"]["correction"]
        assert reopened["active"]["item"]["choices"] == item["choices"]
    else:
        assert receipt["answer_withheld"] and not receipt.get("expected_answer")


def test_blind_middle_retry_then_opposite_rank_at_recheck(env):
    # Drive the real transitions. Seed only preceding groups and the diagnostic.
    from fractions import Fraction

    from deeptutor.services.probability_pilot_bank import GROUPS

    def by_rank(course, payload, rank):
        options = payload["active"]["item"]["choices"]
        ordered = sorted(options, key=lambda option: Fraction(option["text"].split("=")[0].strip()))
        option = ordered[rank - 1]
        return env.store.answer(
            course.id, **_position(payload), answer=option["label"], option_id=option["id"]
        )

    for initial in (2, 3):
        wins = []
        retained = []
        for group in GROUPS:
            if group.id.startswith(("c2-g1", "c2-g2")):
                continue
            course, _ = _course_with_material(env, name=f"rank-{initial}-{group.id}")
            for _ in range(3):
                payload = env.store.start(course.id, concept_id=group.concept_id, new_round=True)
                opened = _answer(env, course, payload)
                if opened["active"]["group_id"] == group.id:
                    break
                _answer(env, course, opened)
            for index, rank in enumerate((initial, 5 - initial, initial)):
                item = (group.new, *group.variants)[index]
                assert opened["active"]["item"]["id"] == item.id
                result = by_rank(course, opened, rank)
                if result["attempt"]["correct"]:
                    assert result["attempt"]["status"] == "independent_complete"
                    wins.append(group.id)
                    env.clock.advance(seconds=86400)
                    current = env.store.status(course.id, concept_id=group.concept_id)
                    assert current["delayed"]["eligible"]
                    delayed = _advance(env, course, current, "delayed")
                    final = by_rank(course, delayed, 5 - rank)
                    assert final["attempt"]["correct"] == final["delayed"]["passed"]
                    if final["attempt"]["correct"]:
                        assert final["attempt"]["status"] == "delayed_retained"
                        retained.append(group.id)
                    break
                assert result["attempt"]["status"] == "needs_review"
                if index < 2:
                    opened = _advance(env, course, result, "retry_new")
                else:
                    assert result["active"]["exhausted"]
        assert 0 < len(wins) < 4
        assert len(retained) <= 1
        if initial == 2:
            assert not retained
