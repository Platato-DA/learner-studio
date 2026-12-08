"""The course_lookup tool: read-only, course-scoped, and citable."""

from __future__ import annotations

import asyncio
import json

import pytest

fitz = pytest.importorskip("fitz")

from deeptutor.services.course_materials import CourseMaterialService
from deeptutor.tools import course_lookup as module
from deeptutor.tools.course_lookup import CourseLookupTool

PAGE = (
    "二分查找依赖有序这一前提。若数组未排序，必须先排序或改用线性扫描。\n"
    "算法：令left=0、right=n-1，循环直到left大于right。\n"
)


def _pdf(text: str) -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 96), text, fontsize=11, fontname="china-s")
    data = document.tobytes()
    document.close()
    return data


@pytest.fixture
def service(tmp_path, monkeypatch) -> CourseMaterialService:
    instance = CourseMaterialService(root=tmp_path / "course-materials")
    monkeypatch.setattr(module, "get_course_material_service", lambda: instance)
    return instance


def _run(**kwargs):
    return asyncio.run(CourseLookupTool().execute(**kwargs))


def test_a_bound_course_returns_passages_with_ids(service) -> None:
    service.import_material("course-1", filename="lecture.pdf", data=_pdf(PAGE), background=False)

    result = _run(_course_id="course-1", question="二分查找什么时候不能用")

    assert result.success
    body = json.loads(result.content)
    assert body["passages"]
    assert body["passages"][0]["point_id"] in body["citations"]
    assert "[[kp:ID]]" in body["contract"]
    assert result.sources and result.sources[0]["point_id"] == body["passages"][0]["point_id"]
    assert result.sources[0]["filename"] == "lecture.pdf"
    assert result.sources[0]["title"] != result.sources[0]["filename"]


def test_an_unbound_turn_never_reaches_a_course(service) -> None:
    service.import_material("course-1", filename="lecture.pdf", data=_pdf(PAGE), background=False)

    result = _run(_course_id="", question="二分查找")

    assert not result.success
    assert "not attached to a course" in result.content


def test_another_course_cannot_be_named_by_the_model(service) -> None:
    service.import_material("course-1", filename="lecture.pdf", data=_pdf(PAGE), background=False)

    # The model has no parameter for a course: an extra argument is ignored
    # and the server-injected id still decides scope.
    result = _run(_course_id="course-1", question="二分查找", course_id="course-2")

    assert result.success
    assert json.loads(result.content)["passages"]


def test_a_missing_topic_reports_the_gap_instead_of_guessing(service) -> None:
    service.import_material("course-1", filename="lecture.pdf", data=_pdf(PAGE), background=False)

    result = _run(_course_id="course-1", question="光合作用的暗反应")

    assert result.success
    body = json.loads(result.content)
    assert body["passages"] == []
    assert body["reason"] == "no_evidence"
    assert "gap" in body["guidance"]


@pytest.mark.parametrize("search_args", [{}, {"action": "search", "question": "   "}])
def test_search_requires_a_question(service, search_args) -> None:
    result = _run(_course_id="course-1", **search_args)

    assert not result.success
    assert "question is required" in result.content


def test_contents_and_focused_read_do_not_require_a_search_question(service) -> None:
    service.import_material("course-1", filename="lecture.pdf", data=_pdf(PAGE), background=False)

    contents = _run(_course_id="course-1", action="contents")
    assert contents.success
    (material,) = json.loads(contents.content)["materials"]
    read = _run(
        _course_id="course-1",
        action="read",
        material_id=material["id"],
        version=material["version"],
        page=1,
    )

    assert read.success
    passage = read.metadata["course_grounding"]["passages"][0]
    assert "二分查找依赖有序这一前提" in passage["quote"]
    assert passage["page"] == 1
    assert read.sources[0]["point_id"] == passage["point_id"]


def test_the_tool_is_registered_for_the_registry() -> None:
    from deeptutor.runtime.registry.tool_registry import ToolRegistry

    registry = ToolRegistry()
    registry.load_builtins()

    assert "course_lookup" in registry.list_tools()
