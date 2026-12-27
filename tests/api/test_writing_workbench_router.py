"""Offline HTTP boundary tests for the writing workbench router."""

from __future__ import annotations

import hashlib
import importlib
import io
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
TestClient = pytest.importorskip("fastapi.testclient").TestClient

from fastapi import FastAPI  # noqa: E402
from pydantic import BaseModel, ValidationError  # noqa: E402

router_module = importlib.import_module("deeptutor.api.routers.writing_workbench")

from deeptutor.api.routers.auth import (  # noqa: E402
    _learning_surface_for_path,
    require_learning_surface,
)
from deeptutor.services.llm.exceptions import LLMConfigError, LLMError  # noqa: E402
from deeptutor.services.task_board import CreateCard, TaskBoardStore  # noqa: E402
from deeptutor.services.writing_workbench import (  # noqa: E402
    AutoVerificationCoverage,
    BrainstormCardKind,
    BrainstormDecisionSubmission,
    BrainstormOption,
    BudgetSectionKind,
    BudgetStatus,
    CharacterBudget,
    ChecklistSourceType,
    CitationKind,
    CreateFromLibraryResponse,
    DigestOutlineItem,
    DigestSourceManifestEntry,
    DigestSourceType,
    DisciplinePresetId,
    DocxExportRecord,
    FootnoteConsistencyReport,
    FootnoteEntry,
    FormatSpecB,
    GateDownstreamState,
    GateId,
    GateMissingReason,
    GateRecord,
    GateState,
    InitWritingProjectResponse,
    LayoutMeasurementMode,
    LayoutMeasurementReport,
    ListLibraryProjectsResponse,
    ManualBudgetAdjustment,
    PolishDecisionState,
    PolishedParagraph,
    PromptMappingEntry,
    RevisionSnapshot,
    SampleClassification,
    SectionCharacterBudget,
    SectionDraft,
    SentenceLengthStatistics,
    StyleProfileA,
    StyleScanCategory,
    StyleScanFinding,
    TailPageMarginStatus,
    TargetedRevisionProposal,
    VerificationChecklistItem,
    VerificationState,
    VoiceClarityPolishRun,
    WritingDigest,
    WritingPhase,
    WritingProject,
    WritingProjectSummary,
    WritingSample,
    phase34_verify_draft,  # noqa: E402
)
from deeptutor.services.writing_workbench.models import BrainstormCard  # noqa: E402
from deeptutor.services.writing_workbench.phase01_digest import (  # noqa: E402
    DigestProseError,
    DigestSourceError,
)
from deeptutor.services.writing_workbench.phase2_blueprint import (
    WritingBlueprintError,  # noqa: E402
)
from deeptutor.services.writing_workbench.phase5_polish import WritingPolishError  # noqa: E402
from deeptutor.services.writing_workbench.phase6_layout_docx import WritingLayoutError  # noqa: E402
from deeptutor.services.writing_workbench.phase34_verify_draft import (  # noqa: E402
    TASK_BOARD_ARTIFACT_MAX_CHARS,
    Gate2LockError,
    WritingVerifyDraftError,
    assemble_full_markdown,
)
from deeptutor.services.writing_workbench.phase65_revision import (  # noqa: E402
    Gate3LockError,
    WritingRevisionError,
)
from deeptutor.services.writing_workbench.storage import (  # noqa: E402
    MAX_SAMPLE_BYTES,
    WritingWorkbenchError,
)
from tests.writing_workbench.test_wave5_long_document import _long_project  # noqa: E402

TS1 = "2026-01-01T00:00:00+00:00"
TS2 = "2026-01-01T00:00:01+00:00"
BASE = "/api/writing-workbench"
ASSIGNMENT = "围绕指定案例完成一份法律分析报告，必须引用原始材料。"

ROUTE_TEMPLATES = {
    ("GET", "/api/writing-workbench/presets"),
    ("POST", "/api/writing-workbench/projects/from-library"),
    ("GET", "/api/writing-workbench/projects/{task_id}"),
    ("POST", "/api/writing-workbench/projects/{task_id}/init"),
    ("PATCH", "/api/writing-workbench/projects/{task_id}/config"),
    ("POST", "/api/writing-workbench/projects/{task_id}/samples"),
    ("DELETE", "/api/writing-workbench/projects/{task_id}/samples/{sample_id}"),
    ("POST", "/api/writing-workbench/projects/{task_id}/phase01/digest"),
    ("POST", "/api/writing-workbench/projects/{task_id}/phase2/brainstorm"),
    ("PUT", "/api/writing-workbench/projects/{task_id}/phase2/decisions"),
    ("POST", "/api/writing-workbench/projects/{task_id}/gates/gate1/lock"),
    ("POST", "/api/writing-workbench/projects/{task_id}/gates/gate1/unlock"),
    ("POST", "/api/writing-workbench/projects/{task_id}/phase34/verify/auto"),
    ("PUT", "/api/writing-workbench/projects/{task_id}/phase34/checklist/{item_id}"),
    ("POST", "/api/writing-workbench/projects/{task_id}/phase34/draft"),
    ("PUT", "/api/writing-workbench/projects/{task_id}/phase34/sections/{section_id}"),
    ("POST", "/api/writing-workbench/projects/{task_id}/gates/gate2/lock"),
    ("POST", "/api/writing-workbench/projects/{task_id}/gates/gate2/unlock"),
    ("POST", "/api/writing-workbench/projects/{task_id}/phase5/scan"),
    ("POST", "/api/writing-workbench/projects/{task_id}/phase5/polish"),
    ("PUT", "/api/writing-workbench/projects/{task_id}/phase5/apply"),
    ("POST", "/api/writing-workbench/projects/{task_id}/phase6/build-docx"),
    ("POST", "/api/writing-workbench/projects/{task_id}/phase6/measure"),
    ("POST", "/api/writing-workbench/projects/{task_id}/phase6/measure-word-pdf"),
    ("GET", "/api/writing-workbench/projects/{task_id}/phase6/export/docx"),
    ("GET", "/api/writing-workbench/projects/{task_id}/phase6/export/pdf"),
    ("GET", "/api/writing-workbench/projects/{task_id}/phase6/preview/{page_number}"),
    ("POST", "/api/writing-workbench/projects/{task_id}/phase65/revisions/propose"),
    ("POST", "/api/writing-workbench/projects/{task_id}/phase65/revisions/apply"),
    ("POST", "/api/writing-workbench/projects/{task_id}/phase65/revisions/{snapshot_id}/rollback"),
    ("POST", "/api/writing-workbench/projects/{task_id}/gates/gate3/lock"),
    ("POST", "/api/writing-workbench/projects/{task_id}/gates/gate3/unlock"),
    ("GET", "/api/writing-workbench/libraries/{library_id}/projects"),
}


def _project(**overrides) -> WritingProject:
    values = {
        "task_id": "task-1",
        "workspace_id": "",
        "library_id": "course:law",
        "assignment_prompt": ASSIGNMENT,
        "target_pages": 8,
        "created_at": TS1,
        "updated_at": TS1,
    }
    values.update(overrides)
    return WritingProject(**values)


def _digest() -> WritingDigest:
    return WritingDigest(
        source_manifest=[
            DigestSourceManifestEntry(
                source_id="assignment-prompt",
                source_type=DigestSourceType.ASSIGNMENT_PROMPT,
                label="Assignment prompt",
                locator="assignment_prompt",
            )
        ],
        logic_outline=[
            DigestOutlineItem(
                id="logic-1",
                position=0,
                title="Issue-first structure",
                summary="Open the issue and close the conflict.",
                source_ids=["assignment-prompt"],
            )
        ],
        knowledge_outline=[
            DigestOutlineItem(
                id="knowledge-1",
                position=0,
                title="Statutory elements",
                summary="Identify the legal elements.",
                source_ids=["assignment-prompt"],
            )
        ],
        prompt_mapping=[
            PromptMappingEntry(
                prompt_excerpt="Analyse the approved case.",
                requirement="Map facts to current legal elements.",
                source_ids=["assignment-prompt"],
                outline_item_ids=["logic-1"],
            )
        ],
        style_profile_a=StyleProfileA(
            sentence_length=SentenceLengthStatistics(
                sample_count=2,
                minimum=8,
                maximum=22,
                mean=15,
                median=15,
            )
        ),
        format_spec_b=FormatSpecB(),
    )


def _card(kind: BrainstormCardKind = BrainstormCardKind.TITLE) -> BrainstormCard:
    return BrainstormCard(
        id=kind.value,
        kind=kind,
        prompt=f"Choose the {kind.value.replace('_', ' ')}.",
        options=[
            BrainstormOption(id=f"{kind.value}-1", text="First bounded option"),
            BrainstormOption(id=f"{kind.value}-2", text="Second bounded option"),
        ],
        recommended_option_id=f"{kind.value}-1",
        recommendation_reason="The first option is best supported by the digest.",
        required=True,
    )


def _sample(sample_id: str = "sample-1") -> WritingSample:
    payload = b"sample bytes"
    return WritingSample(
        id=sample_id,
        classification=SampleClassification.CLASS_A_HANDWRITTEN,
        original_filename="handwritten.txt",
        stored_relative_filename=f"{sample_id}.txt",
        media_type="text/plain",
        extension=".txt",
        size_bytes=len(payload),
        sha256=hashlib.sha256(payload).hexdigest(),
        uploaded_at=TS1,
    )


def _locked_project() -> WritingProject:
    project = _project(updated_at=TS1)
    gate = project.gates[GateId.GATE1]
    gate.state = GateState.LOCKED
    gate.locked_at = TS1
    gate.downstream_state = GateDownstreamState.CURRENT
    project.phase = WritingPhase.PHASE_34_VERIFY_DRAFT
    return project


def _character_budget() -> CharacterBudget:
    return CharacterBudget(
        target_pages=1,
        per_page_capacity_min=100,
        per_page_capacity_max=200,
        tail_page_safety_margin_ratio_min=0.1,
        tail_page_safety_margin_ratio_max=0.2,
        total_min_chars=1,
        total_max_chars=1000,
        sections=[
            SectionCharacterBudget(
                id="body-1",
                kind=BudgetSectionKind.BODY,
                title="Body",
                min_chars=1,
                max_chars=1000,
            )
        ],
        estimated_min_pages=1,
        estimated_max_pages=1,
    )


def _checklist_item(
    item_id: str = "check-1",
    *,
    state: VerificationState = VerificationState.NEEDS_HUMAN_CHECK,
) -> VerificationChecklistItem:
    return VerificationChecklistItem(
        id=item_id,
        owning_section_id="body-1",
        source_type=ChecklistSourceType.STATUTE,
        element="current_statute_version",
        state=state,
        source_ids=[],
    )


def _section_draft(markdown: str = "正文第一段。") -> SectionDraft:
    return SectionDraft(
        section_id="body-1",
        title="Body",
        markdown=markdown,
        char_count=len(markdown),
        budget_min_chars=1,
        budget_max_chars=1000,
        budget_status=BudgetStatus.WITHIN,
        footnote_ids=[],
        updated_at=TS1,
    )


def _phase34_project(
    *,
    task_id: str = "task-1",
    checklist: list[VerificationChecklistItem] | None = None,
    with_draft: bool = True,
) -> WritingProject:
    project = _locked_project()
    project.task_id = task_id
    project.digest = _digest()
    project.brainstorm_cards = [_card()]
    project.budget = _character_budget()
    project.checklist = checklist if checklist is not None else [_checklist_item()]
    project.section_drafts = [_section_draft()] if with_draft else []
    return project


def _phase5_project(*, task_id: str = "task-1") -> WritingProject:
    project = _phase34_project(
        task_id=task_id,
        checklist=[_checklist_item(state=VerificationState.SECONDARY_CITED)],
    )
    project.gates[GateId.GATE2] = GateRecord(
        id=GateId.GATE2,
        state=GateState.LOCKED,
        locked_at=TS1,
        downstream_state=GateDownstreamState.CURRENT,
    )
    project.phase = WritingPhase.PHASE_5_POLISH
    return project


def _polish_run(markdown: str = "正文第一段。") -> VoiceClarityPolishRun:
    return VoiceClarityPolishRun(
        created_at=TS1,
        anchored_to_class_a=True,
        findings=[],
        paragraphs=[
            PolishedParagraph(
                section_id="body-1",
                paragraph_index=0,
                original_text=markdown,
                polished_text=markdown,
                diff_text="",
                drift_warnings=[],
            )
        ],
        stale=False,
    )


@pytest.fixture()
def client() -> TestClient:
    app = FastAPI()
    app.include_router(router_module.router, prefix="/api/writing-workbench")
    app.dependency_overrides[require_learning_surface] = lambda: {"username": "student"}
    return TestClient(app)


def test_the_router_exposes_exactly_the_wave_1_and_wave_2_paths() -> None:
    assert {
        (route.path, tuple(sorted(route.methods or ()))) for route in router_module.router.routes
    } == {
        ("/presets", ("GET",)),
        ("/projects/from-library", ("POST",)),
        ("/projects/{task_id}", ("GET",)),
        ("/projects/{task_id}/init", ("POST",)),
        ("/projects/{task_id}/config", ("PATCH",)),
        ("/projects/{task_id}/samples", ("POST",)),
        ("/projects/{task_id}/samples/{sample_id}", ("DELETE",)),
        ("/projects/{task_id}/phase01/digest", ("POST",)),
        ("/projects/{task_id}/phase2/brainstorm", ("POST",)),
        ("/projects/{task_id}/phase2/decisions", ("PUT",)),
        ("/projects/{task_id}/gates/gate1/lock", ("POST",)),
        ("/projects/{task_id}/gates/gate1/unlock", ("POST",)),
        ("/projects/{task_id}/phase34/verify/auto", ("POST",)),
        ("/projects/{task_id}/phase34/checklist/{item_id}", ("PUT",)),
        ("/projects/{task_id}/phase34/draft", ("POST",)),
        ("/projects/{task_id}/phase34/sections/{section_id}", ("PUT",)),
        ("/projects/{task_id}/gates/gate2/lock", ("POST",)),
        ("/projects/{task_id}/gates/gate2/unlock", ("POST",)),
        ("/projects/{task_id}/phase5/scan", ("POST",)),
        ("/projects/{task_id}/phase5/polish", ("POST",)),
        ("/projects/{task_id}/phase5/apply", ("PUT",)),
        ("/projects/{task_id}/phase6/build-docx", ("POST",)),
        ("/projects/{task_id}/phase6/measure", ("POST",)),
        ("/projects/{task_id}/phase6/measure-word-pdf", ("POST",)),
        ("/projects/{task_id}/phase6/export/docx", ("GET",)),
        ("/projects/{task_id}/phase6/export/pdf", ("GET",)),
        ("/projects/{task_id}/phase6/preview/{page_number}", ("GET",)),
        ("/projects/{task_id}/phase65/revisions/propose", ("POST",)),
        ("/projects/{task_id}/phase65/revisions/apply", ("POST",)),
        ("/projects/{task_id}/phase65/revisions/{snapshot_id}/rollback", ("POST",)),
        ("/projects/{task_id}/gates/gate3/lock", ("POST",)),
        ("/projects/{task_id}/gates/gate3/unlock", ("POST",)),
        ("/libraries/{library_id}/projects", ("GET",)),
    }


