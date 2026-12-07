"""Scripted offline tests for Phase 6.5 targeted revision and Gate 3."""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import pytest

from deeptutor.services.task_board import CreateCard, TaskBoardStore
from deeptutor.services.writing_workbench import (
    phase6_layout_docx,
    phase34_verify_draft,
    phase65_revision,
)
from deeptutor.services.writing_workbench.models import (
    BudgetSectionKind,
    BudgetStatus,
    CharacterBudget,
    CitationKind,
    DocxExportRecord,
    FootnoteEntry,
    GateDownstreamState,
    GateId,
    GateRecord,
    GateState,
    LayoutMeasurementMode,
    LayoutMeasurementRecord,
    SectionCharacterBudget,
    SectionDraft,
    TailPageMarginStatus,
    WritingPhase,
    WritingProject,
    default_gates,
)
from deeptutor.services.writing_workbench.phase34_verify_draft import assemble_full_markdown
from deeptutor.services.writing_workbench.phase65_revision import (
    Gate3LockError,
    WritingRevisionError,
    apply_targeted_revision,
    lock_gate3,
    propose_targeted_revision,
    rollback_revision,
    unlock_gate3,
    validate_gate3,
    writing_content_fingerprint,
)

TS = "2026-01-01T00:00:00+00:00"
SHA = "a" * 64


def _draft(markdown: str, *, footnote_ids: list[str] | None = None) -> SectionDraft:
    return SectionDraft(
        section_id="body-1",
        title="Body",
        markdown=markdown,
        char_count=len(markdown),
        budget_min_chars=0,
        budget_max_chars=100000,
        budget_status=BudgetStatus.WITHIN,
        footnote_ids=list(footnote_ids or []),
        updated_at=TS,
    )


def _project(
    *,
    task_id: str = "writing-task",
    markdown: str = "alpha beta beta omega",
    footnotes: list[FootnoteEntry] | None = None,
    footnote_ids: list[str] | None = None,
    phase: WritingPhase = WritingPhase.PHASE_6_LAYOUT,
) -> WritingProject:
    gates = default_gates()
    gates[GateId.GATE2] = GateRecord(id=GateId.GATE2, state=GateState.LOCKED, locked_at=TS)
    return WritingProject(
        task_id=task_id,
        workspace_id="study-workspace",
        phase=phase,
        gates=gates,
        budget=CharacterBudget(
            target_pages=1,
            per_page_capacity_min=1000,
            per_page_capacity_max=1200,
            tail_page_safety_margin_ratio_min=0.1,
            tail_page_safety_margin_ratio_max=0.2,
            total_min_chars=1,
            total_max_chars=100000,
            sections=[
                SectionCharacterBudget(
                    id="body-1",
                    kind=BudgetSectionKind.BODY,
                    title="Body",
                    min_chars=0,
                    max_chars=100000,
                )
            ],
            estimated_min_pages=1,
            estimated_max_pages=1,
        ),
        section_drafts=[_draft(markdown, footnote_ids=footnote_ids)],
        footnotes=list(footnotes or []),
        created_at=TS,
        updated_at=TS,
    )


def _footnote(fid: str, number: int) -> FootnoteEntry:
    return FootnoteEntry(
        id=fid,
        number=number,
        text=f"脚注{number}。",
        checklist_item_id=None,
        citation_kind=CitationKind.PRIMARY,
    )


def _export(project: WritingProject, **overrides) -> DocxExportRecord:
    payload = {
        "docx_sha256": SHA,
        "content_fingerprint": writing_content_fingerprint(project),
        "built_at": TS,
        "polish_applied": True,
    }
    payload.update(overrides)
    return DocxExportRecord(**payload)


def _measurement(project: WritingProject, **overrides) -> LayoutMeasurementRecord:
    payload = {
        "mode": LayoutMeasurementMode.ESTIMATED_ONLY,
        "actual_pages": 1,
        "target_pages": 1,
        "page_delta": 0,
        "target_font_matched": False,
        "font_substitution_warning": "Measurement unavailable.",
        "tail_page_margin_ratio": 0.15,
        "tail_page_margin_status": TailPageMarginStatus.WITHIN_TARGET,
        "unavailable_reason": "LibreOffice is unavailable.",
        "content_fingerprint": writing_content_fingerprint(project),
        "measured_at": TS,
    }
    payload.update(overrides)
    return LayoutMeasurementRecord(**payload)


