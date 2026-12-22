"""G3-BUG-02: the local probability pilot only appears for eligible courses."""

from __future__ import annotations

import io
from types import SimpleNamespace

import pytest

fitz = pytest.importorskip("fitz")

from deeptutor.services.course_materials.service import CourseMaterialService
from deeptutor.services.courses import CourseService
from deeptutor.services.probability_pilot import PilotError, ProbabilityPilotStore
from deeptutor.services.sample_course import SampleSpaceService


def _pdf(pages: list[tuple[str, list[str]]]) -> bytes:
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


ENGLISH_PAPER = _pdf(
    [
        (
            "Retrieval-Grounded Explanations",
            [
                "Abstract We study how retrieval-grounded explanations affect short-term recall.",
                "Table 1 reports mean accuracy: P(correct | grounded) = 0.782, Ungrounded 0.668.",
                "The effect was largest for questions about Bayes' formula and conditional probability.",
            ],
        )
    ]
)
CONTRACT_LAW = _pdf(
    [
        (
            "Contract Law Foundations",
            [
                "A valid contract needs offer, acceptance and consideration.",
                "Separate facts, issues and rules in a fictional transaction.",
            ],
        )
    ]
)


@pytest.fixture()
def env(tmp_path):
    courses = CourseService(root=tmp_path / "courses")
    materials = CourseMaterialService(root=tmp_path / "course-materials")
    samples = SampleSpaceService(courses, materials)
    store = ProbabilityPilotStore(
        root=tmp_path / "probability-pilot",
        materials=materials,
        courses=courses,
        sample_spaces=samples,
    )
    return SimpleNamespace(courses=courses, materials=materials, samples=samples, store=store)


def _import(env, course, filename: str, data: bytes):
    material = env.materials.import_material(
        course.id, filename=filename, data=data, background=False
    )
    assert material.status == "ready"
    return material


@pytest.mark.parametrize(
    ("name", "filename", "data"),
    [
        ("Research paper", "retrieval-grounded-paper.pdf", ENGLISH_PAPER),
        ("合同法基础", "contract-law.pdf", CONTRACT_LAW),
        ("普通课程", "notes.pdf", CONTRACT_LAW),
    ],
)
def test_non_probability_courses_are_not_eligible(env, name, filename, data) -> None:
    course = env.courses.create(name=name, subject_family="general")
    _import(env, course, filename, data)
    with pytest.raises(PilotError) as exc:
        env.store.status(course.id)
    assert exc.value.code == "probability_pilot_not_eligible"
    with pytest.raises(PilotError) as start:
        env.store.start(course.id)
    assert start.value.code == "probability_pilot_not_eligible"


def test_empty_ordinary_course_is_not_eligible(env) -> None:
    course = env.courses.create(name="Empty course", subject_family="stem")
    with pytest.raises(PilotError) as exc:
        env.store.status(course.id)
    assert exc.value.code == "probability_pilot_not_eligible"


def test_built_in_probability_example_remains_fully_available(env) -> None:
    opened = env.samples.open("probability")
    course = env.courses.get(opened["course"]["id"])
    status = env.store.status(course.id)
    assert status["mode"] == "sample"
    assert status["available"] is True
    assert status["relevant"] is True
    started = env.store.start(course.id)
    assert started["active"]["stage"] == "diagnostic"


def test_built_in_contract_law_example_is_not_offered_the_probability_pilot(env) -> None:
    opened = env.samples.open("contract-law")
    course = env.courses.get(opened["course"]["id"])
    with pytest.raises(PilotError) as exc:
        env.store.status(course.id)
    assert exc.value.code == "probability_pilot_not_eligible"


def test_explicitly_named_probability_course_is_eligible_even_with_path_style_filename(env) -> None:
    course = env.courses.create(name="概率论讲义", subject_family="stem")
    data = _pdf(
        [
            (
                "Conditional Probability Handout",
                [
                    "Conditional probability narrows the denominator to the given condition.",
                    "Given a club member, P(ball) = 10/16 = 5/8.",
                ],
            )
        ]
    )
    _import(env, course, "lecture-05.pdf", data)
    status = env.store.status(course.id)
    assert status["mode"] == "material"
    assert status["available"] is True
    assert status["relevant"] is True


def test_probability_handout_filename_opts_a_course_in(env) -> None:
    course = env.courses.create(name="Math handout", subject_family="stem")
    data = _pdf(
        [
            (
                "Independence",
                [
                    "Independent events satisfy the product rule.",
                    "Mutually exclusive events are not independent.",
                ],
            )
        ]
    )
    _import(env, course, "probability-handout.pdf", data)
    assert env.store.status(course.id)["available"] is True


@pytest.mark.parametrize(
    ("name", "filename", "eligible"),
    [
        ("概率论基础", "lecture.pdf", True),
        ("Probability Theory", "lecture.pdf", True),
        ("Introduction to Probability", "lecture.pdf", True),
        ("Low Probability", "lecture.pdf", False),
        ("课程", "概率论 第1讲.pdf", True),
        ("课程", "probability-handout.pdf", True),
        ("课程", "non-probability-handout.pdf", False),
        ("课程", "不是概率论.pdf", False),
        ("课程", "improbability.pdf", False),
        ("课程", "中奖概率分析.pdf", False),
        ("非概率论", "probability-handout.pdf", False),
        ("不含概率论", "lecture.pdf", False),
        ("不涉及概率论", "lecture.pdf", False),
        ("无关概率论", "lecture.pdf", False),
        ("Not a probability course", "lecture.pdf", False),
        ("Nonprobability Theory", "lecture.pdf", False),
    ],
)
def test_only_explicit_titles_opt_in(env, name, filename, eligible) -> None:
    course = env.courses.create(
        name=name,
        description="Probability theory",
        instructions="概率论基础",
        subject_family="stem",
    )
    _import(env, course, filename, ENGLISH_PAPER)
    assert env.store._pilot_eligible(course) is eligible