@pytest.mark.parametrize(("method", "template"), sorted(ROUTE_TEMPLATES))
def test_every_writing_workbench_route_is_admitted_on_the_chat_surface(
    method: str, template: str
) -> None:
    path = (
        template.replace("{task_id}", "task-1")
        .replace("{sample_id}", "sample-1")
        .replace("{item_id}", "check-1")
        .replace("{section_id}", "body-1")
        .replace("{page_number}", "1")
        .replace("{snapshot_id}", "snapshot-1")
        .replace("{library_id}", "course:law")
    )
    assert _learning_surface_for_path(path, method, route_path=template) == "chat"


def test_non_surface_methods_and_other_paths_remain_denied() -> None:
    template = "/api/writing-workbench/presets"
    assert (
        _learning_surface_for_path("/api/writing-workbench/presets", "POST", route_path=template)
        == ""
    )
    assert (
        _learning_surface_for_path(
            "/api/not-writing-workbench", "GET", route_path="/api/not-writing-workbench"
        )
        == ""
    )
    assert (
        _learning_surface_for_path(
            "/api/writing-workbench/projects/task-1", "POST", route_path=None
        )
        == ""
    )


def test_auth_dependency_override_is_used(client) -> None:
    response = client.get(f"{BASE}/presets")

    assert response.status_code == 200


def test_presets_returns_every_discipline_definition(client) -> None:
    response = client.get(f"{BASE}/presets")

    assert response.status_code == 200
    payload = response.json()["presets"]
    assert {row["id"] for row in payload} == {
        "general_academic",
        "law_case_analysis",
        "social_business_report",
        "custom",
    }
    assert all(row["layout"]["chars_per_page_min"] > 0 for row in payload)
    assert all(row["default_target_pages"] > 0 for row in payload)


def test_create_from_library_derives_workspace_server_side(client, monkeypatch) -> None:
    seen = {}

    async def fake_create(request):
        seen["request"] = request
        return CreateFromLibraryResponse(project=_project(task_id="task-created"), created=True)

    monkeypatch.setattr(router_module, "create_project_from_library", fake_create)

    response = client.post(
        f"{BASE}/projects/from-library",
        json={"library_id": "course:law", "assignment_prompt": ASSIGNMENT, "target_pages": 7},
    )

    assert response.status_code == 200
    request = seen["request"]
    assert request.workspace_id == ""
    assert request.library_id == "course:law"
    assert request.task_id is None
    assert response.json()["project"]["task_id"] == "task-created"

    denied = client.post(
        f"{BASE}/projects/from-library",
        json={
            "library_id": "course:law",
            "assignment_prompt": ASSIGNMENT,
            "workspace_id": "client-supplied",
        },
    )
    assert denied.status_code == 422


def test_init_and_read_happy_paths_pass_context_identity_explicitly(client, monkeypatch) -> None:
    calls = {}

    def fake_init(request):
        calls["init"] = request
        return InitWritingProjectResponse(project=_project(), created=True)

    def fake_load(task_id, workspace_id):
        calls["load"] = (task_id, workspace_id)
        return _project()

    monkeypatch.setattr(router_module, "init_project", fake_init)
    monkeypatch.setattr(router_module, "load_project", fake_load)

    init_response = client.post(
        f"{BASE}/projects/task-1/init",
        json={"library_id": "course:law", "assignment_prompt": ASSIGNMENT, "target_pages": 8},
    )
    read_response = client.get(f"{BASE}/projects/task-1")

    assert init_response.status_code == 200
    assert init_response.json()["created"] is True
    assert calls["init"].task_id == "task-1"
    assert calls["init"].workspace_id == ""
    assert read_response.status_code == 200
    assert read_response.json()["project"]["task_id"] == "task-1"
    assert calls["load"] == ("task-1", "")

    duplicated_identity = client.post(
        f"{BASE}/projects/task-1/init",
        json={"assignment_prompt": ASSIGNMENT, "task_id": "other-task", "workspace_id": "other"},
    )
    assert duplicated_identity.status_code == 422


def test_patch_config_happy_path_uses_optimistic_mutation(client, monkeypatch) -> None:
    seen = {}

    def fake_mutate(task_id, workspace_id, expected_updated_at, mutator):
        seen["args"] = (task_id, workspace_id, expected_updated_at)
        changed = mutator(_project())
        return changed.model_copy(update={"updated_at": TS2})

    monkeypatch.setattr(router_module, "mutate_project", fake_mutate)

    response = client.patch(
        f"{BASE}/projects/task-1/config",
        json={
            "expected_updated_at": TS1,
            "target_pages": 12,
            "assignment_prompt": "Use the original judgment and current statute.",
        },
    )

    assert response.status_code == 200
    assert seen["args"] == ("task-1", "", TS1)
    project = response.json()["project"]
    assert project["target_pages"] == 12
    assert project["assignment_prompt"] == "Use the original judgment and current statute."
    assert project["updated_at"] == TS2


def test_patch_config_rejects_empty_and_duplicate_identity_payloads(client, monkeypatch) -> None:
    monkeypatch.setattr(
        router_module,
        "mutate_project",
        lambda *args, **kwargs: pytest.fail("service must not run"),
    )

    empty = client.patch(f"{BASE}/projects/task-1/config", json={"expected_updated_at": TS1})
    duplicate = client.patch(
        f"{BASE}/projects/task-1/config",
        json={"expected_updated_at": TS1, "target_pages": 9, "workspace_id": "other"},
    )

    assert empty.status_code == 422
    assert duplicate.status_code == 422


def test_stale_config_version_is_a_structured_409(client, monkeypatch) -> None:
    def stale(*args, **kwargs):
        raise WritingWorkbenchError(
            "stale_project_version",
            409,
            "This writing project changed. Read its latest version before saving.",
        )

    monkeypatch.setattr(router_module, "mutate_project", stale)

    response = client.patch(
        f"{BASE}/projects/task-1/config",
        json={"expected_updated_at": TS1, "target_pages": 9},
    )

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["reason"] == "stale_project_version"
    assert "Read its latest version" in detail["message"]


def test_sample_upload_happy_path_passes_bounded_bytes_to_storage(client, monkeypatch) -> None:
    seen = {}

    def fake_add_sample(*args, **kwargs):
        seen["args"] = args
        return _project()

    monkeypatch.setattr(router_module, "add_sample", fake_add_sample)
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: _project())

    response = client.post(
        f"{BASE}/projects/task-1/samples",
        data={"classification": "class_a_handwritten", "expected_updated_at": TS1},
        files={"file": ("handwritten.txt", b"readable sample", "text/plain")},
    )

    assert response.status_code == 200
    assert seen["args"] == (
        "task-1",
        "",
        SampleClassification.CLASS_A_HANDWRITTEN,
        "handwritten.txt",
        b"readable sample",
        "text/plain",
        TS1,
    )


@pytest.mark.parametrize(
    ("filename", "reason"),
    [
        ("reference.exe", "unsupported_sample_extension"),
        ("../reference.txt", "invalid_original_filename"),
        ("folder\\reference.txt", "invalid_original_filename"),
    ],
)
def test_sample_upload_rejects_bad_extensions_and_path_like_names(
    client, monkeypatch, filename: str, reason: str
) -> None:
    monkeypatch.setattr(
        router_module,
        "add_sample",
        lambda *args, **kwargs: pytest.fail("storage must not run"),
    )

    response = client.post(
        f"{BASE}/projects/task-1/samples",
        data={"classification": "class_b_format_ref", "expected_updated_at": TS1},
        files={"file": (filename, b"sample", "text/plain")},
    )

    assert response.status_code == 400
    assert response.json()["detail"]["reason"] == reason


def test_sample_upload_rejects_empty_and_oversize_files_before_storage(client, monkeypatch) -> None:
    monkeypatch.setattr(
        router_module,
        "add_sample",
        lambda *args, **kwargs: pytest.fail("storage must not run"),
    )

    empty = client.post(
        f"{BASE}/projects/task-1/samples",
        data={"classification": "class_a_handwritten", "expected_updated_at": TS1},
        files={"file": ("empty.txt", b"", "text/plain")},
    )
    oversized = client.post(
        f"{BASE}/projects/task-1/samples",
        data={"classification": "class_a_handwritten", "expected_updated_at": TS1},
        files={"file": ("large.txt", b"x" * (MAX_SAMPLE_BYTES + 1), "text/plain")},
    )

    assert empty.status_code == 400
    assert empty.json()["detail"]["reason"] == "empty_sample"
    assert oversized.status_code == 400
    assert oversized.json()["detail"]["reason"] == "sample_too_large"


def test_delete_sample_passes_expected_version_and_workspace(client, monkeypatch) -> None:
    seen = {}

    def fake_delete(*args):
        seen["args"] = args
        return _project()

    monkeypatch.setattr(router_module, "delete_sample", fake_delete)
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: _project())

    response = client.delete(
        f"{BASE}/projects/task-1/samples/sample-1",
        params={"expected_updated_at": TS1},
    )

    assert response.status_code == 200
    assert seen["args"] == ("task-1", "", "sample-1", TS1)
    assert client.delete(f"{BASE}/projects/task-1/samples/sample-1").status_code == 422


def test_digest_calls_generation_and_persists_the_returned_digest(client, monkeypatch) -> None:
    project = _project()
    digest = _digest()
    seen = {}

    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)

    def fake_read_sample(received_project, sample_id, *, workspace_id):
        seen["sample_read"] = (received_project, sample_id, workspace_id)
        return b"sample bytes"

    async def fake_generate(received_project, *, sample_reader, supplementary_materials):
        seen["generate_project"] = received_project
        seen["supplementary"] = supplementary_materials
        assert sample_reader(received_project, _sample()) == b"sample bytes"
        return digest

    def fake_save(candidate, *, expected_updated_at, workspace_id):
        seen["save"] = (candidate, expected_updated_at, workspace_id)
        return candidate.model_copy(update={"updated_at": TS2})

    monkeypatch.setattr(router_module, "read_sample_bytes", fake_read_sample)
    monkeypatch.setattr(router_module, "generate_digest", fake_generate)
    monkeypatch.setattr(router_module, "save_project", fake_save)

    response = client.post(
        f"{BASE}/projects/task-1/phase01/digest",
        json={
            "expected_updated_at": TS1,
            "supplementary_materials": [
                {"label": "Teacher note", "text": "Use the original judgment."}
            ],
        },
    )

    assert response.status_code == 200
    assert seen["generate_project"] is project
    assert [item.label for item in seen["supplementary"]] == ["Teacher note"]
    assert seen["sample_read"] == (project, "sample-1", "")
    candidate, expected, workspace_id = seen["save"]
    assert expected == TS1
    assert workspace_id == ""
    assert candidate.digest == digest
    assert candidate.phase == WritingPhase.PHASE_2_BLUEPRINT
    assert response.json()["digest"]["source_manifest"][0]["source_id"] == "assignment-prompt"
    assert response.json()["project"]["updated_at"] == TS2
    assert "paper正文" not in response.text


def _schema_validation_error() -> ValidationError:
    class Probe(BaseModel):
        count: int

    try:
        Probe.model_validate({"count": "not-an-int"})
    except ValidationError as exc:
        return exc
    raise AssertionError("probe should fail validation")


@pytest.mark.parametrize(
    ("error", "status", "reason"),
    [
        (DigestSourceError("class A is unreadable"), 400, "digest_source_error"),
        (DigestProseError("model drafted prose"), 422, "model_response_invalid"),
        (LLMConfigError("No model is assigned to this account."), 503, "model_not_configured"),
        (TimeoutError("timed out"), 504, "model_timeout"),
        (
            LLMError("provider exploded", details={"inner": "provider-private-marker"}),
            502,
            "model_upstream_failed",
        ),
    ],
)
def test_digest_domain_and_model_errors_have_stable_statuses(
    client, monkeypatch, error: Exception, status: int, reason: str
) -> None:
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: _project())

    async def broken(*args, **kwargs):
        raise error

    monkeypatch.setattr(router_module, "generate_digest", broken)

    response = client.post(
        f"{BASE}/projects/task-1/phase01/digest",
        json={"expected_updated_at": TS1},
    )

    assert response.status_code == status
    assert response.json()["detail"]["reason"] == reason
    assert "provider-private-marker" not in response.text
    assert "provider exploded" not in response.text


def test_digest_model_schema_failure_is_sanitized_422(client, monkeypatch) -> None:
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: _project())
    validation_error = _schema_validation_error()

    async def broken(*args, **kwargs):
        raise validation_error

    monkeypatch.setattr(router_module, "generate_digest", broken)

    response = client.post(
        f"{BASE}/projects/task-1/phase01/digest",
        json={"expected_updated_at": TS1},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["reason"] == "model_response_invalid"
    assert "not-an-int" not in response.text


def test_brainstorm_calls_generation_and_persists_cards(client, monkeypatch) -> None:
    project = _project(digest=_digest(), phase=WritingPhase.PHASE_2_BLUEPRINT)
    cards = [_card()]
    seen = {}

    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)

    async def fake_generate(received_project):
        seen["generate"] = received_project
        return cards

    def fake_save(candidate, *, expected_updated_at, workspace_id):
        seen["save"] = (candidate, expected_updated_at, workspace_id)
        return candidate.model_copy(update={"updated_at": TS2})

    monkeypatch.setattr(router_module, "generate_brainstorm_cards", fake_generate)
    monkeypatch.setattr(router_module, "save_project", fake_save)

    response = client.post(
        f"{BASE}/projects/task-1/phase2/brainstorm",
        json={"expected_updated_at": TS1},
    )

    assert response.status_code == 200
    assert seen["generate"] is project
    candidate, expected, workspace_id = seen["save"]
    assert (expected, workspace_id) == (TS1, "")
    assert candidate.brainstorm_cards == cards
    assert response.json()["cards"][0]["id"] == "title"


def test_brainstorm_missing_digest_is_a_structured_400(client, monkeypatch) -> None:
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: _project())

    async def missing(project):
        raise WritingBlueprintError(
            "missing_digest", "Phase 2 brainstorm requires the digest.", field="digest"
        )

    monkeypatch.setattr(router_module, "generate_brainstorm_cards", missing)

    response = client.post(
        f"{BASE}/projects/task-1/phase2/brainstorm",
        json={"expected_updated_at": TS1},
    )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["reason"] == "missing_digest"
    assert detail["field"] == "digest"


