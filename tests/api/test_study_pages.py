"""One-click study pages with real local stores and synthetic model replies."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers.auth import require_learning_surface
from deeptutor.api.routers.study_pages import router
from deeptutor.services import study_pages
from deeptutor.services.course_materials.service import CourseMaterialService
from deeptutor.services.courses import CourseService
from deeptutor.services.learning_data import LearningDataService
from deeptutor.services.llm.reasoning_params import RETRY_REASONING_EFFORT
from deeptutor.services.notebook import NotebookManager
from deeptutor.services.session.sqlite_store import SQLiteSessionStore
from deeptutor.services.task_board import CreateCard, TaskBoardStore

PREFIX = "/api/learner/study-pages"


@pytest.fixture
def stores(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    workspace = tmp_path / "workspace"
    courses = CourseService(workspace / "courses")
    materials = CourseMaterialService(root=workspace / "course-materials")
    notebook = NotebookManager(base_dir=str(workspace / "notebook"))
    tasks = TaskBoardStore(workspace / "tasks.sqlite")
    sessions = SQLiteSessionStore(tmp_path / "history.sqlite")
    monkeypatch.setattr(study_pages, "_workspace", lambda: workspace)
    monkeypatch.setattr(study_pages, "get_course_service", lambda: courses)
    monkeypatch.setattr(study_pages, "get_course_material_service", lambda: materials)
    monkeypatch.setattr(study_pages, "get_session_store", lambda: sessions)
    monkeypatch.setattr(study_pages, "get_notebook_manager", lambda: notebook)
    monkeypatch.setattr(study_pages, "get_task_board_store", lambda **_kw: tasks)
    monkeypatch.setattr(study_pages, "method_preferences_for_subject", lambda _family: [])
    app = FastAPI(redirect_slashes=False)
    app.dependency_overrides[require_learning_surface] = lambda: None
    app.include_router(router, prefix=PREFIX)
    return TestClient(app), workspace, courses, materials, notebook, tasks, sessions


def _goal(courses: CourseService):
    return courses.create(
        name="Binary search", kind="goal", goal={"description": "Trace the search"}
    )


def _request(course_id: str, **source):
    return {
        "course_id": course_id,
        "source": source or {"kind": "course"},
        "request_id": str(uuid4()),
    }


def _general_reply(name):
    if name in {"explanation", "example"}:
        return {"text": "Each comparison narrows the interval."}
    return {
        "items": [
            {"prompt": "What ordering is required?", "expected": "sorted"},
            {"prompt": "What shrinks after each comparison?", "expected": "range"},
        ]
    }


def test_empty_goal_blocks_notes_and_plan_share_a_durable_session(stores, monkeypatch):
    client, workspace, courses, _, notebook, tasks, sessions = stores
    course = _goal(courses)
    calls = []

    async def model(_page, name):
        calls.append(name)
        return _general_reply(name)

    monkeypatch.setattr(study_pages, "_model", model)
    request = _request(course.id)
    start = client.post(PREFIX, json=request)
    assert start.status_code == 200
    page = start.json()
    assert page["knowledge_basis"] == "general"
    assert page["estimated_model_calls"] == 4
    assert all(block["status"] == "pending" for block in page["blocks"].values())
    assert client.post(PREFIX, json=request).json()["id"] == page["id"]
    assert calls == []
    assert study_pages.course_has_study_pages(course.id, workspace_dir=workspace)

    base = f"{PREFIX}/{page['id']}"
    for name in page["blocks"]:
        previous = page["revision"]
        response = client.post(f"{base}/blocks/{name}/generate", json={"expected_attempt": 0})
        assert response.status_code == 200
        page = response.json()
        assert page["blocks"][name]["status"] == "ready"
        assert page["revision"] > previous
    assert calls == ["explanation", "example", "self_test", "recall"]
    assert page["blocks"]["sources"]["content"]["citations"] == []
    assert "No original source" in page["blocks"]["explanation"]["content"]["text"]
    assert '"expected"' not in json.dumps(page)
    session = asyncio.run(sessions.get_session_with_messages(page["session_id"]))
    assert session["preferences"]["study_page_id"] == page["id"]
    assert session["preferences"]["course_id"] == course.id
    assert '"expected"' not in json.dumps(session)

    blocked = client.post(
        f"{base}/blocks/self_test/answer", json={"item_id": "self_test_1", "answer": ""}
    )
    assert blocked.status_code == 422
    answer = client.post(
        f"{base}/blocks/self_test/answer",
        json={"item_id": "self_test_1", "answer": "sorted"},
    ).json()
    assert answer["expected"] == "sorted"
    assert answer["correct"] is True and answer["result"] == "correct"
    assert answer["attempt_count"] == 1 and answer["attempts_remaining"] == 2
    saved = client.get(base).json()
    assert saved["blocks"]["self_test"]["content"]["questions"][0]["answer"] == answer
    assert saved["blocks"]["self_test"]["content"]["questions"][1]["answer"] is None
    recall = client.post(f"{base}/blocks/recall/answer", json={"item_id": "recall_1", "answer": ""})
    assert recall.status_code == 200
    assert recall.json()["correct"] is None and recall.json()["result"] is None
    assert recall.json()["attempt_count"] == 0

    for action in ("note", "plan"):
        assert client.post(f"{base}/{action}", json={"confirmed": False}).status_code == 422
    assert not notebook.list_notebooks()
    assert not tasks.read().cards
    for action, field in (("note", "notebook_record_id"), ("plan", "plan_task_id")):
        response = client.post(f"{base}/{action}", json={"confirmed": True})
        assert response.status_code == 200
        final = response.json()
        assert final[field]
        assert client.post(f"{base}/{action}", json={"confirmed": True}).json() == final
    assert len(tasks.read().cards) == 1
    assert tasks.read().session_links[0].session_id == page["session_id"]
    assert notebook.list_notebooks()[0]["record_count"] == 1
    resumed = client.post(
        PREFIX,
        json=_request(course.id, kind="plan", task_id=tasks.read().cards[0].id),
    ).json()
    assert resumed["id"] == page["id"] and resumed["session_id"] == page["session_id"]
    assert resumed["blocks"]["self_test"]["content"]["questions"][0]["answer"] == answer
    recap = study_pages.list_study_page_attempts(workspace_dir=workspace)
    assert len(recap) == 1 and recap[0]["verdict"] == "correct"
    assert "sorted" not in json.dumps(recap)
    assert len(calls) == 4


@pytest.mark.asyncio
async def test_concurrent_block_dispatch_and_explicit_retry(stores, monkeypatch):
    _, _, courses, _, *_ = stores
    page = await study_pages.create_page(
        study_pages.CreateStudyPage.model_validate(_request(_goal(courses).id))
    )
    started = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def model(_page, name):
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            await release.wait()
            raise TimeoutError
        return _general_reply(name)

    monkeypatch.setattr(study_pages, "_model", model)
    first = asyncio.create_task(study_pages.generate_block(page.id, "explanation", 0))
    await asyncio.wait_for(started.wait(), timeout=4)
    running = await study_pages.generate_block(page.id, "explanation", 0)
    assert running.blocks["explanation"].status == "running"
    assert calls == 1
    release.set()
    failed = await first
    assert failed.blocks["explanation"].error == "study_block_timeout"
    assert (await study_pages.generate_block(page.id, "explanation", 0)).revision == failed.revision
    assert (await study_pages.generate_block(page.id, "sources", 0)).blocks[
        "sources"
    ].status == "ready"
    assert calls == 1
    result = await study_pages.generate_block(page.id, "explanation", 1)
    assert result.blocks["explanation"].status == "ready"
    assert result.blocks["explanation"].attempt == 2
    assert result.revision > failed.revision and calls == 2


@pytest.mark.asyncio
async def test_deleted_page_drops_a_late_model_reply_even_after_recreation(stores, monkeypatch):
    _, workspace, courses, _, *_ = stores
    request = study_pages.CreateStudyPage.model_validate(_request(_goal(courses).id))
    page = await study_pages.create_page(request)
    started = [asyncio.Event(), asyncio.Event()]
    release = [asyncio.Event(), asyncio.Event()]
    calls = 0

    async def model(_page, _name):
        nonlocal calls
        index = calls
        calls += 1
        started[index].set()
        await release[index].wait()
        return {"text": f"Explanation {index}"}

    monkeypatch.setattr(study_pages, "_model", model)
    first = asyncio.create_task(study_pages.generate_block(page.id, "explanation", 0))
    await asyncio.wait_for(started[0].wait(), timeout=4)
    deletion = await asyncio.to_thread(
        LearningDataService(workspace).delete_learning_data, confirm="delete", scope=["study_pages"]
    )
    assert deletion["deleted"]["study_pages"]["count"] == 1
    with pytest.raises(study_pages.StudyPageError, match="study_page_not_found"):
        await study_pages.read_page(page.id)
    recreated = await study_pages.create_page(request)
    assert recreated.id == page.id
    second = asyncio.create_task(study_pages.generate_block(page.id, "explanation", 0))
    await asyncio.wait_for(started[1].wait(), timeout=4)
    release[0].set()
    assert (await first).blocks["explanation"].status == "running"
    release[1].set()
    explanation = (await second).blocks["explanation"].content
    assert explanation and explanation.text
    assert "Explanation 1" in explanation.text and "Explanation 0" not in explanation.text


def test_grounded_scope_rejects_unknown_citations_and_stale_original(stores, monkeypatch):
    client, _, courses, materials, *_ = stores
    course = courses.create(name="Binary search")
    material = materials.import_material(
        course.id,
        filename="lesson.md",
        background=False,
        data=b"# Search principles\n\nBinary search requires a sorted array and repeatedly halves the interval.\n",
    )
    point = material.knowledge_points[0]
    response = client.post(PREFIX, json=_request(course.id, kind="point", point_id=point.id))
    assert response.status_code == 200
    page = response.json()
    assert page["knowledge_basis"] == "grounded"
    base = f"{PREFIX}/{page['id']}"

    async def model(_page, _name):
        return {"text": "Binary search requires a sorted array. [[kp:invented]]"}

    monkeypatch.setattr(study_pages, "_model", model)
    denied = client.post(f"{base}/blocks/explanation/generate", json={"expected_attempt": 0}).json()
    assert denied["blocks"]["explanation"]["error"] == "study_block_unverified"
    sources = client.post(f"{base}/blocks/sources/generate", json={"expected_attempt": 0}).json()
    citation = sources["blocks"]["sources"]["content"]["citations"][0]
    assert citation["point_id"] == point.id and citation["version"] == material.version
    assert citation["quote"] == materials.read_evidence(course.id, point.id)["quote"]

    async def grounded_reply(_page, name):
        if name == "self_test":
            return {
                "items": [
                    {
                        "prompt": "What initial structure is required?",
                        "expected": "sorted array",
                        "point_id": point.id,
                    },
                    {
                        "prompt": "What is repeatedly halved?",
                        "expected": "interval",
                        "point_id": point.id,
                    },
                ]
            }
        return {
            "text": (
                f"Binary search requires a sorted array. [[kp:{point.id}]]\n\n"
                "Supplementary: In a list with 16 candidates, a failed comparison leaves at most 8."
            )
        }

    monkeypatch.setattr(study_pages, "_model", grounded_reply)
    example = client.post(f"{base}/blocks/example/generate", json={"expected_attempt": 0}).json()
    assert example["blocks"]["example"]["status"] == "ready"
    assert "AI-generated illustration" in example["blocks"]["example"]["content"]["text"]
    retry = client.post(f"{base}/blocks/explanation/generate", json={"expected_attempt": 1}).json()
    assert retry["blocks"]["explanation"]["status"] == "ready"
    quiz = client.post(f"{base}/blocks/self_test/generate", json={"expected_attempt": 0}).json()
    assert quiz["blocks"]["self_test"]["status"] == "ready"
    assert '"expected"' not in json.dumps(quiz)
    grounded_answer = client.post(
        f"{base}/blocks/self_test/answer",
        json={"item_id": "self_test_1", "answer": " Sorted array "},
    ).json()
    assert grounded_answer["correct"] is True and grounded_answer["citation"] == citation

    materials.delete_material(course.id, material.id)
    stale = client.get(base)
    assert stale.status_code == 409
    assert stale.json()["detail"] == "study_page_source_stale"


def test_direct_page_and_owned_plan_source_are_scoped(stores):
    client, _, courses, materials, _, tasks, _ = stores
    course = courses.create(name="Local material")
    material = materials.import_material(
        course.id,
        filename="lesson.md",
        background=False,
        data=b"# Coursework\n\nRead this original paragraph before starting the exercise.\n",
    )
    response = client.post(
        PREFIX,
        json=_request(course.id, kind="page", material_id=material.id, page=1),
    )
    assert response.status_code == 200
    page = response.json()
    assert page["knowledge_basis"] == "grounded"
    result = client.post(
        f"{PREFIX}/{page['id']}/blocks/sources/generate", json={"expected_attempt": 0}
    )
    citation = result.json()["blocks"]["sources"]["content"]["citations"][0]
    assert citation["point_id"].startswith("span_") and citation["page"] == 1
    assert "original paragraph" in citation["quote"]

    foreign_task = tasks.create(
        CreateCard(title="Private title", course_id=course.id, workspace_id="other-workspace")
    ).created_card_id
    refused = client.post(PREFIX, json=_request(course.id, kind="plan", task_id=foreign_task))
    assert refused.status_code == 404
    assert "Private title" not in refused.text


def test_point_locator_binds_to_exact_original_and_preserves_legacy_lookup(stores):
    client, _, courses, materials, *_ = stores
    course = courses.create(name="Original selection")
    material = materials.import_material(
        course.id,
        filename="search.md",
        background=False,
        data=b"# Binary search\n\nBinary search uses a sorted array and compares the midpoint.\n",
    )
    other = materials.import_material(
        course.id,
        filename="sorting.md",
        background=False,
        data=b"# Sorting\n\nA sorting algorithm arranges elements in ascending order.\n",
    )
    point_id = material.knowledge_points[0].id
    for locator in ({"material_id": material.id, "version": material.version}, {}):
        correct = client.post(
            PREFIX, json=_request(course.id, kind="point", point_id=point_id, **locator)
        )
        assert correct.status_code == 200
        result = client.post(
            f"{PREFIX}/{correct.json()['id']}/blocks/sources/generate",
            json={"expected_attempt": 0},
        )
        citation = result.json()["blocks"]["sources"]["content"]["citations"][0]
        assert citation["material_id"] == material.id
        assert citation["version"] == material.version
    wrong = client.post(
        PREFIX, json=_request(course.id, kind="point", point_id=point_id, material_id=other.id)
    )
    assert wrong.status_code == 404 and wrong.json()["detail"] == "study_page_source_not_found"

    for locator in ({"kind": "point", "point_id": point_id}, {"kind": "page", "page": 1}):
        old = client.post(
            PREFIX,
            json=_request(course.id, material_id=material.id, version=other.version, **locator),
        )
        assert old.status_code == 409 and old.json()["detail"] == "study_page_source_stale"


def test_a_late_pdf_page_can_start_a_version_bound_study_page(stores):
    import fitz

    client, _, courses, materials, *_ = stores
    course = courses.create(name="Read the original report", subject_family="humanities")
    with fitz.open() as original:
        for _ in range(420):
            original.new_page()
        original[0].insert_text((50, 80), "The weekly report discusses student feedback.")
        original[419].insert_text((50, 80), "Limited office hours were the main barrier reported.")
        data = original.tobytes()
    material = materials.import_material(
        course.id, filename="report.pdf", background=False, data=data
    )
    lesson = client.post(
        PREFIX,
        json=_request(
            course.id,
            kind="page",
            material_id=material.id,
            page=420,
            version=material.version,
        ),
    )
    assert lesson.status_code == 200
    received = client.post(
        f"{PREFIX}/{lesson.json()['id']}/blocks/sources/generate", json={"expected_attempt": 0}
    )
    citation = received.json()["blocks"]["sources"]["content"]["citations"][0]
    assert (citation["page"], citation["version"]) == (420, material.version)
    assert citation["quote"] == "Limited office hours were the main barrier reported."


def test_reading_grant_is_rechecked_when_reopening_sampled_original(stores, monkeypatch):
    client, _, courses, materials, *_ = stores
    course = courses.create(name="Source access")
    material = materials.import_material(
        course.id,
        filename="lesson.md",
        background=False,
        data=b"# Coursework\n\nThis passage belongs to the active learning space.\n",
    )
    request = _request(course.id, kind="page", material_id=material.id, page=1)
    page = client.post(PREFIX, json=request).json()

    def deny_reading(surface):
        assert surface == "reading"
        raise PermissionError

    monkeypatch.setattr(study_pages, "assert_learning_surface", deny_reading)
    assert client.post(PREFIX, json=request).status_code == 403
    assert client.get(f"{PREFIX}/{page['id']}").status_code == 403


def test_generation_uses_bounded_model_calls_and_saved_teaching_preferences(stores, monkeypatch):
    client, _, courses, _, *_ = stores
    course = _goal(courses)
    calls = []
    monkeypatch.setattr(
        study_pages, "get_study_methods", lambda: SimpleNamespace(teaching_style="hint")
    )
    monkeypatch.setattr(
        study_pages, "method_preferences_for_subject", lambda _family: ["Use a diagram."]
    )
    monkeypatch.setattr(
        study_pages,
        "activate_llm_selection",
        lambda _selection: (SimpleNamespace(model="gpt-4o"), None),
    )
    monkeypatch.setattr(study_pages, "reset_llm_selection", lambda _token: None)

    async def model(**kwargs):
        calls.append(kwargs)
        return json.dumps({"text": "First identify the midpoint."})

    monkeypatch.setattr(study_pages, "complete_with_config", model)
    page = client.post(PREFIX, json=_request(course.id)).json()
    assert not calls
    response = client.post(
        f"{PREFIX}/{page['id']}/blocks/explanation/generate", json={"expected_attempt": 0}
    )
    assert response.json()["blocks"]["explanation"]["status"] == "ready"
    assert len(calls) == 1 and calls[0]["max_retries"] == 0
    assert calls[0]["single_request"] and not calls[0]["allow_image_fallback"]
    prompt = json.loads(calls[0]["prompt"])
    assert prompt["topic"] == "Trace the search" and prompt["teaching_style"] == "hint"
    assert prompt["methods"] == ["Use a diagram."] and prompt["citations"] == []


@pytest.mark.parametrize(
    ("block_name", "valid_payload"),
    [
        ("explanation", {"text": "先确定有序范围，再检查中间位置。"}),
        (
            "self_test",
            {
                "items": [
                    {"prompt": "二分查找要求输入具备什么顺序？", "expected": "有序"},
                    {"prompt": "每次比较后什么范围会缩小？", "expected": "查找范围"},
                ]
            },
        ),
    ],
)
@pytest.mark.parametrize("empty_response", ["", "<think>hidden reasoning</think>"])
def test_empty_structured_response_requires_manual_retry(
    stores, monkeypatch, block_name, valid_payload, empty_response
):
    """Budget exhaustion never authorizes a second request."""
    client, _, courses, _, *_ = stores
    course = _goal(courses)
    calls = []
    monkeypatch.setattr(
        study_pages,
        "activate_llm_selection",
        lambda _selection: (SimpleNamespace(model="gpt-4o"), None),
    )
    monkeypatch.setattr(study_pages, "reset_llm_selection", lambda _token: None)

    async def complete(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return empty_response
        return json.dumps(valid_payload, ensure_ascii=False)

    monkeypatch.setattr(study_pages, "complete_with_config", complete)
    page = client.post(PREFIX, json=_request(course.id)).json()
    result = client.post(
        f"{PREFIX}/{page['id']}/blocks/{block_name}/generate", json={"expected_attempt": 0}
    ).json()

    failed = result["blocks"][block_name]
    assert failed["status"] == "failed" and len(calls) == 1
    assert failed["error"] == "study_block_invalid_response"
    assert failed["error_detail"]["repair_attempted"] is False
    retry = client.post(
        f"{PREFIX}/{page['id']}/blocks/{block_name}/generate",
        json={"expected_attempt": failed["attempt"]},
    ).json()
    assert retry["blocks"][block_name]["status"] == "ready"
    assert len(calls) == 2


def test_model_configured_reasoning_effort_is_used_before_any_retry(stores, monkeypatch):
    """A low-reasoning validation/profile choice must not be discarded by study pages."""
    client, _, courses, _, *_ = stores
    course = _goal(courses)
    calls = []
    monkeypatch.setattr(
        study_pages,
        "activate_llm_selection",
        lambda _selection: (
            SimpleNamespace(model="gpt-4o", reasoning_effort=RETRY_REASONING_EFFORT),
            None,
        ),
    )
    monkeypatch.setattr(study_pages, "reset_llm_selection", lambda _token: None)

    async def complete(**kwargs):
        calls.append(kwargs)
        return json.dumps({"text": "先确定有序范围，再检查中间位置。"}, ensure_ascii=False)

    monkeypatch.setattr(study_pages, "complete_with_config", complete)
    page = client.post(PREFIX, json=_request(course.id)).json()
    result = client.post(
        f"{PREFIX}/{page['id']}/blocks/explanation/generate", json={"expected_attempt": 0}
    ).json()

    assert result["blocks"]["explanation"]["status"] == "ready"
    assert len(calls) == 1
    assert calls[0]["config"].reasoning_effort == RETRY_REASONING_EFFORT


def test_course_with_no_material_never_runs_the_model_as_a_general_goal(stores, monkeypatch):
    client, _, courses, _, *_ = stores
    course = courses.create(name="Ordinary course")

    async def forbidden(*_args):
        pytest.fail("No model call without a supported source")

    monkeypatch.setattr(study_pages, "_model", forbidden)
    start = client.post(PREFIX, json=_request(course.id)).json()
    assert start["knowledge_basis"] == "unavailable" and start["estimated_model_calls"] == 0
    reply = client.post(
        f"{PREFIX}/{start['id']}/blocks/explanation/generate", json={"expected_attempt": 0}
    )
    assert reply.json()["blocks"]["explanation"]["error"] == "study_block_source_required"


def test_question_parse_failure_waits_for_manual_retry(stores, monkeypatch):
    client, _, courses, _, *_ = stores
    course = _goal(courses)
    calls = []
    monkeypatch.setattr(
        study_pages,
        "activate_llm_selection",
        lambda _selection: (SimpleNamespace(model="gpt-4o"), None),
    )
    monkeypatch.setattr(study_pages, "reset_llm_selection", lambda _token: None)

    async def complete(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return "not a JSON object"
        return json.dumps(
            {
                "items": [
                    {"prompt": "What ordering is required?", "expected": "sorted array"},
                    {"prompt": "What shrinks each time?", "expected": "range"},
                ]
            }
        )

    monkeypatch.setattr(study_pages, "complete_with_config", complete)
    page = client.post(PREFIX, json=_request(course.id)).json()
    result = client.post(
        f"{PREFIX}/{page['id']}/blocks/self_test/generate", json={"expected_attempt": 0}
    ).json()

    failed = result["blocks"]["self_test"]
    assert failed["status"] == "failed" and len(calls) == 1
    assert failed["error"] == "study_block_invalid_response"
    assert failed["error_detail"]["repair_attempted"] is False
    retry = client.post(
        f"{PREFIX}/{page['id']}/blocks/self_test/generate",
        json={"expected_attempt": failed["attempt"]},
    ).json()
    assert retry["blocks"]["self_test"]["status"] == "ready"
    assert len(calls) == 2


def test_prose_schema_failure_waits_for_manual_retry(stores, monkeypatch):
    """A wrong-shape but non-empty answer is not mistaken for reasoning starvation."""
    client, _, courses, _, *_ = stores
    course = _goal(courses)
    calls = []
    monkeypatch.setattr(
        study_pages,
        "activate_llm_selection",
        lambda _selection: (SimpleNamespace(model="gpt-4o"), None),
    )
    monkeypatch.setattr(study_pages, "reset_llm_selection", lambda _token: None)

    async def complete(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return json.dumps({"unexpected": "shape"})
        return json.dumps({"text": "先确定有序范围，再检查中间位置。"}, ensure_ascii=False)

    monkeypatch.setattr(study_pages, "complete_with_config", complete)
    page = client.post(PREFIX, json=_request(course.id)).json()
    result = client.post(
        f"{PREFIX}/{page['id']}/blocks/explanation/generate", json={"expected_attempt": 0}
    ).json()

    failed = result["blocks"]["explanation"]
    assert failed["status"] == "failed" and len(calls) == 1
    assert failed["error"] == "study_block_invalid_response"
    assert failed["error_detail"]["repair_attempted"] is False
    retry = client.post(
        f"{PREFIX}/{page['id']}/blocks/explanation/generate",
        json={"expected_attempt": failed["attempt"]},
    ).json()
    assert retry["blocks"]["explanation"]["status"] == "ready"
    assert len(calls) == 2


def test_question_schema_failure_waits_for_manual_retry(stores, monkeypatch):
    client, _, courses, _, *_ = stores
    course = _goal(courses)
    calls = []

    async def model(page, name):
        calls.append({"repair": page.get("repair_feedback"), "name": name})
        if len(calls) == 1:
            return {"items": [{"prompt": "Missing its expected answer"}]}
        return _general_reply(name)

    monkeypatch.setattr(study_pages, "_model", model)
    page = client.post(PREFIX, json=_request(course.id)).json()
    result = client.post(
        f"{PREFIX}/{page['id']}/blocks/self_test/generate", json={"expected_attempt": 0}
    ).json()

    failed = result["blocks"]["self_test"]
    assert failed["status"] == "failed" and len(calls) == 1
    assert failed["error"] == "study_block_invalid_response"
    assert failed["error_detail"]["repair_attempted"] is False
    assert "items.0.expected" in str(failed["error_detail"]["fields"])
    retry = client.post(
        f"{PREFIX}/{page['id']}/blocks/self_test/generate",
        json={"expected_attempt": failed["attempt"]},
    ).json()
    assert retry["blocks"]["self_test"]["status"] == "ready"
    assert len(calls) == 2


def test_question_schema_bad_response_has_sanitized_structured_detail(stores, monkeypatch):
    client, _, courses, _, *_ = stores
    course = _goal(courses)
    calls = 0

    async def model(_page, _name):
        nonlocal calls
        calls += 1
        return {"items": "raw-model-output-with-secret"}

    monkeypatch.setattr(study_pages, "_model", model)
    page = client.post(PREFIX, json=_request(course.id)).json()
    result = client.post(
        f"{PREFIX}/{page['id']}/blocks/recall/generate", json={"expected_attempt": 0}
    ).json()

    block = result["blocks"]["recall"]
    assert block["status"] == "failed"
    assert block["error"] == "study_block_invalid_response"
    detail = block["error_detail"]
    assert detail["code"] == "study_block_invalid_response"
    assert detail["repair_attempted"] is False
    assert any(field.startswith("items:") for field in detail["fields"])
    assert "raw-model-output-with-secret" not in json.dumps(result)
    assert calls == 1


def test_self_test_has_triple_feedback_three_attempts_and_incorrect_recap(stores, monkeypatch):
    client, workspace, courses, _, *_ = stores
    course = _goal(courses)

    async def model(_page, name):
        if name in {"self_test", "recall"}:
            return {
                "items": [
                    {"prompt": "What ordering is required?", "expected": "sorted array"},
                    {"prompt": "What shrinks after each comparison?", "expected": "range"},
                ]
            }
        return _general_reply(name)

    monkeypatch.setattr(study_pages, "_model", model)
    page = client.post(PREFIX, json=_request(course.id)).json()
    base = f"{PREFIX}/{page['id']}"
    assert (
        client.post(f"{base}/blocks/self_test/generate", json={"expected_attempt": 0}).json()[
            "blocks"
        ]["self_test"]["status"]
        == "ready"
    )

    first = client.post(
        f"{base}/blocks/self_test/answer", json={"item_id": "self_test_1", "answer": "random order"}
    ).json()
    assert first["result"] == "wrong" and first["correct"] is False
    assert first["attempt_count"] == 1 and first["attempts_remaining"] == 2
    assert first["can_retry"] is True

    second = client.post(
        f"{base}/blocks/self_test/answer", json={"item_id": "self_test_1", "answer": "sorted"}
    ).json()
    assert second["result"] == "partial" and second["correct"] is False
    assert second["attempt_count"] == 2 and second["attempts_remaining"] == 1
    assert len(second["feedback_history"]) == 2
    assert "array" in second["feedback"]
    assert "random order" not in json.dumps(second)

    duplicate = client.post(
        f"{base}/blocks/self_test/answer", json={"item_id": "self_test_1", "answer": " sorted "}
    ).json()
    assert duplicate["attempt_count"] == 2

    third = client.post(
        f"{base}/blocks/self_test/answer",
        json={"item_id": "self_test_1", "answer": "sorted array"},
    ).json()
    assert third["result"] == "correct" and third["correct"] is True
    assert third["attempt_count"] == 3 and third["attempts_remaining"] == 0
    assert third["can_retry"] is False
    assert len(third["feedback_history"]) == 3

    fourth = client.post(
        f"{base}/blocks/self_test/answer",
        json={"item_id": "self_test_1", "answer": "a sorted input array"},
    )
    # The item is already correct, so a repeated read is a replay rather than a new grade.
    assert fourth.status_code == 200 and fourth.json()["attempt_count"] == 3

    other = client.post(
        f"{base}/blocks/self_test/answer", json={"item_id": "self_test_2", "answer": "nothing"}
    ).json()
    assert other["result"] == "wrong" and other["correct"] is False
    recap = study_pages.list_study_page_attempts(workspace_dir=workspace)
    verdicts = {row["item_id"]: row["verdict"] for row in recap}
    assert verdicts == {"self_test_1": "correct", "self_test_2": "incorrect"}
    assert "nothing" not in json.dumps(recap)


def test_self_test_fourth_distinct_answer_is_refused_after_three(stores, monkeypatch):
    client, _, courses, _, *_ = stores
    course = _goal(courses)

    async def model(_page, name):
        if name in {"self_test", "recall"}:
            return {
                "items": [
                    {"prompt": "What ordering is required?", "expected": "sorted array"},
                    {"prompt": "What shrinks after each comparison?", "expected": "range"},
                ]
            }
        return _general_reply(name)

    monkeypatch.setattr(study_pages, "_model", model)
    page = client.post(PREFIX, json=_request(course.id)).json()
    base = f"{PREFIX}/{page['id']}"
    client.post(f"{base}/blocks/self_test/generate", json={"expected_attempt": 0})
    for answer in ("nothing", "sorted", "an array"):
        reply = client.post(
            f"{base}/blocks/self_test/answer",
            json={"item_id": "self_test_1", "answer": answer},
        )
        assert reply.status_code == 200
    refused = client.post(
        f"{base}/blocks/self_test/answer",
        json={"item_id": "self_test_1", "answer": "sorted array"},
    )
    assert refused.status_code == 409
    assert refused.json()["detail"] == "study_item_attempt_limit_reached"


def test_partial_prose_is_annotated_and_example_without_supplement_degrades(stores, monkeypatch):
    client, _, courses, materials, *_ = stores
    course = courses.create(name="Binary search")
    material = materials.import_material(
        course.id,
        filename="lesson.md",
        background=False,
        data=b"# Search principles\n\nBinary search requires a sorted array and repeatedly halves the interval.\n",
    )
    point = material.knowledge_points[0]
    page = client.post(PREFIX, json=_request(course.id, kind="point", point_id=point.id)).json()
    base = f"{PREFIX}/{page['id']}"

    async def partially_uncited(_page, _name):
        return {
            "text": (
                f"Binary search requires a sorted array. [[kp:{point.id}]]\n\n"
                "This generated claim is deliberately long enough to need a citation, "
                "but it does not have one and must be hidden."
            )
        }

    monkeypatch.setattr(study_pages, "_model", partially_uncited)
    explanation = client.post(
        f"{base}/blocks/explanation/generate", json={"expected_attempt": 0}
    ).json()["blocks"]["explanation"]
    assert explanation["status"] == "ready"
    text = explanation["content"]["text"]
    assert "Binary search requires a sorted array" in text
    assert "must be hidden" not in text
    assert "Partially verified" in text

    async def no_supplement(_page, _name):
        return {"text": f"Binary search requires a sorted array. [[kp:{point.id}]]"}

    monkeypatch.setattr(study_pages, "_model", no_supplement)
    example = client.post(f"{base}/blocks/example/generate", json={"expected_attempt": 0}).json()[
        "blocks"
    ]["example"]
    assert example["status"] == "ready"
    assert "Limited example" in example["content"]["text"]


def test_chinese_courseware_controls_generation_language_in_english_ui(stores, monkeypatch):
    client, _, courses, materials, *_ = stores
    course = courses.create(name="二分查找")
    material = materials.import_material(
        course.id,
        filename="lesson.md",
        background=False,
        data="# 查找原则\n\n二分查找要求数组有序，并逐步缩小一半区间。\n".encode(),
    )
    point = material.knowledge_points[0]
    page = client.post(PREFIX, json=_request(course.id, kind="point", point_id=point.id)).json()
    assert page["content_language"] == "zh"
    calls = []
    monkeypatch.setattr(
        study_pages,
        "activate_llm_selection",
        lambda _selection: (SimpleNamespace(model="gpt-4o"), None),
    )
    monkeypatch.setattr(study_pages, "reset_llm_selection", lambda _token: None)

    async def model(**kwargs):
        calls.append(kwargs)
        return json.dumps(
            {
                "items": [
                    {
                        "prompt": "二分查找需要什么前提？",
                        "expected": "数组有序",
                        "point_id": point.id,
                    },
                    {
                        "prompt": "每一步会怎样变化？",
                        "expected": "缩小一半区间",
                        "point_id": point.id,
                    },
                ]
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(study_pages, "complete_with_config", model)
    result = client.post(
        f"{PREFIX}/{page['id']}/blocks/self_test/generate", json={"expected_attempt": 0}
    )
    assert result.json()["blocks"]["self_test"]["status"] == "ready"
    system = calls[0]["system_prompt"]
    assert "Write all learner-facing content in Simplified Chinese" in system
    assert "question prompts" in system and "expected answers" in system


def test_legacy_recall_reveal_does_not_consume_a_retry(stores, monkeypatch):
    client, workspace, courses, *_ = stores
    course = _goal(courses)

    async def model(_page, name):
        return _general_reply(name)

    monkeypatch.setattr(study_pages, "_model", model)
    page = client.post(PREFIX, json=_request(course.id)).json()
    base = f"{PREFIX}/{page['id']}"
    client.post(f"{base}/blocks/recall/generate", json={"expected_attempt": 0})
    reveal = client.post(f"{base}/blocks/recall/answer", json={"item_id": "recall_1", "answer": ""})
    assert reveal.status_code == 200

    path = workspace / "study-pages" / f"{page['id']}.json"
    stored = json.loads(path.read_text())
    recall = stored["blocks"]["recall"]
    legacy_answer = recall["answers"]["recall_1"]
    for key in (
        "result",
        "attempt_count",
        "max_attempts",
        "attempts_remaining",
        "can_retry",
        "feedback_history",
        "grading",
    ):
        legacy_answer.pop(key, None)
    recall["attempts"] = {}
    path.write_text(json.dumps(stored), encoding="utf-8")

    saved = client.get(base).json()["blocks"]["recall"]["content"]["cards"][0]["answer"]
    assert saved["correct"] is None and saved["result"] is None
    assert saved["attempt_count"] == 0 and saved["attempts_remaining"] == 3

    typed = client.post(
        f"{base}/blocks/recall/answer", json={"item_id": "recall_1", "answer": "sorted"}
    ).json()
    assert typed["attempt_count"] == 1 and typed["attempts_remaining"] == 2


@pytest.mark.asyncio
async def test_cancel_invalidates_running_claim_and_discards_late_model_output(stores, monkeypatch):
    _, _, courses, _, *_ = stores
    page = await study_pages.create_page(
        study_pages.CreateStudyPage.model_validate(_request(_goal(courses).id))
    )
    started = asyncio.Event()
    release = asyncio.Event()

    async def model(_page, _name):
        started.set()
        await release.wait()
        return {"text": "late output that must not land"}

    monkeypatch.setattr(study_pages, "_model", model)
    generation = asyncio.create_task(study_pages.generate_block(page.id, "explanation", 0))
    await asyncio.wait_for(started.wait(), timeout=4)

    cancelled = await study_pages.cancel_block(page.id, "explanation", None)
    assert cancelled.blocks["explanation"].status == "failed"
    assert cancelled.blocks["explanation"].error == "study_block_cancelled"

    release.set()
    finished = await generation
    assert finished.blocks["explanation"].status == "failed"
    assert finished.blocks["explanation"].error == "study_block_cancelled"
    assert not (finished.blocks["explanation"].content or {}).get("text")
