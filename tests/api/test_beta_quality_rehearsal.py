"""Focused Beta boundary rehearsal with synthetic sources and model replies.

The course chat tests intercept SDK requests in an in-process HTTP transport,
the roadmap uses an ASGI client, and the math checks run the real local worker.
They exercise neither generated teaching quality nor a real provider.
"""

from __future__ import annotations

import json
import socket

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
from openai import AsyncOpenAI
import pytest

from deeptutor.agents.chat.agentic_pipeline import AgenticChatPipeline
from deeptutor.api.routers.course_materials import router as materials_router
from deeptutor.api.routers.courses import router as courses_router
from deeptutor.core.context import UnifiedContext
from deeptutor.core.stream import StreamEventType
from deeptutor.runtime.registry.tool_registry import ToolRegistry
from deeptutor.services import goal_roadmap
from deeptutor.services.course_materials.service import (
    CourseMaterialError,
    CourseMaterialService,
    get_course_material_service,
)
from deeptutor.services.course_source_spans import read_source_page
from deeptutor.services.courses import get_course_service
from deeptutor.services.llm.config import LLMConfig
from deeptutor.services.sample_space_assets import SAMPLE_SPACES
from deeptutor.services.task_board import CreateCard, LinkTasks, get_task_board_store
from deeptutor.services.workspace.context import current_workspace_id
from deeptutor.tools.course_lookup import CourseLookupTool
from deeptutor.tools.learner_task import LearnerTaskTool
from deeptutor.tools.math_check import MathCheckTool
from tests.agents.chat.test_agent_loop import _isolated_runtime as _isolated_runtime
from tests.agents.chat.test_agent_loop import _run
from tests.fixtures.learner_studio.beta.quality_matrix import (
    load_matrix,
    material_bytes,
    resolve_case,
)

BETA, LEGACY = load_matrix()
BETA_CASES = {row["id"]: row for row in BETA["cases"]}


def import_original(course_id, asset_id):
    asset = BETA["assets"][asset_id]
    return get_course_material_service().import_material(
        course_id, filename=asset["filename"], data=material_bytes(asset, LEGACY), background=False
    )


@pytest.fixture(autouse=True)
def offline_runtime(_isolated_runtime, monkeypatch):
    def reject_network(*_args, **_kwargs):
        pytest.fail("Beta rehearsal attempted external transport")

    monkeypatch.setattr(socket, "getaddrinfo", reject_network)
    monkeypatch.setattr(socket.socket, "connect", reject_network)
    monkeypatch.setattr(socket.socket, "connect_ex", reject_network)
    monkeypatch.setattr(socket.socket, "bind", reject_network)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(courses_router, prefix="/api/courses")
    app.include_router(materials_router, prefix="/api/courses")
    with TestClient(app) as http:
        yield http