def test_decisions_are_saved_then_persisted_with_current_version(client, monkeypatch) -> None:
    project = _project(digest=_digest(), brainstorm_cards=[_card()])
    seen = {}

    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)

    def fake_decisions(received_project, submissions, *, budget_adjustments=()):
        seen["decisions"] = (received_project, submissions)
        seen["fallback_adjustments"] = budget_adjustments
        changed = received_project.model_copy(deep=True)
        changed.budget = _character_budget()
        changed.checklist = [
            VerificationChecklistItem(
                id="check-current-statute",
                owning_section_id="body-1",
                source_type=ChecklistSourceType.STATUTE,
                element="current_statute_version",
                state=VerificationState.NEEDS_HUMAN_CHECK,
            )
        ]
        return changed

    def fake_save(candidate, *, expected_updated_at, workspace_id):
        seen["save"] = (candidate, expected_updated_at, workspace_id)
        return candidate.model_copy(update={"updated_at": TS2})

    monkeypatch.setattr(router_module, "save_brainstorm_decisions", fake_decisions)
    monkeypatch.setattr(router_module, "save_project", fake_save)

    response = client.put(
        f"{BASE}/projects/task-1/phase2/decisions",
        json={
            "expected_updated_at": TS1,
            "decisions": [{"card_id": "title", "selected_option_id": "title-1"}],
        },
    )

    assert response.status_code == 200
    received_project, submissions = seen["decisions"]
    assert received_project is project
    assert submissions == [
        BrainstormDecisionSubmission(card_id="title", selected_option_id="title-1")
    ]
    assert seen["save"][1:] == (TS1, "")
    assert response.json()["project"]["checklist"][0]["element"] == "current_statute_version"


