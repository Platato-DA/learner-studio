"""Local selected-text binding decisions; native storage and no live model."""

from __future__ import annotations

import copy

import pytest

from deeptutor.learning import lesson_evidence as lesson
from deeptutor.learning import selected_reading as reading
from deeptutor.learning import semantic_assessment as semantic
from deeptutor.learning.models import PendingQuestion
from tests.learning.test_selected_reading import (
    CONFIG,
)
from tests.learning.test_selected_reading import (
    library as library,
)
from tests.learning.test_selected_reading import (
    model_double as model_double,
)
from tests.learning.test_selected_reading import (
    path_store as path_store,
)


def question(qid="q"):
    return PendingQuestion(
        question_id=qid,
        knowledge_point_id="kp",
        module_id="m",
        prompt="How long is the notice period?",
        expected_answer="ten days",
        explanation="The complete correct response identifies the ten-day limit.",
    )


def supported(payload):
    return {
        "supported": True,
        "provenance": "adapted",
        "citations": [{"span_id": payload["sources"][0]["spans"][0]["span_id"]}],
    }


async def prepared(path_store):
    await lesson.prepare_lesson(path_store, "path", "kp", CONFIG)
    return path_store.load("path")


@pytest.mark.asyncio
async def test_native_binding_copies_exact_local_span_and_preserves_contract(
    path_store, model_double, monkeypatch
):
    from deeptutor.learning.service import LearningService

    progress = await prepared(path_store)
    q = question()
    original = copy.deepcopy(semantic.question_contract(q))
    calls = []

    async def decide(config, instruction, payload, **kwargs):
        assert payload["source_binding_protocol"] == semantic.SELECTED_BINDING_PROTOCOL
        assert "text" not in payload["sources"][0]
        assert kwargs.get("sources") is None  # no duplicate full text/image payload
        calls.append(copy.deepcopy(payload))
        return supported(payload)

    monkeypatch.setattr(semantic, "_request", decide)
    await semantic.bind_questions(path_store, progress, [q], CONFIG)
    binding = q.source_evidence["assessment_contract"]
    citation = binding["citations"][0]
    span = calls[0]["sources"][0]["spans"][0]
    assert citation["quote"] == span["text"] == "# Rules\nNotice must be ten days.\n"
    assert citation["index"] == 0
    assert citation["quote_location"] == {
        key: span[key] for key in ("char_start", "char_end", "line_start", "line_end")
    }
    assert binding["fingerprint"] == semantic.fingerprint(original)
    assert semantic.question_contract(q) == original
    semantic.validate_question(path_store, path_store.load("path"), q)
    LearningService(store=path_store).register_question("path", q)
    assert (
        path_store.get_interaction("path", "q").question.source_evidence["assessment_contract"]
        == binding
    )
    assert len(calls) == 1


@pytest.mark.parametrize(
    "kind",
    [
        "unsupported",
        "empty",
        "unknown",
        "duplicate",
        "quote",
        "index",
        "offset",
        "visual",
        "boolean_supported",
    ],
)
@pytest.mark.asyncio
async def test_invalid_model_citations_never_write_bound_contract(
    path_store, model_double, monkeypatch, kind
):
    progress, q = await prepared(path_store), question()
    before = copy.deepcopy(q.source_evidence)

    async def decide(config, instruction, payload, **kwargs):
        result = supported(payload)
        if kind == "unsupported":
            result["supported"] = False
        elif kind == "boolean_supported":
            result["supported"] = 1
        elif kind == "empty":
            result["citations"] = []
        elif kind == "unknown":
            result["citations"][0]["span_id"] = "span-not-authorized"
        elif kind == "duplicate":
            result["citations"] *= 2
        elif kind == "quote":
            result["citations"][0]["quote"] = "ten days"
        elif kind == "index":
            result["citations"][0]["index"] = 0
        elif kind == "offset":
            result["citations"][0]["char_start"] = 0
        elif kind == "visual":
            result["citations"][0]["visual_observation"] = "unseen diagram relationship"
        return result

    monkeypatch.setattr(semantic, "_request", decide)
    with pytest.raises(semantic.AssessmentUnavailable):
        await semantic.bind_questions(path_store, progress, [q], CONFIG)
    assert q.source_evidence == before
    assert not path_store.load("path").quiz_attempts