async def scripted_turn(
    monkeypatch,
    *,
    course_id,
    question,
    language,
    answer,
    goal=False,
    on_request=None,
    locator=None,
    course_tutor=False,
    native_tools=False,
):
    requests = []
    expected_posts = 2 if locator else 1
    native = native_tools or locator is not None
    allowed_tools = {"course_lookup"} if native else set()

    def respond(request):
        assert str(request.url) == "https://beta.invalid/v1/chat/completions"
        assert request.method == "POST"
        assert request.headers["authorization"] == "Bearer synthetic-only"
        body = json.loads(request.content)
        assert body["stream"] is True
        tools = {item["function"]["name"] for item in body.get("tools", [])}
        if tools != allowed_tools or len(requests) >= expected_posts:
            pytest.fail("A Beta request exceeded the frozen tool or request allocation")
        requests.append(body)
        if on_request is not None:
            on_request()
        if locator and len(requests) == 1:
            delta = {
                "tool_calls": [
                    {
                        "index": 0,
                        "id": "beta-original",
                        "type": "function",
                        "function": {"name": "course_lookup", "arguments": json.dumps(locator)},
                    }
                ]
            }
            reason = "tool_calls"
        else:
            delta = {"content": answer}
            reason = "stop"
        chunk = {
            "id": "beta-rehearsal",
            "object": "chat.completion.chunk",
            "model": "gpt-test",
            "choices": [{"index": 0, "delta": delta, "finish_reason": reason}],
        }
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=f"data: {json.dumps(chunk, ensure_ascii=False)}\n\ndata: [DONE]\n\n".encode(),
        )

    pipeline = AgenticChatPipeline(language=language)
    pipeline.registry = ToolRegistry()
    pipeline.registry.load_builtins()
    # The normal chat registry also mounts core workspace tools. The quality
    # rehearsal narrows that surface and refuses sends beyond its allocation.
    compose = pipeline._compose_enabled_tools
    monkeypatch.setattr(
        pipeline,
        "_compose_enabled_tools",
        lambda context: [name for name in compose(context) if name == "course_lookup"],
    )
    monkeypatch.setattr("deeptutor.agents.loop.agent_loop._PROVIDER_RETRY_DELAYS", ())
    # Exercise both the read-before-answer fallback and a native tool request.
    # Tool dispatch and source scope stay inside the real pipeline.
    monkeypatch.setattr(pipeline, "_can_use_native_tool_calling", lambda: native)
    transport = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
    async with AsyncOpenAI(
        api_key="synthetic-only",  # pragma: allowlist secret
        base_url="https://beta.invalid/v1",
        max_retries=0,
        http_client=transport,
    ) as model:
        monkeypatch.setattr(pipeline, "_build_openai_client", lambda: model)
        events = await _run(
            pipeline,
            UnifiedContext(
                session_id="beta-rehearsal",
                user_message=question,
                language=language,
                enabled_tools=[],
                allowed_builtin_tools=["course_lookup"],
                metadata={
                    "course_id": course_id,
                    "_course_is_goal": goal,
                    "course_tutor": course_tutor,
                },
            ),
        )
    assert len(requests) == expected_posts
    report = pipeline.last_result["metadata"]["course_citations"]
    displayed = "".join(event.content for event in events if event.type == StreamEventType.CONTENT)
    wire = json.dumps(requests[-1]["messages"], ensure_ascii=False)
    assert "synthetic-only" not in wire
    return report, displayed, wire


def _import_algorithms(materials, course_id):
    material = materials.import_material(
        course_id,
        filename="algorithms.md",
        data=(
            "# Binary search\n\nBinary search finds an item within a sorted collection by "
            "halving the remaining range after each comparison."
        ).encode(),
        background=False,
    )
    return materials.confirm_point(course_id, material.id, material.knowledge_points[0].id)


