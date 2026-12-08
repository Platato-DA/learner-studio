"""Synthetic originals + real LearningStore SQLite; all model responses are doubles."""

from __future__ import annotations

import copy
from pathlib import Path
from types import SimpleNamespace

import pytest

from deeptutor.learning import lesson_evidence as lesson
from deeptutor.learning import selected_reading as reading
from deeptutor.learning import semantic_assessment as semantic
from deeptutor.learning.models import (
    InteractionStatus,
    KnowledgePoint,
    KnowledgeType,
    LearningModule,
    LearningProgress,
    PendingQuestion,
    TopicMetadata,
    TopicSource,
    TopicSourceKind,
)
from deeptutor.learning.storage import LearningStore


@pytest.fixture
def library(tmp_path, monkeypatch):
    root = tmp_path / "libraries"
    for name in ("allowed", "other"):
        (root / name / "raw").mkdir(parents=True)
    monkeypatch.setenv("DEEPTUTOR_SELECTED_READING", "1")

    def resolve(kb):
        if kb not in {"allowed", "other"}:
            raise PermissionError("denied")
        return SimpleNamespace(base_dir=root, name=kb)

    monkeypatch.setattr("deeptutor.multi_user.knowledge_access.resolve_for_rag", resolve)
    (root / "allowed/raw/a.md").write_text("# Rules\nNotice must be ten days.\n", encoding="utf-8")
    (root / "allowed/raw/unselected.md").write_text("UNSELECTED SECRET", encoding="utf-8")
    (root / "other/raw/a.md").write_text("OTHER LIBRARY SECRET", encoding="utf-8")
    return root


@pytest.fixture
def path_store(tmp_path, library):
    store = LearningStore(root=tmp_path / "learning")
    kp = KnowledgePoint(
        id="kp",
        name="Notice period",
        module_id="m",
        type=KnowledgeType.MEMORY,
        topic_source_ids=["selected-a"],
    )
    progress = LearningProgress(
        book_id="path",
        modules=[
            LearningModule(
                id="m",
                name="Rules",
                order=0,
                knowledge_points=[kp],
                objective="Apply the notice period",
            )
        ],
    )
    store.save(progress)
    store.put_topic(
        TopicMetadata(path_id="path", goal="Understand notice"),
        [
            TopicSource(
                id="selected-a",
                kind=TopicSourceKind.FILE,
                source_id="a.md",
                label="Rules",
                metadata={"kb_name": "allowed", "path": "a.md"},
            )
        ],
    )
    return store


@pytest.fixture
def model_double(monkeypatch):
    calls = []

    async def ask(config, instruction, payload, images=None):
        calls.append((instruction, copy.deepcopy(payload), images))
        return {
            "sufficient": True,
            "selected": [
                {
                    "span_id": payload["sources"][0]["spans"][0]["span_id"],
                    "supports": "The notice period is ten days.",
                }
            ],
        }

    monkeypatch.setattr(lesson, "_ask", ask)
    return calls


CONFIG = SimpleNamespace(model="gpt-4.1", binding="openai")


def test_only_explicit_scope_and_original_offsets(library):
    packet = reading.read_selected_files("allowed", ["a.md"])
    assert packet["complete"] and not packet["ranked_retrieval"]
    entry = packet["sources"][0]
    assert entry["text"] == "# Rules\nNotice must be ten days.\n"
    assert "UNSELECTED" not in str(packet) and "OTHER LIBRARY" not in str(packet)
    assert "page_index" not in entry["ref"]
    assert entry["ref"]["char_end"] == len(entry["text"])
    assert entry["ref"]["line_start"] == 1
    reading.validate_source(entry)


@pytest.mark.parametrize(
    "keys", [[], ["../escape.md"], ["/a.md"], ["a.md", "a.md"], ["a.md\\x"], ["a.docx"], [None]]
)
def test_invalid_selection_rejected(library, keys):
    with pytest.raises(reading.SelectedReadingError):
        reading.read_selected_files("allowed", keys)


