"""Admission through the turn runtime and one-shot tool isolation."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from pydantic import ValidationError
import pytest

from deeptutor.agents.chat.agentic_pipeline import AgenticChatPipeline
from deeptutor.api.contracts.turn_protocol import StartTurnCommand
from deeptutor.app.service import TurnApplicationService
from deeptutor.core.context import UnifiedContext
from deeptutor.core.stream import StreamEvent, StreamEventType
from deeptutor.core.turn_request import TurnRequest
from deeptutor.runtime.registry.tool_registry import ToolRegistry
from deeptutor.services.courses import get_course_service
from deeptutor.services.llm.config import LLMConfig
from deeptutor.services.reasoning_labs.binding import bind_course_lab
from deeptutor.services.session.sqlite_store import SQLiteSessionStore
from deeptutor.services.session.turn_runtime import TurnRuntimeManager
from deeptutor.tools.reasoning_lab import LabTurn, RunReasoningLabTool

LAB = {
    "origin": {"kind": "pack", "id": "ride.home", "rev": 1},
    "change": "home",
    "rule": None,
    "locale": "zh-CN",
}
NAME = "run_reasoning_lab"


def test_legacy_submission_matches_l2_bytes_and_digest():
    request = TurnRequest(
        content="怎样走？",
        client_submission_id="student-1",
        course_id="course_123",
        tools=[],
        config={},
    )
    assert (
        json.dumps(request.to_payload(), ensure_ascii=False).encode()
        == (
            '{"content": "怎样走？", "client_submission_id": "student-1", "tools": [], '
            '"config": {}, "course_id": "course_123"}'
        ).encode()
    )
    assert (
        TurnApplicationService._submission_digest(request.to_payload())
        == (
            "5d451d83b636b7680de19ae83198ce626eafad13791f52563346a95bd2833870"  # pragma: allowlist secret
        )
    )
    command = StartTurnCommand(protocol_version="2.0", content="请检验", course_lab=LAB)
    assert command.to_payload()["course_lab"] == LAB


@pytest.mark.parametrize(
    "extra",
    [
        {"origin": {"kind": "page", "course_id": "other"}},
        {"origin": {**LAB["origin"], "path": "x"}},
        {"origin": {**LAB["origin"], "rev": True}},
        {"origin": {**LAB["origin"], "id": "other"}},
        {"request_id": "q1"},
        {"run_id": "r1"},
        {"role": "admin"},
        {"allowed_builtin_tools": []},
        {"binding_ref": "x"},
        {"op": "reveal"},
        {"comparison": {}},
    ],
)
def test_course_lab_rejects_non_pack_or_transport_and_authority(extra):
    with pytest.raises(ValidationError):
        TurnRequest(content="request", course_lab={**LAB, **extra})


@pytest.fixture
def course(initialized_agent_settings, monkeypatch):
    monkeypatch.setenv("DEEPTUTOR_REASONING_LABS", "1")
    return get_course_service().create(name="Motion", subject_family="stem")


@pytest.mark.parametrize("allowed", [None, []])
def test_direct_course_context_requires_an_explicit_allowlist(course, allowed):
    context = UnifiedContext(
        active_capability="chat",
        metadata={"course_id": course.id, "course_tutor": True},
        allowed_builtin_tools=allowed,
    )
    assert AgenticChatPipeline()._compose_enabled_tools(context) == []


def make_runtime(tmp_path, monkeypatch, *, native=True, engine=None):
    config = LLMConfig(model="scripted", api_key="test", binding="openai" if native else "ollama")
    monkeypatch.setattr(
        "deeptutor.services.model_selection.runtime.resolve_llm_config_for_selection",
        lambda _: config,
    )
    runtime = TurnRuntimeManager(SQLiteSessionStore(tmp_path / "turn.db"), turn_engine=engine)
    monkeypatch.setattr(runtime, "_maybe_generate_session_title", AsyncMock())
    return runtime


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("enabled", "native", "explicit", "allowed", "expected"),
    [
        (True, True, False, None, ["course_lookup", "math_check"]),
        (False, True, True, None, ["course_lookup", "math_check"]),
        (True, False, True, None, ["course_lookup", "math_check"]),
        (True, True, True, None, ["course_lookup", NAME, "math_check"]),
        (True, True, True, [NAME, "course_lookup"], ["course_lookup", NAME]),
        (True, True, True, [NAME], []),
        (True, True, True, ["course_lookup"], ["course_lookup"]),
        (True, True, True, [], []),
    ],
)
async def test_course_turn_intersects_server_and_request_tools(
    course, tmp_path, monkeypatch, enabled, native, explicit, allowed, expected
):
    if not enabled:
        monkeypatch.delenv("DEEPTUTOR_REASONING_LABS")
    captured = []

    async def execute(context):
        captured.append(context)
        yield StreamEvent(type=StreamEventType.CONTENT, content="ok")
        yield StreamEvent(type=StreamEventType.DONE, metadata={"status": "completed"})

    runtime = make_runtime(
        tmp_path, monkeypatch, native=native, engine=SimpleNamespace(execute=execute)
    )
    payload = {
        "content": "请检验",
        "capability": "chat",
        "course_id": course.id,
        "allowed_builtin_tools": allowed,
        "auto_route": True,
        "tools": ["web_search", NAME],
        "knowledge_bases": ["unrelated"],
        "mcp": ["external"],
    }
    if explicit:
        payload["course_lab"] = LAB
    session, turn = await runtime.start_turn(payload)
    events = [event async for event in runtime.subscribe_turn(turn["id"])]
    assert events[-1]["metadata"]["status"] == "completed", events
    (context,) = captured
    assert context.enabled_tools == [] and context.knowledge_bases == []
    assert context.metadata["course_tutor"] is True
    assert ("_course_lab" in context.metadata) == (NAME in expected)
    assert AgenticChatPipeline()._compose_enabled_tools(context) == expected
    prefs = (await runtime.store.get_session(session["id"]))["preferences"]
    assert "course_lab" not in prefs and "_course_lab" not in prefs
    await runtime.close()


@pytest.mark.parametrize(
    "capability,extra",
    [
        ("study_library", {"study_library_id": "lib"}),
        ("study_agenda", {}),
        ("chat", {"selection_tutor_context": {"text": "sample"}}),
        ("chat", {"source": "partner"}),
        ("chat", {"course_tutor": False}),
    ],
)
def test_only_course_chat_can_mount_even_with_an_existing_selection(course, capability, extra):
    context = UnifiedContext(
        active_capability=capability,
        allowed_builtin_tools=["course_lookup", NAME],
        metadata={
            "course_id": course.id,
            "course_tutor": True,
            "_course_lab": {**bind_course_lab(course.id, LAB), "turn_id": "t"},
            **extra,
        },
    )
    context.runtime.turn_id = "t"
    assert NAME not in AgenticChatPipeline()._compose_enabled_tools(context)


def test_tool_schema_accepts_only_relation():
    registry = ToolRegistry()
    registry.load_builtins()
    schema = registry.build_openai_schemas([NAME])[0]["function"]["parameters"]
    assert list(schema["properties"]) == schema["required"] == ["relation"]
    assert schema["properties"]["relation"]["enum"] == [
        "auto",
        "rate",
        "count",
        "necessity",
        "screening",
        "case_mix",
        "selection",
        "compounding",
        "volume",
        "series",
        "collision",
        "rounding",
        "equilibrium",
        "causation",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "change", "relation"),
    [
        ("ride.home", "home", "rate"),
        ("books.blue", "grow_blue", "count"),
        ("logic.badge", "stay_out", "necessity"),
        ("bayes.screening", "lower_prevalence", "screening"),
        ("simpson.clinic", "shift_case_mix", "case_mix"),
        ("berkson.filter", "admit_either", "selection"),
        ("ergodic.gamble", "add_volatility", "compounding"),
        ("highdim.shell", "raise_dimension", "volume"),
        ("series.rearrangement", "rearrange", "series"),
        ("hash.birthday", "add_keys", "collision"),
        ("float.cancel", "increase_big", "rounding"),
        ("braess.shortcut", "open_shortcut", "equilibrium"),
        ("law.overdetermination", "add_cause_b", "causation"),
    ],
)
async def test_selected_lab_prepares_only_the_bound_question(course, name, change, relation):
    selection = {**LAB, "origin": {**LAB["origin"], "id": name}, "change": change}
    command = StartTurnCommand(protocol_version="2.0", content="Check", course_lab=selection)
    assert command.to_payload()["course_lab"] == selection
    for requested in ("auto", relation):
        slot = LabTurn(bind_course_lab(course.id, selection))
        result = await RunReasoningLabTool().execute(_lab_turn=slot, relation=requested)
        assert result.success and result.content == "await_prediction"
        assert slot.artifact["origin"] == selection["origin"]
        assert "comparison" not in slot.artifact
        assert slot.action()["ref"] == {key: selection[key] for key in ("origin", "change", "rule")}
        assert result.public_result == {
            "content": "await_prediction",
            "metadata": {"state": "await_prediction"},
        }


@pytest.mark.asyncio
async def test_mismatch_forgery_and_concurrent_dispatch(course):
    tool = RunReasoningLabTool()
    slot = LabTurn(bind_course_lab(course.id, LAB))
    for args in ({"relation": "count"}, {"relation": "rate", "answer": "x"}, {"relation": "other"}):
        result = await tool.execute(_lab_turn=slot, **args)
        assert not result.success and result.content == "needs_binding"
    forged = await tool.execute(relation="auto", _lab_turn=slot.binding)
    assert not forged.success
    results = await asyncio.gather(
        *(
            tool.execute(_lab_turn=slot, relation=relation)
            for relation in ("auto", "rate", "auto", "rate")
        )
    )
    assert sum(result.success for result in results) == 1
    assert [result.content for result in results].count("already_requested") == 3
    for result in results:
        assert not result.terminate_turn and result.pause_for_user is None
        assert result.content in {"await_prediction", "already_requested"}
        assert result.public_result == {
            "content": result.content,
            "metadata": {"state": result.content},
        }
    assert not (await tool.execute(_lab_turn=slot, relation="auto")).success


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mutation", ["owner", "workspace", "digest", "archive", "disabled", "managed"]
)
async def test_authorization_rechecked_at_execution(course, monkeypatch, mutation):
    binding = bind_course_lab(course.id, LAB)
    if mutation == "archive":
        get_course_service().set_status(course.id, "archived")
    elif mutation == "disabled":
        monkeypatch.delenv("DEEPTUTOR_REASONING_LABS")
    elif mutation == "managed":
        monkeypatch.setattr(
            "deeptutor.services.reasoning_labs.binding.current_learning_policy", lambda: {}
        )
    else:
        binding[mutation] = "changed"
    result = await RunReasoningLabTool().execute(_lab_turn=LabTurn(binding), relation="auto")
    assert not result.success and not result.metadata