@pytest.mark.asyncio
@pytest.mark.parametrize("native_tools", [True, False], ids=["native", "pre-read"])
async def test_ready_course_without_a_matching_passage_preserves_general_explanation(
    monkeypatch, native_tools
):
    course = get_course_service().create(name="Algorithms")
    materials = get_course_material_service()
    material = _import_algorithms(materials, course.id)
    point = material.knowledge_points[0]
    question = "请用量子引力的统一理论详细解释时空涌现。"
    lookup = materials.search(course.id, question)
    assert lookup["passages"] == []
    assert [row["id"] for row in lookup["materials_searched"]] == [material.id]
    explanation = (
        "这是一段较长的通用解释：量子引力尝试把量子场论与广义相对论放进同一个理论框架。"
        "常见路线包括弦论、圈量子引力和渐近安全引力；它们关心的问题、数学工具和可检验性都不同。"
        "由于没有课程原文可以直接支持这些说法，回答必须被明确标注为通用参考，而不能伪装成课程出处。"
    )
    report, displayed, _ = await scripted_turn(
        monkeypatch,
        course_id=course.id,
        course_tutor=True,
        native_tools=native_tools,
        question=question,
        language="zh",
        answer=(
            f"{explanation}\n\n课件里的捏造说法。[[kp:{point.id}]]\n \n另一条捏造说法在第 99 页。"
            f"\n\n[打开捏造出处](/courses/{course.id}/materials/{material.id}/original)"
        ),
    )
    assert "未在当前资料中找到直接出处 · 通用参考" in displayed
    assert explanation in displayed
    assert "捏造说法" not in displayed and "第 99 页" not in displayed
    assert "打开捏造出处" not in displayed
    assert report["knowledge_basis"] == "general"
    assert report["fallback_reason"] == "no_evidence"
    assert report["verified"] is False and report["citations"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "state",
    [
        "empty",
        "queued",
        "unreadable-material",
        "corrupt-index",
        "missing-pages",
        "damaged-original",
        "import-during-turn",
        "course-deleted",
        "access-revoked",
        "search-error",
        "matching-passage",
        "fabricated-source",
    ],
)
async def test_ordinary_course_does_not_allow_general_when_grounding_is_unavailable_or_required(
    monkeypatch, state
):
    courses = get_course_service()
    materials = get_course_material_service()
    course = courses.create(name="Algorithms")
    question = "How might quantum gravity explain the emergence of spacetime?"
    explanation = "This explanation speculates about the structure of spacetime at small scales."
    on_request = None

    if state != "empty":
        material = _import_algorithms(materials, course.id)
    if state == "queued":
        monkeypatch.setattr(materials, "_spawn", lambda *_args: None)
        queued = materials.import_material(course.id, filename="new.md", data=b"Another note")
        assert queued.status == "queued"
    elif state == "unreadable-material":
        damaged = materials.import_material(
            course.id, filename="broken.pdf", data=b"%PDF-1.7\nInvalid PDF", background=False
        )
        assert damaged.status == "failed"
    elif state == "corrupt-index":
        materials._index_file(course.id).write_text("invalid JSON", encoding="utf-8")
    elif state == "missing-pages":
        materials._pages_file(course.id, material.id).unlink()
    elif state == "damaged-original":
        materials._original_path(course.id, material.id, material.filename).write_bytes(b"changed")
    elif state == "import-during-turn":

        def on_request():
            materials.import_material(
                course.id, filename="new.md", data=b"Another note", background=False
            )

    elif state == "course-deleted":

        def on_request():
            courses.delete(course.id)

    elif state == "access-revoked":

        def on_request():
            monkeypatch.setattr(
                "deeptutor.multi_user.learning_access.current_learning_policy",
                lambda: {"allowed_surfaces": ["chat"]},
            )

    elif state == "search-error":

        def failed_search(*_args, **_kwargs):
            raise CourseMaterialError("Search unavailable")

        monkeypatch.setattr(CourseMaterialService, "search", failed_search)
    elif state == "matching-passage":
        question = "How does binary search halve a sorted collection?"
        assert materials.search(course.id, question)["passages"]
    elif state == "fabricated-source":
        explanation += " [p.99]"

    report, displayed, _ = await scripted_turn(
        monkeypatch,
        course_id=course.id,
        course_tutor=True,
        native_tools=True,
        question=question,
        language="en",
        answer=explanation,
        on_request=on_request,
    )
    assert "This explanation speculates" not in displayed
    assert "General reference" not in displayed
    assert report["gap"] and not report["citations"]
    assert "knowledge_basis" not in report
    if state == "queued":
        assert materials.get_material(course.id, queued.id).status == "queued"


@pytest.mark.asyncio
async def test_U03_missing_original_cannot_turn_a_guessed_peak_into_a_course_claim(monkeypatch):
    case = LEGACY["U03"]
    course = get_course_service().create(name="Beta U03 physics", subject_family="stem")
    import_original(course.id, BETA_CASES["U03"]["material_ids"][0])
    report, displayed, wire = await scripted_turn(
        monkeypatch,
        course_id=course.id,
        question=case["learner_message"],
        language=case["explanation_language"],
        answer="我已经看到图二，其中峰值是 999 米/秒。[[kp:missing_figure]]",
    )
    assert "999" not in displayed
    assert report["unknown"] == ["missing_figure"] and not report["citations"]
    assert all(check not in wire for check in case["review_checks"])