def test_decision_domain_error_is_structured_400(client, monkeypatch) -> None:
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: _project())

    def unknown(project, submissions, *, budget_adjustments=()):
        raise WritingBlueprintError(
            "unknown_brainstorm_card",
            "The brainstorm card does not exist.",
            field="decisions.card_id",
        )

    monkeypatch.setattr(router_module, "save_brainstorm_decisions", unknown)

    response = client.put(
        f"{BASE}/projects/task-1/phase2/decisions",
        json={
            "expected_updated_at": TS1,
            "decisions": [{"card_id": "missing", "custom_text": "Custom direction"}],
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"]["reason"] == "unknown_brainstorm_card"


def test_gate1_lock_rejects_missing_work_and_missing_confirmation_with_reasons(
    client, monkeypatch
) -> None:
    def fake_mutate(task_id, workspace_id, expected_updated_at, mutator):
        return mutator(_project())

    monkeypatch.setattr(router_module, "mutate_project", fake_mutate)

    unconfirmed = client.post(
        f"{BASE}/projects/task-1/gates/gate1/lock",
        json={"expected_updated_at": TS1, "confirmed": False},
    )
    confirmed_but_incomplete = client.post(
        f"{BASE}/projects/task-1/gates/gate1/lock",
        json={"expected_updated_at": TS1, "confirmed": True},
    )

    for response, confirmation_required in ((unconfirmed, True), (confirmed_but_incomplete, False)):
        assert response.status_code == 400
        detail = response.json()["detail"]
        assert detail["reason"] == "gate1_lock_rejected"
        assert detail["confirmation_required"] is confirmation_required
        assert isinstance(detail["missing_reasons"], list) and detail["missing_reasons"]
        assert {"code", "message", "field"} <= set(detail["missing_reasons"][0])
        assert "missing_digest" in {row["code"] for row in detail["missing_reasons"]}


def test_gate1_lock_stale_version_is_409(client, monkeypatch) -> None:
    def stale(*args, **kwargs):
        raise WritingWorkbenchError("stale_project_version", 409, "Read the latest version first.")

    monkeypatch.setattr(router_module, "mutate_project", stale)

    response = client.post(
        f"{BASE}/projects/task-1/gates/gate1/lock",
        json={"expected_updated_at": TS1, "confirmed": True},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["reason"] == "stale_project_version"


def test_gate1_confirmed_valid_lock_and_explicit_unlock_succeed(client, monkeypatch) -> None:
    calls = {}

    def fake_lock(project, *, confirmed):
        calls["confirmed"] = confirmed
        return _locked_project()

    def fake_unlock(project, reason=""):
        calls["unlock_reason"] = reason
        unlocked = project.model_copy(deep=True)
        gate = unlocked.gates[GateId.GATE1]
        gate.state = GateState.UNLOCKED
        gate.locked_at = None
        gate.downstream_state = GateDownstreamState.NEEDS_REFRESH
        unlocked.phase = WritingPhase.PHASE_2_BLUEPRINT
        return unlocked

    def fake_mutate_lock(task_id, workspace_id, expected_updated_at, mutator):
        return mutator(_project()).model_copy(update={"updated_at": TS2})

    def fake_mutate_unlock(task_id, workspace_id, expected_updated_at, mutator):
        return mutator(_locked_project()).model_copy(update={"updated_at": TS2})

    monkeypatch.setattr(router_module, "lock_gate1", fake_lock)
    monkeypatch.setattr(router_module, "unlock_gate1", fake_unlock)
    monkeypatch.setattr(router_module, "mutate_project", fake_mutate_lock)

    locked = client.post(
        f"{BASE}/projects/task-1/gates/gate1/lock",
        json={"expected_updated_at": TS1, "confirmed": True},
    )

    assert locked.status_code == 200
    assert calls["confirmed"] is True
    assert locked.json()["locked"] is True
    assert locked.json()["gate"]["state"] == "locked"

    monkeypatch.setattr(router_module, "mutate_project", fake_mutate_unlock)
    unlocked = client.post(
        f"{BASE}/projects/task-1/gates/gate1/unlock",
        json={"expected_updated_at": TS1, "reason": "Revise the case choice."},
    )

    assert unlocked.status_code == 200
    assert calls["unlock_reason"] == "Revise the case choice."
    assert unlocked.json()["gate"]["state"] == "unlocked"
    assert unlocked.json()["downstream_state"] == "needs_refresh"


def test_list_library_projects_passes_limit_offset_and_workspace(client, monkeypatch) -> None:
    seen = {}

    def fake_list(request):
        seen["request"] = request
        return ListLibraryProjectsResponse(
            items=[
                WritingProjectSummary(
                    task_id="task-1",
                    workspace_id="",
                    library_id="course:law",
                    phase=WritingPhase.PHASE_01_DIGEST,
                    discipline_preset=DisciplinePresetId.GENERAL_ACADEMIC,
                    target_pages=8,
                    title="Writing: Analyze the case",
                    gate1_state=GateState.UNLOCKED,
                    gate2_state=GateState.UNLOCKED,
                    gate3_state=GateState.UNLOCKED,
                    updated_at=TS1,
                )
            ],
            total=1,
        )

    monkeypatch.setattr(router_module, "list_library_projects", fake_list)

    response = client.get(
        f"{BASE}/libraries/course:law/projects",
        params={"limit": 10, "offset": 5},
    )

    assert response.status_code == 200
    assert response.json()["total"] == 1
    item = response.json()["items"][0]
    assert item["title"] == "Writing: Analyze the case"
    assert item["gate2_state"] == "unlocked"
    assert item["gate3_state"] == "unlocked"
    assert seen["request"].workspace_id == ""
    assert seen["request"].library_id == "course:law"
    assert (seen["request"].limit, seen["request"].offset) == (10, 5)


def test_integration_wave1_flow_uses_real_storage_and_scripted_llms(tmp_path, monkeypatch) -> None:
    from deeptutor.multi_user.context import reset_current_user, set_current_user
    from deeptutor.multi_user.models import CurrentUser, UserScope
    from deeptutor.multi_user.paths import get_account_path_service
    from deeptutor.services.task_board import CreateCard, TaskBoardStore
    from deeptutor.services.workspace import ContentWorkspaceService
    from deeptutor.services.workspace.context import current_workspace_id, workspace_context
    import deeptutor.services.writing_workbench.phase01_digest as phase01_digest
    import deeptutor.services.writing_workbench.phase2_blueprint as phase2_blueprint
    import deeptutor.services.writing_workbench.storage as storage

    user = CurrentUser(
        "writing-api-test",
        "writing-api-test",
        "admin",
        UserScope("admin", "writing-api-test", tmp_path),
    )
    from deeptutor.multi_user.paths import user_context

    with user_context(user):
        get_account_path_service().ensure_all_directories()
        workspace_row = ContentWorkspaceService().create_workspace("Writing API test")
    store = TaskBoardStore(tmp_path / "tasks.sqlite")
    card = store.create(
        CreateCard(title="写作任务", kind="coursework", workspace_id=workspace_row["workspace_id"])
    ).created_card_id
    monkeypatch.setattr(storage, "get_task_board_store", lambda *args, **kwargs: store)

    seen_library_scopes = []

    async def fake_resolve_library_access(library_id: str):
        seen_library_scopes.append((library_id, current_workspace_id()))
        return {
            "library": {
                "id": library_id,
                "title": "Law materials",
                "owner": {"kind": "course", "id": "law"},
            },
            "sources": [],
        }

    monkeypatch.setattr(storage, "resolve_library_access", fake_resolve_library_access)

    prompts = []

    async def scripted_model_json(prompt, instruction):
        prompts.append(prompt)
        return {
            "logic_outline": [
                {
                    "id": "logic-1",
                    "parent_id": None,
                    "position": 0,
                    "title": "Issue-first structure",
                    "summary": "Open the issue and close the conflict.",
                    "source_ids": ["assignment-prompt"],
                }
            ],
            "knowledge_outline": [
                {
                    "id": "knowledge-1",
                    "parent_id": None,
                    "position": 0,
                    "title": "Statutory elements",
                    "summary": "Identify the legal elements.",
                    "source_ids": ["assignment-prompt"],
                }
            ],
            "prompt_mapping": [
                {
                    "prompt_excerpt": "Analyse the approved case.",
                    "requirement": "Map facts to current legal elements.",
                    "source_ids": ["assignment-prompt"],
                    "outline_item_ids": ["logic-1"],
                }
            ],
        }

    monkeypatch.setattr(phase01_digest, "_model_json", scripted_model_json)

    async def scripted_brainstorm_json(prompt, instruction):
        kinds = prompt["expected_card_kinds"]
        return {
            "cards": [
                {
                    "id": kind,
                    "kind": kind,
                    "prompt": f"Choose the {kind.replace('_', ' ')}.",
                    "options": [
                        {"id": f"{kind}-1", "text": "First bounded option", "detail": ""},
                        {"id": f"{kind}-2", "text": "Second bounded option", "detail": ""},
                    ],
                    "recommended_option_id": f"{kind}-1",
                    "recommendation_reason": "The first option is best supported by the digest.",
                    "required": kind
                    in {
                        "title",
                        "stance",
                        "case_or_subject",
                        "conflict_closure",
                    },
                }
                for kind in kinds
            ]
        }

    monkeypatch.setattr(phase2_blueprint, "_model_json", scripted_brainstorm_json)

    app = FastAPI()
    app.include_router(router_module.router, prefix="/api/writing-workbench")
    app.dependency_overrides[require_learning_surface] = lambda: {"username": "student"}

    @app.middleware("http")
    async def install_request_owner_and_workspace(request, call_next):
        token = set_current_user(user)
        try:
            with workspace_context(workspace_row["workspace_id"]):
                return await call_next(request)
        finally:
            reset_current_user(token)

    with TestClient(app) as integration_client:
        created_from_library = integration_client.post(
            f"{BASE}/projects/from-library",
            json={"library_id": "course:law", "assignment_prompt": ASSIGNMENT, "target_pages": 5},
        )
        assert created_from_library.status_code == 200, created_from_library.text
        created_project = created_from_library.json()["project"]
        assert created_project["workspace_id"] == workspace_row["workspace_id"]
        assert seen_library_scopes == [("course:law", workspace_row["workspace_id"])]
        assert store.card(created_project["task_id"]).kind == "coursework"

        library_projects = integration_client.get(
            f"{BASE}/libraries/course:law/projects",
            params={"limit": 10, "offset": 0},
        )
        assert library_projects.status_code == 200, library_projects.text
        assert library_projects.json()["total"] == 1
        assert library_projects.json()["items"][0]["task_id"] == created_project["task_id"]

        initialized = integration_client.post(
            f"{BASE}/projects/{card}/init",
            json={
                "assignment_prompt": ASSIGNMENT,
                "target_pages": 4,
                "discipline_preset": "custom",
            },
        )
        assert initialized.status_code == 200, initialized.text
        first_version = initialized.json()["project"]["updated_at"]
        assert initialized.json()["project"]["workspace_id"] == workspace_row["workspace_id"]

        sample_text = "首先，本案聚焦合同解释。因此，作者逐步追问责任边界。\n然而，证据仍然有限。最后，判断保持克制。"
        uploaded = integration_client.post(
            f"{BASE}/projects/{card}/samples",
            data={"classification": "class_a_handwritten", "expected_updated_at": first_version},
            files={"file": ("handwritten.txt", sample_text.encode("utf-8"), "text/plain")},
        )
        assert uploaded.status_code == 200, uploaded.text
        second_version = uploaded.json()["project"]["updated_at"]
        assert len(uploaded.json()["project"]["samples"]) == 1

        digested = integration_client.post(
            f"{BASE}/projects/{card}/phase01/digest",
            json={
                "expected_updated_at": second_version,
                "supplementary_materials": [
                    {"label": "Teacher note", "text": "Use the original judgment."}
                ],
            },
        )
        assert digested.status_code == 200, digested.text
        payload = digested.json()
        assert payload["project"]["digest"]["logic_outline"][0]["id"] == "logic-1"
        assert payload["project"]["phase"] == "phase_2_blueprint"
        assert payload["project"]["updated_at"] != second_version
        supplementary_entries = [
            row
            for row in payload["digest"]["source_manifest"]
            if row["source_type"] == "supplementary_material"
        ]
        assert len(supplementary_entries) == 1
        assert supplementary_entries[0]["locator"] == "supplementary_materials/1"
        assert supplementary_entries[0]["sha256"]
        assert supplementary_entries[0]["source_id"].startswith("supplementary-")

        reread = integration_client.get(f"{BASE}/projects/{card}")
        assert reread.status_code == 200
        assert reread.json()["project"]["digest"] == payload["digest"]

        brainstormed = integration_client.post(
            f"{BASE}/projects/{card}/phase2/brainstorm",
            json={"expected_updated_at": payload["project"]["updated_at"]},
        )
        assert brainstormed.status_code == 200, brainstormed.text
        brainstorm_payload = brainstormed.json()
        assert [row["kind"] for row in brainstorm_payload["cards"]] == [
            "title",
            "stance",
            "case_or_subject",
            "conflict_closure",
        ]

        decisions = integration_client.put(
            f"{BASE}/projects/{card}/phase2/decisions",
            json={
                "expected_updated_at": brainstorm_payload["project"]["updated_at"],
                "decisions": [
                    {"card_id": row["id"], "selected_option_id": f"{row['id']}-1"}
                    for row in brainstorm_payload["cards"]
                ],
                "budget_adjustments": [
                    {"section_id": "body-1", "min_chars": 10, "adjusted_at": TS1}
                ],
            },
        )
        assert decisions.status_code == 200, decisions.text
        decided_project = decisions.json()["project"]
        assert decided_project["budget"] is not None
        assert len(decided_project["budget"]["manual_adjustments"]) == 1
        assert decided_project["budget"]["manual_adjustments"][0]["section_id"] == "body-1"
        assert all(row["decision"] is not None for row in decided_project["brainstorm_cards"])

        unconfirmed = integration_client.post(
            f"{BASE}/projects/{card}/gates/gate1/lock",
            json={
                "expected_updated_at": decided_project["updated_at"],
                "confirmed": False,
            },
        )
        assert unconfirmed.status_code == 400
        assert unconfirmed.json()["detail"]["confirmation_required"] is True

        locked = integration_client.post(
            f"{BASE}/projects/{card}/gates/gate1/lock",
            json={
                "expected_updated_at": decided_project["updated_at"],
                "confirmed": True,
            },
        )
        assert locked.status_code == 200, locked.text
        assert locked.json()["locked"] is True
        assert locked.json()["project"]["phase"] == "phase_34_verify_draft"

        blocked_digest = integration_client.post(
            f"{BASE}/projects/{card}/phase01/digest",
            json={"expected_updated_at": locked.json()["project"]["updated_at"]},
        )
        assert blocked_digest.status_code == 400
        assert blocked_digest.json()["detail"]["reason"] == "gate1_locked"

        unlocked = integration_client.post(
            f"{BASE}/projects/{card}/gates/gate1/unlock",
            json={
                "expected_updated_at": locked.json()["project"]["updated_at"],
                "reason": "Revise the verified blueprint.",
            },
        )
        assert unlocked.status_code == 200, unlocked.text
        assert unlocked.json()["downstream_state"] == "needs_refresh"
        assert unlocked.json()["project"]["phase"] == "phase_2_blueprint"

        invalidated_by_sample = integration_client.post(
            f"{BASE}/projects/{card}/samples",
            data={
                "classification": "class_a_handwritten",
                "expected_updated_at": unlocked.json()["project"]["updated_at"],
            },
            files={
                "file": ("second.txt", "其次，作者继续核对原始材料。".encode("utf-8"), "text/plain")
            },
        )
        assert invalidated_by_sample.status_code == 200, invalidated_by_sample.text
        invalidated_project = invalidated_by_sample.json()["project"]
        assert invalidated_project["phase"] == "phase_2_blueprint"
        assert invalidated_project["digest"] is not None
        assert invalidated_project["brainstorm_cards"] != []
        assert invalidated_project["budget"] is not None
        assert invalidated_project["checklist"] is not None

    assert prompts
    supplementary = prompts[0]["assignment_prompt"]["supplementary_materials"]
    assert supplementary[0]["label"] == "Teacher note"
    assert supplementary[0]["text"] == "Use the original judgment."


def test_gate_lock_requires_a_json_boolean_confirmation(client, monkeypatch) -> None:
    monkeypatch.setattr(
        router_module,
        "mutate_project",
        lambda *args, **kwargs: pytest.fail("service must not run"),
    )

    response = client.post(
        f"{BASE}/projects/task-1/gates/gate1/lock",
        json={"expected_updated_at": TS1, "confirmed": "true"},
    )

    assert response.status_code == 422


def test_config_rejects_explicit_null_patch_values(client, monkeypatch) -> None:
    monkeypatch.setattr(
        router_module,
        "mutate_project",
        lambda *args, **kwargs: pytest.fail("service must not run"),
    )

    response = client.patch(
        f"{BASE}/projects/task-1/config",
        json={"expected_updated_at": TS1, "target_pages": None},
    )

    assert response.status_code == 422


def test_locked_gate_allows_nondestructive_sample_refresh_at_router(client, monkeypatch) -> None:
    monkeypatch.setattr(
        router_module, "load_project", lambda task_id, workspace_id: _locked_project()
    )
    monkeypatch.setattr(
        router_module,
        "add_sample",
        lambda *args, **kwargs: _locked_project().model_copy(update={"updated_at": TS2}),
    )

    upload = client.post(
        f"{BASE}/projects/task-1/samples",
        data={"classification": "class_a_handwritten", "expected_updated_at": TS1},
        files={"file": ("handwritten.txt", b"sample", "text/plain")},
    )

    assert upload.status_code == 200, upload.text
    assert upload.json()["project"]["updated_at"] == TS2


def test_unexpected_errors_are_sanitized_with_a_trace_id(client, monkeypatch, caplog) -> None:
    from deeptutor.logging.formatters import ConsoleFormatter, JsonlFormatter

    private_path = "/Users/user/private/draft.sqlite"
    marker = "private sqlite layout exploded"

    def broken(task_id, workspace_id):
        raise RuntimeError(f"{marker} at {private_path}")

    monkeypatch.setattr(router_module, "load_project", broken)

    with caplog.at_level("ERROR", logger="deeptutor.api.routers.writing_workbench"):
        response = client.get(f"{BASE}/projects/task-1")

    assert response.status_code == 500
    detail = response.json()["detail"]
    assert detail["reason"] == "internal_error"
    assert detail["message"] == "An unexpected writing-workbench error occurred."
    assert isinstance(detail["trace_id"], str) and len(detail["trace_id"]) == 32
    (record,) = [r for r in caplog.records if detail["trace_id"] in r.getMessage()]
    for output in (
        response.text,
        ConsoleFormatter().format(record),
        JsonlFormatter().format(record),
    ):
        assert detail["trace_id"] in output
        assert marker not in output and private_path not in output
    assert record.exc_info is None
    assert "RuntimeError" in record.getMessage()
    assert "broken" in record.getMessage()


@pytest.mark.asyncio
async def test_upload_cleanup_does_not_log_raw_errors(monkeypatch, caplog) -> None:
    async def broken_close():
        raise OSError("private upload path")

    upload = router_module.StarletteUploadFile(io.BytesIO())
    monkeypatch.setattr(upload, "close", broken_close)

    async def form():
        return {"unexpected": upload}

    request = SimpleNamespace(
        form=form, headers={"content-type": "multipart/form-data", "content-length": "1"}
    )
    with caplog.at_level("WARNING", logger=router_module.__name__):
        await router_module._close_multipart_uploads(request, upload)
        with pytest.raises(router_module.HTTPException) as caught:
            await router_module._validate_single_word_pdf_form(request)
    assert caught.value.status_code == 400
    assert "private upload path" not in caplog.text
    assert caplog.text.count("OSError") == 2


def test_expected_timestamp_is_validated_in_form_and_query_parameters(client) -> None:
    upload = client.post(
        f"{BASE}/projects/task-1/samples",
        data={"classification": "class_a_handwritten", "expected_updated_at": "not-a-date"},
        files={"file": ("handwritten.txt", b"sample", "text/plain")},
    )
    delete = client.delete(
        f"{BASE}/projects/task-1/samples/sample-1",
        params={"expected_updated_at": "not-a-date"},
    )

    assert upload.status_code == 422
    assert delete.status_code == 422


def test_digest_propagates_library_and_material_domain_statuses(client, monkeypatch) -> None:
    from deeptutor.services.course_materials import MaterialConflictError
    from deeptutor.services.study_library import LibraryAccessError, LibraryNotFoundError

    cases = [
        (LibraryNotFoundError("missing"), 404, "library_not_found"),
        (LibraryAccessError("denied"), 403, "library_access_denied"),
        (MaterialConflictError("stale"), 409, "source_material_conflict"),
    ]
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: _project())
    for error, expected_status, expected_reason in cases:

        async def broken(*args, **kwargs):
            raise error

        monkeypatch.setattr(router_module, "generate_digest", broken)
        response = client.post(
            f"{BASE}/projects/task-1/phase01/digest",
            json={"expected_updated_at": TS1},
        )
        assert response.status_code == expected_status
        assert response.json()["detail"]["reason"] == expected_reason


def test_digest_preserves_storage_error_hidden_inside_source_failure(client, monkeypatch) -> None:
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: _project())

    def read_sample(*args, **kwargs):
        raise WritingWorkbenchError("sample_integrity_error", 500, "The stored sample is damaged.")

    async def broken(project, *, sample_reader, supplementary_materials):
        try:
            sample_reader(project, _sample())
        except Exception as exc:
            raise DigestSourceError("Sample could not be read.") from exc
        raise AssertionError("sample read should fail")

    monkeypatch.setattr(router_module, "read_sample_bytes", read_sample)
    monkeypatch.setattr(router_module, "generate_digest", broken)

    response = client.post(
        f"{BASE}/projects/task-1/phase01/digest",
        json={"expected_updated_at": TS1},
    )

    assert response.status_code == 500
    assert response.json()["detail"]["reason"] == "sample_integrity_error"


def test_brainstorm_model_schema_failures_are_sanitized_422(client, monkeypatch) -> None:
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: _project())

    async def broken(project):
        raise WritingBlueprintError(
            "brainstorm_card_kinds_mismatch",
            "raw model internals should not be returned",
            field="cards.kind",
        )

    monkeypatch.setattr(router_module, "generate_brainstorm_cards", broken)

    response = client.post(
        f"{BASE}/projects/task-1/phase2/brainstorm",
        json={"expected_updated_at": TS1},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["reason"] == "model_response_invalid"
    assert "raw model internals" not in response.text


def test_sample_upload_requires_exactly_one_file_and_no_extra_form_parts(
    client, monkeypatch
) -> None:
    monkeypatch.setattr(
        router_module,
        "add_sample",
        lambda *args, **kwargs: pytest.fail("storage must not run"),
    )

    extra = client.post(
        f"{BASE}/projects/task-1/samples",
        data={
            "classification": "class_a_handwritten",
            "expected_updated_at": TS1,
            "workspace_id": "client-supplied",
        },
        files={"file": ("handwritten.txt", b"sample", "text/plain")},
    )
    multiple = client.post(
        f"{BASE}/projects/task-1/samples",
        data={"classification": "class_a_handwritten", "expected_updated_at": TS1},
        files=[
            ("file", ("one.txt", b"one", "text/plain")),
            ("file", ("two.txt", b"two", "text/plain")),
        ],
    )

    assert extra.status_code == 400
    assert extra.json()["detail"]["reason"] == "invalid_multipart_form"
    assert multiple.status_code == 400
    assert multiple.json()["detail"]["reason"] == "invalid_multipart_form"


@pytest.mark.parametrize(
    ("error", "status", "reason"),
    [
        (
            WritingWorkbenchError(
                "project_not_found",
                404,
                "No writing project exists for this task.",
                details={"task_id": "task-1", "error": "internal details"},
            ),
            404,
            "project_not_found",
        ),
        (
            WritingWorkbenchError(
                "project_workspace_mismatch",
                403,
                "This writing project belongs to a different workspace.",
            ),
            403,
            "project_workspace_mismatch",
        ),
        (
            WritingWorkbenchError(
                "insecure_path",
                400,
                "The writing storage path leaves its workspace root.",
            ),
            400,
            "insecure_path",
        ),
    ],
)
def test_storage_domain_errors_map_to_machine_readable_statuses(
    client, monkeypatch, error: WritingWorkbenchError, status: int, reason: str
) -> None:
    def broken(task_id, workspace_id):
        raise error

    monkeypatch.setattr(router_module, "load_project", broken)

    response = client.get(f"{BASE}/projects/task-1")

    assert response.status_code == status
    detail = response.json()["detail"]
    assert detail["reason"] == reason
    assert detail["message"]
    assert "internal details" not in response.text
    if reason == "project_not_found":
        assert detail["details"] == {"task_id": "task-1"}


def _project_with_downstream_artifacts() -> WritingProject:
    from deeptutor.services.writing_workbench.phase2_blueprint import (
        build_character_budget,
        build_verification_checklist,
    )

    project = _project(
        digest=_digest(),
        brainstorm_cards=[_card()],
        phase=WritingPhase.PHASE_2_BLUEPRINT,
    )
    project.budget = build_character_budget(project)
    project.checklist = build_verification_checklist(project, project.budget)
    return project


def test_config_content_changes_clear_digest_and_all_downstream_artifacts(
    client, monkeypatch
) -> None:
    stored = _project_with_downstream_artifacts()

    def fake_mutate(task_id, workspace_id, expected_updated_at, mutator):
        return mutator(stored).model_copy(update={"updated_at": TS2})

    monkeypatch.setattr(router_module, "mutate_project", fake_mutate)

    response = client.patch(
        f"{BASE}/projects/task-1/config",
        json={"expected_updated_at": TS1, "assignment_prompt": "Use a different original case."},
    )

    assert response.status_code == 200
    project = response.json()["project"]
    assert project["phase"] == "phase_01_digest"
    assert project["digest"] is None
    assert project["brainstorm_cards"] == []
    assert project["budget"] is None
    assert project["checklist"] == []


@pytest.mark.parametrize(
    ("payload_patch", "change_layout"),
    [
        ({"target_pages": 9}, False),
        ({}, True),
    ],
)
def test_config_target_and_layout_only_changes_preserve_digest_and_cards(
    client, monkeypatch, payload_patch: dict, change_layout: bool
) -> None:
    stored = _project_with_downstream_artifacts()
    digest_before = stored.digest
    cards_before = list(stored.brainstorm_cards)

    def fake_mutate(task_id, workspace_id, expected_updated_at, mutator):
        return mutator(stored).model_copy(update={"updated_at": TS2})

    monkeypatch.setattr(router_module, "mutate_project", fake_mutate)
    payload = {"expected_updated_at": TS1, **payload_patch}
    if change_layout:
        layout = stored.layout.model_dump(mode="json")
        layout["chars_per_page_min"] = max(1, layout["chars_per_page_min"] - 1)
        payload["layout"] = layout

    response = client.patch(f"{BASE}/projects/task-1/config", json=payload)

    assert response.status_code == 200, response.text
    project = response.json()["project"]
    assert project["phase"] == "phase_2_blueprint"
    assert project["digest"] == digest_before.model_dump(mode="json")
    assert project["brainstorm_cards"] == [card.model_dump(mode="json") for card in cards_before]
    assert project["budget"] is None
    assert project["checklist"] == []


def test_digest_regeneration_clears_brainstorm_budget_and_checklist(client, monkeypatch) -> None:
    project = _project_with_downstream_artifacts()
    digest = _digest()
    seen = {}
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)

    async def fake_generate(received_project, *, sample_reader, supplementary_materials):
        return digest

    def fake_save(candidate, *, expected_updated_at, workspace_id):
        seen["candidate"] = candidate
        return candidate

    monkeypatch.setattr(router_module, "generate_digest", fake_generate)
    monkeypatch.setattr(router_module, "save_project", fake_save)

    response = client.post(
        f"{BASE}/projects/task-1/phase01/digest",
        json={"expected_updated_at": TS1},
    )

    assert response.status_code == 200
    candidate = seen["candidate"]
    assert candidate.digest == digest
    assert candidate.phase == WritingPhase.PHASE_2_BLUEPRINT
    assert candidate.brainstorm_cards == []
    assert candidate.budget is None
    assert candidate.checklist == []