@pytest.mark.parametrize("change", ["source", "question", "key", "rubric", "revision"])
@pytest.mark.asyncio
async def test_late_binding_rechecks_source_question_key_rubric_and_native_revision(
    path_store, library, model_double, monkeypatch, change
):
    progress, q = await prepared(path_store), question()

    async def late(config, instruction, payload, **kwargs):
        if change == "source":
            (library / "allowed/raw/a.md").write_text("Changed source.", encoding="utf-8")
        elif change == "question":
            q.prompt = "Changed question?"
        elif change == "key":
            q.expected_answer = "changed key"
        elif change == "rubric":
            q.explanation = "changed rubric"
        else:
            current = path_store.load("path")
            current.name = "New native revision"
            path_store.save(current)
        return supported(payload)

    monkeypatch.setattr(semantic, "_request", late)
    with pytest.raises((semantic.AssessmentUnavailable, lesson.LessonUnavailable)):
        await semantic.bind_questions(path_store, progress, [q], CONFIG)
    assert q.source_evidence == {}
    assert path_store.get_interaction("path", "q") is None


@pytest.mark.parametrize(
    "change",
    [
        "quote",
        "index",
        "position",
        "boolean_position",
        "span",
        "protocol",
        "legacy_quote_contract",
        "key",
    ],
)
@pytest.mark.asyncio
async def test_persisted_contract_citations_and_key_are_rechecked(
    path_store, model_double, monkeypatch, change
):
    progress, q = await prepared(path_store), question()

    async def decide(config, instruction, payload, **kwargs):
        return supported(payload)

    monkeypatch.setattr(semantic, "_request", decide)
    await semantic.bind_questions(path_store, progress, [q], CONFIG)
    binding = q.source_evidence["assessment_contract"]
    citation = binding["citations"][0]
    if change == "quote":
        citation["quote"] = "Notice must be ten days."
    elif change == "index":
        citation["index"] = 1
    elif change == "position":
        citation["quote_location"]["char_start"] = 1
    elif change == "boolean_position":
        citation["quote_location"]["char_start"] = False
    elif change == "span":
        citation["span_id"] = "unknown-current-source-span"
    elif change == "protocol":
        binding["source_binding_protocol"] = "old"
    elif change == "legacy_quote_contract":
        binding.pop("source_binding_protocol")
        binding["citations"] = [{"index": 0, "quote": "Notice must be ten days."}]
    else:
        q.expected_answer = "new answer key"
    with pytest.raises(lesson.LessonUnavailable):
        semantic.validate_question(path_store, path_store.load("path"), q)


@pytest.mark.asyncio
async def test_group_binding_is_atomic_when_one_question_unsupported(
    path_store, model_double, monkeypatch
):
    progress = await prepared(path_store)
    questions = [question("q1"), question("q2")]

    async def decide(config, instruction, payload, **kwargs):
        return {
            "contracts": [
                {
                    "question_id": item["question"]["question_id"],
                    **supported(item),
                    "supported": index == 0,
                }
                for index, item in enumerate(payload["questions"])
            ]
        }

    monkeypatch.setattr(semantic, "_request", decide)
    with pytest.raises(semantic.AssessmentUnavailable):
        await semantic.bind_questions(path_store, progress, questions, CONFIG)
    assert all(q.source_evidence == {} for q in questions)


@pytest.mark.asyncio
async def test_valid_group_keeps_separate_exact_question_contracts(
    path_store, model_double, monkeypatch
):
    progress = await prepared(path_store)
    questions = [question("q1"), question("q2")]

    async def decide(config, instruction, payload, **kwargs):
        return {
            "contracts": [
                {"question_id": item["question"]["question_id"], **supported(item)}
                for item in payload["questions"]
            ]
        }

    monkeypatch.setattr(semantic, "_request", decide)
    await semantic.bind_questions(path_store, progress, questions, CONFIG)
    assert (
        questions[0].source_evidence["assessment_contract"]["fingerprint"]
        != questions[1].source_evidence["assessment_contract"]["fingerprint"]
    )
    for q in questions:
        semantic.validate_question(path_store, path_store.load("path"), q)


