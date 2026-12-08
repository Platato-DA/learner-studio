"""Regression coverage for long writing-workbench documents beyond the board snapshot cap."""

from __future__ import annotations

import hashlib
import io
import json
from types import SimpleNamespace
import zipfile

from lxml import etree
import pytest

from deeptutor.services.task_board import CreateCard, TaskBoardStore
from deeptutor.services.writing_workbench import (
    phase6_layout_docx,
    phase34_verify_draft,
    phase65_revision,
)
from deeptutor.services.writing_workbench.models import (
    GateId,
    GateState,
    PolishDecisionState,
    PolishDecisionSubmission,
    PolishedParagraph,
    VoiceClarityPolishRun,
    WritingProject,
)
from deeptutor.services.writing_workbench.phase5_polish import (
    apply_polish_decisions,
    scan_draft_style,
)
from deeptutor.services.writing_workbench.phase6_layout_docx import (
    build_docx,
    read_docx_export,
)
from deeptutor.services.writing_workbench.phase34_verify_draft import (
    TASK_BOARD_ARTIFACT_MAX_CHARS,
    assemble_full_markdown,
    lock_gate2,
    validate_gate2,
)
from deeptutor.services.writing_workbench.phase65_revision import (
    apply_targeted_revision,
    lock_gate3,
    propose_targeted_revision,
    rollback_revision,
    validate_gate3,
)
from tests.writing_workbench.test_phase34_verify_draft import (
    TS1,
    _draft,
    _draftable_sections,
    _footnote,
    _project,
)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@pytest.fixture()
def board_store(tmp_path, monkeypatch) -> TaskBoardStore:
    store = TaskBoardStore(tmp_path / "tasks.sqlite")
    monkeypatch.setattr(phase34_verify_draft, "get_task_board_store", lambda *args, **kwargs: store)

    from contextlib import contextmanager

    @contextmanager
    def fake_workspace_context(workspace_id: str):
        yield SimpleNamespace(workspace_id=workspace_id, archived=False)

    monkeypatch.setattr(phase34_verify_draft, "workspace_context", fake_workspace_context)
    return store


@pytest.fixture()
def export_dir(tmp_path, monkeypatch):
    directory = tmp_path / "exports"
    directory.mkdir()
    monkeypatch.setattr(
        phase6_layout_docx,
        "ensure_project_exports_dir",
        lambda _workspace_id, _task_id: directory,
    )
    monkeypatch.setattr(
        phase6_layout_docx,
        "docx_export_path",
        lambda _workspace_id, _task_id: directory / "latest.docx",
    )
    return directory