def test_brainstorm_regeneration_clears_budget_and_checklist(client, monkeypatch) -> None:
    project = _project_with_downstream_artifacts()
    cards = [_card()]
    seen = {}
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)

    async def fake_generate(received_project):
        return cards

    def fake_save(candidate, *, expected_updated_at, workspace_id):
        seen["candidate"] = candidate
        return candidate

    monkeypatch.setattr(router_module, "generate_brainstorm_cards", fake_generate)
    monkeypatch.setattr(router_module, "save_project", fake_save)

    response = client.post(
        f"{BASE}/projects/task-1/phase2/brainstorm",
        json={"expected_updated_at": TS1},
    )

    assert response.status_code == 200
    candidate = seen["candidate"]
    assert candidate.brainstorm_cards == cards
    assert candidate.budget is None
    assert candidate.checklist == []


def test_decisions_pass_budget_adjustments_when_service_signature_supports_them(
    client, monkeypatch
) -> None:
    project = _project(digest=_digest(), brainstorm_cards=[_card()])
    seen = {}
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)

    def fake_decisions(received_project, submissions, *, budget_adjustments):
        seen["budget_adjustments"] = budget_adjustments
        return received_project.model_copy(deep=True)

    monkeypatch.setattr(router_module, "save_brainstorm_decisions", fake_decisions)
    monkeypatch.setattr(router_module, "save_project", lambda candidate, **kwargs: candidate)

    response = client.put(
        f"{BASE}/projects/task-1/phase2/decisions",
        json={
            "expected_updated_at": TS1,
            "decisions": [{"card_id": "title", "selected_option_id": "title-1"}],
            "budget_adjustments": [{"section_id": "body-1", "min_chars": 10, "adjusted_at": TS1}],
        },
    )

    assert response.status_code == 200
    assert seen["budget_adjustments"] == [
        ManualBudgetAdjustment(section_id="body-1", min_chars=10, adjusted_at=TS1)
    ]


def test_narrowed_source_kinds_reject_legacy_knowledge_base_refs(client, monkeypatch) -> None:
    monkeypatch.setattr(
        router_module,
        "init_project",
        lambda *args, **kwargs: pytest.fail("service must not run"),
    )
    source = {
        "kind": "knowledge_base",
        "library_id": "course:law",
        "source_key": "kb:1",
    }

    response = client.post(
        f"{BASE}/projects/task-1/init",
        json={"assignment_prompt": ASSIGNMENT, "selected_sources": [source]},
    )

    assert response.status_code == 422


def test_narrowed_source_kinds_accept_course_material_and_web_link(client, monkeypatch) -> None:
    seen = {}

    def fake_init(request):
        seen["request"] = request
        return InitWritingProjectResponse(project=_project(), created=True)

    monkeypatch.setattr(router_module, "init_project", fake_init)
    sources = [
        {"kind": "course_material", "library_id": "course:law", "source_key": "material:1"},
        {"kind": "web_link", "library_id": "course:law", "source_key": "link:1"},
    ]

    response = client.post(
        f"{BASE}/projects/task-1/init",
        json={"assignment_prompt": ASSIGNMENT, "selected_sources": sources},
    )

    assert response.status_code == 200
    assert [row.kind for row in seen["request"].selected_sources] == [
        "course_material",
        "web_link",
    ]


def test_gate1_lock_when_already_locked_is_409(client, monkeypatch) -> None:
    def fake_mutate(task_id, workspace_id, expected_updated_at, mutator):
        return mutator(_locked_project())

    monkeypatch.setattr(router_module, "mutate_project", fake_mutate)

    response = client.post(
        f"{BASE}/projects/task-1/gates/gate1/lock",
        json={"expected_updated_at": TS1, "confirmed": True},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["reason"] == "gate1_already_locked"


def test_gate1_unlock_when_not_locked_is_409(client, monkeypatch) -> None:
    def fake_mutate(task_id, workspace_id, expected_updated_at, mutator):
        return mutator(_project())

    monkeypatch.setattr(router_module, "mutate_project", fake_mutate)

    response = client.post(
        f"{BASE}/projects/task-1/gates/gate1/unlock",
        json={"expected_updated_at": TS1, "reason": "Rework"},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["reason"] == "gate1_not_locked"


def _saved(candidate, *, expected_updated_at, workspace_id):
    assert expected_updated_at == TS1
    assert workspace_id == ""
    return candidate.model_copy(update={"updated_at": TS2})


def _auto_coverage() -> AutoVerificationCoverage:
    return AutoVerificationCoverage(
        complete=True,
        segment_limit=20,
        segment_character_limit=3000,
        total_segment_count=0,
        included_segment_count=0,
        omitted_segment_count=0,
        truncated_segment_count=0,
        items_excluded_by_segment_limit=0,
        items_partially_covered_by_segment_limit=0,
        items_without_source_segments=0,
    )


def test_phase34_auto_verify_happy_path_injects_identity_and_saves(client, monkeypatch) -> None:
    project = _phase34_project()
    seen = {}
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)

    def fake_auto_verify(received, *, allow_web_search=False, item_ids=None):
        seen["service"] = (received, allow_web_search, item_ids)
        return received.model_copy(deep=True), _auto_coverage()

    monkeypatch.setattr(router_module, "auto_verify_checklist", fake_auto_verify)
    monkeypatch.setattr(router_module, "save_project", _saved)

    response = client.post(
        f"{BASE}/projects/task-1/phase34/verify/auto",
        json={"expected_updated_at": TS1, "allow_web_search": True, "item_ids": ["check-1"]},
    )

    assert response.status_code == 200, response.text
    assert seen["service"] == (project, True, ["check-1"])
    assert response.json()["project"]["updated_at"] == TS2
    assert [row["id"] for row in response.json()["items"]] == ["check-1"]
    assert response.json()["coverage"]["complete"] is True


def test_phase34_manual_checklist_update_uses_path_item_and_mutation_seam(
    client, monkeypatch
) -> None:
    project = _phase34_project()
    seen = {}

    def fake_update(stored, item_id, **kwargs):
        seen["update"] = (stored, item_id, kwargs)
        updated = stored.model_copy(deep=True)
        updated.checklist[0].state = VerificationState.SECONDARY_CITED
        updated.checklist[0].secondary_source_note = kwargs["secondary_source_note"]
        return updated

    def fake_mutate(task_id, workspace_id, expected_updated_at, mutator):
        seen["mutation"] = (task_id, workspace_id, expected_updated_at)
        return mutator(project).model_copy(update={"updated_at": TS2})

    monkeypatch.setattr(router_module, "update_checklist_item", fake_update)
    monkeypatch.setattr(router_module, "mutate_project", fake_mutate)

    response = client.put(
        f"{BASE}/projects/task-1/phase34/checklist/check-1",
        json={
            "expected_updated_at": TS1,
            "target_state": "secondary_cited",
            "secondary_source_note": "转引自课堂讲义，原始裁判文书无法取得。",
            "secondary_confirmed": True,
        },
    )

    assert response.status_code == 200, response.text
    assert seen["mutation"] == ("task-1", "", TS1)
    assert seen["update"][1] == "check-1"
    assert seen["update"][2]["secondary_confirmed"] is True
    assert response.json()["item"]["state"] == "secondary_cited"


def test_phase34_draft_generation_happy_path_uses_scoped_async_service_then_save(
    client, monkeypatch
) -> None:
    project = _phase34_project(with_draft=False)
    report = FootnoteConsistencyReport()
    seen = {}
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)

    async def fake_generate(received, *, section_ids=None):
        seen["service"] = (received, section_ids)
        candidate = received.model_copy(deep=True)
        candidate.section_drafts = [_section_draft("生成的正文。")]
        return candidate, report

    monkeypatch.setattr(router_module, "generate_section_drafts", fake_generate)
    monkeypatch.setattr(router_module, "save_project", _saved)

    response = client.post(
        f"{BASE}/projects/task-1/phase34/draft",
        json={"expected_updated_at": TS1, "section_ids": ["body-1"]},
    )

    assert response.status_code == 200, response.text
    assert seen["service"] == (project, ["body-1"])
    assert response.json()["drafts"][0]["markdown"] == "生成的正文。"
    assert response.json()["footnote_report"]["valid"] is True


def test_phase34_section_edit_happy_path_uses_path_section_and_returns_report(
    client, monkeypatch
) -> None:
    project = _phase34_project()
    footnote = FootnoteEntry(
        id="note-1",
        number=1,
        text="原始条文第一页。",
        checklist_item_id=None,
        citation_kind=CitationKind.PRIMARY,
    )
    report = FootnoteConsistencyReport(per_section_distribution={"body-1": 1})
    seen = {}

    def fake_update_section(stored, section_id, markdown, footnotes):
        seen["service"] = (stored, section_id, markdown, list(footnotes))
        candidate = stored.model_copy(deep=True)
        candidate.section_drafts = [
            _section_draft(markdown).model_copy(update={"footnote_ids": ["note-1"]})
        ]
        candidate.footnotes = list(footnotes)
        return candidate, report

    def fake_mutate(task_id, workspace_id, expected_updated_at, mutator):
        seen["mutation"] = (task_id, workspace_id, expected_updated_at)
        return mutator(project).model_copy(update={"updated_at": TS2})

    monkeypatch.setattr(router_module, "update_section_draft", fake_update_section)
    monkeypatch.setattr(router_module, "mutate_project", fake_mutate)

    response = client.put(
        f"{BASE}/projects/task-1/phase34/sections/body-1",
        json={
            "expected_updated_at": TS1,
            "markdown": "人工修订正文。[^note-1]",
            "footnotes": [footnote.model_dump(mode="json")],
        },
    )

    assert response.status_code == 200, response.text
    assert seen["mutation"] == ("task-1", "", TS1)
    assert seen["service"][1] == "body-1"
    assert seen["service"][3] == [footnote]
    assert response.json()["draft"]["footnote_ids"] == ["note-1"]
    assert response.json()["footnote_report"]["per_section_distribution"] == {"body-1": 1}


def test_gate2_lock_and_unlock_happy_paths_return_final_contracts(client, monkeypatch) -> None:
    calls = {}

    def fake_lock(stored, *, confirmed):
        calls["confirmed"] = confirmed
        return _phase5_project()

    def fake_unlock(stored, reason=""):
        calls["reason"] = reason
        unlocked = _phase5_project().model_copy(deep=True)
        unlocked.gates[GateId.GATE2] = GateRecord(
            id=GateId.GATE2,
            state=GateState.UNLOCKED,
            unlocked_at=TS2,
            unlock_reason=reason,
            downstream_state=GateDownstreamState.NEEDS_REFRESH,
        )
        unlocked.phase = WritingPhase.PHASE_34_VERIFY_DRAFT
        return unlocked

    def fake_mutate_lock(task_id, workspace_id, expected_updated_at, mutator):
        return mutator(_phase34_project()).model_copy(update={"updated_at": TS2})

    def fake_mutate_unlock(task_id, workspace_id, expected_updated_at, mutator):
        return mutator(_phase5_project()).model_copy(update={"updated_at": TS2})

    monkeypatch.setattr(router_module, "lock_gate2", fake_lock)
    monkeypatch.setattr(router_module, "unlock_gate2", fake_unlock)
    monkeypatch.setattr(router_module, "mutate_project", fake_mutate_lock)
    locked = client.post(
        f"{BASE}/projects/task-1/gates/gate2/lock",
        json={"expected_updated_at": TS1, "confirmed": True},
    )

    assert locked.status_code == 200, locked.text
    assert calls["confirmed"] is True
    assert locked.json()["locked"] is True
    assert locked.json()["gate"]["id"] == "gate2"
    assert locked.json()["missing_reasons"] == []

    monkeypatch.setattr(router_module, "mutate_project", fake_mutate_unlock)
    unlocked = client.post(
        f"{BASE}/projects/task-1/gates/gate2/unlock",
        json={"expected_updated_at": TS1, "reason": "改正文"},
    )

    assert unlocked.status_code == 200, unlocked.text
    assert calls["reason"] == "改正文"
    assert unlocked.json()["gate"]["state"] == "unlocked"
    assert unlocked.json()["downstream_state"] == "needs_refresh"


def test_gate2_lock_route_accepts_long_document_and_persists_bounded_board_snapshot(
    client, monkeypatch, tmp_path
) -> None:
    store = TaskBoardStore(tmp_path / "tasks.sqlite")
    monkeypatch.setattr(phase34_verify_draft, "get_task_board_store", lambda *args, **kwargs: store)

    from contextlib import contextmanager

    @contextmanager
    def fake_workspace_context(workspace_id: str):
        yield SimpleNamespace(workspace_id=workspace_id, archived=False)

    monkeypatch.setattr(phase34_verify_draft, "workspace_context", fake_workspace_context)
    created = store.create(
        CreateCard(title="100 页法学论文", kind="coursework", workspace_id="study-workspace")
    )
    task_id = created.created_card_id
    project = _long_project(task_id)

    def fake_mutate(task_id_arg, workspace_id, expected_updated_at, mutator):
        assert (task_id_arg, workspace_id, expected_updated_at) == (task_id, "", TS1)
        return mutator(project)

    monkeypatch.setattr(router_module, "mutate_project", fake_mutate)

    response = client.post(
        f"{BASE}/projects/{task_id}/gates/gate2/lock",
        json={"expected_updated_at": TS1, "confirmed": True},
    )

    assert response.status_code == 200, response.text
    assert response.json()["locked"] is True
    assert response.json()["gate"]["state"] == "locked"
    full_markdown = assemble_full_markdown(project)
    artifact = store.card(task_id).artifact
    assert len(full_markdown) > 81_930
    assert len(artifact) <= TASK_BOARD_ARTIFACT_MAX_CHARS
    assert artifact != full_markdown
    assert hashlib.sha256(full_markdown.encode("utf-8")).hexdigest() in artifact
    assert "完整全文与全部脚注保存在 6 阶段写作工作台" in artifact


def test_phase5_scan_polish_and_apply_happy_paths(client, monkeypatch) -> None:
    project = _phase5_project()
    finding = StyleScanFinding(
        section_id="body-1",
        paragraph_index=0,
        category=StyleScanCategory.META_NARRATION,
        pattern="本文将",
        matched_text="本文将",
        suggestion="直接陈述论点。",
    )
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)
    monkeypatch.setattr(router_module, "scan_draft_style", lambda received: [finding])

    scanned = client.post(f"{BASE}/projects/task-1/phase5/scan")

    assert scanned.status_code == 200, scanned.text
    assert scanned.json()["findings"][0]["category"] == "meta_narration"

    run = _polish_run()

    async def fake_polish(received):
        candidate = received.model_copy(deep=True)
        candidate.polish_run = run
        return candidate

    monkeypatch.setattr(router_module, "run_voice_clarity_polish", fake_polish)
    monkeypatch.setattr(router_module, "save_project", _saved)
    polished = client.post(
        f"{BASE}/projects/task-1/phase5/polish",
        json={"expected_updated_at": TS1},
    )

    assert polished.status_code == 200, polished.text
    assert polished.json()["polish_run"]["paragraphs"][0]["decision"] == "pending"

    def fake_apply(stored, submissions, *, advance_to_layout=True):
        assert advance_to_layout is False
        candidate = stored.model_copy(deep=True)
        candidate.polish_run = _polish_run()
        paragraph = candidate.polish_run.paragraphs[0]
        candidate.polish_run.paragraphs[0] = paragraph.model_copy(
            update={"decision": PolishDecisionState.REJECT}
        )
        return candidate

    def fake_mutate(task_id, workspace_id, expected_updated_at, mutator):
        return mutator(project).model_copy(update={"updated_at": TS2})

    monkeypatch.setattr(router_module, "apply_polish_decisions", fake_apply)
    monkeypatch.setattr(router_module, "mutate_project", fake_mutate)
    applied = client.put(
        f"{BASE}/projects/task-1/phase5/apply",
        json={
            "expected_updated_at": TS1,
            "decisions": [{"section_id": "body-1", "paragraph_index": 0, "decision": "reject"}],
            "advance_to_layout": False,
        },
    )

    assert applied.status_code == 200, applied.text
    assert applied.json()["polish_run"]["paragraphs"][0]["decision"] == "reject"
    assert applied.json()["project"]["updated_at"] == TS2