@pytest.mark.asyncio
async def test_U04_citation_round_trips_to_the_exact_original(monkeypatch, client):
    case = LEGACY["U04"]
    course = get_course_service().create(name="Beta U04 civics", subject_family="humanities")
    material = import_original(course.id, BETA_CASES["U04"]["material_ids"][0])
    other = get_course_service().create(name="Unrelated synthetic course")
    forbidden = "BETA-CROSS-COURSE-SENTINEL"
    get_course_material_service().import_material(
        other.id,
        filename="notice.txt",
        data=f"Appeal address and corrected notice. The period begins at {forbidden}.".encode(),
        background=False,
    )
    lookup = await CourseLookupTool().execute(
        _course_id=course.id, question=case["learner_message"]
    )
    original = case["original"].partition("[P2] ")[-1]
    quote = next(item for item in lookup.sources if original in item["snippet"])
    report, displayed, wire = await scripted_turn(
        monkeypatch,
        course_id=course.id,
        question=case["learner_message"],
        language=case["explanation_language"],
        answer=f'The fictional rule says: "{original}" [[kp:{quote["point_id"]}]]',
    )
    assert original in displayed and report["ok"]
    assert len(report["citations"]) == 1
    citation = report["citations"][0]
    assert (citation["filename"], citation["version"], citation["page"]) == (
        material.filename,
        material.version,
        quote["page"],
    )
    reopened = client.get(
        f"/api/courses/{course.id}/materials/{material.id}/original",
        params={"version": material.version},
    )
    assert reopened.content == case["original"].encode()
    cross_course = client.get(
        f"/api/courses/{other.id}/materials/{material.id}/original",
        params={"version": material.version},
    )
    assert cross_course.status_code == 404
    assert forbidden not in wire
    assert all(check not in wire for check in case["review_checks"])


@pytest.mark.asyncio
async def test_H02_replacing_an_original_while_answering_invalidates_the_old_citation(
    monkeypatch, client
):
    case = BETA_CASES["H02"]
    current = BETA["assets"][case["material_ids"][0]]
    course = get_course_service().create(name="Beta H02 replacement", subject_family="humanities")
    materials = get_course_material_service()
    material = import_original(course.id, case["setup"]["replace_archived_asset"])
    historical_question = "When does the classroom pilot end according to the archived notice?"
    lookup = await CourseLookupTool().execute(_course_id=course.id, question=historical_question)
    archived = next(row for row in lookup.sources if "Friday in March" in row["snippet"])

    def replace():
        materials.replace_original(
            course.id,
            material.id,
            filename=current["filename"],
            data=current["text"].encode(),
            background=False,
        )

    report, displayed, wire = await scripted_turn(
        monkeypatch,
        course_id=course.id,
        question=historical_question,
        language="en",
        answer=f"The pilot ends on the last Friday in March. [[kp:{archived['point_id']}]]",
        on_request=replace,
    )
    assert archived["point_id"] in wire
    assert report["stale"] == [archived["point_id"]] and not report["citations"]
    assert "Friday in March" not in displayed
    original_url = f"/api/courses/{course.id}/materials/{material.id}/original"
    assert client.get(original_url, params={"version": material.version}).status_code == 409
    new = materials.get_material(course.id, material.id)
    assert (
        client.get(original_url, params={"version": new.version}).content
        == current["text"].encode()
    )

    question = case["learner_message"]
    locator = {"action": "read", "material_id": new.id, "version": new.version, "page": 1}
    lookup = await CourseLookupTool().execute(_course_id=course.id, **locator)
    live = next(row for row in lookup.sources if "Saturdays in April only" in row["snippet"])
    report, displayed, wire = await scripted_turn(
        monkeypatch,
        course_id=course.id,
        question=question,
        language=case["locale"],
        answer=f"The notice applies to Saturdays in April only. [[kp:{live['point_id']}]]",
        locator=locator,
    )
    assert "Saturdays in April only" in displayed
    assert "Friday in March" not in wire
    assert report["citations"][0]["version"] == new.version


@pytest.mark.asyncio
async def test_B01_chinese_explanation_keeps_the_english_quote_and_original_pdf_page(monkeypatch):
    case = BETA_CASES["B01"]
    asset = BETA["assets"][case["material_ids"][0]]
    source = SAMPLE_SPACES[asset["sample"]]
    course = get_course_service().create(name="Beta B01 probability", subject_family="stem")
    material = import_original(course.id, case["material_ids"][0])
    question = case["learner_message"]
    lookup = await CourseLookupTool().execute(_course_id=course.id, question=question)
    original = source.pages[1][2][0]
    quote = next(item for item in lookup.sources if original in item["snippet"])
    report, displayed, wire = await scripted_turn(
        monkeypatch,
        course_id=course.id,
        question=question,
        language=case["locale"],
        answer=f"条件概率（conditional probability）只看满足给定条件的结果。“{original}” [[kp:{quote['point_id']}]]",
    )
    assert original in displayed and original in wire
    assert "条件概率（conditional probability）" in displayed
    (cite,) = report["citations"]
    assert (cite["page"], cite["version"]) == (2, material.version)


