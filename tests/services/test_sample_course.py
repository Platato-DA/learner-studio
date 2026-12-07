"""The sample course is real courseware, in both languages."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json

import pytest

from deeptutor.services.course_materials.service import CourseMaterialService
from deeptutor.services.courses import CourseService
from deeptutor.services.learner_doubts import DoubtStore
from deeptutor.services.sample_course import (
    SAMPLE_COURSE_NAME,
    SAMPLE_FILENAME,
    SampleSpaceError,
    SampleSpaceService,
    build_sample_pdf,
    create_sample_course,
)


@pytest.fixture()
def services(tmp_path):
    return CourseService(root=tmp_path / "courses"), CourseMaterialService(
        root=tmp_path / "materials"
    )


def test_the_pdf_has_one_readable_page_per_language(services):
    courses, materials = services
    result = create_sample_course(courses=courses, materials=materials)
    assert result["material"]["filename"] == SAMPLE_FILENAME
    assert result["material"]["status"] == "ready"
    assert result["material"]["page_count"] == 2
    assert result["material"]["counts"]["available"] == 2
    assert result["material"]["counts"]["unavailable"] == 0

    pages = materials.get_pages(result["course"]["id"], result["material"]["id"])
    assert [page.status for page in pages] == ["available", "available"]
    assert "sky" in pages[0].text
    assert "天空" in pages[1].text


def test_each_language_yields_points_that_quote_the_same_page(services):
    courses, materials = services
    result = create_sample_course(courses=courses, materials=materials)
    material = materials.get_material(result["course"]["id"], result["material"]["id"])
    points = material.knowledge_points
    assert len(points) >= 4
    assert {point.page for point in points} == {1, 2}
    assert any("阳光" in point.title for point in points)
    assert any("scatter" in point.title.lower() for point in points)
    for point in points:
        reading = materials.read_evidence(result["course"]["id"], point.id)
        assert reading["reason"] == "ok"
        assert reading["quote"]


def test_the_sample_outline_carries_weights_but_no_invented_exam_date(services):
    courses, materials = services
    result = create_sample_course(courses=courses, materials=materials)
    course = courses.get(result["course"]["id"])
    assert [unit.weight for unit in course.syllabus] == [60.0, 40.0]
    assert all(unit.exam_date == "" for unit in course.syllabus)
    assert all(unit.source == "template" for unit in course.syllabus)


def test_a_second_sample_gets_its_own_name(services):
    courses, materials = services
    first = create_sample_course(courses=courses, materials=materials)
    second = create_sample_course(courses=courses, materials=materials)
    assert first["course"]["name"] == SAMPLE_COURSE_NAME
    assert second["course"]["name"] == f"{SAMPLE_COURSE_NAME} (2)"
    assert first["course"]["id"] != second["course"]["id"]
    assert len(courses.list_courses()) == 2


def test_the_generated_bytes_are_stable():
    assert build_sample_pdf()[:4] == b"%PDF"
    first = build_sample_pdf()
    second = build_sample_pdf()
    assert len(first) == len(second)


@pytest.mark.parametrize(
    ("key", "family", "points", "text"),
    [
        ("probability", "stem", 12, "概率为 2/3"),
        ("contract-law", "humanities", 18, "印刷义务尚未生效"),
    ],
)
def test_sample_spaces_use_original_local_material_and_real_source_spans(
    services,
    key,
    family,
    points,
    text,
):
    courses, materials = services
    samples = SampleSpaceService(courses, materials)
    opened = samples.open(key)
    course_id = opened["course"]["id"]
    material_id = opened["material"]["id"]
    course = courses.get(course_id)
    material = materials.get_material(course_id, material_id)
    assert course.subject_family == family
    assert opened["key"] == key
    assert opened["material"]["counts"]["available"] == 4
    assert len(material.knowledge_points) == points
    pages = {page.number: page.text for page in materials.get_pages(course_id, material_id)}
    assert any(text in page for page in pages.values())
    assert not any(unit.exam_date for unit in course.syllabus)
    for point in material.knowledge_points:
        evidence = materials.read_evidence(course_id, point.id, material_id=material_id)
        assert evidence["reason"] == "ok"
        assert evidence["quote"] in pages[point.page]


def test_concurrent_sample_opens_return_one_course_and_original(services):
    courses, materials = services
    samples = SampleSpaceService(courses, materials)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(samples.open, ("probability", "probability"))
    assert first == second
    assert len(courses.list_courses()) == 1
    assert len(materials.list_materials(first["course"]["id"])) == 1


def test_retry_keeps_the_course_and_original_after_interrupted_creation(services, monkeypatch):
    courses, materials = services
    samples = SampleSpaceService(courses, materials)
    import_material = materials.import_material

    def interrupt(*args, **kwargs):
        import_material(*args, **kwargs)
        raise RuntimeError("Interruption after writing the original")

    monkeypatch.setattr(materials, "import_material", interrupt)
    with pytest.raises(RuntimeError, match="Interruption"):
        samples.open("probability")
    first = courses.list_courses()[0]
    first_material = materials.list_materials(first.id)[0]

    monkeypatch.setattr(materials, "import_material", import_material)
    reopened = samples.open("probability")
    assert reopened["course"]["id"] == first.id
    assert reopened["material"]["id"] == first_material.id


def test_clear_only_removes_owned_untouched_samples(services):
    courses, materials = services
    samples = SampleSpaceService(courses, materials)
    pristine = samples.open("probability")
    edited = samples.open("contract-law")
    personal = courses.create(name=pristine["course"]["name"] + " (my copy)")
    pristine_id = pristine["course"]["id"]
    edited_id = edited["course"]["id"]
    courses.update(edited_id, instructions="Ask me to state the issue before explaining.")
    copy = materials.import_material(
        personal.id,
        filename="my-source.txt",
        data=b"My personal notes stay attached to my own course.",
        background=False,
    )

    assert samples.clear(linked_course_ids=set()) == {
        "removed": [pristine_id],
        "retained": [edited_id],
    }
    assert materials.list_materials(pristine_id) == []
    assert materials.get_material(personal.id, copy.id).status == "ready"
    assert courses.get(edited_id).instructions.startswith("Ask me")
    assert all(row["course_id"] is None for row in samples.catalog())
    assert samples.open("contract-law")["course"]["id"] != edited_id


def test_clear_preserves_learner_links_and_untracked_material_files(services):
    courses, materials = services
    samples = SampleSpaceService(courses, materials)
    linked = samples.open("probability")["course"]["id"]
    other = samples.open("contract-law")
    other_id = other["course"]["id"]
    user_file = materials.root / other_id / other["material"]["id"] / "my-notes.txt"
    user_file.write_text("Keep my notes", encoding="utf-8")

    assert samples.clear(linked_course_ids={linked}) == {
        "removed": [],
        "retained": [linked, other_id],
    }
    assert user_file.read_text(encoding="utf-8") == "Keep my notes"
    assert len(courses.list_courses()) == 2


def test_duplicate_registry_from_a_different_scope_is_not_clearable(services):
    courses, materials = services
    original = SampleSpaceService(courses, materials, scope="owner-a:workspace-a")
    result = original.open("probability")
    copied = SampleSpaceService(courses, materials, scope="owner-a:workspace-b")
    assert copied.clear(linked_course_ids=set()) == {"removed": [], "retained": []}
    assert courses.get(result["course"]["id"]).name == result["course"]["name"]


def test_corrupt_registry_does_not_cause_clear_or_recreation(services):
    courses, materials = services
    samples = SampleSpaceService(courses, materials)
    samples.open("probability")
    samples.registry.write_text("not a valid registry", encoding="utf-8")
    with pytest.raises(SampleSpaceError):
        samples.clear(linked_course_ids=set())
    with pytest.raises(SampleSpaceError):
        samples.open("probability")
    assert len(courses.list_courses()) == 1


def test_clear_keeps_sample_with_resolved_doubt_or_retained_study_page(services):
    samples = SampleSpaceService(*services)
    stem = samples.open("probability")["course"]["id"]
    humanities = samples.open("contract-law")["course"]["id"]

    doubts = DoubtStore(samples.workspace)
    doubt = doubts.create(course_id=stem, text="Why does the denominator change?")
    doubts.set_resolved(doubt.id, revision=doubt.revision, resolved=True)
    folder = samples.workspace / "study-pages"
    folder.mkdir()
    page_id = "sp_" + "a" * 32
    path = folder / f"{page_id}.json"
    path.write_text(json.dumps({"id": page_id, "format": 1, "course_id": humanities}))

    result = samples.clear(linked_course_ids=set())
    assert result["removed"] == []
    assert set(result["retained"]) == {humanities, stem}
    assert doubts.get(doubt.id).resolved
    assert path.is_file()