def _write_real_docx(project: WritingProject, export_dir) -> tuple[bytes, str, str]:
    data, fingerprint = phase6_layout_docx.build_docx_bytes(project)
    (export_dir / "latest.docx").write_bytes(data)
    return data, hashlib.sha256(data).hexdigest(), fingerprint


def _export_with_real_artifact(project: WritingProject, export_dir) -> DocxExportRecord:
    _data, sha256, fingerprint = _write_real_docx(project, export_dir)
    return _export(project, docx_sha256=sha256, content_fingerprint=fingerprint)


def _with_exports(project: WritingProject, export_dir) -> WritingProject:
    return project.model_copy(
        update={
            "docx_export": _export_with_real_artifact(project, export_dir),
            "layout_measurement": _measurement(project),
        }
    )


@pytest.fixture()
def export_dir(tmp_path, monkeypatch):
    directory = tmp_path / "exports"
    directory.mkdir()
    monkeypatch.setattr(
        phase6_layout_docx,
        "docx_export_path",
        lambda _workspace_id, _task_id: directory / "latest.docx",
    )
    return directory


@pytest.fixture()
def board_store(tmp_path, monkeypatch) -> TaskBoardStore:
    store = TaskBoardStore(tmp_path / "tasks.sqlite")
    monkeypatch.setattr(phase34_verify_draft, "get_task_board_store", lambda *a, **k: store)

    from contextlib import contextmanager

    @contextmanager
    def fake_workspace_context(workspace_id: str):
        yield SimpleNamespace(workspace_id=workspace_id, archived=False)

    monkeypatch.setattr(phase34_verify_draft, "workspace_context", fake_workspace_context)
    return store


def _bind(store: TaskBoardStore) -> str:
    return store.create(
        CreateCard(title="写作任务", kind="coursework", workspace_id="study-workspace")
    ).created_card_id


def _script_llm(monkeypatch: pytest.MonkeyPatch, responses: list[str]) -> list[dict]:
    calls: list[dict] = []

    def fake_activate(selection):
        assert selection is None
        return SimpleNamespace(model="scripted-model"), "token"

    async def fake_complete(*, prompt: str, system_prompt: str, max_retries: int, **kwargs):
        calls.append({"prompt": prompt, "system_prompt": system_prompt, "kwargs": kwargs})
        assert responses, "scripted model called too many times"
        return responses.pop(0)

    monkeypatch.setattr(phase65_revision, "_selection_for_request", lambda: None)
    monkeypatch.setattr(phase65_revision, "activate_llm_selection", fake_activate)
    monkeypatch.setattr(phase65_revision, "reset_llm_selection", lambda token: None)
    monkeypatch.setattr(phase65_revision, "complete", fake_complete)
    return calls


def _payload(text: str) -> str:
    return json.dumps({"revised_text": text, "rationale": "scripted"}, ensure_ascii=False)


async def _propose(
    project: WritingProject,
    monkeypatch: pytest.MonkeyPatch,
    replacement: str,
    *,
    excerpt: str = "beta",
    occurrence: int | None = 0,
    instruction: str = "改写",
):
    _script_llm(monkeypatch, [_payload(replacement)])
    return await propose_targeted_revision(
        project,
        section_id="body-1",
        paragraph_index=0,
        target_excerpt=excerpt,
        occurrence_index=occurrence,
        instruction=instruction,
    )


def test_content_fingerprint_is_exact_assembled_markdown_sha256() -> None:
    project = _project()
    expected = hashlib.sha256(assemble_full_markdown(project).encode("utf-8")).hexdigest()
    assert writing_content_fingerprint(project) == expected