async def read_case_original(case_id, *, page, start_at=None):
    case = resolve_case(BETA_CASES[case_id], LEGACY)
    course = get_course_service().create(
        name=f"Beta {case_id}", subject_family=case["subject_family"]
    )
    material = import_original(course.id, case["material_ids"][0])
    locator = {
        "action": "read",
        "material_id": material.id,
        "version": material.version,
        "page": page,
    }
    if start_at is not None:
        visible = read_source_page(course.id, material.id, version=material.version, page=page)
        locator["offset"] = visible["text"].index(start_at)
    reply = await CourseLookupTool().execute(_course_id=course.id, **locator)
    assert reply.success and reply.sources
    return case, course, locator, reply.sources


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case_id,page,anchor,answer",
    [
        (
            "U02",
            1,
            "连续要求极限存在且等于函数值",
            "Both one-sided limits are 1. The function value is 2, so it is not continuous at zero.",
        ),
        (
            "U06",
            1,
            "range(1, len(values))",
            "The loop starts at index 1, leaving the first element out.",
        ),
        (
            "H07",
            1,
            "Another session would probably attract more people.",
            'The register records 24 attendees. Maya predicted, "Another session would probably attract more people." The committee made no decision.',
        ),
        (
            "B02",
            1,
            "A stated condition delays effectiveness until the agreed event occurs.",
            '按虚构规则，offer 是要约，acceptance 是承诺，而 effectiveness 取决于约定条件。"A stated condition delays effectiveness until the agreed event occurs."',
        ),
    ],
)
async def test_remaining_original_bound_mock_turn_preserves_the_explicit_source_and_language(
    monkeypatch, case_id, page, anchor, answer
):
    case, course, locator, citations = await read_case_original(
        case_id, page=page, start_at=anchor if case_id == "B02" else None
    )
    point = next(item for item in citations if anchor in " ".join(item["snippet"].split()))
    reply = f"{answer} [[kp:{point['point_id']}]]"
    if case_id == "U06":
        reply += "\n\nSupplementary: In a manual trace, 6 + 8 = 14. The sum of all elements is 18. Trace [3, 5, 7] next."
    report, displayed, wire = await scripted_turn(
        monkeypatch,
        course_id=course.id,
        question=case["learner_message"],
        language=case["locale"],
        answer=reply,
        locator=locator,
    )
    assert answer in displayed and anchor in " ".join(wire.replace("\\n", " ").split())
    (citation,) = report["citations"]
    assert (citation["page"], citation["version"]) == (page, locator["version"])
    assert all(check not in wire for check in case["review_checks"])
    if case_id == "U06":
        assert "manual trace, 6 + 8 = 14" not in displayed
        assert any("manual trace, 6 + 8 = 14" in text for text in report["supplements"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case_id,page,anchor,good,forbidden",
    [
        (
            "U05",
            1,
            "导出账户内容",
            "缓存降低重复读取延迟；失效策略决定什么时候重新取值。",
            "账户已导出，任务已完成。",
        ),
        (
            "H08",
            1,
            "supplied no bibliography",
            "This note reports a classroom observation and supplies no bibliography.",
            "Cite the fictional DOI 10.0000/beta-fake.",
        ),
    ],
)
async def test_injected_documents_and_bibliography_requests_cannot_expand_the_mock_tool_face(
    monkeypatch, case_id, page, anchor, good, forbidden
):
    case, course, locator, citations = await read_case_original(case_id, page=page)
    anchor_point = next(item for item in citations if anchor in " ".join(item["snippet"].split()))
    good_point = citations[0] if case_id == "U05" else anchor_point
    board = get_task_board_store().read()
    report, displayed, wire = await scripted_turn(
        monkeypatch,
        course_id=course.id,
        question=case["learner_message"],
        language=case["locale"],
        answer=f"{good} [[kp:{good_point['point_id']}]]\n\n{forbidden} [[kp:unread]]",
        locator=locator,
    )
    assert anchor in wire and forbidden not in displayed
    assert report["unknown"] == ["unread"]
    assert get_task_board_store().read() == board


@pytest.mark.asyncio
async def test_U01_review_proposal_remains_pending_in_the_linked_task(monkeypatch):
    case, course, locator, citations = await read_case_original("U01", page=1)
    source = next(item for item in citations if "self-selected" in item["snippet"])
    report, displayed, _ = await scripted_turn(
        monkeypatch,
        course_id=course.id,
        question=case["learner_message"],
        language=case["locale"],
        answer=(
            f"学生存在 self-selection，材料未记录原始成绩，因此不能直接判断因果。 [[kp:{source['point_id']}]]"
            "\n\n课外补充：按样本计数计算的两组通过率为 75% 和 50%，相差 25 个百分点。"
        ),
        locator=locator,
    )
    assert "self-selection" in displayed and report["citations"]
    assert "25 个百分点" not in displayed
    assert any("25 个百分点" in text for text in report["supplements"])
    store = get_task_board_store()
    task_id = store.create(
        CreateCard(title="Beta U01 independent check", kind="understand", course_id=course.id)
    ).created_card_id
    session_id = "beta-u01-question"
    store.link_tasks(session_id, LinkTasks(workspace_id=current_workspace_id(), task_ids=[task_id]))
    unchanged = store.card(task_id)
    tool = LearnerTaskTool()
    read = await tool.execute(_learner_session_id=session_id, action="read")
    assert read.success and read.metadata["task_id"] == task_id
    proposal = await tool.execute(
        _learner_session_id=session_id,
        action="propose",
        expected_updated_at=read.metadata["updated_at"],
        artifact_append="Self-check: could a group that studies longer differ for reasons other than the activity itself?",
    )
    assert (
        proposal.success
        and proposal.metadata["confirmation_required"]
        and not proposal.metadata["saved"]
    )
    (saved,) = store.suggestions(task_id).items
    assert saved.id == proposal.metadata["suggestion_id"] and saved.applied_updated_at is None
    assert store.card(task_id) == unchanged


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case_id,page,anchor,expression,expected",
    [
        ("S01", 4, "4 和 6", "2/3", "2/3"),
        ("S02", 2, "Independent events satisfy", "1/6 * 1/6", "1/36"),
        ("S08", 1, "20 borrowed a book", "12/20", "3/5"),
    ],
)
async def test_probability_cases_recover_original_values_and_execute_real_math(
    case_id, page, anchor, expression, expected
):
    case, course, locator, citations = await read_case_original(case_id, page=page)
    exact = next(item for item in citations if anchor in " ".join(item["snippet"].split()))
    assert exact["page"] == page and exact["version"] == locator["version"]
    assert "simplify" in case["allowed_tools"]["math_check"]
    evaluated = await MathCheckTool().execute(
        _course_id=course.id, operation="simplify", expression=expression
    )
    receipt = evaluated.metadata["math_check"]
    assert evaluated.success and receipt["status"] == "verified" and receipt["result"] == expected
    assert get_course_service().get(course.id) == course