def test_office_text_has_ordered_versioned_locations(library):
    from docx import Document
    from pptx import Presentation
    from pptx.util import Inches

    raw = library / "allowed/raw"
    doc = Document()
    doc.add_paragraph("标题")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "Table source"
    doc.add_paragraph("最后一行")
    doc.save(raw / "course.docx")

    deck = Presentation()
    for text in ("第一页", "Second slide"):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.shapes.add_textbox(Inches(1), Inches(1), Inches(5), Inches(1)).text = text
    deck.save(raw / "course.pptx")

    packet = reading.read_selected_files("allowed", ["course.docx", "course.pptx"])
    doc_unit, slide_one, slide_two = packet["sources"]
    assert doc_unit["text"] == "标题\nTable source\n最后一行"
    assert doc_unit["ref"]["line_end"] == 3
    assert [slide["ref"]["page_index"] for slide in (slide_one, slide_two)] == [0, 1]
    assert [slide["text"] for slide in (slide_one, slide_two)] == ["第一页", "Second slide"]
    assert not packet["image_understanding"] and "diagram" in packet["text_limitations"]
    for unit in packet["sources"]:
        assert reading.resolve_reference(unit["ref"]) == unit

    doc.add_paragraph("新版本")
    doc.save(raw / "course.docx")
    with pytest.raises(reading.SelectedReadingError, match="version changed"):
        reading.resolve_reference(doc_unit["ref"])


def test_office_rejects_unreadable_or_oversized_sections(library, monkeypatch):
    from pptx import Presentation
    from pptx.util import Inches

    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    slide.shapes.add_textbox(Inches(1), Inches(1), Inches(5), Inches(1)).text = "Readable slide"
    deck.slides.add_slide(deck.slide_layouts[6])
    deck.save(library / "allowed/raw/incomplete.pptx")

    with pytest.raises(reading.SelectedReadingError, match="no readable text"):
        reading.read_selected_files("allowed", ["incomplete.pptx"])
    monkeypatch.setattr(reading, "MAX_OFFICE_EXPANDED_BYTES", 1)
    with pytest.raises(reading.SelectedReadingError, match="smaller, unlocked"):
        reading.read_selected_files("allowed", ["incomplete.pptx"])


def test_symlink_and_symlink_directory_rejected(library):
    (library / "allowed/raw/link.md").symlink_to(library / "other/raw/a.md")
    (library / "allowed/raw/dir").symlink_to(library / "other/raw", target_is_directory=True)
    for key in ("link.md", "dir/a.md"):
        with pytest.raises(reading.SelectedReadingError):
            reading.read_selected_files("allowed", [key])


def test_source_bytes_text_quote_and_parser_changes_rejected(library):
    entry = reading.read_selected_files("allowed", ["a.md"])["sources"][0]
    for field in ("text_digest", "source_digest", "parser_signature", "char_start"):
        altered = copy.deepcopy(entry)
        altered["ref"][field] = "forged"
        with pytest.raises(reading.SelectedReadingError):
            reading.validate_source(altered)
    altered = copy.deepcopy(entry)
    altered["quote"] = "invented original words"
    with pytest.raises(reading.SelectedReadingError):
        reading.validate_source(altered)
    (library / "allowed/raw/a.md").write_text("Changed original", encoding="utf-8")
    with pytest.raises(reading.SelectedReadingError, match="changed"):
        reading.validate_source(entry)


def test_over_budget_uses_no_prefix(library):
    (library / "allowed/raw/large.txt").write_text("字" * 4001, encoding="utf-8")
    with pytest.raises(reading.SelectedReadingError, match="no partial text"):
        reading.read_selected_files("allowed", ["a.md", "large.txt"])


def test_pdf_physical_page_and_scan_failure(library):
    import pymupdf

    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 50), "Original first page.")
        pdf.new_page().insert_text((50, 50), "Second physical page.")
        pdf.save(library / "allowed/raw/pages.pdf")
    entries = reading.read_selected_files("allowed", ["pages.pdf"])["sources"]
    assert [entry["ref"]["page_index"] for entry in entries] == [0, 1]
    assert reading.public_source(entries[1])["page"] == 2
    for entry in entries:
        reading.validate_source(entry)
    with pymupdf.open() as pdf:
        pdf.new_page()
        pdf.save(library / "allowed/raw/scan.pdf")
    with pytest.raises(reading.SelectedReadingError, match="no readable text layer"):
        reading.read_selected_files("allowed", ["scan.pdf"])