@pytest.mark.asyncio()
async def test_propose_requires_unambiguous_exact_occurrence_and_uses_default_tolerance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = _project(markdown="alpha beta beta omega")
    with pytest.raises(WritingRevisionError, match="occurs more than once") as ambiguous:
        await propose_targeted_revision(
            project,
            section_id="body-1",
            paragraph_index=0,
            target_excerpt="beta",
            occurrence_index=None,
            instruction="改写",
        )
    assert ambiguous.value.code == "ambiguous_revision_target"

    calls = _script_llm(monkeypatch, [_payload("gamma")])
    updated, proposal = await propose_targeted_revision(
        project,
        section_id="body-1",
        paragraph_index=0,
        target_excerpt="beta",
        occurrence_index=1,
        instruction="改得更正式",
    )
    assert proposal.occurrence_index == 1
    assert proposal.char_tolerance == 5  # max(5, round(4 * 0.03))
    assert proposal.char_delta == 1
    assert proposal.within_tolerance is True
    assert proposal.source_content_fingerprint == writing_content_fingerprint(project)
    assert updated.revision_proposals == [proposal]
    prompt = json.loads(calls[0]["prompt"])
    assert set(prompt) == {
        "task",
        "target_paragraph",
        "target_excerpt",
        "instruction",
        "char_tolerance",
    }
    assert prompt["target_paragraph"] == "alpha beta beta omega"


@pytest.mark.asyncio()
async def test_explicit_zero_selects_first_repeated_occurrence(
    monkeypatch: pytest.MonkeyPatch, board_store: TaskBoardStore
) -> None:
    task_id = _bind(board_store)
    project = _project(task_id=task_id, markdown="alpha beta beta omega")
    _script_llm(monkeypatch, [_payload("gamma")])
    with_proposal, proposal = await propose_targeted_revision(
        project,
        section_id="body-1",
        paragraph_index=0,
        target_excerpt="beta",
        occurrence_index=0,
        instruction="改写",
    )

    assert proposal.occurrence_index == 0
    updated, _snapshot = apply_targeted_revision(with_proposal, proposal.proposal_id)
    assert updated.section_drafts[0].markdown == "alpha gamma beta omega"


@pytest.mark.asyncio()
async def test_overlapping_exact_occurrences_are_ambiguous_and_individually_selectable(
    monkeypatch: pytest.MonkeyPatch, board_store: TaskBoardStore
) -> None:
    task_id = _bind(board_store)
    project = _project(task_id=task_id, markdown="aaa")
    with pytest.raises(WritingRevisionError) as ambiguous:
        await propose_targeted_revision(
            project,
            section_id="body-1",
            paragraph_index=0,
            target_excerpt="aa",
            occurrence_index=None,
            instruction="改写",
        )
    assert ambiguous.value.code == "ambiguous_revision_target"

    _script_llm(monkeypatch, [_payload("x"), _payload("x")])
    with_first, first = await propose_targeted_revision(
        project,
        section_id="body-1",
        paragraph_index=0,
        target_excerpt="aa",
        occurrence_index=0,
        instruction="改写",
    )
    with_second, second = await propose_targeted_revision(
        project,
        section_id="body-1",
        paragraph_index=0,
        target_excerpt="aa",
        occurrence_index=1,
        instruction="改写",
    )

    updated_first, _first_snapshot = apply_targeted_revision(with_first, first.proposal_id)
    updated_second, _second_snapshot = apply_targeted_revision(with_second, second.proposal_id)
    assert updated_first.section_drafts[0].markdown == "xa"
    assert updated_second.section_drafts[0].markdown == "ax"


@pytest.mark.asyncio()
async def test_target_occurrence_cannot_split_footnote_anchor_before_model_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def forbidden_complete(**_kwargs):
        raise AssertionError("model must not be called")

    monkeypatch.setattr(phase65_revision, "complete", forbidden_complete)
    project = _project(
        markdown="abc[^note-1]def",
        footnotes=[_footnote("note-1", 1)],
        footnote_ids=["note-1"],
    )
    with pytest.raises(WritingRevisionError) as exc:
        await propose_targeted_revision(
            project,
            section_id="body-1",
            paragraph_index=0,
            target_excerpt="c[^note",
            occurrence_index=None,
            instruction="改写",
        )
    assert exc.value.code == "revision_target_splits_footnote_anchor"