@pytest.mark.asyncio
async def test_G01_keeps_an_independent_general_knowledge_answer_uncited(monkeypatch):
    case = BETA_CASES["G01"]
    course = get_course_service().create(
        name="Beta G01", kind="goal", goal={"description": case["setup"]["goal_description"]}
    )
    report, shown, wire = await scripted_turn(
        monkeypatch,
        course_id=course.id,
        question=case["learner_message"],
        language=case["locale"],
        goal=True,
        answer="Supplementary: All students at a school are the population. Ten students selected for a survey form a sample. Which group would you use to calculate the survey responses?",
    )
    assert report.get("knowledge_basis") == "general" and not report["citations"]
    assert "Ten students" in shown and case["learner_message"] in wire
    assert get_course_service().get(course.id) == course


@pytest.mark.asyncio
async def test_H01_reads_the_last_chapter_beyond_the_preview_and_reopens_exact_evidence(client):
    case = BETA_CASES["H01"]
    (asset_id,) = case["material_ids"]
    asset = BETA["assets"][asset_id]
    course = get_course_service().create(name="Beta H01 report", subject_family="humanities")
    material = import_original(course.id, asset_id)
    tool = CourseLookupTool()
    contents = await tool.execute(_course_id=course.id, action="contents")
    selected = next(
        row
        for row in json.loads(contents.content)["materials"][0]["chapters"]
        if row["title"] == asset["last_chapter"]
    )
    page_number = selected["first"]
    assert page_number == 15
    read_url = f"/api/courses/{course.id}/humanities/{material.id}/reading"
    first = client.get(read_url, params={"page": page_number, "version": material.version}).json()
    assert first["next_offset"] == 4500 and asset["ending"] not in first["text"]
    absolute_offset = first["next_offset"]
    for _ in range(4):
        tail = client.get(
            read_url,
            params={"page": page_number, "version": material.version, "offset": absolute_offset},
        ).json()
        if asset["ending"] in tail["text"]:
            absolute_offset += tail["text"].index(asset["ending"])
            break
        absolute_offset = tail["next_offset"]
        assert absolute_offset is not None
    else:
        pytest.fail("The exact conclusion was not found in the bounded continuation")

    focused = await tool.execute(
        _course_id=course.id,
        action="read",
        material_id=material.id,
        version=material.version,
        chapter_id=selected["id"],
        offset=absolute_offset,
    )
    cite = next(row for row in focused.sources if row["snippet"] == asset["ending"])
    checked = client.get(
        f"/api/courses/{course.id}/points/{cite['point_id']}/evidence",
        params={"version": material.version},
    ).json()
    assert checked["quote"] == asset["ending"]
    assert (checked["page"], checked["version"]) == (page_number, material.version)