@pytest.mark.asyncio
async def test_real_sqlite_prepare_reopen_cache_and_change_invalidation(
    path_store, library, model_double
):
    evidence = await lesson.prepare_lesson(path_store, "path", "kp", CONFIG)
    assert evidence["evidence_mode"] == "selected_text"
    assert evidence["image_understanding"] is False
    reopened = LearningStore(root=path_store.db_path.parent)
    assert reopened.load("path").lesson_evidence["kp"] == evidence
    assert len(model_double) == 1
    assert "UNSELECTED SECRET" not in str(model_double)
    assert await lesson.prepare_lesson(path_store, "path", "kp", CONFIG) == evidence
    assert len(model_double) == 1
    (library / "allowed/raw/a.md").write_text("Changed notice is five days.", encoding="utf-8")
    with pytest.raises(lesson.LessonUnavailable, match="changed"):
        lesson.validate_evidence(path_store, path_store.load("path"), "kp", evidence)
    assert path_store.load("path").lesson_evidence["kp"] == evidence


@pytest.mark.asyncio
async def test_legacy_vector_branch_explains_its_missing_optional_dependency(
    path_store, monkeypatch
):
    monkeypatch.setenv("DEEPTUTOR_SELECTED_READING", "0")
    monkeypatch.setattr("deeptutor.services.rag.factory.llamaindex_available", lambda: False)
    path_store.put_topic(
        TopicMetadata(path_id="path", goal="Understand notice"),
        [
            TopicSource(
                id="selected-a",
                kind=TopicSourceKind.FILE,
                source_id="rules.pdf",
                label="Rules",
                metadata={"kb_name": "allowed", "path": "rules.pdf"},
            )
        ],
    )

    with pytest.raises(lesson.LessonUnavailable, match="learner-studio.*rag-vector"):
        await lesson.prepare_lesson(path_store, "path", "kp", CONFIG)
    assert path_store.load("path").lesson_evidence == {}


@pytest.mark.asyncio
async def test_late_source_change_does_not_commit_lesson(path_store, library, monkeypatch):
    async def ask(config, instruction, payload, images=None):
        (library / "allowed/raw/a.md").write_text("Changed mid-request.", encoding="utf-8")
        return {
            "sufficient": True,
            "selected": [
                {"span_id": payload["sources"][0]["spans"][0]["span_id"], "supports": "Ten days"}
            ],
        }

    monkeypatch.setattr(lesson, "_ask", ask)
    with pytest.raises(lesson.LessonUnavailable, match="changed"):
        await lesson.prepare_lesson(path_store, "path", "kp", CONFIG)
    progress = path_store.load("path")
    assert progress.lesson_evidence == {} and not progress.source_grounded


@pytest.mark.asyncio
async def test_whole_library_and_visual_objectives_rejected(path_store, monkeypatch, model_double):
    topic = path_store.get_topic("path")
    topic.sources[0].kind = TopicSourceKind.KNOWLEDGE_BASE
    topic.sources[0].source_id = "allowed"
    path_store.put_topic(topic.metadata, topic.sources)
    with pytest.raises(lesson.LessonUnavailable, match="specific files"):
        await lesson.prepare_lesson(path_store, "path", "kp", CONFIG)
    assert not model_double


@pytest.mark.asyncio
async def test_visual_task_and_fabricated_quote_rejected(path_store, monkeypatch, model_double):
    progress = path_store.load("path")
    progress.modules[0].knowledge_points[0].required_visual_tasks = ["relationship"]
    path_store.save(progress)
    with pytest.raises(lesson.LessonUnavailable, match="requires images"):
        await lesson.prepare_lesson(path_store, "path", "kp", CONFIG)
    assert not model_double
    progress.modules[0].knowledge_points[0].required_visual_tasks = []
    path_store.save(progress)

    async def fabricated(config, instruction, payload, images=None):
        return {
            "sufficient": True,
            "selected": [
                {
                    "span_id": payload["sources"][0]["spans"][0]["span_id"],
                    "quote": "Invented.",
                    "supports": "false",
                }
            ],
        }

    monkeypatch.setattr(lesson, "_ask", fabricated)
    with pytest.raises(lesson.LessonUnavailable, match="only span_id"):
        await lesson.prepare_lesson(path_store, "path", "kp", CONFIG)
    assert path_store.load("path").lesson_evidence == {}