def test_wave2_payloads_reject_client_supplied_server_identity(client, monkeypatch) -> None:
    monkeypatch.setattr(
        router_module,
        "load_project",
        lambda *args, **kwargs: pytest.fail("payload validation must happen first"),
    )
    cases = [
        (
            "post",
            "/projects/task-1/phase34/verify/auto",
            {"expected_updated_at": TS1, "workspace_id": "client"},
        ),
        (
            "put",
            "/projects/task-1/phase34/checklist/check-1",
            {
                "expected_updated_at": TS1,
                "target_state": "needs_human_check",
                "item_id": "client-item",
            },
        ),
        (
            "post",
            "/projects/task-1/phase34/draft",
            {"expected_updated_at": TS1, "task_id": "client-task"},
        ),
        (
            "put",
            "/projects/task-1/phase34/sections/body-1",
            {
                "expected_updated_at": TS1,
                "markdown": "正文",
                "footnotes": [],
                "section_id": "client-section",
            },
        ),
        (
            "post",
            "/projects/task-1/gates/gate2/lock",
            {"expected_updated_at": TS1, "confirmed": True, "workspace_id": "client"},
        ),
        (
            "post",
            "/projects/task-1/phase5/polish",
            {"expected_updated_at": TS1, "workspace_id": "client"},
        ),
    ]
    for method, suffix, body in cases:
        response = getattr(client, method)(f"{BASE}{suffix}", json=body)
        assert response.status_code == 422, (suffix, response.text)


def test_wave2_concurrency_failures_are_structured_409(client, monkeypatch) -> None:
    project = _phase34_project()
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)
    monkeypatch.setattr(
        router_module,
        "auto_verify_checklist",
        lambda received, **kwargs: (received.model_copy(deep=True), _auto_coverage()),
    )

    def stale_save(*args, **kwargs):
        raise WritingWorkbenchError("stale_project_version", 409, "Read the latest version first.")

    monkeypatch.setattr(router_module, "save_project", stale_save)
    save_based = client.post(
        f"{BASE}/projects/task-1/phase34/verify/auto",
        json={"expected_updated_at": TS1},
    )
    assert save_based.status_code == 409
    assert save_based.json()["detail"]["reason"] == "stale_project_version"

    def stale_mutate(*args, **kwargs):
        raise WritingWorkbenchError("stale_project_version", 409, "Read the latest version first.")

    monkeypatch.setattr(router_module, "mutate_project", stale_mutate)
    mutation_based = client.put(
        f"{BASE}/projects/task-1/phase34/checklist/check-1",
        json={"expected_updated_at": TS1, "target_state": "needs_human_check"},
    )
    assert mutation_based.status_code == 409
    assert mutation_based.json()["detail"]["reason"] == "stale_project_version"


def test_wave2_gate_order_and_state_conflicts_have_stable_statuses(client, monkeypatch) -> None:
    project = _phase34_project()
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)

    def gate1_missing(received, **kwargs):
        raise WritingVerifyDraftError("gate1_not_locked", "Lock Gate 1 first.", field="gates.gate1")

    monkeypatch.setattr(router_module, "auto_verify_checklist", gate1_missing)
    before_gate1 = client.post(
        f"{BASE}/projects/task-1/phase34/verify/auto",
        json={"expected_updated_at": TS1},
    )
    assert before_gate1.status_code == 400
    assert before_gate1.json()["detail"]["reason"] == "gate1_not_locked"

    def gate2_missing(received):
        raise WritingPolishError("gate2_not_locked", "Lock Gate 2 first.", field="gates.gate2")

    monkeypatch.setattr(router_module, "scan_draft_style", gate2_missing)
    before_gate2 = client.post(f"{BASE}/projects/task-1/phase5/scan")
    assert before_gate2.status_code == 400
    assert before_gate2.json()["detail"]["reason"] == "gate2_not_locked"

    def fake_mutate(task_id, workspace_id, expected_updated_at, mutator):
        return mutator(project)

    monkeypatch.setattr(router_module, "mutate_project", fake_mutate)

    def already_locked(stored, *, confirmed):
        raise WritingVerifyDraftError(
            "gate2_already_locked", "Already locked.", field="gates.gate2"
        )

    monkeypatch.setattr(router_module, "lock_gate2", already_locked)
    locked_conflict = client.post(
        f"{BASE}/projects/task-1/gates/gate2/lock",
        json={"expected_updated_at": TS1, "confirmed": True},
    )
    assert locked_conflict.status_code == 409
    assert locked_conflict.json()["detail"]["reason"] == "gate2_already_locked"

    def not_locked(stored, reason=""):
        raise WritingVerifyDraftError("gate2_not_locked", "Not locked.", field="gates.gate2")

    monkeypatch.setattr(router_module, "unlock_gate2", not_locked)
    unlock_conflict = client.post(
        f"{BASE}/projects/task-1/gates/gate2/unlock",
        json={"expected_updated_at": TS1, "reason": " revise "},
    )
    assert unlock_conflict.status_code == 409
    assert unlock_conflict.json()["detail"]["reason"] == "gate2_not_locked"

    def stale(stored, submissions, *, advance_to_layout=True):
        raise WritingPolishError(
            "stale_polish_run",
            "The polish run is stale; rerun voice-clarity polish before applying decisions.",
            field="polish_run.stale",
        )

    monkeypatch.setattr(router_module, "apply_polish_decisions", stale)
    stale_response = client.put(
        f"{BASE}/projects/task-1/phase5/apply",
        json={
            "expected_updated_at": TS1,
            "decisions": [{"section_id": "body-1", "paragraph_index": 0, "decision": "reject"}],
        },
    )
    assert stale_response.status_code == 409
    assert stale_response.json()["detail"]["reason"] == "stale_polish_run"


def test_wave2_domain_validation_errors_are_machine_readable(client, monkeypatch) -> None:
    project = _phase34_project()

    def fake_mutate(task_id, workspace_id, expected_updated_at, mutator):
        return mutator(project)

    monkeypatch.setattr(router_module, "mutate_project", fake_mutate)

    def insufficient(stored, item_id, **kwargs):
        raise WritingVerifyDraftError(
            "insufficient_primary_evidence",
            "Complete substantive human evidence first.",
            field="checklist.check-1.primary_details",
            missing_reasons=[
                GateMissingReason(
                    code="missing_primary_detail",
                    message="A verbatim excerpt is required.",
                    field="checklist.check-1.primary_details.verbatim_excerpt",
                )
            ],
        )

    monkeypatch.setattr(router_module, "update_checklist_item", insufficient)
    validation = client.put(
        f"{BASE}/projects/task-1/phase34/checklist/check-1",
        json={"expected_updated_at": TS1, "target_state": "verified_primary"},
    )

    assert validation.status_code == 400
    detail = validation.json()["detail"]
    assert detail["reason"] == "insufficient_primary_evidence"
    assert detail["message"] == "Complete substantive human evidence first."
    assert detail["missing_reasons"][0]["code"] == "missing_primary_detail"

    def malformed(stored, section_id, markdown, footnotes):
        raise WritingVerifyDraftError(
            "malformed_footnotes", "Footnotes conflict.", field="footnotes"
        )

    monkeypatch.setattr(router_module, "update_section_draft", malformed)
    malformed_response = client.put(
        f"{BASE}/projects/task-1/phase34/sections/body-1",
        json={"expected_updated_at": TS1, "markdown": "正文", "footnotes": []},
    )
    assert malformed_response.status_code == 400
    assert malformed_response.json()["detail"]["reason"] == "malformed_footnotes"

    def rejected(stored, *, confirmed):
        raise Gate2LockError(
            missing_reasons=[
                GateMissingReason(
                    code="confirmation_required",
                    message="Gate 2 requires explicit student confirmation.",
                    field="confirmed",
                )
            ],
            confirmation_required=True,
        )

    monkeypatch.setattr(router_module, "lock_gate2", rejected)
    gate_rejection = client.post(
        f"{BASE}/projects/task-1/gates/gate2/lock",
        json={"expected_updated_at": TS1, "confirmed": False},
    )
    assert gate_rejection.status_code == 400
    assert gate_rejection.json()["detail"]["reason"] == "gate2_lock_rejected"
    assert gate_rejection.json()["detail"]["confirmation_required"] is True


def test_wave2_path_entities_and_model_schema_failures_are_mapped(client, monkeypatch) -> None:
    project = _phase34_project()

    def fake_mutate(task_id, workspace_id, expected_updated_at, mutator):
        return mutator(project)

    monkeypatch.setattr(router_module, "mutate_project", fake_mutate)

    def unknown_item(stored, item_id, **kwargs):
        raise WritingVerifyDraftError(
            "unknown_checklist_item", "The item is absent.", field=f"checklist.{item_id}"
        )

    monkeypatch.setattr(router_module, "update_checklist_item", unknown_item)
    missing_item = client.put(
        f"{BASE}/projects/task-1/phase34/checklist/missing",
        json={"expected_updated_at": TS1, "target_state": "needs_human_check"},
    )
    assert missing_item.status_code == 404
    assert missing_item.json()["detail"]["reason"] == "unknown_checklist_item"

    def unknown_section(stored, section_id, markdown, footnotes):
        raise WritingVerifyDraftError(
            "unknown_section_id", "The section is absent.", field="section_id"
        )

    monkeypatch.setattr(router_module, "update_section_draft", unknown_section)
    missing_section = client.put(
        f"{BASE}/projects/task-1/phase34/sections/missing",
        json={"expected_updated_at": TS1, "markdown": "正文", "footnotes": []},
    )
    assert missing_section.status_code == 404
    assert missing_section.json()["detail"]["reason"] == "unknown_section_id"

    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)

    async def invalid_model(received, *, section_ids=None):
        raise WritingVerifyDraftError(
            "invalid_section_payload",
            "model returned private schema detail",
            field="section_payload",
        )

    monkeypatch.setattr(router_module, "generate_section_drafts", invalid_model)
    invalid = client.post(
        f"{BASE}/projects/task-1/phase34/draft",
        json={"expected_updated_at": TS1},
    )
    assert invalid.status_code == 422
    assert invalid.json()["detail"]["reason"] == "model_response_invalid"
    assert "private schema detail" not in invalid.text

    async def invalid_polish_model(received):
        raise WritingPolishError(
            "invalid_polish_payload",
            "polish model returned private schema detail",
            field="paragraphs",
        )

    monkeypatch.setattr(router_module, "run_voice_clarity_polish", invalid_polish_model)
    invalid_polish = client.post(
        f"{BASE}/projects/task-1/phase5/polish",
        json={"expected_updated_at": TS1},
    )
    assert invalid_polish.status_code == 422
    assert invalid_polish.json()["detail"]["reason"] == "model_response_invalid"
    assert "private schema detail" not in invalid_polish.text


def test_sample_add_and_delete_are_allowed_after_gate1_lock(client, monkeypatch) -> None:
    project = _phase34_project()
    calls = {}
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)

    def fake_add(*args):
        calls["add"] = args
        return project.model_copy(update={"updated_at": TS2})

    def fake_delete(*args):
        calls["delete"] = args
        return project.model_copy(update={"updated_at": TS2})

    monkeypatch.setattr(router_module, "add_sample", fake_add)
    monkeypatch.setattr(router_module, "delete_sample", fake_delete)

    uploaded = client.post(
        f"{BASE}/projects/task-1/samples",
        data={"classification": "class_a_handwritten", "expected_updated_at": TS1},
        files={"file": ("handwritten.txt", b"new sample text", "text/plain")},
    )
    deleted = client.delete(
        f"{BASE}/projects/task-1/samples/sample-1",
        params={"expected_updated_at": TS1},
    )

    assert uploaded.status_code == 200, uploaded.text
    assert deleted.status_code == 200, deleted.text
    assert calls["add"][:2] == ("task-1", "")
    assert calls["delete"] == ("task-1", "", "sample-1", TS1)


def test_gate2_lock_real_service_writes_task_board_snapshot(client, monkeypatch, tmp_path) -> None:
    from contextlib import contextmanager

    from deeptutor.services.task_board import CreateCard, TaskBoardStore
    from deeptutor.services.writing_workbench import phase34_verify_draft

    store = TaskBoardStore(tmp_path / "tasks.sqlite")
    task_id = store.create(
        CreateCard(title="写作", kind="coursework", workspace_id="")
    ).created_card_id
    project = _phase34_project(
        task_id=task_id,
        checklist=[_checklist_item(state=VerificationState.SECONDARY_CITED)],
    )
    monkeypatch.setattr(phase34_verify_draft, "get_task_board_store", lambda *args, **kwargs: store)

    @contextmanager
    def fake_workspace_context(workspace_id):
        yield SimpleNamespace(workspace_id=workspace_id, archived=False)

    monkeypatch.setattr(phase34_verify_draft, "workspace_context", fake_workspace_context)

    def fake_mutate(received_task_id, workspace_id, expected_updated_at, mutator):
        assert (received_task_id, workspace_id, expected_updated_at) == (task_id, "", TS1)
        return mutator(project).model_copy(update={"updated_at": TS2})

    monkeypatch.setattr(router_module, "mutate_project", fake_mutate)

    response = client.post(
        f"{BASE}/projects/{task_id}/gates/gate2/lock",
        json={"expected_updated_at": TS1, "confirmed": True},
    )

    assert response.status_code == 200, response.text
    assert response.json()["locked"] is True
    assert "正文第一段。" in store.card(task_id).artifact
    versions = store.artifact_versions(task_id).items
    assert len(versions) == 1
    assert versions[0].origin == "agent_confirmed"