@pytest.mark.asyncio()
async def test_model_schema_gets_one_bounded_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(markdown="alpha beta omega")
    calls = _script_llm(monkeypatch, ["not-json", _payload("gamma")])
    _updated, proposal = await propose_targeted_revision(
        project,
        section_id="body-1",
        paragraph_index=0,
        target_excerpt="beta",
        occurrence_index=None,
        instruction="改写",
    )
    assert proposal.revised_text == "gamma"
    assert len(calls) == 2
    assert "previous_invalid_json" in json.loads(calls[1]["prompt"])


@pytest.mark.asyncio()
async def test_model_revised_text_with_blank_line_separator_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = _project(markdown="alpha beta omega")
    bad = _payload("first\n \nsecond")
    calls = _script_llm(monkeypatch, [bad, bad])

    with pytest.raises(WritingRevisionError) as exc:
        await propose_targeted_revision(
            project,
            section_id="body-1",
            paragraph_index=0,
            target_excerpt="beta",
            occurrence_index=None,
            instruction="改写",
        )

    assert exc.value.code == "revision_replacement_splits_paragraph"
    assert exc.value.field == "revised_text"
    assert len(calls) == 2
    retry_prompt = json.loads(calls[1]["prompt"])
    assert retry_prompt["validation_errors"][0]["type"] == "revision_replacement_splits_paragraph"


@pytest.mark.asyncio()
async def test_apply_rejects_legacy_revised_text_with_blank_line_separator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = _project(markdown="alpha beta omega")
    with_proposal, proposal = await _propose(project, monkeypatch, "gamma")
    separator_text = "first\n \nsecond"
    delta = len(separator_text) - len(proposal.target_excerpt)
    bad_proposal = proposal.model_copy(
        update={
            "revised_text": separator_text,
            "revised_chars": len(separator_text),
            "char_delta": delta,
            "within_tolerance": abs(delta) <= proposal.char_tolerance,
        }
    )
    with_proposal.revision_proposals[0] = bad_proposal

    with pytest.raises(WritingRevisionError) as exc:
        apply_targeted_revision(with_proposal, proposal.proposal_id)

    assert exc.value.code == "revision_replacement_splits_paragraph"
    assert exc.value.field == "revised_text"


@pytest.mark.asyncio()
async def test_override_text_with_blank_line_separator_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = _project(markdown="alpha beta omega")
    with_proposal, proposal = await _propose(project, monkeypatch, "gamma")

    with pytest.raises(WritingRevisionError) as exc:
        apply_targeted_revision(
            with_proposal, proposal.proposal_id, override_text="first\n \nsecond"
        )

    assert exc.value.code == "revision_replacement_splits_paragraph"
    assert exc.value.field == "override_text"


@pytest.mark.asyncio()
async def test_apply_replaces_exactly_one_occurrence_and_syncs_board(
    monkeypatch: pytest.MonkeyPatch, board_store: TaskBoardStore
) -> None:
    task_id = _bind(board_store)
    project = _project(task_id=task_id, markdown="alpha beta beta omega")
    with_proposal, proposal = await _propose(project, monkeypatch, "gamma", occurrence=1)

    updated, snapshot = apply_targeted_revision(with_proposal, proposal.proposal_id)

    assert updated.section_drafts[0].markdown == "alpha beta gamma omega"
    assert updated.section_drafts[0].char_count == len("alpha beta gamma omega")
    assert updated.phase is WritingPhase.PHASE_65_REVISION
    assert snapshot.before_markdown == "alpha beta beta omega"
    assert snapshot.after_markdown == "alpha beta gamma omega"
    assert board_store.card(task_id).artifact == assemble_full_markdown(updated)
    assert len(board_store.artifact_versions(task_id).items) == 1
    with pytest.raises(WritingRevisionError, match="already been applied") as repeat:
        apply_targeted_revision(updated, proposal.proposal_id)
    assert repeat.value.code == "revision_proposal_already_applied"