@pytest.mark.asyncio
async def test_changed_source_preserves_durable_answer_and_no_mastery(
    path_store, library, model_double
):
    from deeptutor.learning.service import LearningService, MasteryInteractionError

    await lesson.prepare_lesson(path_store, "path", "kp", CONFIG)
    question = PendingQuestion(
        question_id="q",
        knowledge_point_id="kp",
        module_id="m",
        prompt="How long?",
        expected_answer="ten days",
    )
    question.source_evidence = copy.deepcopy(path_store.load("path").lesson_evidence["kp"])
    semantic._attach_support(
        question,
        question.source_evidence["sources"],
        {
            "supported": True,
            "citations": [
                {"span_id": question.source_evidence["sources"][0]["selected_spans"][0]["span_id"]}
            ],
            "provenance": "adapted",
        },
    )
    service = LearningService(store=path_store)
    service.register_question("path", question)
    service.record_question_answer("path", "My saved learner answer", interaction_id="q")
    (library / "allowed/raw/a.md").write_text("Changed source.", encoding="utf-8")
    with pytest.raises(MasteryInteractionError, match="changed"):
        await service.grade_interaction_semantic("path", question_id="q", answer="", config=CONFIG)
    stored = path_store.get_interaction("path", "q")
    assert stored.user_answer == "My saved learner answer"
    assert stored.status == InteractionStatus.ANSWERED
    assert path_store.load("path").quiz_attempts == []
    assert path_store.load("path").mastery_levels == {}


def test_text_support_cannot_claim_visual_observation(library):
    entry = reading.read_selected_files("allowed", ["a.md"])["sources"][0]
    question = PendingQuestion(question_id="q", knowledge_point_id="kp")
    with pytest.raises(semantic.AssessmentUnavailable, match="cannot verify visual"):
        semantic._attach_support(
            question,
            [entry],
            {
                "supported": True,
                "citations": [{"index": 0, "visual_observation": "Invented unseen relationship"}],
            },
        )


def test_topic_materials_whole_selection_budget_is_atomic(path_store, library):
    from deeptutor.learning.topic_materials import build_topic_materials

    sources = path_store.get_topic("path").sources
    materials = build_topic_materials(sources)
    assert "ten days" in materials.source_index()["ft-selected-a"]
    (library / "allowed/raw/large.txt").write_text("字" * 4001, encoding="utf-8")
    sources.append(
        TopicSource(
            id="large",
            kind=TopicSourceKind.FILE,
            source_id="large.txt",
            label="Large",
            metadata={"kb_name": "allowed", "path": "large.txt"},
        )
    )
    materials = build_topic_materials(sources)
    assert materials.source_index() == {} and materials.warnings


@pytest.mark.asyncio
async def test_text_display_records_assistance_and_blocks_pending_disclosure(
    path_store, model_double
):
    from deeptutor.learning.service import LearningService, MasteryInteractionError

    evidence = await lesson.prepare_lesson(path_store, "path", "kp", CONFIG)
    service = LearningService(store=path_store)
    sources = lesson.public_sources(evidence)
    shown = service.present_sources("path", sources, "teaching", session_id="study", turn_id="t1")
    assert shown[0]["quote"] == "# Rules\nNotice must be ten days.\n"
    assert shown[0]["quote_location"]["line_start"] == 1
    assert len(path_store.load("path").source_exposures) == 1
    question = PendingQuestion(
        question_id="q",
        knowledge_point_id="kp",
        module_id="m",
        prompt="How long?",
        expected_answer="ten days",
    )
    _, interaction, _ = service.register_question(
        "path", question, session_id="study", turn_id="t1"
    )
    assert interaction.question.assistance_used is True
    with pytest.raises(MasteryInteractionError, match="pending answer"):
        service.present_sources("path", sources, "teaching", session_id="study", turn_id="t2")


@pytest.mark.asyncio
async def test_presentation_rejects_unselected_original(path_store, model_double):
    from deeptutor.learning.service import LearningService, MasteryInteractionError

    await lesson.prepare_lesson(path_store, "path", "kp", CONFIG)
    entry = reading.read_selected_files("allowed", ["unselected.md"])["sources"][0]
    with pytest.raises(MasteryInteractionError, match="not current selected"):
        LearningService(store=path_store).present_sources(
            "path", [reading.public_source(entry)], "teaching"
        )
    assert path_store.load("path").source_exposures == []