@pytest.mark.asyncio
async def test_partial_packet_needs_supported_exact_contract_before_assessment(
    path_store, model_double, monkeypatch
):
    await prepared(path_store)
    progress = path_store.load("path")
    progress.lesson_evidence["kp"]["coverage"].update(
        complete=False, missing="Other facets are unsupported"
    )
    path_store.save(progress)
    q = question()
    q.source_evidence = copy.deepcopy(path_store.load("path").lesson_evidence["kp"])
    with pytest.raises(lesson.LessonUnavailable, match="teaching slice"):
        semantic.validate_question(path_store, path_store.load("path"), q)

    async def supported_contract(config, instruction, payload, **kwargs):
        return supported(payload)

    monkeypatch.setattr(semantic, "_request", supported_contract)
    await semantic.bind_questions(path_store, path_store.load("path"), [q], CONFIG)
    semantic.validate_question(path_store, path_store.load("path"), q)
    assert path_store.load("path").quiz_attempts == []


@pytest.mark.asyncio
async def test_other_library_span_cannot_bind_current_question(
    path_store, library, model_double, monkeypatch
):
    progress, q = await prepared(path_store), question()
    other = reading.read_selected_files("other", ["a.md"])["sources"]
    other_payload, _ = reading.span_candidates(other)

    async def wrong_library(config, instruction, payload, **kwargs):
        return {
            "supported": True,
            "provenance": "adapted",
            "citations": [{"span_id": other_payload[0]["spans"][0]["span_id"]}],
        }

    monkeypatch.setattr(semantic, "_request", wrong_library)
    with pytest.raises(semantic.AssessmentUnavailable):
        await semantic.bind_questions(path_store, progress, [q], CONFIG)
    assert q.source_evidence == {}


@pytest.mark.parametrize("mode", ["missing", "legacy", None])
@pytest.mark.parametrize("entry", ["validate", "bind", "attach"])
@pytest.mark.asyncio
async def test_selected_reference_cannot_be_demoted_by_tampering_lesson_mode(
    path_store, model_double, monkeypatch, mode, entry
):
    progress, q = await prepared(path_store), question()
    calls = []

    async def decide(config, instruction, payload, **kwargs):
        calls.append(payload)
        return supported(payload)

    monkeypatch.setattr(semantic, "_request", decide)
    await semantic.bind_questions(path_store, progress, [q], CONFIG)
    evidence = q.source_evidence
    if mode == "missing":
        evidence.pop("evidence_mode")
    else:
        evidence["evidence_mode"] = mode
    # This previously passed the legacy branch while retaining the exact
    # question fingerprint. Typed selected refs must keep their stricter gate.
    contract = evidence["assessment_contract"]
    contract.pop("source_binding_protocol")
    contract["citations"] = [{"index": 0, "quote": "Notice must be ten days."}]
    assert contract["fingerprint"] == semantic.fingerprint(semantic.question_contract(q))
    before_calls = len(calls)
    if entry == "validate":
        with pytest.raises(lesson.LessonUnavailable, match="lesson mode"):
            semantic.validate_question(path_store, path_store.load("path"), q)
    elif entry == "attach":
        before = copy.deepcopy(q.source_evidence)
        with pytest.raises(semantic.AssessmentUnavailable):
            semantic._attach_support(
                q,
                [],
                {
                    "supported": True,
                    "provenance": "adapted",
                    "citations": [{"index": 0, "quote": "Notice must be ten days."}],
                },
            )
        assert q.source_evidence == before
    else:
        current = path_store.load("path")
        current.lesson_evidence["kp"] = copy.deepcopy(evidence)
        path_store.save(current)
        new_question = question("new-q")
        with pytest.raises(lesson.LessonUnavailable, match="lesson mode"):
            await semantic.bind_questions(
                path_store, path_store.load("path"), [new_question], CONFIG
            )
        assert new_question.source_evidence == {}
    assert len(calls) == before_calls


@pytest.mark.asyncio
async def test_mixed_selected_text_and_legacy_visual_group_fails_before_model(
    path_store, model_double, monkeypatch
):
    progress = await prepared(path_store)
    other = question("visual-q")
    other.knowledge_point_id = "visual-kp"
    progress.lesson_evidence["visual-kp"] = {
        "status": "ready",
        "sources": [
            {
                "ref": {
                    "kb_ref": "allowed",
                    "document_key": "old.pdf",
                    "source_digest": "0" * 64,
                    "page_index": 0,
                }
            }
        ],
    }

    async def must_not_call(*args, **kwargs):
        raise AssertionError("A mixed unverifiable source group must not reach the model")

    monkeypatch.setattr(semantic, "_request", must_not_call)
    with pytest.raises(semantic.AssessmentUnavailable, match="separately"):
        await semantic.bind_questions(path_store, progress, [question(), other], CONFIG)
    assert other.source_evidence == {}