def test_gate2_task_board_sync_failure_aborts_the_mutation(client, monkeypatch) -> None:
    project = _phase34_project(checklist=[_checklist_item(state=VerificationState.SECONDARY_CITED)])
    persisted = []

    def sync_failure(stored, *, confirmed):
        raise WritingVerifyDraftError(
            "task_not_found",
            "The coursework task is unavailable for artifact sync.",
            field="task_id",
        )

    def fake_mutate(task_id, workspace_id, expected_updated_at, mutator):
        candidate = mutator(project)
        persisted.append(candidate)
        return candidate

    monkeypatch.setattr(router_module, "lock_gate2", sync_failure)
    monkeypatch.setattr(router_module, "mutate_project", fake_mutate)

    response = client.post(
        f"{BASE}/projects/task-1/gates/gate2/lock",
        json={"expected_updated_at": TS1, "confirmed": True},
    )

    assert response.status_code == 404
    assert response.json()["detail"]["reason"] == "task_not_found"
    assert persisted == []


def _layout_export() -> DocxExportRecord:
    return DocxExportRecord(
        docx_sha256="a" * 64,
        content_fingerprint="b" * 64,
        built_at=TS1,
        polish_applied=True,
    )


def _layout_report() -> LayoutMeasurementReport:
    return LayoutMeasurementReport(
        mode=LayoutMeasurementMode.LIBREOFFICE_MEASURED,
        actual_pages=8,
        target_pages=8,
        page_delta=0,
        target_font_matched=True,
        tail_page_margin_ratio=0.15,
        tail_page_margin_status=TailPageMarginStatus.WITHIN_TARGET,
        measured_pdf_sha256="c" * 64,
        content_fingerprint="b" * 64,
        measured_at=TS1,
    )


def _phase6_project() -> WritingProject:
    project = _phase5_project()
    project.phase = WritingPhase.PHASE_6_LAYOUT
    project.docx_export = _layout_export()
    project.layout_measurement = _layout_report().to_record()
    return project


def _revision_proposal() -> TargetedRevisionProposal:
    excerpt = "目标文本"
    revised = "修订文本"
    return TargetedRevisionProposal(
        proposal_id="proposal-1",
        section_id="body-1",
        paragraph_index=0,
        target_excerpt=excerpt,
        occurrence_index=0,
        instruction="改得更清楚",
        revised_text=revised,
        original_chars=len(excerpt),
        revised_chars=len(revised),
        char_delta=len(revised) - len(excerpt),
        char_tolerance=5,
        within_tolerance=abs(len(revised) - len(excerpt)) <= 5,
        source_content_fingerprint="b" * 64,
        created_at=TS1,
    )


def _revision_snapshot() -> RevisionSnapshot:
    before = "修改前。"
    after = "修改后。"
    return RevisionSnapshot(
        snapshot_id="snapshot-1",
        proposal_id="proposal-1",
        section_id="body-1",
        paragraph_index=0,
        before_markdown=before,
        after_markdown=after,
        before_markdown_sha256=hashlib.sha256(before.encode()).hexdigest(),
        after_markdown_sha256=hashlib.sha256(after.encode()).hexdigest(),
        created_at=TS1,
    )


def _wave3_mutate(project, seen=None):
    def fake_mutate(task_id, workspace_id, expected_updated_at, mutator):
        if seen is not None:
            seen["mutation"] = (task_id, workspace_id, expected_updated_at)
        return mutator(project).model_copy(update={"updated_at": TS2})

    return fake_mutate


def test_phase6_build_and_measure_happy_paths_and_gate_error(client, monkeypatch) -> None:
    project = _phase5_project()
    project.phase = WritingPhase.PHASE_6_LAYOUT
    export = _layout_export()
    report = _layout_report()
    seen = {}

    def fake_build(stored, *, measure_after_build=False):
        seen["build"] = measure_after_build
        candidate = stored.model_copy(deep=True)
        candidate.docx_export = export
        candidate.layout_measurement = report.to_record()
        return candidate, export, report

    monkeypatch.setattr(router_module, "build_docx", fake_build)
    monkeypatch.setattr(router_module, "mutate_project", _wave3_mutate(project, seen))
    built = client.post(
        f"{BASE}/projects/task-1/phase6/build-docx",
        json={"expected_updated_at": TS1, "measure_after_build": True},
    )

    assert built.status_code == 200, built.text
    assert seen["mutation"] == ("task-1", "", TS1)
    assert seen["build"] is True
    assert built.json()["docx_export"]["docx_sha256"] == "a" * 64
    assert built.json()["measurement"]["mode"] == "libreoffice_measured"

    def fake_measure(stored):
        seen["measured"] = stored
        return stored, report

    monkeypatch.setattr(router_module, "measure_layout", fake_measure)
    measured = client.post(
        f"{BASE}/projects/task-1/phase6/measure",
        json={"expected_updated_at": TS1},
    )
    assert measured.status_code == 200, measured.text
    assert measured.json()["measurement"]["actual_pages"] == 8

    def gate_error(stored, **kwargs):
        raise WritingLayoutError("gate2_not_locked", "Lock Gate 2 first.", field="gates.gate2")

    monkeypatch.setattr(router_module, "build_docx", gate_error)
    rejected = client.post(
        f"{BASE}/projects/task-1/phase6/build-docx",
        json={"expected_updated_at": TS1},
    )
    assert rejected.status_code == 400
    assert rejected.json()["detail"]["reason"] == "gate2_not_locked"

    def converter_invalid_pdf(stored):
        raise WritingLayoutError("invalid_pdf", "converter output was invalid", field="pdf")

    monkeypatch.setattr(router_module, "measure_layout", converter_invalid_pdf)
    conversion_failure = client.post(
        f"{BASE}/projects/task-1/phase6/measure",
        json={"expected_updated_at": TS1},
    )
    assert conversion_failure.status_code == 502
    assert conversion_failure.json()["detail"]["reason"] == "invalid_pdf"

    def unreadable_pdf(stored):
        raise WritingLayoutError(
            "pdf_glyphs_unreadable",
            "5 of 5 CJK glyph slots are missing",
            field="pdf",
        )

    monkeypatch.setattr(router_module, "measure_layout", unreadable_pdf)
    unreadable = client.post(
        f"{BASE}/projects/task-1/phase6/measure",
        json={"expected_updated_at": TS1},
    )
    assert unreadable.status_code == 422
    assert unreadable.json()["detail"]["reason"] == "pdf_glyphs_unreadable"

    def stale_mutation(*args, **kwargs):
        raise WritingWorkbenchError("stale_project_version", 409, "Read latest first.")

    monkeypatch.setattr(router_module, "mutate_project", stale_mutation)
    stale = client.post(
        f"{BASE}/projects/task-1/phase6/measure",
        json={"expected_updated_at": TS1},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["reason"] == "stale_project_version"


@pytest.mark.parametrize(
    "code",
    [
        "docx_invalid",
        "docx_validation_failed",
        "docx_footnote_reference_mismatch",
        "docx_footnote_definition_mismatch",
        "docx_missing_footnotes_relationship",
        "docx_missing_footnotes_content_type",
        "docx_reopen_failed",
        "docx_too_large",
    ],
)
def test_phase6_generated_docx_failures_are_opaque_server_errors(client, monkeypatch, code) -> None:
    project = _phase5_project()
    project.phase = WritingPhase.PHASE_6_LAYOUT

    def broken_build(stored, *, measure_after_build=False):
        raise WritingLayoutError(code, "private /tmp/generated.docx failure detail", field="docx")

    monkeypatch.setattr(router_module, "build_docx", broken_build)
    monkeypatch.setattr(router_module, "mutate_project", _wave3_mutate(project))
    response = client.post(
        f"{BASE}/projects/task-1/phase6/build-docx",
        json={"expected_updated_at": TS1},
    )

    assert response.status_code == 500
    detail = response.json()["detail"]
    assert detail["reason"] == code
    assert detail["message"] == "The server-generated writing artifact failed validation."
    assert "private /tmp/generated.docx failure detail" not in response.text


def test_phase6_docx_download_uses_verified_bytes_and_safe_headers(client, monkeypatch) -> None:
    project = _phase6_project()
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)
    monkeypatch.setattr(router_module, "read_docx_export", lambda received: b"docx-bytes")

    response = client.get(f"{BASE}/projects/task-1/phase6/export/docx")

    assert response.status_code == 200, response.text
    assert response.content == b"docx-bytes"
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in response.headers["content-security-policy"]
    assert response.headers["content-disposition"].startswith("attachment;")
    assert response.headers["cache-control"] == "private, no-store"

    def corrupt(received):
        raise WritingLayoutError(
            "artifact_hash_mismatch", "artifact mismatch at /private/layout.docx", field="docx"
        )

    monkeypatch.setattr(router_module, "read_docx_export", corrupt)
    corrupted = client.get(f"{BASE}/projects/task-1/phase6/export/docx")
    assert corrupted.status_code == 500
    assert corrupted.json()["detail"]["reason"] == "artifact_hash_mismatch"
    assert "/private/layout.docx" not in corrupted.text


def test_phase6_pdf_download_converts_current_docx_and_never_uses_measured_pdf(
    client, monkeypatch
) -> None:
    project = _phase6_project()
    calls = {}
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)
    monkeypatch.setattr(router_module, "read_docx_export", lambda received: b"verified-docx")
    monkeypatch.setattr(router_module, "discover_soffice", lambda: "/fake/soffice")

    def fake_convert(docx, soffice):
        calls["convert"] = (docx, soffice)
        return b"%PDF-converted"

    monkeypatch.setattr(router_module, "convert_docx_to_pdf_sync", fake_convert)
    response = client.get(f"{BASE}/projects/task-1/phase6/export/pdf")

    assert response.status_code == 200, response.text
    assert response.content == b"%PDF-converted"
    assert calls["convert"] == (b"verified-docx", "/fake/soffice")
    assert response.headers["content-type"].startswith("application/pdf")

    monkeypatch.setattr(router_module, "discover_soffice", lambda: None)
    unavailable = client.get(f"{BASE}/projects/task-1/phase6/export/pdf")
    assert unavailable.status_code == 503
    assert unavailable.json()["detail"]["reason"] == "layout_engine_unavailable"

    monkeypatch.setattr(router_module, "discover_soffice", lambda: "/fake/soffice")

    def timeout(docx, soffice):
        raise WritingLayoutError("libreoffice_timeout", "timed out", field="measurement")

    monkeypatch.setattr(router_module, "convert_docx_to_pdf_sync", timeout)
    timed_out = client.get(f"{BASE}/projects/task-1/phase6/export/pdf")
    assert timed_out.status_code == 504

    def bad_pdf(docx, soffice):
        raise WritingLayoutError("invalid_pdf", "bad converter output", field="pdf")

    monkeypatch.setattr(router_module, "convert_docx_to_pdf_sync", bad_pdf)
    conversion_invalid = client.get(f"{BASE}/projects/task-1/phase6/export/pdf")
    assert conversion_invalid.status_code == 502

    def unreadable_pdf(docx, soffice):
        raise WritingLayoutError(
            "pdf_glyphs_unreadable",
            "3 of 3 CJK glyph slots are missing",
            field="pdf",
        )

    monkeypatch.setattr(router_module, "convert_docx_to_pdf_sync", unreadable_pdf)
    unreadable = client.get(f"{BASE}/projects/task-1/phase6/export/pdf")
    assert unreadable.status_code == 422
    assert unreadable.json()["detail"]["reason"] == "pdf_glyphs_unreadable"


def test_phase6_preview_returns_png_and_maps_range_errors(client, monkeypatch) -> None:
    project = _phase6_project()
    png = b"\x89PNG\r\n\x1a\npreview"
    seen = {}
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)

    def fake_preview(received, page_number):
        seen["page"] = page_number
        return png

    monkeypatch.setattr(router_module, "preview_layout", fake_preview)
    response = client.get(f"{BASE}/projects/task-1/phase6/preview/2")

    assert response.status_code == 200, response.text
    assert response.content == png
    assert response.headers["content-type"].startswith("image/png")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "private, no-store"
    assert seen["page"] == 2

    def out_of_range(received, page_number):
        raise WritingLayoutError("preview_page_out_of_range", "No such page.", field="page_number")

    monkeypatch.setattr(router_module, "preview_layout", out_of_range)
    missing = client.get(f"{BASE}/projects/task-1/phase6/preview/99")
    assert missing.status_code == 400
    assert missing.json()["detail"]["reason"] == "preview_page_out_of_range"
    assert client.get(f"{BASE}/projects/task-1/phase6/preview/0").status_code == 422


class _UnknownLengthBinaryStream:
    def __init__(self, payload: bytes):
        self._stream = io.BytesIO(payload)

    def read(self, size=-1):
        return self._stream.read(size)


def test_measure_word_pdf_upload_validation_and_success(client, monkeypatch) -> None:
    url = f"{BASE}/projects/task-1/phase6/measure-word-pdf"
    monkeypatch.setattr(
        router_module,
        "mutate_project",
        lambda *args, **kwargs: pytest.fail("invalid upload must not enter mutation"),
    )
    bad_cases = [
        ({"expected_updated_at": TS1, "extra": "x"}, ("word.pdf", b"%PDF-1.7", "application/pdf")),
        ({"expected_updated_at": TS1}, ("../word.pdf", b"%PDF-1.7", "application/pdf")),
        ({"expected_updated_at": TS1}, ("word.docx", b"%PDF-1.7", "application/pdf")),
        ({"expected_updated_at": TS1}, ("word.pdf", b"", "application/pdf")),
        ({"expected_updated_at": TS1}, ("word.pdf", b"not-pdf", "application/pdf")),
    ]
    for data, file_tuple in bad_cases:
        response = client.post(url, data=data, files={"file": file_tuple})
        assert response.status_code == 400, (file_tuple[0], response.text)

    duplicate = client.post(
        url,
        data=[("expected_updated_at", TS1), ("expected_updated_at", TS1)],
        files={"file": ("word.pdf", b"%PDF-1.7", "application/pdf")},
    )
    assert duplicate.status_code == 400

    monkeypatch.setattr(router_module, "MAX_MEASURED_PDF_BYTES", 8)
    oversize = client.post(
        url,
        data={"expected_updated_at": TS1},
        files={"file": ("word.pdf", b"%PDF-12345", "application/pdf")},
    )
    assert oversize.status_code == 400
    assert oversize.json()["detail"]["reason"] == "pdf_too_large"

    monkeypatch.setattr(router_module, "MAX_MEASURED_PDF_BYTES", 60 * 1024 * 1024)
    project = _phase6_project()
    report = _layout_report()
    seen = {}

    def fake_measure_word(stored, pdf):
        seen["pdf"] = pdf
        candidate = stored.model_copy(deep=True)
        candidate.layout_measurement = report.to_record()
        return candidate, report

    monkeypatch.setattr(router_module, "measure_word_pdf", fake_measure_word)
    monkeypatch.setattr(router_module, "mutate_project", _wave3_mutate(project, seen))
    success = client.post(
        url,
        data={"expected_updated_at": TS1},
        files={"file": ("word-export.pdf", b"%PDF-1.7\nbody", "text/plain")},
    )
    assert success.status_code == 200, success.text
    assert seen["mutation"] == ("task-1", "", TS1)
    assert seen["pdf"] == b"%PDF-1.7\nbody"
    assert success.json()["measurement"]["mode"] == "libreoffice_measured"