@pytest.mark.asyncio()
async def test_direct_apply_rejects_over_tolerance(monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(markdown="alpha beta omega")
    with_proposal, proposal = await _propose(project, monkeypatch, "a much longer replacement")
    assert proposal.within_tolerance is False
    with pytest.raises(WritingRevisionError, match="character tolerance") as exc:
        apply_targeted_revision(with_proposal, proposal.proposal_id)
    assert exc.value.code == "revision_char_delta_out_of_tolerance"


@pytest.mark.asyncio()
async def test_footnote_loss_and_reorder_are_structured_drift(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    footnotes = [_footnote("note-1", 1), _footnote("note-2", 2)]
    markdown = "Claim[^note-1] and more[^note-2]."
    project = _project(markdown=markdown, footnotes=footnotes, footnote_ids=["note-1", "note-2"])
    target = "Claim[^note-1] and more[^note-2]"
    with_loss, loss_proposal = await _propose(
        project, monkeypatch, "Claim and more[^note-2]", excerpt=target
    )
    assert loss_proposal.footnote_drift
    with pytest.raises(WritingRevisionError, match="footnote anchors") as exc:
        apply_targeted_revision(with_loss, loss_proposal.proposal_id)
    assert exc.value.code == "footnote_drift"

    _script_llm(monkeypatch, [_payload("Claim[^note-2] and more[^note-1]")])
    with_reorder, reorder = await propose_targeted_revision(
        project,
        section_id="body-1",
        paragraph_index=0,
        target_excerpt=target,
        occurrence_index=None,
        instruction="改写",
    )
    assert reorder.footnote_drift
    assert "order" in reorder.footnote_drift[0].message
    with pytest.raises(WritingRevisionError) as reorder_error:
        apply_targeted_revision(with_reorder, reorder.proposal_id)
    assert reorder_error.value.code == "footnote_drift"


@pytest.mark.asyncio()
async def test_colloquial_warning_is_reported_and_direct_apply_rejects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = _project(markdown="alpha beta omega")
    with_proposal, proposal = await _propose(
        monkeypatch=monkeypatch, project=project, replacement="说白了，beta"
    )
    assert proposal.colloquial_warnings
    with pytest.raises(WritingRevisionError, match="colloquial") as exc:
        apply_targeted_revision(with_proposal, proposal.proposal_id)
    assert exc.value.code == "revision_colloquial_introduced"


@pytest.mark.asyncio()
async def test_override_text_is_manual_micro_edit_and_bypasses_only_model_tolerance(
    monkeypatch: pytest.MonkeyPatch, board_store: TaskBoardStore
) -> None:
    task_id = _bind(board_store)
    project = _project(task_id=task_id, markdown="alpha beta omega")
    with_proposal, proposal = await _propose(
        project, monkeypatch, "this model answer is far too long"
    )
    override = "a deliberately longer learner controlled replacement"
    updated, snapshot = apply_targeted_revision(
        with_proposal, proposal.proposal_id, override_text=override
    )
    assert updated.section_drafts[0].markdown == f"alpha {override} omega"
    assert len(snapshot.after_markdown) - len(snapshot.before_markdown) == len(override) - len(
        "beta"
    )
    assert "beta" not in updated.section_drafts[0].markdown

    deleted, delete_snapshot = apply_targeted_revision(
        with_proposal, proposal.proposal_id, override_text=""
    )
    assert deleted.section_drafts[0].markdown == "alpha  omega"
    assert len(delete_snapshot.before_markdown) - len(delete_snapshot.after_markdown) == len("beta")

    with pytest.raises(WritingRevisionError, match="colloquial"):
        apply_targeted_revision(with_proposal, proposal.proposal_id, override_text="说白了，改")


@pytest.mark.asyncio()
async def test_revision_operations_require_gate2_and_valid_footnotes_before_model_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def forbidden_complete(**_kwargs):
        raise AssertionError("model must not be called")

    monkeypatch.setattr(phase65_revision, "complete", forbidden_complete)
    unlocked = _project(markdown="alpha beta omega")
    unlocked.gates[GateId.GATE2] = GateRecord(id=GateId.GATE2)
    with pytest.raises(WritingRevisionError) as gate_error:
        await propose_targeted_revision(
            unlocked,
            section_id="body-1",
            paragraph_index=0,
            target_excerpt="beta",
            instruction="改写",
        )
    assert gate_error.value.code == "gate2_not_locked"

    invalid = _project(markdown="alpha beta omega", footnotes=[_footnote("note-1", 1)])
    with pytest.raises(WritingRevisionError) as footnote_error:
        await propose_targeted_revision(
            invalid,
            section_id="body-1",
            paragraph_index=0,
            target_excerpt="beta",
            instruction="改写",
        )
    assert footnote_error.value.code == "footnote_consistency_invalid"


@pytest.mark.asyncio()
async def test_apply_preserves_all_unrelated_markdown_whitespace_exactly(
    monkeypatch: pytest.MonkeyPatch, board_store: TaskBoardStore
) -> None:
    task_id = _bind(board_store)
    markdown = "intro keep.  \n\n  alpha beta omega  \n\nend keep."
    project = _project(task_id=task_id, markdown=markdown)
    _script_llm(monkeypatch, [_payload("gamma")])
    with_proposal, proposal = await propose_targeted_revision(
        project,
        section_id="body-1",
        paragraph_index=1,
        target_excerpt="beta",
        occurrence_index=None,
        instruction="改写",
    )

    updated, snapshot = apply_targeted_revision(with_proposal, proposal.proposal_id)

    assert updated.section_drafts[0].markdown == markdown.replace("beta", "gamma", 1)
    assert snapshot.before_markdown == markdown
    assert snapshot.after_markdown == markdown.replace("beta", "gamma", 1)


@pytest.mark.asyncio()
async def test_override_rejects_footnote_definition_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = _project(markdown="alpha beta omega")
    with_proposal, proposal = await _propose(project, monkeypatch, "gamma")
    with pytest.raises(WritingRevisionError) as exc:
        apply_targeted_revision(
            with_proposal,
            proposal.proposal_id,
            override_text="gamma\n[^note-1]: 不应定义脚注",
        )
    assert exc.value.code == "revision_replacement_contains_footnote_definition"


@pytest.mark.asyncio()
async def test_apply_retry_after_post_sync_failure_does_not_duplicate_board_version(
    monkeypatch: pytest.MonkeyPatch, board_store: TaskBoardStore
) -> None:
    task_id = _bind(board_store)
    project = _project(task_id=task_id, markdown="alpha beta omega")
    with_proposal, proposal = await _propose(project, monkeypatch, "gamma")
    real_sync = phase65_revision._sync_coursework_snapshot

    def write_then_fail(candidate: WritingProject):
        real_sync(candidate)
        raise RuntimeError("simulated post-sync project persistence failure")

    monkeypatch.setattr(phase65_revision, "_sync_coursework_snapshot", write_then_fail)
    with pytest.raises(RuntimeError, match="post-sync"):
        apply_targeted_revision(with_proposal, proposal.proposal_id)
    revision_after_failure = board_store.revision()
    monkeypatch.setattr(phase65_revision, "_sync_coursework_snapshot", real_sync)

    applied, _snapshot = apply_targeted_revision(with_proposal, proposal.proposal_id)

    assert applied.section_drafts[0].markdown == "alpha gamma omega"
    assert board_store.revision() == revision_after_failure
    assert len(board_store.artifact_versions(task_id).items) == 1


@pytest.mark.asyncio()
async def test_stale_docx_and_measurement_are_marked_then_rollback_restores_exactly(
    monkeypatch: pytest.MonkeyPatch, board_store: TaskBoardStore, export_dir
) -> None:
    task_id = _bind(board_store)
    project = _with_exports(_project(task_id=task_id, markdown="alpha beta omega"), export_dir)
    with_proposal, proposal = await _propose(project, monkeypatch, "gamma")

    applied, snapshot = apply_targeted_revision(with_proposal, proposal.proposal_id)

    assert applied.docx_export is not None
    assert applied.layout_measurement is not None
    assert applied.docx_export.stale is True
    assert applied.docx_export.stale_reason == "content_changed_by_targeted_revision"
    assert applied.layout_measurement.stale is True
    assert applied.layout_measurement.stale_reason == "content_changed_by_targeted_revision"

    rolled_back, rolled = rollback_revision(applied, snapshot.snapshot_id)
    assert rolled.rolled_back_at is not None
    assert rolled_back.section_drafts[0].markdown == "alpha beta omega"
    assert rolled_back.docx_export is not None
    assert rolled_back.layout_measurement is not None
    assert rolled_back.docx_export.stale_reason == "content_changed_by_revision_rollback"
    assert rolled_back.layout_measurement.stale_reason == "content_changed_by_revision_rollback"
    assert len(rolled_back.revision_history) == 1
    assert len(board_store.artifact_versions(task_id).items) == 2

    tampered_draft = _draft("alpha gamma omega changed")
    tampered = rolled_back.model_copy(update={"section_drafts": [tampered_draft]})
    tampered.revision_history[0] = tampered.revision_history[0].model_copy(
        update={"rolled_back_at": None}
    )
    with pytest.raises(WritingRevisionError, match="no longer exact") as exc:
        rollback_revision(tampered, snapshot.snapshot_id)
    assert exc.value.code == "revision_rollback_source_changed"


@pytest.mark.asyncio()
async def test_stale_proposal_rejected_and_no_double_apply(
    monkeypatch: pytest.MonkeyPatch, board_store: TaskBoardStore
) -> None:
    task_id = _bind(board_store)
    project = _project(task_id=task_id, markdown="alpha beta omega")
    with_proposal, proposal = await _propose(project, monkeypatch, "gamma")
    changed = with_proposal.model_copy(
        update={"section_drafts": [_draft("alpha beta delta omega")]}
    )
    with pytest.raises(WritingRevisionError, match="regenerate") as exc:
        apply_targeted_revision(changed, proposal.proposal_id)
    assert exc.value.code == "stale_revision_proposal"

    applied, snapshot = apply_targeted_revision(with_proposal, proposal.proposal_id)
    assert snapshot.proposal_id == proposal.proposal_id
    with pytest.raises(WritingRevisionError) as double:
        apply_targeted_revision(applied, proposal.proposal_id)
    assert double.value.code == "revision_proposal_already_applied"


def _gate3_project(task_id: str, export_dir) -> WritingProject:
    base = _project(task_id=task_id, markdown="alpha beta omega")
    # Gate 3 intentionally requires the fresh DOCX export, not measurement or polish.
    return base.model_copy(update={"docx_export": _export_with_real_artifact(base, export_dir)})


def test_validate_gate3_exact_handoff_reasons_and_lock_unlock(
    board_store: TaskBoardStore, export_dir
) -> None:
    task_id = _bind(board_store)
    project = _gate3_project(task_id, export_dir)
    assert project.layout_measurement is None
    assert project.polish_run is None
    missing = validate_gate3(project, confirmed=False)
    assert [row.code for row in missing] == ["confirmation_required"]
    locked = lock_gate3(project, confirmed=True)
    gate = locked.gates[GateId.GATE3]
    assert gate.state is GateState.LOCKED
    assert gate.downstream_state is GateDownstreamState.CURRENT
    assert locked.phase is WritingPhase.SIGNED_OFF
    assert board_store.card(task_id).artifact == assemble_full_markdown(locked)

    unlocked = unlock_gate3(locked, reason="需要继续修改")
    assert unlocked.phase is WritingPhase.PHASE_65_REVISION
    assert unlocked.gates[GateId.GATE3].downstream_state is GateDownstreamState.NEEDS_REFRESH
    assert unlocked.gates[GateId.GATE3].unlock_reason == "需要继续修改"
    assert unlocked.revision_history == locked.revision_history
    assert unlocked.docx_export == locked.docx_export


def test_validate_gate3_missing_stale_export_and_gate2(export_dir) -> None:
    project = _project(markdown="alpha beta omega")
    codes = [row.code for row in validate_gate3(project, confirmed=True)]
    assert "missing_docx_export" in codes

    stale_project = project.model_copy(
        update={"docx_export": _export(project, stale=True, stale_reason="old")}
    )
    assert "stale_docx_export" in [
        row.code for row in validate_gate3(stale_project, confirmed=True)
    ]
    mismatched = project.model_copy(
        update={"docx_export": _export(project, content_fingerprint="b" * 64)}
    )
    assert "stale_docx_export" in [row.code for row in validate_gate3(mismatched, confirmed=True)]

    gates = default_gates()
    real_export = _export_with_real_artifact(project, export_dir)
    unlocked = project.model_copy(update={"gates": gates, "docx_export": real_export})
    codes = [row.code for row in validate_gate3(unlocked, confirmed=True)]
    assert "gate2_not_locked" in codes

    with pytest.raises(Gate3LockError) as exc:
        lock_gate3(stale_project, confirmed=False)
    assert {row.code for row in exc.value.missing_reasons} >= {
        "stale_docx_export",
        "confirmation_required",
    }


def test_gate3_rejects_missing_fixed_docx_artifact(export_dir) -> None:
    project = _project(markdown="alpha beta omega")
    data, fingerprint = phase6_layout_docx.build_docx_bytes(project)
    missing_export = _export(
        project,
        docx_sha256=hashlib.sha256(data).hexdigest(),
        content_fingerprint=fingerprint,
    )
    candidate = project.model_copy(update={"docx_export": missing_export})

    reasons = validate_gate3(candidate, confirmed=True)

    assert [row.code for row in reasons] == ["missing_docx_export"]
    assert reasons[0].field == "docx_export"
    assert str(export_dir) not in reasons[0].message
    with pytest.raises(Gate3LockError) as exc:
        lock_gate3(candidate, confirmed=True)
    assert [row.code for row in exc.value.missing_reasons] == ["missing_docx_export"]


def test_gate3_rejects_tampered_fixed_docx_artifact(export_dir) -> None:
    project = _gate3_project("writing-task", export_dir)
    (export_dir / "latest.docx").write_bytes(b"tampered docx bytes")

    reasons = validate_gate3(project, confirmed=True)

    assert [row.code for row in reasons] == ["docx_artifact_integrity_invalid"]
    assert reasons[0].field == "docx_export.docx_sha256"
    assert str(export_dir) not in reasons[0].message
    with pytest.raises(Gate3LockError) as exc:
        lock_gate3(project, confirmed=True)
    assert [row.code for row in exc.value.missing_reasons] == ["docx_artifact_integrity_invalid"]


def test_gate3_rejects_metadata_hash_that_does_not_match_fixed_artifact(export_dir) -> None:
    project = _gate3_project("writing-task", export_dir)
    assert project.docx_export is not None
    mismatched = project.model_copy(
        update={"docx_export": project.docx_export.model_copy(update={"docx_sha256": "0" * 64})}
    )

    reasons = validate_gate3(mismatched, confirmed=True)

    assert [row.code for row in reasons] == ["docx_artifact_integrity_invalid"]


def test_lock_gate3_retry_after_post_sync_failure_does_not_duplicate_board_version(
    monkeypatch: pytest.MonkeyPatch, board_store: TaskBoardStore, export_dir
) -> None:
    task_id = _bind(board_store)
    project = _gate3_project(task_id, export_dir)
    real_validate = phase65_revision._validate_project
    failed = False

    def fail_once(candidate):
        nonlocal failed
        if not failed:
            failed = True
            raise RuntimeError("simulated post-sync persistence failure")
        return real_validate(candidate)

    monkeypatch.setattr(phase65_revision, "_validate_project", fail_once)
    with pytest.raises(RuntimeError, match="post-sync"):
        lock_gate3(project, confirmed=True)
    revision_after_failure = board_store.revision()
    monkeypatch.setattr(phase65_revision, "_validate_project", real_validate)

    locked = lock_gate3(project, confirmed=True)

    assert locked.phase is WritingPhase.SIGNED_OFF
    assert board_store.revision() == revision_after_failure
    assert len(board_store.artifact_versions(task_id).items) == 1