@pytest.mark.asyncio
async def test_source_change_during_model_judgment_cannot_commit_grade(
    path_store, library, model_double, monkeypatch
):
    from deeptutor.learning.service import LearningService, MasteryInteractionError

    await lesson.prepare_lesson(path_store, "path", "kp", CONFIG)
    question = PendingQuestion(
        question_id="q",
        knowledge_point_id="kp",
        module_id="m",
        prompt="How long?",
        expected_answer="ten days",
    )
    question.source_evidence = copy.deepcopy(path_store.load("path").lesson_evidence["kp"])
    semantic._attach_support(
        question,
        question.source_evidence["sources"],
        {
            "supported": True,
            "citations": [
                {"span_id": question.source_evidence["sources"][0]["selected_spans"][0]["span_id"]}
            ],
            "provenance": "adapted",
        },
    )
    service = LearningService(store=path_store)
    service.register_question("path", question)
    service.record_question_answer("path", "A paraphrased answer", interaction_id="q")

    async def late_response(*args, **kwargs):
        (library / "allowed/raw/a.md").write_text("Changed during grading.", encoding="utf-8")
        return {"q": semantic.Verdict(result="correct", confidence=1, feedback="stub only")}

    monkeypatch.setattr(semantic, "judge_answers", late_response)
    with pytest.raises(MasteryInteractionError, match="changed"):
        await service.grade_interaction_semantic("path", question_id="q", answer="", config=CONFIG)
    stored = path_store.get_interaction("path", "q")
    assert (
        stored.status == InteractionStatus.ANSWERED and stored.user_answer == "A paraphrased answer"
    )
    assert path_store.load("path").quiz_attempts == []
    assert path_store.load("path").mastery_levels == {}


def _add_second_selected_file(path_store):
    topic = path_store.get_topic("path")
    topic.sources.append(
        TopicSource(
            id="selected-b",
            kind=TopicSourceKind.FILE,
            source_id="unselected.md",
            label="Other rules",
            metadata={"kb_name": "allowed", "path": "unselected.md"},
        )
    )
    path_store.put_topic(topic.metadata, topic.sources)
    progress = path_store.load("path")
    progress.modules[0].knowledge_points.append(
        KnowledgePoint(
            id="kp-b",
            name="Other rules",
            module_id="m",
            type=KnowledgeType.MEMORY,
            topic_source_ids=["selected-b"],
        )
    )
    path_store.save(progress)


@pytest.mark.asyncio
async def test_actual_runtime_manifest_filters_before_read_and_refreshes_on_kp_change(
    path_store, monkeypatch
):
    from deeptutor.capabilities.mastery.loop import MasteryLoopCapability
    from deeptutor.core.context import UnifiedContext
    from deeptutor.services.session._turn_runtime_shared import _topic_material_manifest
    from deeptutor.tools.builtin import ReadSourceTool

    _add_second_selected_file(path_store)
    monkeypatch.setattr("deeptutor.learning.storage.LearningStore", lambda: path_store)
    manifest, index = _topic_material_manifest("path")
    assert list(index) == ["ft-selected-a"]
    assert "UNSELECTED SECRET" not in str(index) and "selected-b" not in manifest
    context = UnifiedContext(
        session_id="study",
        user_message="Read my file",
        metadata={
            "mastery_mode": True,
            "mastery_path_id": "path",
            "turn_id": "turn",
            "mastery_topic_source_index": index,
        },
    )
    capability = MasteryLoopCapability()
    kwargs = capability.augment_kwargs("read_source", {"source_id": "ft-selected-a"}, context)
    assert (await ReadSourceTool().execute(**kwargs)).success
    progress = path_store.load("path")
    progress.pending_question = PendingQuestion(
        question_id="next-q", knowledge_point_id="kp-b", prompt="Other?"
    )
    path_store.save(progress)
    # Reuse the earlier tool binding deliberately: its callback must consult
    # current SQLite state, not the turn's stale A index.
    result = await ReadSourceTool().execute(**kwargs)
    assert not result.success and "ten days" not in result.content
    assert list(context.metadata["mastery_topic_source_index"]) == ["ft-selected-b"]


