"""Course glossary: derived terms, original pairs, and student suggestions."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from deeptutor.services.course_glossary import CourseGlossaryService


@dataclass
class _Point:
    id: str
    page: int
    terms: list[str] = field(default_factory=list)


@dataclass
class _Material:
    id: str
    course_id: str
    filename: str
    version: str
    knowledge_points: list[_Point] = field(default_factory=list)


def _service(tmp_path) -> CourseGlossaryService:
    return CourseGlossaryService(root=tmp_path / "course-materials")


def test_derived_terms_collect_sources_per_material(tmp_path) -> None:
    service = _service(tmp_path)
    material = _Material(
        id="mat-1",
        course_id="course-1",
        filename="lecture.pdf",
        version="v" * 64,
        knowledge_points=[
            _Point(id="kp-1", page=3, terms=["gradient descent", "梯度下降"]),
            _Point(id="kp-2", page=5, terms=["gradient descent"]),
        ],
    )

    glossary = service.glossary("course-1", [material])

    entry = next(item for item in glossary["entries"] if item["term"] == "gradient descent")
    assert entry["origin"] == "derived"
    assert entry["language"] == "en"
    assert {source["point_id"] for source in entry["sources"]} == {"kp-1", "kp-2"}
    assert all(source["filename"] == "lecture.pdf" for source in entry["sources"])
    assert glossary["suggested"] == 0


def test_bilingual_point_yields_original_pairs_both_ways(tmp_path) -> None:
    service = _service(tmp_path)
    material = _Material(
        id="mat-1",
        course_id="course-1",
        filename="lecture.pdf",
        version="v1",
        knowledge_points=[_Point(id="kp-1", page=1, terms=["chain rule", "链式法则"])],
    )

    glossary = service.glossary("course-1", [material])

    english = next(item for item in glossary["entries"] if item["term"] == "chain rule")
    chinese = next(item for item in glossary["entries"] if item["term"] == "链式法则")
    assert english["translations"][0]["text"] == "链式法则"
    assert english["translations"][0]["kind"] == "original"
    assert chinese["translations"][0]["text"] == "chain rule"
    assert chinese["translations"][0]["kind"] == "original"


def test_two_terms_on_one_side_disable_pairing(tmp_path) -> None:
    service = _service(tmp_path)
    material = _Material(
        id="mat-1",
        course_id="course-1",
        filename="lecture.pdf",
        version="v1",
        knowledge_points=[_Point(id="kp-1", page=1, terms=["gradient descent", "GD", "梯度下降"])],
    )

    glossary = service.glossary("course-1", [material])

    assert all(item["translations"] == [] for item in glossary["entries"])


def test_suggestion_upsert_merge_and_delete(tmp_path) -> None:
    service = _service(tmp_path)
    material = _Material(
        id="mat-1",
        course_id="course-1",
        filename="lecture.pdf",
        version="v1",
        knowledge_points=[_Point(id="kp-1", page=2, terms=["gradient descent"])],
    )

    saved = service.set_translation("course-1", "gradient descent", "梯度下降法", [material])
    entry = saved["entries"][0]
    assert saved["suggested"] == 1
    assert {item["kind"] for item in entry["translations"]} == {"suggested"}

    service.set_translation("course-1", "Gradient Descent", "梯度下降（GD）", [material])
    again = service.glossary("course-1", [material])
    assert again["suggested"] == 1
    suggested = [
        item for item in again["entries"][0]["translations"] if item["kind"] == "suggested"
    ]
    assert suggested[0]["text"] == "梯度下降（GD）"

    cleared = service.set_translation("course-1", "gradient descent", "", [material])
    assert cleared["suggested"] == 0
    entry = next(item for item in cleared["entries"] if item["term"] == "gradient descent")
    assert entry["translations"] == []


def test_orphan_term_still_lists_suggestion(tmp_path) -> None:
    service = _service(tmp_path)

    saved = service.set_translation("course-1", "backprop", "反向传播", [])

    assert saved["entries"][0]["term"] == "backprop"
    assert saved["entries"][0]["origin"] == "suggested"
    assert saved["entries"][0]["sources"] == []
    assert saved["suggested"] == 1


def test_suggestion_survives_material_realignment(tmp_path) -> None:
    service = _service(tmp_path)
    old = _Material(
        id="mat-1",
        course_id="course-1",
        filename="lecture.pdf",
        version="v1",
        knowledge_points=[_Point(id="kp-1", page=1, terms=["chain rule"])],
    )
    service.set_translation("course-1", "chain rule", "链式法则", [old])
    # Realign/re-parse: the material was replaced and the point id changed.
    new = _Material(
        id="mat-2",
        course_id="course-1",
        filename="lecture-v2.pdf",
        version="v2",
        knowledge_points=[_Point(id="kp-9", page=4, terms=["chain rule"])],
    )

    glossary = service.glossary("course-1", [new])

    entry = glossary["entries"][0]
    assert entry["sources"][0]["material_id"] == "mat-2"
    assert {item["text"] for item in entry["translations"] if item["kind"] == "suggested"} == {
        "链式法则"
    }
    assert glossary["suggested"] == 1


def test_empty_term_is_rejected(tmp_path) -> None:
    service = _service(tmp_path)
    with pytest.raises(ValueError):
        service.set_translation("course-1", "   ", "x", [])


def test_the_live_glossary_service_follows_the_current_workspace(monkeypatch, tmp_path) -> None:
    """A process-wide cache must not pin the first account's course directory."""
    from types import SimpleNamespace

    from deeptutor.services import course_glossary as module

    current = {"root": tmp_path / "account-a"}
    monkeypatch.setattr(
        module,
        "get_path_service",
        lambda: SimpleNamespace(get_workspace_dir=lambda: current["root"]),
    )
    monkeypatch.setattr(module, "_SERVICES", {})

    first = module.get_course_glossary_service()
    current["root"] = tmp_path / "account-b"
    second = module.get_course_glossary_service()

    assert first is not second
    assert first.root == tmp_path / "account-a" / "course-materials"
    assert second.root == tmp_path / "account-b" / "course-materials"
    assert module.get_course_glossary_service() is second
    module.reset_course_glossary_service()
    assert module.get_course_glossary_service() is not second
