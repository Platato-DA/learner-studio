"""Deterministic storage boundary tests for the writing workbench."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

import pytest

from deeptutor.multi_user.models import CurrentUser, UserScope
from deeptutor.multi_user.paths import get_account_path_service, user_context
from deeptutor.services.file_io import atomic_write_json
from deeptutor.services.study_library import LibraryNotFoundError
from deeptutor.services.task_board import CreateCard, TaskBoardStore, UpdateCard
from deeptutor.services.workspace import ContentWorkspaceService
from deeptutor.services.workspace.context import current_workspace_id
from deeptutor.services.writing_workbench import (
    BrainstormCard,
    BrainstormCardKind,
    BrainstormOption,
    BudgetSectionKind,
    BudgetStatus,
    CharacterBudget,
    ChecklistSourceType,
    CitationKind,
    CreateFromLibraryRequest,
    DigestSourceManifestEntry,
    DigestSourceType,
    FootnoteEntry,
    FormatSpecB,
    GateId,
    GateState,
    InitWritingProjectRequest,
    ListLibraryProjectsRequest,
    SampleClassification,
    SectionCharacterBudget,
    SectionDraft,
    SentenceLengthStatistics,
    StyleProfileA,
    VerificationChecklistItem,
    VoiceClarityPolishRun,
    WritingDigest,
    WritingPhase,
    default_gates,
)
from deeptutor.services.writing_workbench.phase01_digest import (
    FORMAT_REFERENCE_CHANGED_WARNING,
    MISSING_CLASS_A_SAMPLE_WARNING,
)
from deeptutor.services.writing_workbench.storage import (
    DOCX_EXPORT_FILENAME,
    MEASURED_PDF_EXPORT_FILENAME,
    PDF_EXPORT_FILENAME,
    WritingWorkbenchError,
    add_sample,
    create_project_from_library,
    delete_sample,
    docx_export_path,
    ensure_project_exports_dir,
    init_project,
    list_library_projects,
    list_samples,
    load_project,
    measured_pdf_export_path,
    pdf_export_path,
    project_exports_dir,
    project_file_path,
    read_sample_bytes,
    save_project,
)

ASSIGNMENT = "围绕指定案例完成一份法律分析报告，必须引用原始材料。"


@pytest.fixture()
def workbench(tmp_path, monkeypatch):
    monkeypatch.delenv("DEEPTUTOR_WORKSPACE_ROOT", raising=False)
    user = CurrentUser(
        "writing-storage-test",
        "writing-storage-test",
        "admin",
        UserScope("admin", "writing-storage-test", tmp_path),
    )
    with user_context(user):
        get_account_path_service().ensure_all_directories()
        workspaces = ContentWorkspaceService()
        primary = workspaces.create_workspace("Primary writing")
        other = workspaces.create_workspace("Other writing")
        store = TaskBoardStore(tmp_path / "tasks.sqlite")

        import deeptutor.services.writing_workbench.storage as storage

        monkeypatch.setattr(storage, "get_task_board_store", lambda *args, **kwargs: store)
        yield SimpleNamespace(
            root=tmp_path,
            workspaces=workspaces,
            primary=primary,
            other=other,
            store=store,
        )


def _workspace_data_root(workspace_row: dict) -> Path:
    return Path(workspace_row["path"]) / ".deeptutor" / "data" / "user" / "workspace"


def _create_card(
    workbench,
    workspace_id: str,
    *,
    kind: str = "coursework",
    title: str = "写作任务",
    archived: bool = False,
):
    created = workbench.store.create(CreateCard(title=title, kind=kind, workspace_id=workspace_id))
    card = workbench.store.card(created.created_card_id)
    if archived:
        workbench.store.update(card.id, UpdateCard(archived=True))
        card = workbench.store.card(card.id)
    return card


def _init_request(card_id: str, workspace_id: str, **overrides) -> InitWritingProjectRequest:
    payload = {
        "task_id": card_id,
        "workspace_id": workspace_id,
        "library_id": "course:law",
        "assignment_prompt": ASSIGNMENT,
        "target_pages": 8,
    }
    payload.update(overrides)
    return InitWritingProjectRequest.model_validate(payload)


def _init_project(workbench, card=None):
    card = card or _create_card(workbench, workbench.primary["workspace_id"])
    return card, init_project(_init_request(card.id, workbench.primary["workspace_id"]))


def test_init_existing_coursework_task_is_idempotent_and_workspace_local(workbench) -> None:
    workspace_id = workbench.primary["workspace_id"]
    card = _create_card(workbench, workspace_id)

    first = init_project(_init_request(card.id, workspace_id))

    assert first.created is True
    assert first.project.task_id == card.id
    assert first.project.workspace_id == workspace_id
    assert first.project.library_id == "course:law"
    assert first.project.assignment_prompt == ASSIGNMENT
    assert first.project.target_pages == 8
    assert workbench.store.card(card.id).artifact == ""

    workspace_root = _workspace_data_root(workbench.primary)
    expected = workspace_root / "writing-projects" / f"{card.id}.json"
    assert project_file_path(workspace_id, card.id) == expected
    assert expected.is_file()
    assert "study-libraries" not in expected.parts
    assert "outputs" not in expected.parts
    assert (workspace_root / "writing-projects").is_dir()

    before = expected.read_bytes()
    second = init_project(_init_request(card.id, workspace_id, assignment_prompt="Changed prompt"))
    assert second.created is False
    assert second.project == first.project
    assert expected.read_bytes() == before


def test_init_refuses_non_coursework_missing_cross_workspace_and_archived_tasks(workbench) -> None:
    workspace_id = workbench.primary["workspace_id"]
    other_id = workbench.other["workspace_id"]

    idea = _create_card(workbench, workspace_id, kind="idea")
    with pytest.raises(WritingWorkbenchError) as wrong_kind:
        init_project(_init_request(idea.id, workspace_id))
    assert wrong_kind.value.status == 400
    assert wrong_kind.value.reason == "task_not_coursework"

    with pytest.raises(WritingWorkbenchError) as missing:
        init_project(_init_request("missing-task", workspace_id))
    assert missing.value.status == 404

    foreign = _create_card(workbench, other_id)
    with pytest.raises(WritingWorkbenchError) as cross_workspace:
        init_project(_init_request(foreign.id, workspace_id))
    assert cross_workspace.value.status == 403
    assert cross_workspace.value.reason == "task_workspace_mismatch"

    archived = _create_card(workbench, workspace_id, archived=True)
    with pytest.raises(WritingWorkbenchError) as archived_task:
        init_project(_init_request(archived.id, workspace_id))
    assert archived_task.value.status == 403
    assert archived_task.value.reason == "task_archived"


def test_init_rejects_mutation_in_an_archived_workspace(workbench) -> None:
    workspace_id = workbench.primary["workspace_id"]
    card = _create_card(workbench, workspace_id)
    workbench.workspaces.update_workspace(workspace_id, archived=True)

    with pytest.raises(WritingWorkbenchError) as excinfo:
        init_project(_init_request(card.id, workspace_id))

    assert excinfo.value.status == 403
    assert excinfo.value.reason == "workspace_archived"


def test_empty_workspace_id_uses_canonical_default_scope_and_stays_isolated(workbench) -> None:
    card = _create_card(workbench, "")
    created = init_project(_init_request(card.id, ""))

    assert created.created is True
    assert created.project.workspace_id == ""
    assert load_project(card.id, "") == created.project
    default_root = get_account_path_service().get_workspace_dir()
    expected = default_root / "writing-projects" / f"{card.id}.json"
    assert project_file_path("", card.id) == expected
    assert expected.is_file()

    whitespace_repeat = init_project(_init_request(card.id, "   "))
    assert whitespace_repeat.created is False
    assert whitespace_repeat.project == created.project
    builtin_id = workbench.workspaces._builtin_id("general")
    assert project_file_path(builtin_id, card.id) == expected
    builtin_repeat = init_project(_init_request(card.id, builtin_id))
    assert builtin_repeat.created is False
    assert builtin_repeat.project.workspace_id == ""

    payload = b"default workspace sample"
    updated = add_sample(
        card.id,
        "",
        SampleClassification.CLASS_A_HANDWRITTEN,
        "default.txt",
        payload,
        expected_updated_at=created.project.updated_at,
    )
    assert read_sample_bytes(updated, updated.samples[0].id, workspace_id="") == payload
    assert read_sample_bytes(updated, updated.samples[0].id, workspace_id=builtin_id) == payload

    listed = list_library_projects(
        ListLibraryProjectsRequest.model_validate(
            {"workspace_id": "", "library_id": "course:law", "limit": 10}
        )
    )
    assert listed.total == 1
    assert [item.task_id for item in listed.items] == [card.id]
    explicit_listed = list_library_projects(
        ListLibraryProjectsRequest.model_validate(
            {
                "workspace_id": workbench.primary["workspace_id"],
                "library_id": "course:law",
                "limit": 10,
            }
        )
    )
    assert explicit_listed.total == 0

    explicit_card = _create_card(workbench, workbench.primary["workspace_id"])
    with pytest.raises(WritingWorkbenchError) as explicit_in_default:
        init_project(_init_request(explicit_card.id, ""))
    assert explicit_in_default.value.status == 403
    assert explicit_in_default.value.reason == "task_workspace_mismatch"

    with pytest.raises(WritingWorkbenchError) as default_in_explicit:
        init_project(_init_request(card.id, workbench.primary["workspace_id"]))
    assert default_in_explicit.value.status == 403
    assert default_in_explicit.value.reason == "task_workspace_mismatch"

    with pytest.raises(WritingWorkbenchError) as save_cross_workspace:
        save_project(
            updated,
            workspace_id=workbench.primary["workspace_id"],
            expected_updated_at=updated.updated_at,
        )
    assert save_cross_workspace.value.status == 403
    assert save_cross_workspace.value.reason == "project_workspace_mismatch"


def test_explicit_workspace_id_syntax_is_still_validated(workbench) -> None:
    card = _create_card(workbench, "")
    init_project(_init_request(card.id, ""))

    for invalid in ("bad/workspace", "bad\\workspace", "bad\x00workspace"):
        with pytest.raises(WritingWorkbenchError) as excinfo:
            project_file_path(invalid, card.id)
        assert excinfo.value.status == 400
        assert excinfo.value.reason == "invalid_workspace_id"

    with pytest.raises(WritingWorkbenchError) as missing:
        project_file_path("missing-explicit-workspace", card.id)
    assert missing.value.status == 404
    assert missing.value.reason == "workspace_not_found"


@pytest.mark.asyncio()
async def test_create_from_library_uses_canonical_default_workspace(workbench, monkeypatch) -> None:
    seen = {}

    async def fake_resolve_library_access(library_id: str):
        seen["workspace_id"] = current_workspace_id()
        return {"library": {"id": library_id, "title": "Law materials"}, "sources": []}

    import deeptutor.services.writing_workbench.storage as storage

    monkeypatch.setattr(storage, "resolve_library_access", fake_resolve_library_access)
    response = await create_project_from_library(
        CreateFromLibraryRequest.model_validate(
            {
                "workspace_id": "",
                "library_id": "course:law",
                "assignment_prompt": ASSIGNMENT,
            }
        )
    )

    assert seen == {"workspace_id": ""}
    assert response.created is True
    assert response.project.workspace_id == ""
    card = workbench.store.card(response.project.task_id)
    assert card.workspace_id == ""
    assert card.artifact == ""


@pytest.mark.asyncio()
async def test_create_from_library_creates_coursework_card_without_artifact_prose(
    workbench, monkeypatch
) -> None:
    workspace_id = workbench.primary["workspace_id"]
    seen = {}

    async def fake_resolve_library_access(library_id: str):
        seen["library_id"] = library_id
        seen["workspace_id"] = current_workspace_id()
        return {
            "library": {
                "id": library_id,
                "title": "Law materials",
                "owner": {"kind": "course", "id": "law"},
            },
            "sources": [],
        }

    import deeptutor.services.writing_workbench.storage as storage

    monkeypatch.setattr(storage, "resolve_library_access", fake_resolve_library_access)
    prompt = "Complete a case analysis report.\nUse the original judgment as evidence."
    response = await create_project_from_library(
        CreateFromLibraryRequest.model_validate(
            {
                "workspace_id": workspace_id,
                "library_id": "course:law",
                "assignment_prompt": prompt,
                "target_pages": 6,
            }
        )
    )

    assert seen == {"library_id": "course:law", "workspace_id": workspace_id}
    assert response.created is True
    cards = workbench.store.read().cards
    assert len(cards) == 1
    card = cards[0]
    assert response.project.task_id == card.id
    assert card.kind == "coursework"
    assert card.workspace_id == workspace_id
    assert card.artifact == ""
    assert card.title == "Writing: Complete a case analysis report."
    assert response.project.library_id == "course:law"
    assert response.project.target_pages == 6


@pytest.mark.asyncio()
async def test_create_from_library_archives_orphaned_card_when_init_fails(
    workbench, monkeypatch
) -> None:
    async def fake_resolve_library_access(library_id: str):
        return {"library": {"id": library_id, "title": "Law materials"}, "sources": []}

    import deeptutor.services.writing_workbench.storage as storage

    monkeypatch.setattr(storage, "resolve_library_access", fake_resolve_library_access)

    def failing_init(_request):
        raise WritingWorkbenchError("controlled_init_failure", 500, "controlled init failure")

    monkeypatch.setattr(storage, "init_project", failing_init)
    with pytest.raises(WritingWorkbenchError) as excinfo:
        await create_project_from_library(
            CreateFromLibraryRequest.model_validate(
                {
                    "workspace_id": workbench.primary["workspace_id"],
                    "library_id": "course:law",
                    "assignment_prompt": ASSIGNMENT,
                }
            )
        )

    assert excinfo.value.reason == "controlled_init_failure"
    orphan_id = excinfo.value.details["orphan_task_id"]
    assert excinfo.value.details["created_task_id"] == orphan_id
    assert excinfo.value.details["compensation_action"] == "archive_task_card"
    assert excinfo.value.details["compensation_succeeded"] is True
    assert workbench.store.card(orphan_id).archived is True


@pytest.mark.asyncio()
async def test_create_from_library_compensation_failure_does_not_mask_init_error(
    workbench, monkeypatch
) -> None:
    async def fake_resolve_library_access(library_id: str):
        return {"library": {"id": library_id, "title": "Law materials"}, "sources": []}

    import deeptutor.services.writing_workbench.storage as storage

    monkeypatch.setattr(storage, "resolve_library_access", fake_resolve_library_access)

    def failing_init(_request):
        raise WritingWorkbenchError("controlled_init_failure", 500, "controlled init failure")

    def failing_update(*_args, **_kwargs):
        raise RuntimeError("controlled compensation failure")

    monkeypatch.setattr(storage, "init_project", failing_init)
    monkeypatch.setattr(workbench.store, "update", failing_update)
    with pytest.raises(WritingWorkbenchError) as excinfo:
        await create_project_from_library(
            CreateFromLibraryRequest.model_validate(
                {
                    "workspace_id": workbench.primary["workspace_id"],
                    "library_id": "course:law",
                    "assignment_prompt": ASSIGNMENT,
                }
            )
        )

    assert excinfo.value.reason == "controlled_init_failure"
    assert excinfo.value.details["compensation_succeeded"] is False
    assert "controlled compensation failure" in excinfo.value.details["compensation_error"]
    orphan_id = excinfo.value.details["orphan_task_id"]
    assert workbench.store.card(orphan_id).archived is False


@pytest.mark.asyncio()
async def test_create_from_library_uses_existing_library_resolution_errors(
    workbench, monkeypatch
) -> None:
    async def missing_library(_library_id: str):
        raise LibraryNotFoundError("course:missing")

    import deeptutor.services.writing_workbench.storage as storage

    monkeypatch.setattr(storage, "resolve_library_access", missing_library)
    with pytest.raises(WritingWorkbenchError) as excinfo:
        await create_project_from_library(
            CreateFromLibraryRequest.model_validate(
                {
                    "workspace_id": workbench.primary["workspace_id"],
                    "library_id": "course:missing",
                    "assignment_prompt": ASSIGNMENT,
                }
            )
        )

    assert excinfo.value.status == 404
    assert excinfo.value.reason == "library_not_found"
    assert workbench.store.read().cards == []


def test_project_persistence_roundtrip_and_exact_optimistic_concurrency(workbench) -> None:
    card, initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]

    loaded = load_project(card.id, workspace_id)
    assert loaded == initial.project

    changed = loaded.model_copy(update={"assignment_prompt": "Updated assignment"})
    saved = save_project(changed, expected_updated_at=loaded.updated_at)
    assert saved.assignment_prompt == "Updated assignment"
    assert saved.updated_at != loaded.updated_at
    assert load_project(card.id, workspace_id).updated_at == saved.updated_at

    with pytest.raises(WritingWorkbenchError) as conflict:
        save_project(
            saved.model_copy(update={"assignment_prompt": "Stale overwrite"}),
            workspace_id=workspace_id,
            expected_updated_at=loaded.updated_at,
        )
    assert conflict.value.status == 409
    assert conflict.value.reason == "stale_project_version"
    assert load_project(card.id, workspace_id).assignment_prompt == "Updated assignment"


def test_load_rejects_a_symlinked_project_file(workbench) -> None:
    card, _initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]
    path = project_file_path(workspace_id, card.id)
    decoy = workbench.root / "decoy.json"
    decoy.write_text("{}", encoding="utf-8")
    path.unlink()
    path.symlink_to(decoy)

    with pytest.raises(WritingWorkbenchError) as excinfo:
        load_project(card.id, workspace_id)

    assert excinfo.value.status == 400
    assert excinfo.value.reason == "insecure_path"


def test_init_rejects_a_symlinked_writing_root(workbench) -> None:
    workspace_id = workbench.primary["workspace_id"]
    card = _create_card(workbench, workspace_id)
    workspace_root = _workspace_data_root(workbench.primary)
    workspace_root.mkdir(parents=True, exist_ok=True)
    outside = workbench.root / "outside-writing"
    outside.mkdir()
    (workspace_root / "writing-projects").symlink_to(outside, target_is_directory=True)

    with pytest.raises(WritingWorkbenchError) as excinfo:
        init_project(_init_request(card.id, workspace_id))

    assert excinfo.value.status == 400
    assert excinfo.value.reason == "insecure_path"


def _derived_artifact_state() -> dict:
    gates = default_gates()
    gates[GateId.GATE1] = gates[GateId.GATE1].model_copy(
        update={
            "state": GateState.LOCKED,
            "locked_at": "2026-01-01T00:00:00+00:00",
        }
    )
    return {
        "phase": WritingPhase.PHASE_2_BLUEPRINT,
        "gates": gates,
        "digest": WritingDigest(
            source_manifest=[
                DigestSourceManifestEntry(
                    source_id="source1",
                    source_type=DigestSourceType.ASSIGNMENT_PROMPT,
                    label="Assignment",
                )
            ],
            style_profile_a=StyleProfileA(
                sentence_length=SentenceLengthStatistics(
                    sample_count=1, minimum=1, maximum=1, mean=1, median=1
                )
            ),
            format_spec_b=FormatSpecB(),
        ),
        "brainstorm_cards": [
            BrainstormCard(
                id="card1",
                kind=BrainstormCardKind.TITLE,
                prompt="Choose a title.",
                options=[
                    BrainstormOption(id="option1", text="First"),
                    BrainstormOption(id="option2", text="Second"),
                ],
                recommended_option_id="option1",
                recommendation_reason="Most precise.",
            )
        ],
        "budget": CharacterBudget(
            target_pages=8,
            per_page_capacity_min=500,
            per_page_capacity_max=600,
            tail_page_safety_margin_ratio_min=0.1,
            tail_page_safety_margin_ratio_max=0.2,
            total_min_chars=4000,
            total_max_chars=4800,
            sections=[
                SectionCharacterBudget(
                    id="body",
                    kind=BudgetSectionKind.BODY,
                    title="Body",
                    min_chars=3000,
                    max_chars=3600,
                )
            ],
            estimated_min_pages=7,
            estimated_max_pages=8,
        ),
        "checklist": [
            VerificationChecklistItem(
                id="check1",
                owning_section_id="body",
                source_type=ChecklistSourceType.JUDGMENT_OR_CASE,
                element="Verify the original holding.",
            )
        ],
        "section_drafts": [
            SectionDraft(
                section_id="body",
                title="Body",
                markdown="Draft body.",
                char_count=11,
                budget_min_chars=0,
                budget_max_chars=100,
                budget_status=BudgetStatus.WITHIN,
                footnote_ids=["foot1"],
                updated_at="2026-01-01T00:00:00+00:00",
            )
        ],
        "footnotes": [
            FootnoteEntry(
                id="foot1",
                number=1,
                text="Original judgment citation.",
                checklist_item_id="check1",
                citation_kind=CitationKind.PRIMARY,
            )
        ],
        "polish_run": VoiceClarityPolishRun(anchored_to_class_a=True),
    }


def _assert_sample_mutation_preserves_downstream(before, after) -> None:
    assert before.digest is not None
    assert after.digest is not None
    assert after.phase == before.phase
    assert after.gates == before.gates
    assert after.brainstorm_cards == before.brainstorm_cards
    assert after.budget == before.budget
    assert after.checklist == before.checklist
    assert after.section_drafts == before.section_drafts
    assert after.footnotes == before.footnotes
    assert after.digest.source_manifest == before.digest.source_manifest
    assert after.digest.logic_outline == before.digest.logic_outline
    assert after.digest.knowledge_outline == before.digest.knowledge_outline
    assert after.digest.prompt_mapping == before.digest.prompt_mapping


def test_load_project_migrates_unique_legacy_title_owner_to_section_id(workbench) -> None:
    card, initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]
    seeded = save_project(
        initial.project.model_copy(update=_derived_artifact_state()),
        expected_updated_at=initial.project.updated_at,
    )
    path = project_file_path(workspace_id, card.id)
    payload = json.loads(path.read_text())
    payload["checklist"][0].pop("owning_section_id")
    payload["checklist"][0]["owning_section"] = "Body"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    loaded = load_project(card.id, workspace_id)

    assert seeded.checklist[0].owning_section_id == "body"
    assert loaded.checklist[0].owning_section_id == "body"


def test_add_class_a_sample_refreshes_style_and_preserves_locked_downstream(workbench) -> None:
    card, initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]
    state = _derived_artifact_state()
    state["digest"] = state["digest"].model_copy(
        update={"warnings": [MISSING_CLASS_A_SAMPLE_WARNING]}
    )
    seeded = save_project(
        initial.project.model_copy(update=state),
        expected_updated_at=initial.project.updated_at,
    )
    assert seeded.digest is not None

    updated = add_sample(
        card.id,
        workspace_id,
        SampleClassification.CLASS_A_HANDWRITTEN,
        "sample.txt",
        b"sample bytes",
        expected_updated_at=seeded.updated_at,
    )

    assert len(updated.samples) == 1
    _assert_sample_mutation_preserves_downstream(seeded, updated)
    assert updated.digest is not None
    assert updated.digest.style_profile_a is not None
    assert updated.digest.style_profile_a != seeded.digest.style_profile_a
    assert updated.digest.style_profile_a.evidence_excerpts
    assert updated.digest.format_spec_b == seeded.digest.format_spec_b
    assert MISSING_CLASS_A_SAMPLE_WARNING not in updated.digest.warnings
    assert updated.polish_run is not None
    assert updated.polish_run.stale is True
    assert updated.polish_run.stale_reason == (
        "Class-A handwritten samples changed; rerun Phase 5 voice polish."
    )
    persisted = load_project(card.id, workspace_id)
    assert persisted.digest is not None
    assert persisted.digest.style_profile_a == updated.digest.style_profile_a
    assert persisted.phase == WritingPhase.PHASE_2_BLUEPRINT


def test_delete_class_a_sample_sets_none_warning_and_preserves_locked_downstream(workbench) -> None:
    card, initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]
    uploaded = add_sample(
        card.id,
        workspace_id,
        SampleClassification.CLASS_A_HANDWRITTEN,
        "sample.txt",
        b"sample bytes",
        expected_updated_at=initial.project.updated_at,
    )
    seeded = save_project(
        uploaded.model_copy(update=_derived_artifact_state()),
        expected_updated_at=uploaded.updated_at,
    )

    deleted = delete_sample(
        card.id,
        workspace_id,
        seeded.samples[0].id,
        expected_updated_at=seeded.updated_at,
    )

    assert deleted.samples == []
    _assert_sample_mutation_preserves_downstream(seeded, deleted)
    assert deleted.digest is not None
    assert deleted.digest.style_profile_a is None
    assert deleted.digest.warnings.count(MISSING_CLASS_A_SAMPLE_WARNING) == 1
    assert deleted.digest.format_spec_b == seeded.digest.format_spec_b
    assert deleted.polish_run is not None
    assert deleted.polish_run.stale is True
    persisted = load_project(card.id, workspace_id)
    assert persisted.brainstorm_cards == seeded.brainstorm_cards
    assert persisted.phase == WritingPhase.PHASE_2_BLUEPRINT


def test_delete_one_class_a_sample_recomputes_from_remaining_readable_samples(workbench) -> None:
    card, initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]
    first_bytes = b"First sample opens directly. Therefore it stays."
    second_bytes = b"Second sample opens directly. However it leaves."
    first_added = add_sample(
        card.id,
        workspace_id,
        SampleClassification.CLASS_A_HANDWRITTEN,
        "first.txt",
        first_bytes,
        expected_updated_at=initial.project.updated_at,
    )
    both_added = add_sample(
        card.id,
        workspace_id,
        SampleClassification.CLASS_A_HANDWRITTEN,
        "second.txt",
        second_bytes,
        expected_updated_at=first_added.updated_at,
    )
    seeded = save_project(
        both_added.model_copy(update=_derived_artifact_state()),
        expected_updated_at=both_added.updated_at,
    )
    first_id = seeded.samples[0].id

    deleted = delete_sample(
        card.id,
        workspace_id,
        seeded.samples[1].id,
        expected_updated_at=seeded.updated_at,
    )

    assert [sample.id for sample in deleted.samples] == [first_id]
    _assert_sample_mutation_preserves_downstream(seeded, deleted)
    assert deleted.digest is not None
    assert deleted.digest.style_profile_a is not None
    assert deleted.digest.style_profile_a.sentence_length.sample_count == 2
    assert deleted.digest.style_profile_a.evidence_excerpts
    assert all(
        excerpt.sample_id == first_id
        for excerpt in deleted.digest.style_profile_a.evidence_excerpts
    )
    assert MISSING_CLASS_A_SAMPLE_WARNING not in deleted.digest.warnings
    assert deleted.polish_run is not None
    assert deleted.polish_run.stale is True


def test_add_and_delete_class_b_sample_refreshes_format_and_preserves_locked_downstream(
    workbench,
) -> None:
    card, initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]
    first_uploaded = add_sample(
        card.id,
        workspace_id,
        SampleClassification.CLASS_B_FORMAT_REF,
        "first.md",
        b"# First reference heading\n\nReference body.\n",
        media_type="text/markdown",
        expected_updated_at=initial.project.updated_at,
    )
    seeded = save_project(
        first_uploaded.model_copy(update=_derived_artifact_state()),
        expected_updated_at=first_uploaded.updated_at,
    )

    added = add_sample(
        card.id,
        workspace_id,
        SampleClassification.CLASS_B_FORMAT_REF,
        "second.md",
        b"## Second reference heading\n\nReference body.\n",
        media_type="text/markdown",
        expected_updated_at=seeded.updated_at,
    )

    assert len(added.samples) == 2
    _assert_sample_mutation_preserves_downstream(seeded, added)
    assert added.digest is not None
    assert added.digest.format_spec_b != FormatSpecB()
    assert {row.level for row in added.digest.format_spec_b.heading_styles} == {1, 2}
    assert added.digest.style_profile_a == seeded.digest.style_profile_a
    assert added.digest.warnings.count(FORMAT_REFERENCE_CHANGED_WARNING) == 1
    assert added.polish_run is not None
    assert added.polish_run.stale is False

    deleted_second = delete_sample(
        card.id,
        workspace_id,
        added.samples[1].id,
        expected_updated_at=added.updated_at,
    )

    assert len(deleted_second.samples) == 1
    _assert_sample_mutation_preserves_downstream(added, deleted_second)
    assert deleted_second.digest is not None
    assert {row.level for row in deleted_second.digest.format_spec_b.heading_styles} == {1}
    assert deleted_second.digest.style_profile_a == added.digest.style_profile_a
    assert deleted_second.digest.warnings.count(FORMAT_REFERENCE_CHANGED_WARNING) == 1

    deleted_all = delete_sample(
        card.id,
        workspace_id,
        deleted_second.samples[0].id,
        expected_updated_at=deleted_second.updated_at,
    )

    assert deleted_all.samples == []
    _assert_sample_mutation_preserves_downstream(deleted_second, deleted_all)
    assert deleted_all.digest is not None
    assert deleted_all.digest.format_spec_b == FormatSpecB()
    assert deleted_all.digest.style_profile_a == deleted_second.digest.style_profile_a
    assert deleted_all.digest.warnings.count(FORMAT_REFERENCE_CHANGED_WARNING) == 1
    assert deleted_all.polish_run is not None
    assert deleted_all.polish_run.stale is False


def test_class_b_sample_refresh_adds_no_format_warning_before_gate1_is_locked(workbench) -> None:
    card, initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]
    state = _derived_artifact_state()
    state["gates"] = default_gates()
    seeded = save_project(
        initial.project.model_copy(update=state),
        expected_updated_at=initial.project.updated_at,
    )

    updated = add_sample(
        card.id,
        workspace_id,
        SampleClassification.CLASS_B_FORMAT_REF,
        "format.md",
        b"# Reference heading\n\nReference body.\n",
        media_type="text/markdown",
        expected_updated_at=seeded.updated_at,
    )

    assert updated.digest is not None
    assert updated.digest.format_spec_b.heading_styles
    assert FORMAT_REFERENCE_CHANGED_WARNING not in updated.digest.warnings
    _assert_sample_mutation_preserves_downstream(seeded, updated)


def test_unreadable_class_a_refresh_fails_without_stale_digest_or_orphan_bytes(workbench) -> None:
    card, initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]
    seeded = save_project(
        initial.project.model_copy(update=_derived_artifact_state()),
        expected_updated_at=initial.project.updated_at,
    )

    with pytest.raises(WritingWorkbenchError) as excinfo:
        add_sample(
            card.id,
            workspace_id,
            SampleClassification.CLASS_A_HANDWRITTEN,
            "bad.pdf",
            b"not a pdf",
            media_type="application/pdf",
            expected_updated_at=seeded.updated_at,
        )

    assert excinfo.value.status == 400
    assert excinfo.value.reason == "sample_derived_refresh_failed"
    persisted = load_project(card.id, workspace_id)
    assert persisted.samples == []
    assert persisted.digest == seeded.digest
    assert persisted.updated_at == seeded.updated_at
    samples_dir = _workspace_data_root(workbench.primary) / "writing-projects" / card.id / "samples"
    assert not any(samples_dir.iterdir())


def test_sample_upload_roundtrip_hash_metadata_and_private_relative_name(workbench) -> None:
    card, initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]
    data = b"%PDF-1.7 synthetic sample bytes"

    updated = add_sample(
        card.id,
        workspace_id,
        SampleClassification.CLASS_A_HANDWRITTEN,
        "Student Example.PDF",
        data,
        media_type="application/pdf",
        expected_updated_at=initial.project.updated_at,
    )

    assert len(updated.samples) == 1
    sample = updated.samples[0]
    assert sample.classification is SampleClassification.CLASS_A_HANDWRITTEN
    assert sample.original_filename == "Student Example.PDF"
    assert sample.stored_relative_filename == f"{sample.id}.pdf"
    assert PurePosixPath(sample.stored_relative_filename).name == sample.stored_relative_filename
    assert not Path(sample.stored_relative_filename).is_absolute()
    assert sample.extension == ".pdf"
    assert sample.size_bytes == len(data)
    assert sample.sha256 == hashlib.sha256(data).hexdigest()
    assert updated.updated_at != initial.project.updated_at

    sample_path = (
        _workspace_data_root(workbench.primary)
        / "writing-projects"
        / card.id
        / "samples"
        / sample.stored_relative_filename
    )
    assert sample_path.read_bytes() == data
    assert read_sample_bytes(updated, sample.id) == data
    assert list_samples(card.id, workspace_id) == [sample]

    with pytest.raises(WritingWorkbenchError) as conflict:
        add_sample(
            card.id,
            workspace_id,
            SampleClassification.CLASS_B_FORMAT_REF,
            "format.md",
            b"# format",
            expected_updated_at=initial.project.updated_at,
        )
    assert conflict.value.status == 409


@pytest.mark.parametrize(
    "filename",
    [
        "../evil.pdf",
        "sub/evil.pdf",
        "sub\\evil.pdf",
        "bad\nname.pdf",
        "\x00evil.pdf",
        "..",
        ".",
    ],
)
def test_sample_upload_rejects_path_and_control_original_names(workbench, filename) -> None:
    card, initial = _init_project(workbench)
    with pytest.raises(WritingWorkbenchError) as excinfo:
        add_sample(
            card.id,
            workbench.primary["workspace_id"],
            SampleClassification.CLASS_A_HANDWRITTEN,
            filename,
            b"data",
            expected_updated_at=initial.project.updated_at,
        )
    assert excinfo.value.status == 400
    assert load_project(card.id, workbench.primary["workspace_id"]).samples == []


@pytest.mark.parametrize("filename", ["evil.exe", "document.doc", "no-extension", "archive.PDFx"])
def test_sample_upload_rejects_extensions_outside_whitelist(workbench, filename) -> None:
    card, initial = _init_project(workbench)
    with pytest.raises(WritingWorkbenchError) as excinfo:
        add_sample(
            card.id,
            workbench.primary["workspace_id"],
            SampleClassification.CLASS_A_HANDWRITTEN,
            filename,
            b"data",
            expected_updated_at=initial.project.updated_at,
        )
    assert excinfo.value.status == 400
    assert excinfo.value.reason == "unsupported_sample_extension"


def test_sample_upload_rejects_empty_oversize_and_bad_classification(workbench) -> None:
    card, initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]

    with pytest.raises(WritingWorkbenchError) as empty:
        add_sample(
            card.id,
            workspace_id,
            SampleClassification.CLASS_A_HANDWRITTEN,
            "empty.txt",
            b"",
            expected_updated_at=initial.project.updated_at,
        )
    assert empty.value.status == 400
    assert empty.value.reason == "empty_sample"

    with pytest.raises(WritingWorkbenchError) as oversize:
        add_sample(
            card.id,
            workspace_id,
            SampleClassification.CLASS_A_HANDWRITTEN,
            "large.txt",
            b"x" * (10 * 1024 * 1024 + 1),
            expected_updated_at=initial.project.updated_at,
        )
    assert oversize.value.status == 400
    assert oversize.value.reason == "sample_too_large"

    with pytest.raises(WritingWorkbenchError) as classification:
        add_sample(
            card.id,
            workspace_id,
            "class_c_other",
            "valid.txt",
            b"data",
            expected_updated_at=initial.project.updated_at,
        )
    assert classification.value.status == 400
    assert classification.value.reason == "invalid_sample_classification"


def test_delete_sample_is_concurrent_safe_and_removes_only_sample_bytes(workbench) -> None:
    card, initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]
    data = b"markdown sample"
    updated = add_sample(
        card.id,
        workspace_id,
        SampleClassification.CLASS_B_FORMAT_REF,
        "format.md",
        data,
        media_type="text/markdown",
        expected_updated_at=initial.project.updated_at,
    )
    sample = updated.samples[0]
    sample_path = (
        _workspace_data_root(workbench.primary)
        / "writing-projects"
        / card.id
        / "samples"
        / sample.stored_relative_filename
    )

    with pytest.raises(WritingWorkbenchError) as conflict:
        delete_sample(
            card.id,
            workspace_id,
            sample.id,
            expected_updated_at=initial.project.updated_at,
        )
    assert conflict.value.status == 409
    assert sample_path.exists()

    deleted = delete_sample(
        card.id,
        workspace_id,
        sample.id,
        expected_updated_at=updated.updated_at,
    )
    assert deleted.samples == []
    assert not sample_path.exists()

    with pytest.raises(WritingWorkbenchError) as missing:
        delete_sample(
            card.id,
            workspace_id,
            sample.id,
            expected_updated_at=deleted.updated_at,
        )
    assert missing.value.status == 404
    assert missing.value.reason == "sample_not_found"


def test_load_rejects_project_metadata_with_traversal_sample_name(workbench) -> None:
    card, initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]
    updated = add_sample(
        card.id,
        workspace_id,
        SampleClassification.CLASS_A_HANDWRITTEN,
        "sample.txt",
        b"original bytes",
        expected_updated_at=initial.project.updated_at,
    )
    path = project_file_path(workspace_id, card.id)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["samples"][0]["stored_relative_filename"] = "../outside.txt"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(WritingWorkbenchError) as excinfo:
        load_project(card.id, workspace_id)

    assert excinfo.value.status == 400
    assert excinfo.value.reason == "insecure_path"
    assert updated.samples[0].id == payload["samples"][0]["id"]


def test_sample_reader_verifies_size_and_sha256(workbench) -> None:
    card, initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]
    updated = add_sample(
        card.id,
        workspace_id,
        SampleClassification.CLASS_A_HANDWRITTEN,
        "sample.txt",
        b"original bytes",
        expected_updated_at=initial.project.updated_at,
    )
    sample = updated.samples[0]
    sample_path = (
        _workspace_data_root(workbench.primary)
        / "writing-projects"
        / card.id
        / "samples"
        / sample.stored_relative_filename
    )
    sample_path.write_bytes(b"tampered bytes")

    with pytest.raises(WritingWorkbenchError) as excinfo:
        read_sample_bytes(updated, sample.id)

    assert excinfo.value.status == 500
    assert excinfo.value.reason == "sample_integrity_error"


def test_sample_reader_and_delete_reject_symlinked_sample_targets(workbench) -> None:
    card, initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]
    updated = add_sample(
        card.id,
        workspace_id,
        SampleClassification.CLASS_A_HANDWRITTEN,
        "sample.txt",
        b"original bytes",
        expected_updated_at=initial.project.updated_at,
    )
    sample = updated.samples[0]
    sample_path = (
        _workspace_data_root(workbench.primary)
        / "writing-projects"
        / card.id
        / "samples"
        / sample.stored_relative_filename
    )
    outside = workbench.root / "outside-sample.txt"
    outside.write_bytes(b"outside")
    sample_path.unlink()
    sample_path.symlink_to(outside)

    with pytest.raises(WritingWorkbenchError) as read_error:
        read_sample_bytes(updated, sample.id)
    assert read_error.value.status == 400
    assert read_error.value.reason == "insecure_path"

    with pytest.raises(WritingWorkbenchError) as delete_error:
        delete_sample(
            card.id,
            workspace_id,
            sample.id,
            expected_updated_at=updated.updated_at,
        )
    assert delete_error.value.status == 400
    assert delete_error.value.reason == "insecure_path"
    assert outside.read_bytes() == b"outside"
    assert sample_path.is_symlink()


def test_list_library_projects_filters_sorts_paginates_and_isolates_workspaces(workbench) -> None:
    workspace_id = workbench.primary["workspace_id"]
    other_id = workbench.other["workspace_id"]
    first_card, first_initial = _init_project(workbench)
    second_card = _create_card(workbench, workspace_id, title="Second")
    second_initial = init_project(_init_request(second_card.id, workspace_id))
    other_card = _create_card(workbench, other_id, title="Other workspace")
    init_project(_init_request(other_card.id, other_id))

    first_fixed = first_initial.project.model_copy(
        update={"updated_at": "2026-01-01T00:00:00+00:00"}
    )
    second_fixed = second_initial.project.model_copy(
        update={"updated_at": "2026-01-02T00:00:00+00:00"}
    )
    atomic_write_json(
        project_file_path(workspace_id, first_card.id), first_fixed.model_dump(mode="json")
    )
    atomic_write_json(
        project_file_path(workspace_id, second_card.id), second_fixed.model_dump(mode="json")
    )

    response = list_library_projects(
        ListLibraryProjectsRequest.model_validate(
            {"workspace_id": workspace_id, "library_id": "course:law", "limit": 10}
        )
    )

    assert response.total == 2
    assert [item.task_id for item in response.items] == [second_card.id, first_card.id]
    assert [item.workspace_id for item in response.items] == [workspace_id, workspace_id]
    assert response.items[0].title == f"Writing: {ASSIGNMENT}"
    assert response.items[0].gate1_state == GateState.UNLOCKED
    assert response.items[0].gate2_state == GateState.UNLOCKED
    assert response.items[0].gate3_state == GateState.UNLOCKED
    assert response.items[0].updated_at == "2026-01-02T00:00:00+00:00"

    page = list_library_projects(
        ListLibraryProjectsRequest.model_validate(
            {"workspace_id": workspace_id, "library_id": "course:law", "limit": 1, "offset": 1}
        )
    )
    assert page.total == 2
    assert [item.task_id for item in page.items] == [first_card.id]

    other_response = list_library_projects(
        ListLibraryProjectsRequest.model_validate(
            {"workspace_id": other_id, "library_id": "course:law", "limit": 10}
        )
    )
    assert other_response.total == 1
    assert [item.task_id for item in other_response.items] == [other_card.id]


def test_list_library_projects_surfaces_malformed_project_json(workbench) -> None:
    card, _initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]
    broken = project_file_path(workspace_id, card.id).parent / "broken.json"
    broken.write_text("{not json", encoding="utf-8")

    with pytest.raises(WritingWorkbenchError) as excinfo:
        list_library_projects(
            ListLibraryProjectsRequest.model_validate(
                {"workspace_id": workspace_id, "library_id": "course:law"}
            )
        )

    assert excinfo.value.status == 500
    assert excinfo.value.reason == "project_corrupted"


def test_project_workspace_mismatch_is_forbidden_even_when_file_is_copied(workbench) -> None:
    card, initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]
    other_id = workbench.other["workspace_id"]
    source = project_file_path(workspace_id, card.id)
    target_root = _workspace_data_root(workbench.other) / "writing-projects"
    target_root.mkdir(parents=True, exist_ok=True)
    target = target_root / source.name
    target.write_bytes(source.read_bytes())

    with pytest.raises(WritingWorkbenchError) as excinfo:
        load_project(card.id, other_id)

    assert excinfo.value.status == 403
    assert excinfo.value.reason == "project_workspace_mismatch"
    assert initial.project.workspace_id == workspace_id


def test_corrupt_project_json_is_a_clear_service_error(workbench) -> None:
    card, _initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]
    project_file_path(workspace_id, card.id).write_text("{bad json", encoding="utf-8")

    with pytest.raises(WritingWorkbenchError) as excinfo:
        load_project(card.id, workspace_id)

    assert excinfo.value.status == 500
    assert excinfo.value.reason == "project_corrupted"
    assert json.dumps(excinfo.value.details)


def test_corrupt_project_encoding_is_a_clear_service_error(workbench) -> None:
    card, _initial = _init_project(workbench)
    workspace_id = workbench.primary["workspace_id"]
    project_file_path(workspace_id, card.id).write_bytes(b"\xff\xfe\x00bad")

    with pytest.raises(WritingWorkbenchError) as excinfo:
        load_project(card.id, workspace_id)

    assert excinfo.value.status == 500
    assert excinfo.value.reason == "project_corrupted"


def test_export_paths_are_fixed_private_and_workspace_local(workbench) -> None:
    workspace_id = workbench.primary["workspace_id"]
    card = _create_card(workbench, workspace_id)

    exports_dir = ensure_project_exports_dir(workspace_id, card.id)
    expected_dir = (
        _workspace_data_root(workbench.primary) / "writing-projects" / card.id / "exports"
    )
    assert exports_dir == expected_dir
    assert exports_dir.is_dir()
    assert project_exports_dir(workspace_id, card.id) == expected_dir
    assert docx_export_path(workspace_id, card.id) == expected_dir / DOCX_EXPORT_FILENAME
    assert pdf_export_path(workspace_id, card.id) == expected_dir / PDF_EXPORT_FILENAME
    assert (
        measured_pdf_export_path(workspace_id, card.id)
        == expected_dir / MEASURED_PDF_EXPORT_FILENAME
    )
    assert docx_export_path(workspace_id, card.id).name == "latest.docx"
    assert pdf_export_path(workspace_id, card.id).name == "latest.pdf"
    assert measured_pdf_export_path(workspace_id, card.id).name == "measurement.pdf"


def test_export_paths_reject_symlinked_exports_directory(workbench) -> None:
    workspace_id = workbench.primary["workspace_id"]
    card = _create_card(workbench, workspace_id)
    project_dir = _workspace_data_root(workbench.primary) / "writing-projects" / card.id
    project_dir.mkdir(parents=True)
    outside = workbench.root / "outside-exports"
    outside.mkdir()
    (project_dir / "exports").symlink_to(outside, target_is_directory=True)

    for resolve in (
        project_exports_dir,
        docx_export_path,
        pdf_export_path,
        measured_pdf_export_path,
    ):
        with pytest.raises(WritingWorkbenchError) as excinfo:
            resolve(workspace_id, card.id)
        assert excinfo.value.status == 400
        assert excinfo.value.reason == "insecure_path"
    with pytest.raises(WritingWorkbenchError) as excinfo:
        ensure_project_exports_dir(workspace_id, card.id)
    assert excinfo.value.status == 400
    assert excinfo.value.reason == "insecure_path"