def test_measure_word_pdf_maps_unreadable_glyph_error_to_422(client, monkeypatch) -> None:
    url = f"{BASE}/projects/task-1/phase6/measure-word-pdf"
    project = _phase6_project()

    def unreadable_pdf(_stored, _pdf):
        raise WritingLayoutError(
            "pdf_glyphs_unreadable",
            "10 of 10 CJK glyph slots are missing",
            field="pdf",
        )

    monkeypatch.setattr(router_module, "measure_word_pdf", unreadable_pdf)
    monkeypatch.setattr(router_module, "mutate_project", _wave3_mutate(project))
    response = client.post(
        url,
        data={"expected_updated_at": TS1},
        files={"file": ("word-export.pdf", b"%PDF-1.7\nbody", "application/pdf")},
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["reason"] == "pdf_glyphs_unreadable"
    assert "CJK glyph slots" in detail["message"]


def test_measure_word_pdf_rejects_oversized_content_length_before_multipart_parsing(
    client, monkeypatch
) -> None:
    url = f"{BASE}/projects/task-1/phase6/measure-word-pdf"
    monkeypatch.setattr(router_module, "MAX_MEASURED_PDF_BYTES", 8)
    monkeypatch.setattr(
        router_module,
        "mutate_project",
        lambda *args, **kwargs: pytest.fail("oversized upload must not enter mutation"),
    )
    form_calls = 0
    original_form = router_module.Request.form

    async def counting_form(self):
        nonlocal form_calls
        form_calls += 1
        return await original_form(self)

    monkeypatch.setattr(router_module.Request, "form", counting_form)
    payload = b"%PDF-" + b"0" * 8192
    response = client.post(
        url,
        data={"expected_updated_at": TS1},
        files={"file": ("word.pdf", payload, "application/pdf")},
    )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["reason"] == "pdf_too_large"
    details = detail["details"]
    assert details["max_content_length_bytes"] == (
        8 + router_module._WORD_PDF_MULTIPART_OVERHEAD_BYTES
    )
    assert details["content_length_bytes"] > details["max_content_length_bytes"]
    assert form_calls == 0


def test_measure_word_pdf_rejects_chunked_upload_before_parsing_or_mutation(
    client, monkeypatch
) -> None:
    url = f"{BASE}/projects/task-1/phase6/measure-word-pdf"
    monkeypatch.setattr(
        router_module,
        "mutate_project",
        lambda *args, **kwargs: pytest.fail("chunked upload must not enter mutation"),
    )
    monkeypatch.setattr(
        router_module,
        "measure_word_pdf",
        lambda *args, **kwargs: pytest.fail("chunked upload must not reach measurement"),
    )
    form_calls = 0
    original_form = router_module.Request.form

    async def counting_form(self):
        nonlocal form_calls
        form_calls += 1
        return await original_form(self)

    monkeypatch.setattr(router_module.Request, "form", counting_form)
    response = client.post(
        url,
        data={"expected_updated_at": TS1},
        files={
            "file": (
                "word-export.pdf",
                _UnknownLengthBinaryStream(b"%PDF-1.7\nchunked-body"),
                "application/pdf",
            )
        },
    )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["reason"] == "invalid_multipart_form"
    assert "Content-Length" in detail["message"]
    assert form_calls == 0


def test_phase65_propose_apply_rollback_happy_paths_and_error_mappings(client, monkeypatch) -> None:
    project = _phase6_project()
    proposal = _revision_proposal()
    snapshot = _revision_snapshot()
    seen = {}
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)

    async def fake_propose(received, **kwargs):
        seen["propose"] = kwargs
        candidate = received.model_copy(deep=True)
        candidate.revision_proposals = [proposal]
        return candidate, proposal

    monkeypatch.setattr(router_module, "propose_targeted_revision", fake_propose)
    monkeypatch.setattr(router_module, "save_project", _saved)
    proposed = client.post(
        f"{BASE}/projects/task-1/phase65/revisions/propose",
        json={
            "expected_updated_at": TS1,
            "section_id": "body-1",
            "paragraph_index": 0,
            "target_excerpt": "目标文本",
            "instruction": "改得更清楚",
            "char_tolerance": 8,
        },
    )
    assert proposed.status_code == 200, proposed.text
    assert seen["propose"]["occurrence_index"] is None
    assert seen["propose"]["char_tolerance"] == 8
    assert proposed.json()["proposal"]["proposal_id"] == "proposal-1"

    explicit = client.post(
        f"{BASE}/projects/task-1/phase65/revisions/propose",
        json={
            "expected_updated_at": TS1,
            "section_id": "body-1",
            "paragraph_index": 0,
            "target_excerpt": "目标文本",
            "occurrence_index": 1,
            "instruction": "改得更清楚",
        },
    )
    assert explicit.status_code == 200, explicit.text
    assert seen["propose"]["occurrence_index"] == 1

    def fake_apply(stored, proposal_id, *, override_text=None):
        seen["apply"] = (proposal_id, override_text)
        candidate = stored.model_copy(deep=True)
        candidate.revision_proposals = [proposal]
        candidate.revision_history = [snapshot]
        return candidate, snapshot

    monkeypatch.setattr(router_module, "apply_targeted_revision", fake_apply)
    monkeypatch.setattr(router_module, "mutate_project", _wave3_mutate(project, seen))
    applied = client.post(
        f"{BASE}/projects/task-1/phase65/revisions/apply",
        json={
            "expected_updated_at": TS1,
            "proposal_id": "proposal-1",
            "override_text": "手工修订",
        },
    )
    assert applied.status_code == 200, applied.text
    assert seen["apply"] == ("proposal-1", "手工修订")
    assert applied.json()["snapshot"]["snapshot_id"] == "snapshot-1"

    def fake_rollback(stored, snapshot_id):
        seen["rollback"] = snapshot_id
        return stored.model_copy(deep=True), snapshot

    monkeypatch.setattr(router_module, "rollback_revision", fake_rollback)
    rolled_back = client.post(
        f"{BASE}/projects/task-1/phase65/revisions/snapshot-1/rollback",
        json={"expected_updated_at": TS1},
    )
    assert rolled_back.status_code == 200, rolled_back.text
    assert seen["rollback"] == "snapshot-1"
    assert rolled_back.json()["snapshot"]["proposal_id"] == "proposal-1"

    error_cases = [
        ("stale_revision_proposal", 409),
        ("revision_proposal_already_applied", 409),
        ("revision_rollback_source_changed", 409),
        ("revision_snapshot_already_rolled_back", 409),
        ("unknown_revision_proposal", 404),
        ("unknown_revision_snapshot", 404),
    ]
    for code, expected_status in error_cases:

        def broken(*args, **kwargs):
            raise WritingRevisionError(code, "machine failure", field="proposal_id")

        monkeypatch.setattr(router_module, "apply_targeted_revision", broken)
        response = client.post(
            f"{BASE}/projects/task-1/phase65/revisions/apply",
            json={"expected_updated_at": TS1, "proposal_id": "proposal-1"},
        )
        assert response.status_code == expected_status, (code, response.text)
        assert response.json()["detail"]["reason"] == code

    async def invalid_model(received, **kwargs):
        raise WritingRevisionError(
            "revision_replacement_contains_footnote_definition",
            "private schema detail",
            field="revised_text",
        )

    monkeypatch.setattr(router_module, "propose_targeted_revision", invalid_model)
    invalid = client.post(
        f"{BASE}/projects/task-1/phase65/revisions/propose",
        json={
            "expected_updated_at": TS1,
            "section_id": "body-1",
            "paragraph_index": 0,
            "target_excerpt": "目标文本",
            "instruction": "改写",
        },
    )
    assert invalid.status_code == 422
    assert invalid.json()["detail"]["reason"] == "model_response_invalid"
    assert "private schema detail" not in invalid.text


def test_gate3_lock_unlock_success_and_structured_failures(client, monkeypatch) -> None:
    project = _phase6_project()
    seen = {}

    locked_project = project.model_copy(deep=True)
    locked_project.gates[GateId.GATE3] = GateRecord(
        id=GateId.GATE3,
        state=GateState.LOCKED,
        locked_at=TS2,
        downstream_state=GateDownstreamState.CURRENT,
    )
    locked_project.phase = WritingPhase.SIGNED_OFF

    def fake_lock(stored, *, confirmed):
        seen["confirmed"] = confirmed
        return locked_project

    monkeypatch.setattr(router_module, "lock_gate3", fake_lock)
    monkeypatch.setattr(router_module, "mutate_project", _wave3_mutate(project, seen))
    locked = client.post(
        f"{BASE}/projects/task-1/gates/gate3/lock",
        json={"expected_updated_at": TS1, "confirmed": True},
    )
    assert locked.status_code == 200, locked.text
    assert seen["confirmed"] is True
    assert locked.json()["locked"] is True
    assert locked.json()["project"]["phase"] == "signed_off"
    assert locked.json()["gate"]["id"] == "gate3"

    unlocked_project = project.model_copy(deep=True)
    unlocked_project.gates[GateId.GATE3] = GateRecord(
        id=GateId.GATE3,
        state=GateState.UNLOCKED,
        unlocked_at=TS2,
        unlock_reason="再修订",
        downstream_state=GateDownstreamState.NEEDS_REFRESH,
    )
    unlocked_project.phase = WritingPhase.PHASE_65_REVISION

    def fake_unlock(stored, reason=""):
        seen["reason"] = reason
        return unlocked_project

    monkeypatch.setattr(router_module, "unlock_gate3", fake_unlock)
    monkeypatch.setattr(router_module, "mutate_project", _wave3_mutate(locked_project, seen))
    unlocked = client.post(
        f"{BASE}/projects/task-1/gates/gate3/unlock",
        json={"expected_updated_at": TS1, "reason": "再修订"},
    )
    assert unlocked.status_code == 200, unlocked.text
    assert seen["reason"] == "再修订"
    assert unlocked.json()["downstream_state"] == "needs_refresh"

    def rejected_lock(stored, *, confirmed):
        raise Gate3LockError(
            missing_reasons=[
                GateMissingReason(
                    code="stale_docx_export",
                    message="The DOCX export is stale.",
                    field="docx_export.stale",
                ),
                GateMissingReason(
                    code="confirmation_required",
                    message="Confirm before sign-off.",
                    field="confirmed",
                ),
            ],
            confirmation_required=True,
        )

    monkeypatch.setattr(router_module, "lock_gate3", rejected_lock)
    rejected = client.post(
        f"{BASE}/projects/task-1/gates/gate3/lock",
        json={"expected_updated_at": TS1, "confirmed": False},
    )
    assert rejected.status_code == 400
    detail = rejected.json()["detail"]
    assert detail["reason"] == "gate3_lock_rejected"
    assert detail["confirmation_required"] is True
    assert [row["code"] for row in detail["missing_reasons"]] == [
        "stale_docx_export",
        "confirmation_required",
    ]

    strict_bool = client.post(
        f"{BASE}/projects/task-1/gates/gate3/lock",
        json={"expected_updated_at": TS1, "confirmed": "true"},
    )
    assert strict_bool.status_code == 422

    def already(stored, *, confirmed):
        raise WritingRevisionError("gate3_already_locked", "Already locked.", field="gates.gate3")

    monkeypatch.setattr(router_module, "lock_gate3", already)
    conflict = client.post(
        f"{BASE}/projects/task-1/gates/gate3/lock",
        json={"expected_updated_at": TS1, "confirmed": True},
    )
    assert conflict.status_code == 409

    def not_locked(stored, reason=""):
        raise WritingRevisionError("gate3_not_locked", "Not locked.", field="gates.gate3")

    monkeypatch.setattr(router_module, "unlock_gate3", not_locked)
    unlock_conflict = client.post(
        f"{BASE}/projects/task-1/gates/gate3/unlock",
        json={"expected_updated_at": TS1, "reason": "再修订"},
    )
    assert unlock_conflict.status_code == 409
    assert unlock_conflict.json()["detail"]["reason"] == "gate3_not_locked"


def test_phase65_omitted_occurrence_preserves_ambiguity_and_explicit_zero_selects_first(
    client, monkeypatch
) -> None:
    project = _phase6_project()
    proposal = _revision_proposal()
    seen: dict[str, object] = {}
    monkeypatch.setattr(router_module, "load_project", lambda task_id, workspace_id: project)

    async def service_semantics(received, **kwargs):
        seen["occurrence_index"] = kwargs["occurrence_index"]
        if kwargs["occurrence_index"] is None:
            raise WritingRevisionError(
                "ambiguous_revision_target",
                "The target excerpt occurs more than once; supply occurrence_index.",
                field="occurrence_index",
            )
        candidate = received.model_copy(deep=True)
        candidate.revision_proposals = [proposal]
        return candidate, proposal

    monkeypatch.setattr(router_module, "propose_targeted_revision", service_semantics)
    monkeypatch.setattr(router_module, "save_project", _saved)
    body = {
        "expected_updated_at": TS1,
        "section_id": "body-1",
        "paragraph_index": 0,
        "target_excerpt": "重复 重复",
        "instruction": "改写第一处",
    }

    omitted = client.post(f"{BASE}/projects/task-1/phase65/revisions/propose", json=body)
    assert omitted.status_code == 400
    assert omitted.json()["detail"]["reason"] == "ambiguous_revision_target"
    assert seen["occurrence_index"] is None

    explicit_first = client.post(
        f"{BASE}/projects/task-1/phase65/revisions/propose",
        json={**body, "occurrence_index": 0},
    )
    assert explicit_first.status_code == 200, explicit_first.text
    assert seen["occurrence_index"] == 0
    assert explicit_first.json()["proposal"]["proposal_id"] == "proposal-1"


def test_gate1_and_gate2_unlock_map_gate3_locked_as_a_state_conflict(client, monkeypatch) -> None:
    project = _phase6_project()
    monkeypatch.setattr(router_module, "mutate_project", _wave3_mutate(project))

    def gate1_guard(stored, *, reason=""):
        raise WritingBlueprintError(
            "gate3_locked",
            "Gate 3 is locked; unlock Gate 3 before reopening Gate 1.",
            field="gates.gate3",
        )

    monkeypatch.setattr(router_module, "unlock_gate1", gate1_guard)
    gate1_response = client.post(
        f"{BASE}/projects/task-1/gates/gate1/unlock",
        json={"expected_updated_at": TS1, "reason": "重新规划"},
    )
    assert gate1_response.status_code == 409
    assert gate1_response.json()["detail"]["reason"] == "gate3_locked"

    def gate2_guard(stored, reason=""):
        raise WritingVerifyDraftError(
            "gate3_locked",
            "Gate 3 is locked; unlock Gate 3 before reopening Gate 2.",
            field="gates.gate3",
        )

    monkeypatch.setattr(router_module, "unlock_gate2", gate2_guard)
    gate2_response = client.post(
        f"{BASE}/projects/task-1/gates/gate2/unlock",
        json={"expected_updated_at": TS1, "reason": "重新起草"},
    )
    assert gate2_response.status_code == 409
    assert gate2_response.json()["detail"]["reason"] == "gate3_locked"
