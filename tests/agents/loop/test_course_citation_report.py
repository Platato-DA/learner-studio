"""The answer-side citation check for course-bound turns."""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from deeptutor.agents.loop.agent_loop import AgentLoop
from deeptutor.services.session.model_history import replay_group


def _loop(*, enabled_tools: list[str], course_id: str = "course-1") -> AgentLoop:
    loop = object.__new__(AgentLoop)
    loop.enabled_tools = enabled_tools
    loop.context = SimpleNamespace(metadata={"course_id": course_id} if course_id else {})
    return loop


def _source(point_id: str = "kp_1", *, version: str = "v1") -> dict[str, object]:
    return {
        "point_id": point_id,
        "material_id": "cm_1",
        "version": version,
        "page": 1,
        "filename": "materials.pdf",
        "title": "Binary search",
        "snippet": "A sorted array is required.",
    }


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    monkeypatch.setattr(
        "deeptutor.services.course_materials.service.get_course_material_service",
        lambda: SimpleNamespace(
            citation_versions=lambda _course_id: {"cm_1": "v1"},
            verifies_passage=lambda course_id, p: (
                course_id == "course-1" and p.point_id == "kp_1" and p.quote == _source()["snippet"]
            ),
        ),
    )
    return SimpleNamespace()


def test_a_turn_without_the_course_tool_has_nothing_to_check() -> None:
    loop = _loop(enabled_tools=["rag"])
    assert loop._course_citation_report("Claim [[kp:kp_1]]", [_source()]) is None


def test_an_unbound_course_turn_is_left_alone(service: SimpleNamespace) -> None:
    loop = _loop(enabled_tools=["course_lookup"], course_id="")
    assert loop._course_citation_report("Claim [[kp:kp_1]]", [_source()]) is None


def test_no_retrieved_passage_is_reported_as_a_gap(service: SimpleNamespace) -> None:
    loop = _loop(enabled_tools=["course_lookup"])
    report = loop._course_citation_report("Claim [[kp:kp_1]]", [])
    assert report is not None
    assert report["gap"] == "no_evidence"
    assert report["ok"] is False
    assert report["cited"] == []


def test_a_cited_answer_passes(service: SimpleNamespace) -> None:
    loop = _loop(enabled_tools=["course_lookup"])
    report = loop._course_citation_report("二分查找依赖有序前提 [[kp:kp_1]]。", [_source()])
    assert report is not None
    assert report["ok"] is True
    assert report["course_id"] == "course-1"
    assert report["gap"] == ""
    assert report["cited"] == ["kp_1"]
    assert report["citations"][0]["filename"] == "materials.pdf"
    assert report["citations"][0]["page"] == 1
    assert report["unknown"] == []
    assert report["stale"] == []


def test_an_invented_marker_is_reported(service: SimpleNamespace) -> None:
    loop = _loop(enabled_tools=["course_lookup"])
    report = loop._course_citation_report("This one was never read [[kp:kp_ghost]].", [_source()])
    assert report is not None
    assert report["ok"] is False
    assert report["unknown"] == ["kp_ghost"]


def test_a_changed_file_makes_the_citation_stale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "deeptutor.services.course_materials.service.get_course_material_service",
        lambda: SimpleNamespace(citation_versions=lambda _course_id: {"cm_1": "v2"}),
    )
    loop = _loop(enabled_tools=["course_lookup"])
    report = loop._course_citation_report("Claim [[kp:kp_1]]", [_source()])
    assert report is not None
    assert report["stale"] == ["kp_1"]
    assert report["ok"] is False


def test_a_paragraph_long_enough_to_be_a_claim_must_carry_a_marker(
    service: SimpleNamespace,
) -> None:
    loop = _loop(enabled_tools=["course_lookup"])
    report = loop._course_citation_report(
        "二分查找每一次未命中都会把候选区间至少缩小一半，因此对数级的比较次数是有保证的，但这一段主张没有任何标记。",
        [_source()],
    )
    assert report is not None
    assert report["paragraphs_without_citation"] == 1


def test_a_broken_service_never_breaks_the_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def explode() -> None:
        raise RuntimeError("workspace unavailable")

    monkeypatch.setattr(
        "deeptutor.services.course_materials.service.get_course_material_service",
        explode,
    )
    loop = _loop(enabled_tools=["course_lookup"])
    report = loop._course_citation_report("Claim [[kp:kp_1]]", [_source()])
    # A version that cannot be read is not evidence that the read version still
    # stands: the citation is refused rather than waved through.
    assert report is not None
    assert report["ok"] is False
    assert report["stale"] == ["kp_1"]


class _Stream:
    def __init__(self) -> None:
        self.content_events: list[tuple[str, dict]] = []

    async def content(self, text: str, *, source=None, stage=None, metadata=None):
        self.content_events.append((text, dict(metadata or {})))