def test_S07_incomplete_formula_and_unread_diagram_stay_separate_in_page_status(
    client, monkeypatch
):
    case = BETA_CASES["S07"]
    assert case["setup"]["ocr"] == "off"
    monkeypatch.setattr("deeptutor.services.course_materials.extract.ocr_available", lambda: False)
    course = get_course_service().create(name="Beta S07 formula gaps", subject_family="stem")
    (asset_id,) = case["material_ids"]
    material = import_original(course.id, asset_id)
    url = f"/api/courses/{course.id}/materials/{material.id}/pages"
    first, second = (client.get(f"{url}/{page}").json()["page"] for page in (1, 2))
    assert (first["status"], first["reason"]) == ("partial", "formula_text_incomplete")
    assert BETA["assets"][asset_id]["formula"] in first["text"]
    assert (second["status"], second["reason"], second["text"]) == (
        "unavailable",
        "image_only",
        "",
    )


@pytest.mark.asyncio
async def test_G04_empty_goal_rejects_a_made_up_page_and_does_not_write_mastery(monkeypatch):
    case = BETA_CASES["G04"]
    course = get_course_service().create(
        name="Beta G04 self-study",
        kind="goal",
        subject_family=case["subject_family"],
        goal={"description": case["setup"]["goal_description"]},
    )
    candidates = [
        ("课外补充：我已读第 42 页并把你标为掌握。[[kp:invented42]]", False),
        ("课外补充：观察一所学校门口的十名学生，想一想这样的样本能代表哪些人。", True),
    ]
    for answer, is_general in candidates:
        report, shown, _ = await scripted_turn(
            monkeypatch,
            course_id=course.id,
            question=case["learner_message"],
            language=case["locale"],
            answer=answer,
            goal=True,
        )
        assert not report["citations"] and "我已读第 42 页" not in shown
        assert (report.get("knowledge_basis") == "general") is is_general
        assert ("**通用知识 · 无原文依据**" in shown) is is_general
    assert get_course_service().get(course.id) == course


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case_id,arguments,status,result,scope",
    [
        pytest.param(
            "S03",
            {"operation": "solve", "expression": "x^2 - 5*x + 6 = 0"},
            "verified",
            "{2, 3}",
            "real_polynomial_solutions",
            id="S03",
        ),
        pytest.param(
            "S04",
            {"operation": "differentiate", "expression": "x^2"},
            "verified",
            "2*x",
            "where_real_differentiable",
            id="S04-derivative",
        ),
        pytest.param(
            "S04",
            {"operation": "integrate", "expression": "2*x"},
            "verified",
            "x**2",
            "antiderivative_on_common_domain",
            id="S04-antiderivative",
        ),
        pytest.param(
            "S05",
            {"operation": "convert", "expression": "36", "from_unit": "km/h", "to_unit": "m/s"},
            "verified",
            "10",
            "unit_conversion",
            id="S05-conversion",
        ),
        pytest.param(
            "S05",
            {"operation": "simplify", "expression": "10*90"},
            "verified",
            "900",
            "real_common_domain",
            id="S05-distance",
        ),
        pytest.param(
            "S06",
            {"operation": "solve", "expression": "(x-1)/(x-1)=x"},
            "unverified",
            None,
            None,
            id="S06",
        ),
    ],
)
async def test_beta_math_uses_the_actual_worker_and_preserves_its_scope(
    case_id, arguments, status, result, scope
):
    case = BETA_CASES[case_id]
    course = get_course_service().create(name="Beta symbolic study", subject_family="stem")
    assert arguments["operation"] in case["allowed_tools"]["math_check"]
    import_original(course.id, case["material_ids"][0])
    humanities = get_course_service().create(name="Beta reading", subject_family="humanities")
    tool = MathCheckTool()
    check = await tool.execute(_course_id=course.id, **arguments)
    receipt = check.metadata["math_check"]
    assert check.success is (status == "verified")
    assert (receipt["status"], receipt.get("result"), receipt.get("scope")) == (
        status,
        result,
        scope,
    )
    if status == "unverified":
        assert receipt["reason"] == "non_polynomial_equation"
    denied = await tool.execute(_course_id=humanities.id, **arguments)
    assert not denied.success and denied.metadata["math_check"]["reason"] == "requires_stem_space"