def _long_body(index: int, filler_chars: int = 27_300) -> str:
    filler = "事实、规范与材料需要逐项核对。"

    def paragraph(prefix: str, suffix: str, length: int) -> str:
        needed = length - len(prefix) - len(suffix)
        padding = (filler * ((needed // len(filler)) + 1))[:needed]
        return prefix + padding + suffix

    first_length = filler_chars // 3
    middle_length = filler_chars // 3
    last_length = filler_chars - first_length - middle_length
    revision_marker = " REVME" if index == 2 else ""
    first = paragraph(
        f"BODY{index}-START 条文核对 ",
        f"{revision_marker} BODY{index}-P1-END",
        first_length,
    )
    middle = paragraph(
        f"BODY{index}-MIDDLE ",
        f" BODY{index}-P2-END",
        middle_length,
    )
    last = paragraph(
        f"BODY{index}-FINAL ",
        f" BODY{index}-END[^{index}]",
        last_length,
    )
    return "\n\n".join([first, middle, last])


def _long_project(task_id: str) -> WritingProject:
    project = _project(body_count=3).model_copy(
        update={"task_id": task_id, "workspace_id": "study-workspace", "target_pages": 100}
    )
    assert project.budget is not None
    budget = project.budget.model_copy(deep=True)
    budget.target_pages = 100
    budget.total_min_chars = 1
    budget.total_max_chars = 120_000
    budget.estimated_min_pages = 90.0
    budget.estimated_max_pages = 100.0
    for section in budget.sections:
        section.max_chars = 40_000
    project = project.model_copy(update={"budget": budget})

    footnotes = [
        _footnote(
            f"long-note-{index}",
            number=index,
            text=f"合成原始材料第{index}页。",
            checklist_item_id=None,
        )
        for index in range(1, 4)
    ]
    drafts = []
    for section in _draftable_sections(project):
        if section.id.startswith("body-"):
            index = int(section.id.rsplit("-", 1)[1])
            markdown = _long_body(index)
            footnote_ids = [f"long-note-{index}"]
        elif section.id == "abstract":
            markdown = "ABSTRACT-START 摘要核对全文结构。 ABSTRACT-END"
            footnote_ids = []
        else:
            markdown = "CONCLUSION-START 结论回到原始材料。 CONCLUSION-END"
            footnote_ids = []
        drafts.append(
            _draft(
                section.id,
                section.title,
                markdown,
                minimum=0,
                maximum=40_000,
                footnote_ids=footnote_ids,
            )
        )
    return project.model_copy(update={"section_drafts": drafts, "footnotes": footnotes})


def _board_texts(docx_bytes: bytes) -> tuple[str, list[int], list[int], str]:
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as package:
        document = etree.fromstring(package.read("word/document.xml"))
        footnotes = etree.fromstring(package.read("word/footnotes.xml"))
        core = package.read("docProps/core.xml").decode()
    reference_ids = [int(node.attrib[f"{W}id"]) for node in document.iter(f"{W}footnoteReference")]
    definition_ids = [
        int(node.attrib[f"{W}id"])
        for node in footnotes.iter(f"{W}footnote")
        if int(node.attrib[f"{W}id"]) > 0
    ]
    return "".join(document.itertext()), reference_ids, definition_ids, core


def _script_revision_llm(monkeypatch: pytest.MonkeyPatch, replacement: str) -> None:
    def fake_activate(selection):
        assert selection is None
        return SimpleNamespace(model="scripted-model"), "token"

    async def fake_complete(*, prompt: str, system_prompt: str, max_retries: int, **kwargs):
        return json.dumps(
            {"revised_text": replacement, "rationale": "scripted"}, ensure_ascii=False
        )

    monkeypatch.setattr(phase65_revision, "_selection_for_request", lambda: None)
    monkeypatch.setattr(phase65_revision, "activate_llm_selection", fake_activate)
    monkeypatch.setattr(phase65_revision, "reset_llm_selection", lambda token: None)
    monkeypatch.setattr(phase65_revision, "complete", fake_complete)


@pytest.mark.asyncio()
async def test_100_page_long_document_complete_workbench_flow_uses_bounded_board_snapshot(
    board_store: TaskBoardStore,
    export_dir,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created = board_store.create(
        CreateCard(title="100 页法学论文", kind="coursework", workspace_id="study-workspace")
    )
    task_id = created.created_card_id
    project = _long_project(task_id)

    assert validate_gate2(project, True) == []
    locked = lock_gate2(project, confirmed=True)
    full_after_lock = assemble_full_markdown(locked)
    assert len(full_after_lock) > 81_930
    assert all(draft.budget_status.value == "within" for draft in locked.section_drafts)

    first_board_snapshot = board_store.card(task_id).artifact
    assert len(first_board_snapshot) <= TASK_BOARD_ARTIFACT_MAX_CHARS
    assert first_board_snapshot != full_after_lock
    assert f"完整全文真实字符数: {len(full_after_lock)}" in first_board_snapshot
    assert hashlib.sha256(full_after_lock.encode("utf-8")).hexdigest() in first_board_snapshot
    assert "Sections / 总章节数: 5" in first_board_snapshot
    assert "Footnotes / 总脚注数: 3" in first_board_snapshot

    assert scan_draft_style(locked) == []
    body = next(draft for draft in locked.section_drafts if draft.section_id == "body-1")
    first_paragraph = body.markdown.split("\n\n")[0]
    polished_text = first_paragraph.replace("BODY1-START", "BODY1-BEGIN", 1)
    polish_run = VoiceClarityPolishRun(
        created_at=TS1,
        anchored_to_class_a=True,
        findings=[],
        paragraphs=[
            PolishedParagraph(
                section_id="body-1",
                paragraph_index=0,
                original_text=first_paragraph,
                polished_text=polished_text,
                diff_text="",
                drift_warnings=[],
            )
        ],
        stale=False,
    )
    with_polish_run = locked.model_copy(update={"polish_run": polish_run})
    polished = apply_polish_decisions(
        with_polish_run,
        [
            PolishDecisionSubmission(
                section_id="body-1",
                paragraph_index=0,
                decision=PolishDecisionState.ACCEPT,
            )
        ],
        advance_to_layout=True,
    )
    full_after_polish = assemble_full_markdown(polished)
    polished_board_snapshot = board_store.card(task_id).artifact
    assert polished_board_snapshot != first_board_snapshot
    assert len(polished_board_snapshot) <= TASK_BOARD_ARTIFACT_MAX_CHARS
    assert hashlib.sha256(full_after_polish.encode("utf-8")).hexdigest() in polished_board_snapshot

    exported, export_record, measurement = build_docx(polished, measure_after_build=False)
    assert measurement is None
    assert (
        export_record.content_fingerprint
        == hashlib.sha256(full_after_polish.encode("utf-8")).hexdigest()
    )
    docx_bytes = read_docx_export(exported)
    document_text, reference_ids, definition_ids, core = _board_texts(docx_bytes)
    assert "BODY1-BEGIN" in document_text
    assert "BODY1-END" in document_text
    assert "BODY2-END" in document_text
    assert "BODY3-END" in document_text
    assert "CONCLUSION-END" in document_text
    assert sorted(reference_ids) == sorted(definition_ids) == [1, 2, 3]
    assert len(set(reference_ids)) == 3
    assert "2013-12-23T23:15:00Z" not in core

    _script_revision_llm(monkeypatch, "REVIS")
    with_proposal, proposal = await propose_targeted_revision(
        exported,
        section_id="body-2",
        paragraph_index=0,
        target_excerpt="REVME",
        occurrence_index=0,
        instruction="等字数替换修订标记",
        char_tolerance=0,
    )
    assert proposal.within_tolerance is True
    revised, revision_snapshot = apply_targeted_revision(with_proposal, proposal.proposal_id)
    revised_full = assemble_full_markdown(revised)
    assert "REVIS" in revised_full
    revised_board_snapshot = board_store.card(task_id).artifact
    assert len(revised_board_snapshot) <= TASK_BOARD_ARTIFACT_MAX_CHARS
    assert hashlib.sha256(revised_full.encode("utf-8")).hexdigest() in revised_board_snapshot

    rolled_back, rolled_snapshot = rollback_revision(revised, revision_snapshot.snapshot_id)
    assert rolled_snapshot.rolled_back_at is not None
    assert assemble_full_markdown(rolled_back) == full_after_polish
    rollback_board_snapshot = board_store.card(task_id).artifact
    assert rollback_board_snapshot == polished_board_snapshot

    rebuilt, rebuilt_export, _measurement = build_docx(rolled_back, measure_after_build=False)
    assert rebuilt_export.content_fingerprint == export_record.content_fingerprint
    assert validate_gate3(rebuilt, True) == []
    signed_off = lock_gate3(rebuilt, confirmed=True)
    assert signed_off.phase.value == "signed_off"
    assert signed_off.gates[GateId.GATE3].state is GateState.LOCKED
    final_snapshot = board_store.card(task_id).artifact
    assert final_snapshot == rollback_board_snapshot
    assert len(final_snapshot) <= TASK_BOARD_ARTIFACT_MAX_CHARS