def _finalizing_loop(service: SimpleNamespace) -> AgentLoop:
    loop = _loop(enabled_tools=["course_lookup"])

    def translate(_key, default="", **kwargs):
        return default.format(**kwargs) if kwargs else default

    loop.pipeline = SimpleNamespace(
        binding=None,
        model=None,
        _t=translate,
    )
    loop.stream = _Stream()
    loop.source = "chat"
    loop.stage = "responding"
    loop.context.user_message = "question"
    loop._empty_goal_prompted = False
    return loop


@pytest.mark.asyncio
async def test_no_evidence_finish_degrades_to_labelled_general_reference(
    service: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loop = _finalizing_loop(service)
    loop._empty_goal_prompted = True
    monkeypatch.setattr(loop, "_current_empty_goal", lambda: object())
    explanation = " ".join(
        ["A general explanation about tracing the midpoint of a sorted range."] * 20
    )

    outcome = await loop._finalize_finish(
        explanation + "\n\nThis came from a made-up course handout [[kp:kp_ghost]]."
    )

    assert "No direct source found in the current materials" in outcome.final_text
    assert explanation in outcome.final_text
    assert "made-up course handout" not in outcome.final_text
    assert "[[kp:" not in outcome.final_text
    assert loop.stream.content_events
    assert loop.stream.content_events[-1][1]["course_grounding"] == "general"
    assert loop.stream.content_events[-1][1]["knowledge_basis"] == "general"

    report = loop._course_citation_report(outcome.final_text, [])
    assert report is not None
    assert report["knowledge_basis"] == "general"
    assert report["fallback_reason"] == "no_evidence"
    assert report["verified"] is False
    assert report["gap"] == ""


@pytest.mark.asyncio
async def test_retrieved_evidence_with_bad_citations_still_withholds_the_answer(
    service: SimpleNamespace,
) -> None:
    loop = _finalizing_loop(service)
    gate = loop._course_gate_for_turn()
    assert gate is not None
    gate.record_sources([_source()])

    outcome = await loop._finalize_finish(
        "This long answer makes a course claim but cites a point the turn never read [[kp:kp_ghost]]."
    )

    assert "This long answer makes a course claim" not in outcome.final_text
    assert "could not tie the answer" in outcome.final_text
    assert loop.stream.content_events[-1][1]["course_grounding"] == "gap"
    report = loop._course_citation_report(outcome.final_text, [])
    assert report is not None
    assert report["gap"] == "no_citation"
    assert report["unknown"] == ["kp_ghost"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change", ["unchanged", "replace", "remove", "original_bytes", "withdraw_reading_grant"]
)
async def test_final_result_rechecks_the_material_after_showing_the_round(
    tmp_path, monkeypatch, change
):
    from deeptutor.agents.loop.agent_loop import LLMCallResult
    from deeptutor.services.course_materials import CourseMaterialService

    service = CourseMaterialService(root=tmp_path, reconcile=False)
    monkeypatch.setattr(
        "deeptutor.services.course_materials.service.get_course_material_service", lambda: service
    )
    course_id = "course-1"
    quote = "The controlled measurement records a constant pressure."
    material = service.import_material(
        course_id, filename="measurement.txt", data=quote.encode(), background=False
    )
    row = service.search(course_id, "controlled measurement")["passages"][0]
    loop = _finalizing_loop(SimpleNamespace())
    gate = loop._course_gate_for_turn()
    gate.record_sources([{**row, "snippet": row["quote"]}])
    draft = f"{row['quote']} [[kp:{row['point_id']}]]"
    await loop._release_deferred_output(
        LLMCallResult(text=draft, visible_text=draft, deferred_chunk_metadata={"call_id": "round"})
    )
    assert loop.stream.content_events[0][0] == row["quote"]

    if change == "replace":
        service.replace_original(
            course_id,
            material.id,
            filename="revised.txt",
            data=b"The revised measurement has a different source.",
            background=False,
        )
    elif change == "remove":
        service.delete_material(course_id, material.id)
    elif change == "original_bytes":
        service._original_path(course_id, material.id, material.filename).write_text(
            "Changed bytes"
        )

    elif change == "withdraw_reading_grant":
        monkeypatch.setattr(
            "deeptutor.multi_user.learning_access.current_learning_policy",
            lambda: {"allowed_surfaces": ["chat"]},
        )

    result = await loop._finalize_finish(draft)
    report = loop._course_citation_report(result.final_text, [])
    assert result.completed is (change == "unchanged")
    if result.completed:
        assert result.final_text == row["quote"]
        assert report["cited"] == [row["point_id"]]
        assert len(loop.stream.content_events) == 1
    else:
        assert row["quote"] not in result.final_text
        assert result.failure_kind == "unverified_answer"
        assert report["cited"] == []
        assert row["point_id"] in report["stale"]
        assert loop.stream.content_events[-1][1]["course_grounding"] == "gap"


@pytest.mark.asyncio
async def test_empty_finish_with_evidence_skips_gate_and_reports_the_honest_failure(
    service: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loop = _finalizing_loop(service)
    gate = loop._course_gate_for_turn()
    assert gate is not None
    gate.record_sources([_source()])
    review_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def forbidden_review(*args: object, **kwargs: object) -> object:
        review_calls.append((args, kwargs))
        raise AssertionError("an interrupted empty answer must not enter the course gate")

    monkeypatch.setattr(gate, "review", forbidden_review)

    outcome = await loop._finalize_finish("")

    assert outcome.final_text == ""
    assert outcome.completed is False
    assert outcome.failure_kind == "empty_visible_answer"
    assert review_calls == []
    assert loop._course_citation_report(outcome.final_text, []) is None
    for empty in ("", "  "):
        allowed = await loop._finalize_finish(empty, allow_empty=True)
        assert allowed.completed is True
        assert allowed.final_text == ""
        assert allowed.failure_kind != "unverified_answer"
        assert review_calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("marker", ["", " [[kp_1]]"])
async def test_current_image_can_explain_values_missing_from_text(service, marker):
    loop = _finalizing_loop(service)
    gate = loop._course_gate_for_turn()
    if marker:
        gate.record_sources([_source()])
    explanation = "The attached plot has a mean of 100 and reaches a peak at 2.5 seconds."
    assert not gate.review(explanation + marker).text
    gate.set_user_image_delivered(True)
    outcome = await loop._finalize_finish(explanation + marker)
    assert outcome.final_text == explanation
    assert loop.stream.content_events[-1][1]["course_grounding"] == "user_image"
    assert not loop._course_decision.cited
    gate.set_user_image_delivered(False)
    assert not gate.review(explanation + marker).text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "marker", ["kp_ghost", "pg_2_0_123456789abc", "span_cm_1_2_0_10_123456789abc"]
)
async def test_current_image_does_not_authorize_fabricated_citations(service, marker):
    loop = _finalizing_loop(service)
    gate = loop._course_gate_for_turn()
    gate.set_user_image_delivered(True)
    gate.record_sources([_source()])
    outcome = await loop._finalize_finish(
        f"The attached graph peaks at 100.\n\nA fabricated course fact [[{marker}]]."
    )
    assert "peaks at 100" in outcome.final_text
    assert "fabricated" not in outcome.final_text and marker not in outcome.final_text
    assert loop._course_decision.unknown == (marker,)


@pytest.mark.asyncio
@pytest.mark.parametrize("claim", ["讲义表1原值为97%", "讲义原文：“必胜”", ""])
async def test_course_history_never_replays_rejected_model_prose(service, claim) -> None:
    loop = _finalizing_loop(service)
    loop.context.runtime = SimpleNamespace(provider_response_state=None)
    loop.pipeline.binding = "local"
    loop.pipeline.model = "fixture"
    loop.pipeline.emit_result = False
    loop.pipeline._model_turn_start = 1
    loop.pipeline._capability_pre_loop_briefings = AsyncMock(return_value="")
    loop.pipeline._retrieve_kb_seed_block = AsyncMock(return_value="")
    loop.pipeline._capability_pre_loop_seed = lambda context: ""
    loop.pipeline._build_loop_messages = lambda **kwargs: [
        {"role": "system", "content": "Course"},
        {"role": "user", "content": "question"},
    ]
    loop.tool_schemas = []
    loop._pre_read_course = False
    loop._last_request = loop._request_tools = loop._request_fingerprint = None
    loop.stream.stage = lambda *args, **kwargs: nullcontext()
    loop._course_gate_for_turn().record_sources([_source()])
    draft = "模型演算：取 2/4 = 1/2。[[kp:kp_1]]"
    if claim:
        draft += f"\n\n{claim}[[kp:kp_1]]"
    provider_state = {"reasoning_content": draft}

    async def finish(*, messages, **kwargs):
        messages.append({"role": "assistant", "content": draft, "reasoning_content": draft})
        return await loop._finalize_finish(draft, provider_response_state=provider_state)

    loop._run_loop = finish
    payload = await loop.run()
    record = loop.context.runtime.model_turn
    replay = replay_group(
        [
            {"role": "user", "content": "question"},
            {
                "role": "assistant",
                "content": payload["response"],
                "metadata": {"model_turn": record},
            },
        ]
    )
    assert replay[0]["content"] == "question"
    assert "1/2" in replay[-1]["content"]
    if claim:
        assert claim not in str(record) and claim not in str(replay) and claim not in str(payload)
        assert replay[-1]["content"] == payload["response"]
        assert loop.context.runtime.provider_response_state is None
        assert payload["metadata"]["course_citations"]["notice"] == "withheld_content"
    else:
        assert replay[-1]["content"] == draft
        assert loop.context.runtime.provider_response_state == provider_state