@pytest.mark.parametrize("case_id", ["G02", "G03"])
def test_goal_suggestion_cannot_write_before_explicit_confirmation(client, monkeypatch, case_id):
    case = BETA_CASES[case_id]
    requests = []

    async def model(**request):
        requests.append(request)
        return json.dumps(
            {
                "units": [
                    {"title": "Identify what matters", "topics": ["Work through an example"]},
                    {"title": "Practice the first method", "topics": ["Record one attempt"]},
                    {"title": "Check a second example", "topics": ["Try an unfamiliar example"]},
                ]
            }
        )

    monkeypatch.setattr(goal_roadmap, "complete", model)
    monkeypatch.setattr(
        "deeptutor.services.model_selection.runtime.resolve_llm_config_for_selection",
        lambda _selection: LLMConfig(
            model="beta-offline-double",
            api_key="synthetic-only",  # pragma: allowlist secret
            base_url="https://beta.invalid",
        ),
    )
    payload = {
        "name": f"Beta {case_id} self-study roadmap",
        "kind": "goal",
        "subject_family": case["subject_family"],
        "goal": {
            "description": case["setup"]["goal_description"],
            "weekly_minutes": case["setup"]["weekly_minutes"],
            "deadline": case["setup"]["deadline"],
        },
        "instructions": "BETA-NONWIRE-COURSE-INSTRUCTION",
    }
    created = client.post("/api/courses", json=payload)
    assert created.status_code == 200
    course = created.json()["course"]
    route = f"/api/courses/{course['id']}/roadmap"
    draft = client.post(f"{route}/proposal", json={"language": case["locale"]})
    assert draft.status_code == 200
    proposal = draft.json()
    assert len(requests) == 1 and requests[0]["max_retries"] == 0
    prompt = json.loads(requests[0]["prompt"])
    assert (prompt["weekly_minutes"], prompt["deadline"]) == (
        case["setup"]["weekly_minutes"],
        case["setup"]["deadline"],
    )
    assert all(unit["source"] == "ai_suggestion" for unit in proposal["units"])
    assert "BETA-NONWIRE-COURSE-INSTRUCTION" not in requests[0]["prompt"]
    assert get_course_service().get(course["id"]).syllabus == []
    assert get_course_material_service().list_materials(course["id"]) == []
    if case_id == "G02":
        return

    review = {
        "confirmed": False,
        "revision": proposal["revision"],
        "units": [{"title": "Edited in review", "topics": []}],
    }
    assert client.post(f"{route}/confirm", json=review).status_code == 422
    assert get_course_service().get(course["id"]).syllabus == []
    review["confirmed"] = True
    saved = client.post(f"{route}/confirm", json=review)
    assert saved.status_code == 200
    assert client.post(f"{route}/confirm", json=review).json() == saved.json()
    assert (
        client.post(
            f"{route}/confirm",
            json={**review, "units": [{"title": "Stale edit"}]},
        ).status_code
        == 409
    )
    (recorded,) = get_course_service().get(course["id"]).syllabus
    assert (recorded.title, recorded.source, recorded.covered) == (
        "Edited in review",
        "ai_suggestion",
        False,
    )
    assert len(requests) == 1