@pytest.mark.asyncio
@pytest.mark.parametrize("pending", [False, True])
async def test_native_loop_emits_selected_citation_and_real_exposure_receipt(
    path_store, tmp_path, model_double, monkeypatch, pending
):
    import asyncio
    import json

    from deeptutor.agents.loop.agent_loop import AgentLoop, LLMCallResult
    from deeptutor.capabilities.mastery.pipeline import MasteryLoopPipeline
    from deeptutor.core.context import UnifiedContext
    from deeptutor.runtime.stream_bus import StreamBus
    from deeptutor.services.path_service import PathService
    from deeptutor.tools.builtin import ReadSourceTool

    await lesson.prepare_lesson(path_store, "path", "kp", CONFIG)
    if pending:
        from deeptutor.learning.service import LearningService

        LearningService(store=path_store).register_question(
            "path",
            PendingQuestion(
                question_id="pending-q",
                knowledge_point_id="kp",
                module_id="m",
                prompt="How long?",
                expected_answer="ten days",
            ),
        )
    monkeypatch.setattr("deeptutor.learning.storage.LearningStore", lambda: path_store)
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path / "native-home"))
    paths = PathService(workspace_root=tmp_path / "native-data")
    monkeypatch.setattr(PathService, "_instance", paths)
    paths.ensure_all_directories()
    config = SimpleNamespace(
        binding="openai",
        model="gpt-4.1",
        api_key="synthetic-local-only",
        base_url="http://127.0.0.1:9",
        api_version=None,
        extra_headers={},
        reasoning_effort=None,
    )
    monkeypatch.setattr("deeptutor.agents.loop.pipeline.get_llm_config", lambda: config)

    class Registry:
        def get(self, name):
            return ReadSourceTool() if name == "read_source" else None

        def deferred_tools(self):
            return []

        def get_enabled(self, names):
            return []

        def build_prompt_text(self, *args, **kwargs):
            return "read_source reads explicit selected files"

        def build_openai_schemas(self, *args, **kwargs):
            return [ReadSourceTool().get_definition().to_openai_schema()]

        async def execute(self, name, **kwargs):
            assert name == "read_source"
            return await ReadSourceTool().execute(**kwargs)

    registry = Registry()
    monkeypatch.setattr("deeptutor.agents.loop.pipeline.get_tool_registry", lambda: registry)
    monkeypatch.setattr(
        "deeptutor.runtime.agentic.tool_dispatch.get_tool_registry", lambda: registry
    )
    replies = iter(
        [
            LLMCallResult(
                text="",
                tool_calls=[
                    {
                        "id": "show-original",
                        "name": "read_source",
                        "arguments": json.dumps(
                            {"source_id": "ft-selected-a", "presentation": "teaching"}
                        ),
                    }
                ],
                finish_reason="tool_calls",
            ),
            LLMCallResult(
                text="The notice period is ten days.",
                visible_text="The notice period is ten days.",
                finish_reason="stop",
            ),
        ]
    )

    async def model_boundary_double(self, **kwargs):
        return next(replies)

    monkeypatch.setattr(AgentLoop, "_call_llm", model_boundary_double)
    pipeline = MasteryLoopPipeline(language="en")
    monkeypatch.setattr(pipeline, "_build_openai_client", lambda: object())
    context = UnifiedContext(
        session_id="native-study",
        user_message="Show the original notice rule",
        metadata={
            "mastery_mode": True,
            "mastery_path_id": "path",
            "turn_id": "native-turn",
            "mastery_session_mode": "study",
        },
    )
    bus, records = StreamBus(), []

    async def consume():
        async for event in bus.subscribe():
            records.append(event.to_dict())

    consumer = asyncio.create_task(consume())
    await asyncio.sleep(0)
    try:
        await pipeline.run(context, bus)
    finally:
        await bus.close()
        await consumer
    events = [event for event in records if event["type"] == "sources"]
    if pending:
        assert events == []
        assert path_store.load("path").source_exposures == []
        assert (
            path_store.get_interaction("path", "pending-q").status == InteractionStatus.REGISTERED
        )
        return
    assert events, records
    shown = events[-1]["metadata"]["sources"]
    assert shown[0]["presentation"] == "teaching"
    assert shown[0]["quote"] == "# Rules\nNotice must be ten days.\n"
    receipts = path_store.load("path").source_exposures
    assert len(receipts) == 1 and receipts[0]["session_id"] == "native-study"


@pytest.mark.asyncio
async def test_selected_reading_cannot_mount_pageindex_sdk_bypass(monkeypatch):
    from deeptutor.agents.loop.pipeline import AgenticLoopPipeline
    from deeptutor.capabilities.mastery.pipeline import MasteryLoopPipeline

    calls = []

    async def original(self, context):
        calls.append(context)
        return [("library", "sdk-bundle")]

    monkeypatch.setattr(AgenticLoopPipeline, "_pageindex_sdk_tool_bundles", original)
    pipeline = object.__new__(MasteryLoopPipeline)
    monkeypatch.setenv("DEEPTUTOR_SELECTED_READING", "1")
    assert await pipeline._pageindex_sdk_tool_bundles("selected-context") == []
    assert calls == []
    monkeypatch.delenv("DEEPTUTOR_SELECTED_READING")
    assert await pipeline._pageindex_sdk_tool_bundles("upstream-context") == [
        ("library", "sdk-bundle")
    ]
    assert calls == ["upstream-context"]
