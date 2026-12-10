"""Offline scripted tests for Phase 3-4 verification, drafting, and Gate 2."""

from __future__ import annotations

import asyncio
import hashlib
import json
from types import SimpleNamespace

import pytest

from deeptutor.multi_user.models import CurrentUser, UserScope
from deeptutor.multi_user.paths import get_account_path_service, user_context
from deeptutor.services.task_board import CreateCard, TaskBoardStore
from deeptutor.services.workspace import ContentWorkspaceService
from deeptutor.services.writing_workbench import phase34_verify_draft
from deeptutor.services.writing_workbench.models import (
    BrainstormCard,
    BrainstormCardKind,
    BrainstormDecision,
    BrainstormOption,
    BudgetSectionKind,
    BudgetStatus,
    CharacterBudget,
    ChecklistSourceType,
    CitationKind,
    DigestOutlineItem,
    DigestSourceManifestEntry,
    DigestSourceType,
    DocxExportRecord,
    FootnoteEntry,
    FormatSpecB,
    GateDownstreamState,
    GateId,
    GateRecord,
    GateState,
    LayoutMeasurementMode,
    LayoutMeasurementRecord,
    PolishedParagraph,
    PrimaryVerificationDetails,
    PromptMappingEntry,
    SectionCharacterBudget,
    SectionDraft,
    TailPageMarginStatus,
    VerificationChecklistItem,
    VerificationMethod,
    VerificationState,
    VoiceClarityPolishRun,
    WritingDigest,
    WritingPhase,
    WritingProject,
    WritingSourceRef,
    default_gates,
)
from deeptutor.services.writing_workbench.phase34_verify_draft import (
    MAX_FULL_MARKDOWN_CHARS,
    TASK_BOARD_ARTIFACT_MAX_CHARS,
    Gate2LockError,
    WritingVerifyDraftError,
    assemble_full_markdown,
    auto_verify_checklist,
    build_task_board_snapshot,
    generate_section_drafts,
    lock_gate2,
    unlock_gate2,
    update_checklist_item,
    update_section_draft,
    validate_footnote_consistency,
    validate_gate2,
)

TS1 = "2026-01-01T00:00:00+00:00"
TS2 = "2026-01-02T00:00:00+00:00"
SHA_A = "a" * 64
VERSION = "b" * 64
SOURCE_KEY = "course_material:law:mat-1"
CLASS_B_CANARY = "CLASS-B-CANARY-7f3a9f22"


def _status(count: int, minimum: int, maximum: int) -> BudgetStatus:
    if count < minimum:
        return BudgetStatus.UNDER
    if count > maximum:
        return BudgetStatus.OVER
    return BudgetStatus.WITHIN


def _digest(*, class_b_canary: bool = False) -> WritingDigest:
    manifest = [
        DigestSourceManifestEntry(
            source_id="assignment-prompt",
            source_type=DigestSourceType.ASSIGNMENT_PROMPT,
            label="Assignment prompt",
            locator="assignment_prompt",
        ),
        DigestSourceManifestEntry(
            source_id="src-course",
            source_type=DigestSourceType.COURSE_SOURCE,
            label="Original judgment extract",
            locator=SOURCE_KEY,
            sha256=VERSION,
        ),
    ]
    if class_b_canary:
        manifest.append(
            DigestSourceManifestEntry(
                source_id="sample-b-format",
                source_type=DigestSourceType.CLASS_B_SAMPLE,
                label=CLASS_B_CANARY,
                locator=f"samples/{CLASS_B_CANARY}.docx",
                sha256=SHA_A,
            )
        )
    return WritingDigest(
        source_manifest=manifest,
        logic_outline=[
            DigestOutlineItem(
                id="logic-1",
                position=0,
                title="Issue and facts",
                summary="Open the issue, then anchor every material fact in the original.",
                source_ids=["src-course"],
            ),
            DigestOutlineItem(
                id="logic-2",
                position=1,
                title="Rule application",
                summary="Apply the verified rule to those facts and close the conflict.",
                source_ids=["src-course"],
            ),
        ],
        knowledge_outline=[
            DigestOutlineItem(
                id="knowledge-1",
                position=0,
                title="Verified elements",
                summary="Use only elements supported by the checklist state.",
                source_ids=["src-course"],
            )
        ],
        prompt_mapping=[
            PromptMappingEntry(
                prompt_excerpt="Analyse the approved case.",
                requirement="Use verified primary evidence and transparent secondary citation.",
                source_ids=["assignment-prompt"],
                outline_item_ids=["logic-1", "logic-2"],
            )
        ],
        format_spec_b=FormatSpecB(
            body_chinese_font_family="宋体",
            footnote_convention="Sequential footnotes with original pinpoint pages.",
        ),
    )


def _budget(body_count: int = 2) -> CharacterBudget:
    sections = [
        SectionCharacterBudget(
            id="title",
            kind=BudgetSectionKind.TITLE,
            title="Title",
            min_chars=1,
            max_chars=80,
        ),
        SectionCharacterBudget(
            id="abstract",
            kind=BudgetSectionKind.ABSTRACT,
            title="Abstract",
            min_chars=1,
            max_chars=200,
        ),
    ]
    body_titles = ["Issue and facts", "Rule application", "Additional analysis", "Final analysis"]
    for index in range(1, body_count + 1):
        sections.append(
            SectionCharacterBudget(
                id=f"body-{index}",
                kind=BudgetSectionKind.BODY,
                title=body_titles[index - 1],
                min_chars=1,
                max_chars=500,
            )
        )
    sections.extend(
        [
            SectionCharacterBudget(
                id="conclusion",
                kind=BudgetSectionKind.CONCLUSION,
                title="Conclusion",
                min_chars=1,
                max_chars=200,
            ),
            SectionCharacterBudget(
                id="footnote-references",
                kind=BudgetSectionKind.FOOTNOTE_REFERENCE_SHARE,
                title="Footnotes and references",
                min_chars=0,
                max_chars=100,
            ),
        ]
    )
    return CharacterBudget(
        target_pages=4,
        per_page_capacity_min=850,
        per_page_capacity_max=1000,
        tail_page_safety_margin_ratio_min=0.1,
        tail_page_safety_margin_ratio_max=0.2,
        total_min_chars=1,
        total_max_chars=2000,
        sections=sections,
        estimated_min_pages=1.0,
        estimated_max_pages=4.0,
    )


def _title_card() -> BrainstormCard:
    return BrainstormCard(
        id="title",
        kind=BrainstormCardKind.TITLE,
        prompt="Choose the paper title.",
        options=[
            BrainstormOption(id="title-1", text="Original evidence in student writing"),
            BrainstormOption(id="title-2", text="A secondary summary of the case"),
        ],
        recommended_option_id="title-1",
        recommendation_reason="The first title follows the verified evidence.",
        required=True,
        decision=BrainstormDecision(selected_option_id="title-1"),
    )


def _checklist_item(
    item_id: str = "check-statute",
    *,
    state: VerificationState = VerificationState.NEEDS_HUMAN_CHECK,
    source_type: ChecklistSourceType = ChecklistSourceType.STATUTE,
    owning_section_id: str = "body-1",
    candidate_excerpt: str = "",
    source_ids: list[str] | None = None,
) -> VerificationChecklistItem:
    return VerificationChecklistItem(
        id=item_id,
        owning_section_id=owning_section_id,
        source_type=source_type,
        element=f"element-{item_id}",
        state=state,
        oral_defense_notes="Be ready to point to the original location.",
        source_ids=source_ids or ["src-course"],
        candidate_excerpt=candidate_excerpt,
    )


def _local_verified_item(
    item_id: str = "check-verified",
    *,
    owning_section_id: str = "body-1",
) -> VerificationChecklistItem:
    return _checklist_item(
        item_id,
        state=VerificationState.VERIFIED_PRIMARY,
        owning_section_id=owning_section_id,
    ).model_copy(
        update={
            "locator": "src-course page 2",
            "verified_excerpt": "原判决的精确原文。",
            "verification_method": VerificationMethod.LOCAL_PRIMARY,
        }
    )


def _human_verified_item(
    item_id: str = "check-verified",
    *,
    source_type: ChecklistSourceType = ChecklistSourceType.STATUTE,
    details: PrimaryVerificationDetails | None = None,
    owning_section_id: str = "body-1",
) -> VerificationChecklistItem:
    if details is None:
        details = PrimaryVerificationDetails(
            statute_version="2021 年修正本",
            verbatim_excerpt="原判决的精确原文。",
            original_page_numbers="第 3-4 页",
        )
    return _checklist_item(
        item_id,
        state=VerificationState.VERIFIED_PRIMARY,
        source_type=source_type,
        owning_section_id=owning_section_id,
    ).model_copy(
        update={
            "locator": "src-course page 2",
            "verified_excerpt": "原判决的精确原文。",
            "verification_method": VerificationMethod.HUMAN_PRIMARY,
            "primary_details": details,
        }
    )


def _locked_gates() -> dict[GateId, GateRecord]:
    gates = default_gates()
    gates[GateId.GATE1] = GateRecord(
        id=GateId.GATE1,
        state=GateState.LOCKED,
        locked_at=TS1,
    )
    return gates


def _selected_source() -> WritingSourceRef:
    return WritingSourceRef(
        kind="course_material",
        library_id="course:law",
        source_key=SOURCE_KEY,
        label="Judgment materials",
        version=VERSION,
    )


def _project(
    *,
    gates: dict[GateId, GateRecord] | None = None,
    checklist: list[VerificationChecklistItem] | None = None,
    section_drafts: list[SectionDraft] | None = None,
    footnotes: list[FootnoteEntry] | None = None,
    selected_sources: list[WritingSourceRef] | None = None,
    body_count: int = 2,
    digest: WritingDigest | None = None,
    task_id: str = "task-1",
    workspace_id: str = "",
    phase: WritingPhase = WritingPhase.PHASE_34_VERIFY_DRAFT,
    polish_run: VoiceClarityPolishRun | None = None,
) -> WritingProject:
    return WritingProject(
        task_id=task_id,
        workspace_id=workspace_id,
        library_id="course:law",
        phase=phase,
        gates=gates or _locked_gates(),
        assignment_prompt="Analyse the approved case with original evidence.",
        selected_sources=selected_sources or [],
        digest=digest or _digest(),
        brainstorm_cards=[_title_card()],
        budget=_budget(body_count=body_count),
        checklist=checklist or [],
        section_drafts=section_drafts or [],
        footnotes=footnotes or [],
        polish_run=polish_run,
        created_at=TS1,
        updated_at=TS1,
    )


def _footnote(
    footnote_id: str = "note-1",
    *,
    number: int = 1,
    text: str = "Original judgment page 3.",
    checklist_item_id: str | None = None,
    citation_kind: CitationKind = CitationKind.PRIMARY,
) -> FootnoteEntry:
    return FootnoteEntry(
        id=footnote_id,
        number=number,
        text=text,
        checklist_item_id=checklist_item_id,
        citation_kind=citation_kind,
    )


def _draft(
    section_id: str,
    title: str,
    markdown: str,
    *,
    minimum: int = 1,
    maximum: int = 500,
    footnote_ids: list[str] | None = None,
) -> SectionDraft:
    return SectionDraft(
        section_id=section_id,
        title=title,
        markdown=markdown,
        char_count=len(markdown),
        budget_min_chars=minimum,
        budget_max_chars=maximum,
        budget_status=_status(len(markdown), minimum, maximum),
        footnote_ids=footnote_ids or [],
        updated_at=TS1,
    )


def _draftable_sections(project: WritingProject) -> list[SectionCharacterBudget]:
    assert project.budget is not None
    return [
        section
        for section in project.budget.sections
        if section.kind not in {BudgetSectionKind.TITLE, BudgetSectionKind.FOOTNOTE_REFERENCE_SHARE}
    ]


def _complete_project(**overrides) -> WritingProject:
    project = _project(**overrides)
    drafts = [
        _draft(
            section.id,
            section.title,
            f"{section.title} draft.",
            minimum=section.min_chars,
            maximum=section.max_chars,
        )
        for section in _draftable_sections(project)
    ]
    return project.model_copy(update={"section_drafts": drafts})


def _project_with_assembled_length(target_length: int) -> WritingProject:
    project = _project(body_count=1)
    sections = {section.id: section for section in _draftable_sections(project)}
    body = sections["body-1"]
    note = _footnote("long-note", number=1, checklist_item_id=None)

    def with_markdown(markdown: str) -> WritingProject:
        draft = _draft(
            body.id,
            body.title,
            markdown,
            minimum=0,
            maximum=1_000_000,
            footnote_ids=[note.id],
        )
        return project.model_copy(update={"section_drafts": [draft], "footnotes": [note]})

    base_markdown = "[^1]"
    base_length = len(assemble_full_markdown(with_markdown(base_markdown)))
    padding = target_length - base_length
    assert padding >= 0
    candidate = with_markdown("x" * padding + base_markdown)
    if target_length <= MAX_FULL_MARKDOWN_CHARS:
        assert len(assemble_full_markdown(candidate)) == target_length
    return candidate


def _fresh_layout_artifact_update(project: WritingProject) -> dict[str, object]:
    fingerprint = hashlib.sha256(assemble_full_markdown(project).encode("utf-8")).hexdigest()
    return {
        "docx_export": DocxExportRecord(
            docx_sha256=SHA_A,
            content_fingerprint=fingerprint,
            built_at=TS1,
            polish_applied=True,
        ),
        "layout_measurement": LayoutMeasurementRecord(
            mode=LayoutMeasurementMode.ESTIMATED_ONLY,
            actual_pages=1,
            target_pages=1,
            page_delta=0,
            target_font_matched=False,
            font_substitution_warning="Measurement unavailable.",
            tail_page_margin_ratio=0.15,
            tail_page_margin_status=TailPageMarginStatus.WITHIN_TARGET,
            unavailable_reason="LibreOffice is unavailable.",
            content_fingerprint=fingerprint,
            measured_at=TS1,
        ),
    }


def _gate2_locked(project: WritingProject) -> WritingProject:
    gates = project.model_copy(deep=True).gates
    gates[GateId.GATE2] = GateRecord(
        id=GateId.GATE2,
        state=GateState.LOCKED,
        locked_at=TS2,
    )
    return project.model_copy(update={"gates": gates, "phase": WritingPhase.PHASE_5_POLISH})


def _install_course_source(monkeypatch: pytest.MonkeyPatch, page_texts: dict[int, str]) -> None:
    async def resolve_library(library_id: str):
        assert library_id == "course:law"
        return {
            "sources": [
                {
                    "key": SOURCE_KEY,
                    "kind": "course_material",
                    "ref_id": "mat-1",
                    "label": "Judgment materials",
                    "available": True,
                    "qa_ready": True,
                    "ref": {"material_id": "mat-1", "version": VERSION},
                }
            ]
        }

    async def material_detail(library_id, material_id, *, source="", version=""):
        assert (library_id, material_id, source, version) == (
            "course:law",
            "mat-1",
            SOURCE_KEY,
            VERSION,
        )
        return {"material": {"id": material_id, "filename": "judgment.pdf", "version": VERSION}}

    async def material_pages(library_id, material_id, page_number=None, *, source="", version=""):
        assert (library_id, material_id, source, version) == (
            "course:law",
            "mat-1",
            SOURCE_KEY,
            VERSION,
        )
        if page_number is None:
            return {
                "pages": [
                    {"number": number, "status": "available"} for number in sorted(page_texts)
                ]
            }
        return {
            "page": {
                "number": page_number,
                "status": "available",
                "text": page_texts[page_number],
            }
        }

    monkeypatch.setattr(
        phase34_verify_draft.study_library, "resolve_library_access", resolve_library
    )
    monkeypatch.setattr(
        phase34_verify_draft.study_library, "library_material_detail", material_detail
    )
    monkeypatch.setattr(
        phase34_verify_draft.study_library, "library_material_pages", material_pages
    )


def _patch_llm(monkeypatch: pytest.MonkeyPatch, responder) -> tuple[list[dict], list[object]]:
    calls: list[dict] = []
    resets: list[object] = []

    def fake_activate(selection):
        assert selection is None
        return SimpleNamespace(model="scripted-phase34-model"), "scoped-token"

    async def fake_complete(*, prompt: str, system_prompt: str, max_retries: int, **kwargs):
        calls.append(
            {
                "prompt": prompt,
                "payload": json.loads(prompt),
                "system_prompt": system_prompt,
                "max_retries": max_retries,
                "kwargs": kwargs,
            }
        )
        return responder(json.loads(prompt), len(calls))

    monkeypatch.setattr(phase34_verify_draft, "_selection_for_request", lambda: None)
    monkeypatch.setattr(phase34_verify_draft, "activate_llm_selection", fake_activate)
    monkeypatch.setattr(phase34_verify_draft, "reset_llm_selection", resets.append)
    monkeypatch.setattr(phase34_verify_draft, "complete", fake_complete)
    return calls, resets


@pytest.mark.asyncio
async def test_model_json_budget_covers_reasoning_and_retries_starvation(monkeypatch):
    """The phase 3-4 call sizes hidden thinking plus visible JSON and retries starvation."""
    token = object()
    captured = []

    async def fake_complete(*, prompt, system_prompt, max_retries, **kwargs):
        captured.append(kwargs)
        if len(captured) == 1:
            return "<think>hidden reasoning consumed the visible budget</think>"
        return '{"candidates": []}'

    monkeypatch.setattr(phase34_verify_draft, "_selection_for_request", lambda: None)
    monkeypatch.setattr(
        phase34_verify_draft,
        "activate_llm_selection",
        lambda selection: (
            SimpleNamespace(model="scripted-phase34-model", reasoning_effort=None),
            token,
        ),
    )
    resets = []
    monkeypatch.setattr(
        phase34_verify_draft, "reset_llm_selection", lambda received: resets.append(received)
    )
    monkeypatch.setattr(phase34_verify_draft, "complete", fake_complete)

    result = await phase34_verify_draft._model_json({"task": "x"}, "instruction")

    assert result == {"candidates": []}
    assert len(captured) == 2
    from deeptutor.services.llm.config import (
        REASONING_OUTPUT_HEADROOM_TOKENS,
        structured_output_token_budget,
    )
    from deeptutor.services.llm.reasoning_params import RETRY_REASONING_EFFORT

    expected = structured_output_token_budget(
        phase34_verify_draft._VERIFY_DRAFT_VISIBLE_OUTPUT_TOKENS
    )
    assert expected == 6000 + REASONING_OUTPUT_HEADROOM_TOKENS
    for call in captured:
        limit = call.get("max_tokens") or call.get("max_completion_tokens")
        assert limit == expected
    assert captured[0]["reasoning_effort"] == ""
    assert captured[1]["reasoning_effort"] == RETRY_REASONING_EFFORT
    assert resets == [token]


@pytest.mark.asyncio
async def test_model_json_does_not_retry_an_answered_malformed_response(monkeypatch):
    """A visible but malformed answer belongs to schema validation, not starvation retry."""
    monkeypatch.setattr(phase34_verify_draft, "_selection_for_request", lambda: None)
    monkeypatch.setattr(
        phase34_verify_draft,
        "activate_llm_selection",
        lambda selection: (
            SimpleNamespace(model="scripted-phase34-model", reasoning_effort=None),
            object(),
        ),
    )
    monkeypatch.setattr(phase34_verify_draft, "reset_llm_selection", lambda received: None)
    calls = 0

    async def fake_complete(*, prompt, system_prompt, max_retries, **kwargs):
        nonlocal calls
        calls += 1
        return "not json at all"

    monkeypatch.setattr(phase34_verify_draft, "complete", fake_complete)

    result = await phase34_verify_draft._model_json({"task": "x"}, "instruction")

    assert result is None
    assert calls == 1


def _patch_candidate_extraction(
    monkeypatch: pytest.MonkeyPatch,
    rows: list[dict[str, str]],
) -> tuple[list[dict], list[object]]:
    return _patch_llm(
        monkeypatch,
        lambda _payload, _count: json.dumps({"candidates": rows}, ensure_ascii=False),
    )


def test_structured_error_shape_and_gate1_ordering_for_sync_mutations(monkeypatch) -> None:
    project = _project(gates=default_gates(), checklist=[_checklist_item()])

    def forbidden_web_search(*_args, **_kwargs):
        raise AssertionError("web search must not run when the Gate 1 precheck fails")

    monkeypatch.setattr(phase34_verify_draft, "web_search", forbidden_web_search)
    for invoke in (
        lambda: auto_verify_checklist(project),
        lambda: update_checklist_item(
            project,
            "check-statute",
            target_state=VerificationState.NEEDS_HUMAN_CHECK,
        ),
        lambda: update_section_draft(project, "body-1", "草稿", []),
        lambda: lock_gate2(project, confirmed=True),
        lambda: unlock_gate2(project, "reason"),
    ):
        with pytest.raises(WritingVerifyDraftError) as raised:
            invoke()
        assert raised.value.code == "gate1_not_locked"
        assert raised.value.message
        assert raised.value.field == "gates.gate1"
        assert raised.value.missing_reasons == []


@pytest.mark.asyncio
async def test_generate_section_drafts_requires_locked_gate1_before_llm(monkeypatch) -> None:
    project = _project(gates=default_gates())

    async def forbidden_complete(**_kwargs):
        raise AssertionError("the model seam must not run before Gate 1 is locked")

    monkeypatch.setattr(phase34_verify_draft, "complete", forbidden_complete)
    with pytest.raises(WritingVerifyDraftError, match="Gate 1") as raised:
        await generate_section_drafts(project)
    assert raised.value.code == "gate1_not_locked"


def test_auto_verify_promotes_exact_local_excerpt_with_page_locator(monkeypatch) -> None:
    _install_course_source(
        monkeypatch,
        {
            1: "第一段介绍程序事实。\n",
            2: "原判决写明  关键事实，并连接争议焦点。\n第二段继续分析。",
        },
    )

    def forbidden_web_search(*_args, **_kwargs):
        raise AssertionError("allow_web_search defaults to false and must not call the network")

    monkeypatch.setattr(phase34_verify_draft, "web_search", forbidden_web_search)
    candidate = "原判决写明  关键事实，并连接争议焦点。"
    item = _checklist_item(candidate_excerpt=candidate)
    untouched = _checklist_item(
        "check-verified",
        state=VerificationState.VERIFIED_PRIMARY,
        candidate_excerpt=candidate,
    )
    project = _project(
        checklist=[item, untouched],
        selected_sources=[_selected_source()],
    )

    updated, _coverage = auto_verify_checklist(project)

    promoted = next(row for row in updated.checklist if row.id == "check-statute")
    assert promoted.state is VerificationState.VERIFIED_PRIMARY
    assert promoted.verification_method is VerificationMethod.LOCAL_PRIMARY
    assert promoted.verified_excerpt == candidate
    assert promoted.locator is not None
    assert "src-course" in promoted.locator
    assert "page=2" in promoted.locator
    assert SOURCE_KEY in promoted.locator
    assert next(row for row in updated.checklist if row.id == "check-verified") == untouched
    assert updated.updated_at != project.updated_at


def test_auto_verify_non_hit_and_empty_candidate_remain_pending(monkeypatch) -> None:
    _install_course_source(monkeypatch, {1: "原文只有这一句。"})
    missing = _checklist_item("check-missing", candidate_excerpt="判决中不存在的一句话。")
    empty = _checklist_item("check-empty", candidate_excerpt="")
    project = _project(checklist=[missing, empty], selected_sources=[_selected_source()])
    calls, _resets = _patch_candidate_extraction(monkeypatch, [])

    updated, _coverage = auto_verify_checklist(project)

    assert len(calls) == 1

    assert [item.state for item in updated.checklist] == [
        VerificationState.NEEDS_HUMAN_CHECK,
        VerificationState.NEEDS_HUMAN_CHECK,
    ]
    assert all(item.verification_method is None for item in updated.checklist)
    assert all(item.verified_excerpt is None for item in updated.checklist)
    assert updated.updated_at == project.updated_at


def test_auto_verify_source_ids_are_strict_for_existing_candidates(monkeypatch) -> None:
    _install_course_source(monkeypatch, {1: "另一份材料中的精确原文。"})
    item = _checklist_item(
        candidate_excerpt="另一份材料中的精确原文。",
        source_ids=["assignment-prompt"],
    )
    project = _project(checklist=[item], selected_sources=[_selected_source()])

    async def forbidden_complete(**_kwargs):
        raise AssertionError("no extraction model call is possible without a scoped source segment")

    monkeypatch.setattr(phase34_verify_draft, "complete", forbidden_complete)
    updated, _coverage = auto_verify_checklist(project)

    assert updated.checklist[0].state is VerificationState.NEEDS_HUMAN_CHECK
    assert updated.checklist[0].locator is None
    assert updated.checklist[0].verified_excerpt is None


def test_auto_verify_with_no_pending_items_returns_without_source_or_model_work(
    monkeypatch,
) -> None:
    verified = _checklist_item(state=VerificationState.VERIFIED_PRIMARY)
    project = _project(checklist=[verified], selected_sources=[_selected_source()])

    async def forbidden_library_views(_project):
        raise AssertionError("no source re-read is needed when nothing is pending")

    async def forbidden_complete(**_kwargs):
        raise AssertionError("no extraction model call is needed when nothing is pending")

    monkeypatch.setattr(
        phase34_verify_draft.phase01_digest, "_library_views", forbidden_library_views
    )
    monkeypatch.setattr(phase34_verify_draft, "complete", forbidden_complete)
    updated, _coverage = auto_verify_checklist(project)

    assert updated.checklist == project.checklist


def test_candidate_extraction_promotes_initially_empty_item_with_exact_source_text(
    monkeypatch,
) -> None:
    excerpt = "原判决写明  关键事实，并连接争议焦点。"
    _install_course_source(monkeypatch, {1: f"第一段。\n\n{excerpt}"})
    item = _checklist_item(candidate_excerpt="")
    project = _project(checklist=[item], selected_sources=[_selected_source()])
    calls, resets = _patch_candidate_extraction(
        monkeypatch,
        [{"item_id": item.id, "source_id": "src-course", "excerpt": excerpt}],
    )

    updated, _coverage = auto_verify_checklist(project)

    row = updated.checklist[0]
    assert row.state is VerificationState.VERIFIED_PRIMARY
    assert row.candidate_excerpt == excerpt
    assert row.verified_excerpt == excerpt
    assert row.verification_method is VerificationMethod.LOCAL_PRIMARY
    assert row.locator is not None and "src-course" in row.locator
    assert len(calls) == 1
    assert resets == ["scoped-token"]
    payload = calls[0]["payload"]
    assert set(payload) == {"task", "coverage", "pending_items", "source_segments"}
    assert payload["pending_items"] == [
        {
            "id": item.id,
            "element": item.element,
            "source_type": item.source_type.value,
            "oral_prompt": item.oral_defense_notes,
            "source_ids": item.source_ids,
        }
    ]
    assert "candidate_excerpt" not in payload["pending_items"][0]
    assert len(payload["source_segments"]) == 1
    assert payload["source_segments"][0]["source_id"] == "src-course"
    assert len(payload["source_segments"][0]["text"]) <= 3000


def test_candidate_extraction_schema_retry_then_exact_promotion(monkeypatch) -> None:
    excerpt = "第二次重试后出现的精确原文。"
    _install_course_source(monkeypatch, {1: excerpt})
    item = _checklist_item(candidate_excerpt="")
    project = _project(checklist=[item], selected_sources=[_selected_source()])

    def responder(payload, count):
        if count == 1:
            return json.dumps({"not_candidates": []}, ensure_ascii=False)
        assert payload["retry_reason"] == "schema_validation_failed"
        return json.dumps(
            {"candidates": [{"item_id": item.id, "source_id": "src-course", "excerpt": excerpt}]},
            ensure_ascii=False,
        )

    calls, resets = _patch_llm(monkeypatch, responder)
    updated, _coverage = auto_verify_checklist(project)

    assert len(calls) == 2
    assert resets == ["scoped-token", "scoped-token"]
    assert updated.checklist[0].state is VerificationState.VERIFIED_PRIMARY
    assert updated.checklist[0].candidate_excerpt == excerpt


def test_candidate_extraction_paraphrase_remains_pending(monkeypatch) -> None:
    _install_course_source(monkeypatch, {1: "原判决写明关键事实。"})
    item = _checklist_item(candidate_excerpt="")
    project = _project(checklist=[item], selected_sources=[_selected_source()])
    calls, _resets = _patch_candidate_extraction(
        monkeypatch,
        [
            {
                "item_id": item.id,
                "source_id": "src-course",
                "excerpt": "这句话是对原判决内容的转述。",
            }
        ],
    )

    updated, _coverage = auto_verify_checklist(project)

    assert len(calls) == 1
    assert updated.checklist[0].state is VerificationState.NEEDS_HUMAN_CHECK
    assert updated.checklist[0].candidate_excerpt == ""
    assert updated.checklist[0].verified_excerpt is None


def test_candidate_extraction_rejects_exact_match_outside_source_id_scope(monkeypatch) -> None:
    second_key = "course_material:law:mat-2"
    digest = _digest()
    digest.source_manifest.append(
        DigestSourceManifestEntry(
            source_id="src-other",
            source_type=DigestSourceType.COURSE_SOURCE,
            label="Other material",
            locator=second_key,
            sha256="c" * 64,
        )
    )

    async def resolve_library(library_id: str):
        assert library_id == "course:law"
        return {
            "sources": [
                {
                    "key": SOURCE_KEY,
                    "kind": "course_material",
                    "ref_id": "mat-1",
                    "label": "Judgment materials",
                    "available": True,
                    "qa_ready": True,
                    "ref": {"material_id": "mat-1", "version": VERSION},
                },
                {
                    "key": second_key,
                    "kind": "course_material",
                    "ref_id": "mat-2",
                    "label": "Other material",
                    "available": True,
                    "qa_ready": True,
                    "ref": {"material_id": "mat-2", "version": VERSION},
                },
            ]
        }

    async def material_detail(library_id, material_id, *, source="", version=""):
        assert library_id == "course:law"
        return {
            "material": {"id": material_id, "filename": f"{material_id}.pdf", "version": VERSION}
        }

    async def material_pages(library_id, material_id, page_number=None, *, source="", version=""):
        assert library_id == "course:law"
        text = {
            "mat-1": "正确来源中的精确原文。",
            "mat-2": "错误来源中的精确原文。",
        }[material_id]
        if page_number is None:
            return {"pages": [{"number": 1, "status": "available"}]}
        return {"page": {"number": 1, "status": "available", "text": text}}

    monkeypatch.setattr(
        phase34_verify_draft.study_library, "resolve_library_access", resolve_library
    )
    monkeypatch.setattr(
        phase34_verify_draft.study_library, "library_material_detail", material_detail
    )
    monkeypatch.setattr(
        phase34_verify_draft.study_library, "library_material_pages", material_pages
    )
    item = _checklist_item(candidate_excerpt="", source_ids=["src-course"])
    second_ref = WritingSourceRef(
        kind="course_material",
        library_id="course:law",
        source_key=second_key,
        label="Other material",
        version=VERSION,
    )
    project = _project(
        checklist=[item],
        selected_sources=[_selected_source(), second_ref],
        digest=digest,
    )
    calls, _resets = _patch_candidate_extraction(
        monkeypatch,
        [
            {
                "item_id": item.id,
                "source_id": "src-other",
                "excerpt": "错误来源中的精确原文。",
            }
        ],
    )

    updated, _coverage = auto_verify_checklist(project)

    assert len(calls) == 1
    assert updated.checklist[0].state is VerificationState.NEEDS_HUMAN_CHECK
    assert updated.checklist[0].candidate_excerpt == ""
    assert updated.checklist[0].verified_excerpt is None


def test_candidate_extraction_model_failure_is_not_silent(monkeypatch) -> None:
    _install_course_source(monkeypatch, {1: "精确原文。"})
    item = _checklist_item(candidate_excerpt="")
    project = _project(checklist=[item], selected_sources=[_selected_source()])

    def responder(_payload, _count):
        raise RuntimeError("scripted model failure")

    _patch_llm(monkeypatch, responder)
    with pytest.raises(RuntimeError, match="scripted model failure"):
        auto_verify_checklist(project)


def test_auto_verify_web_search_failure_is_structured(monkeypatch) -> None:
    _install_course_source(monkeypatch, {1: "本地原文。"})
    item = _checklist_item(candidate_excerpt="无法命中的原文。")
    project = _project(checklist=[item], selected_sources=[_selected_source()])
    _patch_candidate_extraction(monkeypatch, [])

    def failing_web_search(*_args, **_kwargs):
        raise RuntimeError("scripted search outage")

    monkeypatch.setattr(phase34_verify_draft, "web_search", failing_web_search)
    with pytest.raises(WritingVerifyDraftError) as raised:
        auto_verify_checklist(project, allow_web_search=True)

    assert raised.value.code == "web_search_error"
    assert raised.value.field == f"checklist.{item.id}.web_candidates"


def test_auto_verify_item_scope_and_unknown_ids(monkeypatch) -> None:
    _install_course_source(monkeypatch, {1: "精确原文。"})
    first = _checklist_item("check-first", candidate_excerpt="精确原文。")
    second = _checklist_item("check-second", candidate_excerpt="精确原文。")
    project = _project(checklist=[first, second], selected_sources=[_selected_source()])

    scoped, _coverage = auto_verify_checklist(project, item_ids=["check-first"])

    assert next(item for item in scoped.checklist if item.id == "check-first").state is (
        VerificationState.VERIFIED_PRIMARY
    )
    assert next(item for item in scoped.checklist if item.id == "check-second").state is (
        VerificationState.NEEDS_HUMAN_CHECK
    )
    with pytest.raises(WritingVerifyDraftError) as raised:
        auto_verify_checklist(project, item_ids=["missing-item"])
    assert raised.value.code == "unknown_checklist_item"
    assert raised.value.field == "checklist.missing-item"


def test_auto_verify_web_candidates_are_bounded_and_never_promote(monkeypatch) -> None:
    _install_course_source(monkeypatch, {1: "本地原文不含候选句。"})
    queries: list[str] = []

    def fake_web_search(query: str, **kwargs):
        queries.append(query)
        assert kwargs["max_results"] == 5
        return {
            "search_results": [
                {
                    "title": f"Result {index}",
                    "url": f"https://example.edu/source-{index}",
                    "snippet": f"Useful secondary snippet {index}",
                }
                for index in range(1, 8)
            ]
        }

    monkeypatch.setattr(phase34_verify_draft, "web_search", fake_web_search)
    item = _checklist_item(candidate_excerpt="无法本地命中的句子。")
    project = _project(checklist=[item], selected_sources=[_selected_source()])
    _patch_candidate_extraction(monkeypatch, [])

    updated, _coverage = auto_verify_checklist(project, allow_web_search=True)

    row = updated.checklist[0]
    assert queries and "无法本地命中的句子" in queries[0]
    assert len(row.web_candidates) == 5
    assert row.web_candidates[0].title == "Result 1"
    assert row.web_candidates[0].url == "https://example.edu/source-1"
    assert row.state is VerificationState.NEEDS_HUMAN_CHECK
    assert row.verification_method is None
    assert row.verified_excerpt is None


def test_auto_verify_web_search_error_result_is_structured(monkeypatch) -> None:
    _install_course_source(monkeypatch, {1: "本地原文。"})
    item = _checklist_item(candidate_excerpt="无法命中的原文。")
    project = _project(checklist=[item], selected_sources=[_selected_source()])
    _patch_candidate_extraction(monkeypatch, [])

    def disabled_web_search(*_args, **_kwargs):
        return {
            "search_results": [],
            "citations": [],
            "error_code": "web_search_disabled",
        }

    monkeypatch.setattr(phase34_verify_draft, "web_search", disabled_web_search)
    with pytest.raises(WritingVerifyDraftError) as raised:
        auto_verify_checklist(project, allow_web_search=True)

    assert raised.value.code == "web_search_error"
    assert "web_search_disabled" in raised.value.message


def test_manual_primary_statue_requires_and_preserves_substantive_human_evidence() -> None:
    item = _checklist_item()
    sentinel = _checklist_item("check-other")
    project = _project(checklist=[item, sentinel])
    details = PrimaryVerificationDetails(
        statute_version="2021 年修正本",
        verbatim_excerpt=" statute exact original wording ",
        original_page_numbers="第 3-4 页",
    )

    updated = update_checklist_item(
        project,
        item.id,
        target_state=VerificationState.VERIFIED_PRIMARY,
        locator="原始法律文本第 3 页",
        verified_excerpt="statute exact original wording",
        verification_method=VerificationMethod.HUMAN_PRIMARY,
        primary_details=details,
    )

    changed = next(row for row in updated.checklist if row.id == item.id)
    assert changed.state is VerificationState.VERIFIED_PRIMARY
    assert changed.locator == "原始法律文本第 3 页"
    assert changed.verified_excerpt == "statute exact original wording"
    assert changed.verification_method is VerificationMethod.HUMAN_PRIMARY
    assert changed.primary_details == details
    assert next(row for row in updated.checklist if row.id == sentinel.id) == sentinel


@pytest.mark.parametrize(
    ("source_type", "details", "missing_field"),
    [
        (
            ChecklistSourceType.STATUTE,
            PrimaryVerificationDetails(verbatim_excerpt="原文", original_page_numbers="第3页"),
            "statute_version",
        ),
        (
            ChecklistSourceType.JUDGMENT_OR_CASE,
            PrimaryVerificationDetails(
                case_number="(2024)京01民终1号",
                court="北京市第一中级人民法院",
                verbatim_excerpt="判决原文",
                original_page_numbers="第5页",
            ),
            "presiding_judge",
        ),
        (
            ChecklistSourceType.STANDARD,
            PrimaryVerificationDetails(verbatim_excerpt="标准原文"),
            "standard_number",
        ),
        (
            ChecklistSourceType.DATASET,
            PrimaryVerificationDetails(original_data_reference="table.csv row 3"),
            "key_numbers_or_verbatim_excerpt",
        ),
        (
            ChecklistSourceType.JOURNAL_ARTICLE,
            PrimaryVerificationDetails(verbatim_excerpt="论文原文"),
            "original_page_numbers_or_other_reference",
        ),
    ],
)
def test_manual_primary_strict_minimums_are_machine_readable(
    source_type: ChecklistSourceType,
    details: PrimaryVerificationDetails,
    missing_field: str,
) -> None:
    item = _checklist_item(source_type=source_type)
    project = _project(checklist=[item])

    with pytest.raises(WritingVerifyDraftError) as raised:
        update_checklist_item(
            project,
            item.id,
            target_state=VerificationState.VERIFIED_PRIMARY,
            locator="original location",
            verified_excerpt="原文",
            verification_method=VerificationMethod.HUMAN_PRIMARY,
            primary_details=details,
        )

    assert raised.value.code == "insufficient_primary_evidence"
    assert raised.value.field == f"checklist.{item.id}.primary_details"
    assert any(missing_field in reason.field for reason in raised.value.missing_reasons)


@pytest.mark.parametrize(
    ("source_type", "details"),
    [
        (
            ChecklistSourceType.JUDGMENT_OR_CASE,
            PrimaryVerificationDetails(
                case_number="(2024)京01民终1号",
                court="北京市第一中级人民法院",
                presiding_judge="张三",
                verbatim_excerpt="判决原文",
                original_page_numbers="第5页",
            ),
        ),
        (
            ChecklistSourceType.STANDARD,
            PrimaryVerificationDetails(
                standard_number="GB/T 1.1-2020", verbatim_excerpt="标准原文"
            ),
        ),
        (
            ChecklistSourceType.DATASET,
            PrimaryVerificationDetails(
                original_data_reference="table.csv row 3", key_numbers=["42.0%"]
            ),
        ),
        (
            ChecklistSourceType.COURSE_MATERIAL,
            PrimaryVerificationDetails(
                original_page_numbers="讲义第 8 页", verbatim_excerpt="课程原文"
            ),
        ),
        (
            ChecklistSourceType.OTHER,
            PrimaryVerificationDetails(
                other_reference="档案盒 A-1", verbatim_excerpt="一般资料原文"
            ),
        ),
    ],
)
def test_manual_primary_minimums_accept_each_supported_source_family(
    source_type: ChecklistSourceType,
    details: PrimaryVerificationDetails,
) -> None:
    item = _checklist_item(source_type=source_type)
    project = _project(checklist=[item])

    updated = update_checklist_item(
        project,
        item.id,
        target_state=VerificationState.VERIFIED_PRIMARY,
        locator="original location",
        verified_excerpt="原文",
        verification_method=VerificationMethod.HUMAN_PRIMARY,
        primary_details=details,
    )

    assert updated.checklist[0].state is VerificationState.VERIFIED_PRIMARY


def test_manual_secondary_and_pending_transitions_are_explicit_and_coherent() -> None:
    details = PrimaryVerificationDetails(
        statute_version="2021 年修正本",
        verbatim_excerpt="原文",
        original_page_numbers="第3页",
    )
    project = _project(checklist=[_checklist_item()])
    primary = update_checklist_item(
        project,
        "check-statute",
        target_state=VerificationState.VERIFIED_PRIMARY,
        locator="原文第3页",
        verified_excerpt="原文",
        verification_method=VerificationMethod.HUMAN_PRIMARY,
        primary_details=details,
    )

    secondary = update_checklist_item(
        primary,
        "check-statute",
        target_state=VerificationState.SECONDARY_CITED,
        secondary_source_note="无法取得原件，转引自课堂讲义第 8 页。",
        secondary_confirmed=True,
    )
    row = secondary.checklist[0]
    assert row.state is VerificationState.SECONDARY_CITED
    assert row.secondary_source_note == "无法取得原件，转引自课堂讲义第 8 页。"
    assert row.locator is None
    assert row.verified_excerpt is None
    assert row.verification_method is None
    assert row.primary_details is None

    pending = update_checklist_item(
        secondary,
        "check-statute",
        target_state=VerificationState.NEEDS_HUMAN_CHECK,
    )
    row = pending.checklist[0]
    assert row.state is VerificationState.NEEDS_HUMAN_CHECK
    assert row.secondary_source_note is None
    assert row.verified_excerpt is None


def test_manual_secondary_requires_note_and_confirmation_without_primary_evidence() -> None:
    project = _project(checklist=[_checklist_item()])

    with pytest.raises(WritingVerifyDraftError) as unconfirmed:
        update_checklist_item(
            project,
            "check-statute",
            target_state=VerificationState.SECONDARY_CITED,
            secondary_source_note="转引自课堂讲义。",
            secondary_confirmed=False,
        )
    assert unconfirmed.value.code == "secondary_confirmation_required"

    with pytest.raises(WritingVerifyDraftError) as missing_note:
        update_checklist_item(
            project,
            "check-statute",
            target_state=VerificationState.SECONDARY_CITED,
            secondary_confirmed=True,
        )
    assert missing_note.value.code == "missing_secondary_source_note"

    with pytest.raises(WritingVerifyDraftError) as conflicting:
        update_checklist_item(
            project,
            "check-statute",
            target_state=VerificationState.SECONDARY_CITED,
            secondary_source_note="转引自课堂讲义。",
            secondary_confirmed=True,
            verified_excerpt="不应要求原文",
        )
    assert conflicting.value.code == "conflicting_verification_evidence"


def test_manual_update_rejects_unknown_item_without_mutating_others() -> None:
    project = _project(checklist=[_checklist_item()])
    with pytest.raises(WritingVerifyDraftError) as raised:
        update_checklist_item(
            project,
            "missing",
            target_state=VerificationState.NEEDS_HUMAN_CHECK,
        )
    assert raised.value.code == "unknown_checklist_item"
    assert project.checklist[0].state is VerificationState.NEEDS_HUMAN_CHECK


def test_footnote_consistency_reports_orphans_unused_duplicates_and_empty() -> None:
    item = _checklist_item(state=VerificationState.VERIFIED_PRIMARY)
    footnotes = [
        _footnote("note-1", number=1, checklist_item_id=item.id),
        _footnote("note-2", number=2, checklist_item_id=item.id),
        _footnote("note-3", number=3, checklist_item_id=item.id),
    ]
    drafts = [
        _draft(
            "body-1",
            "Issue and facts",
            "正文使用。[^1] 缺锚。[^99]",
            footnote_ids=["note-1", "note-2", "note-3"],
        )
    ]
    project = _project(checklist=[item], section_drafts=drafts, footnotes=footnotes)
    project.footnotes[1].text = project.footnotes[0].text
    project.footnotes[2].text = ""

    report = validate_footnote_consistency(project)

    assert report.valid is False
    assert report.orphan_anchors == ["99"]
    assert report.unused_footnotes == ["note-2", "note-3"]
    assert report.duplicate_footnotes == ["note-2"]
    assert report.empty_footnotes == ["note-3"]
    assert report.per_section_distribution == {"body-1": 3}


def test_footnote_consistency_accepts_id_anchors_and_valid_distribution() -> None:
    item = _checklist_item(state=VerificationState.VERIFIED_PRIMARY)
    footnote = _footnote("note-1", number=7, checklist_item_id=item.id)
    draft = _draft(
        "body-1",
        "Issue and facts",
        "正文使用。[^note-1]",
        footnote_ids=["note-1"],
    )
    project = _project(checklist=[item], section_drafts=[draft], footnotes=[footnote])

    report = validate_footnote_consistency(project)

    assert report.valid is True
    assert report.orphan_anchors == []
    assert report.unused_footnotes == []
    assert report.per_section_distribution == {"body-1": 1}


def test_footnote_consistency_flags_globally_unassigned_footnotes() -> None:
    item = _checklist_item("check-verified", state=VerificationState.VERIFIED_PRIMARY)
    footnote = _footnote("note-unassigned", number=1, checklist_item_id=item.id)
    project = _project(checklist=[item], footnotes=[footnote])

    report = validate_footnote_consistency(project)

    assert report.valid is False
    assert report.unused_footnotes == ["note-unassigned"]


@pytest.mark.asyncio
async def test_generate_section_drafts_parallel_renumbers_and_isolates_prompts(monkeypatch) -> None:
    verified = _checklist_item(
        "check-verified",
        state=VerificationState.VERIFIED_PRIMARY,
        owning_section_id="body-1",
    )
    verified = verified.model_copy(
        update={
            "locator": "src-course page 2",
            "verified_excerpt": "原判决的精确原文。",
            "verification_method": VerificationMethod.LOCAL_PRIMARY,
        }
    )
    secondary = _checklist_item(
        "check-secondary",
        state=VerificationState.SECONDARY_CITED,
        source_type=ChecklistSourceType.JOURNAL_ARTICLE,
        owning_section_id="body-2",
    )
    secondary = secondary.model_copy(update={"secondary_source_note": "转引自课堂讲义第 8 页。"})
    pending = _checklist_item(
        "check-pending",
        source_type=ChecklistSourceType.DATASET,
        owning_section_id="body-2",
    )
    project = _project(
        body_count=4,
        checklist=[verified, secondary, pending],
        digest=_digest(class_b_canary=True),
    )
    active = 0
    max_active = 0

    def fake_activate(selection):
        return SimpleNamespace(model="scripted-phase34-model"), "scoped-token"

    async def fake_complete(*, prompt: str, system_prompt: str, max_retries: int, **kwargs):
        nonlocal active, max_active
        payload = json.loads(prompt)
        section_id = payload["section_budget"]["id"]
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.02)
        active -= 1
        footnotes = []
        markdown = f"{payload['section_budget']['title']} draft"
        if section_id == "body-1":
            markdown += "[^1]"
            footnotes = [
                {
                    "text": "原判决第 2 页。",
                    "checklist_item_id": "check-verified",
                    "citation_kind": "primary",
                }
            ]
        elif section_id == "body-2":
            markdown += "[待核验: check-pending][^1]"
            footnotes = [
                {
                    "text": "转引自课堂讲义第 8 页。",
                    "checklist_item_id": "check-secondary",
                    "citation_kind": "secondary",
                }
            ]
        return json.dumps(
            {"section_id": section_id, "markdown": markdown, "footnotes": footnotes},
            ensure_ascii=False,
        )

    monkeypatch.setattr(phase34_verify_draft, "_selection_for_request", lambda: None)
    monkeypatch.setattr(phase34_verify_draft, "activate_llm_selection", fake_activate)
    monkeypatch.setattr(phase34_verify_draft, "reset_llm_selection", lambda _token: None)
    monkeypatch.setattr(phase34_verify_draft, "complete", fake_complete)

    updated, report = await generate_section_drafts(project)

    assert max_active <= 3
    assert max_active > 1
    assert report.valid is True
    expected_ids = [section.id for section in _draftable_sections(project)]
    assert [draft.section_id for draft in updated.section_drafts] == expected_ids
    assert len(updated.footnotes) == 2
    assert [footnote.number for footnote in updated.footnotes] == [1, 2]
    body1 = next(draft for draft in updated.section_drafts if draft.section_id == "body-1")
    body2 = next(draft for draft in updated.section_drafts if draft.section_id == "body-2")
    assert "[^1]" in body1.markdown
    assert "[^2]" in body2.markdown
    assert body1.char_count == len(body1.markdown)
    assert body1.budget_status is BudgetStatus.WITHIN


@pytest.mark.asyncio
async def test_generate_prompt_contents_include_evidence_rules_but_no_class_b_canary(
    monkeypatch,
) -> None:
    verified = _checklist_item("check-verified", state=VerificationState.VERIFIED_PRIMARY)
    verified = verified.model_copy(
        update={
            "verified_excerpt": "精确原文证据。",
            "locator": "src-course page 2",
            "verification_method": VerificationMethod.HUMAN_PRIMARY,
        }
    )
    secondary = _checklist_item(
        "check-secondary",
        state=VerificationState.SECONDARY_CITED,
        owning_section_id="body-1",
    )
    secondary = secondary.model_copy(update={"secondary_source_note": "转引自讲义。"})
    pending = _checklist_item("check-pending", owning_section_id="body-1")
    project = _project(
        body_count=1,
        checklist=[verified, secondary, pending],
        digest=_digest(class_b_canary=True),
    )
    calls, _resets = _patch_llm(
        monkeypatch,
        lambda payload, _count: json.dumps(
            {"section_id": payload["section_budget"]["id"], "markdown": "正文", "footnotes": []},
            ensure_ascii=False,
        ),
    )

    await generate_section_drafts(project, section_ids=["body-1"])

    assert len(calls) == 1
    prompt = calls[0]["prompt"]
    assert CLASS_B_CANARY not in prompt
    assert "samples/" not in prompt
    assert "phase_history" not in prompt
    assert "精确原文证据。" in prompt
    assert "转引自讲义。" in prompt
    assert "[待核验: check-pending]" in prompt
    assert "transparent secondary-citation wording" in prompt
    payload = calls[0]["payload"]
    assert set(payload) <= {
        "task",
        "locked_blueprint",
        "section_budget",
        "checklist_entries",
        "digest_outline",
        "format_metadata",
    }


@pytest.mark.asyncio
async def test_selective_regeneration_preserves_unrelated_sections(monkeypatch) -> None:
    project = _project(body_count=2)
    drafts = []
    for section in _draftable_sections(project):
        text = f"Preserve {section.id} exactly."
        drafts.append(
            _draft(
                section.id,
                section.title,
                text,
                minimum=section.min_chars,
                maximum=section.max_chars,
            )
        )
    project = project.model_copy(update={"section_drafts": drafts})
    calls, _resets = _patch_llm(
        monkeypatch,
        lambda payload, _count: json.dumps(
            {
                "section_id": payload["section_budget"]["id"],
                "markdown": "Regenerated body one.",
                "footnotes": [],
            },
            ensure_ascii=False,
        ),
    )

    updated, report = await generate_section_drafts(project, section_ids=["body-1"])

    assert len(calls) == 1
    assert report.valid is True
    assert next(d for d in updated.section_drafts if d.section_id == "body-1").markdown == (
        "Regenerated body one."
    )
    assert next(d for d in updated.section_drafts if d.section_id == "body-2").markdown == (
        "Preserve body-2 exactly."
    )
    assert next(d for d in updated.section_drafts if d.section_id == "abstract").markdown == (
        "Preserve abstract exactly."
    )


@pytest.mark.asyncio
async def test_duplicate_section_titles_keep_positional_outline_and_id_scoped_evidence(
    monkeypatch,
) -> None:
    digest = _digest().model_copy(
        update={
            "logic_outline": [
                DigestOutlineItem(
                    id="logic-first",
                    position=0,
                    title="Analysis",
                    summary="First distinct analysis subtree.",
                    source_ids=["src-course"],
                ),
                DigestOutlineItem(
                    id="logic-second",
                    position=1,
                    title="Analysis",
                    summary="Second distinct analysis subtree.",
                    source_ids=["src-course"],
                ),
            ],
            "prompt_mapping": [],
        }
    )
    project = _project(
        body_count=2,
        digest=digest,
        checklist=[
            _local_verified_item("check-first", owning_section_id="body-1"),
            _local_verified_item("check-second", owning_section_id="body-2"),
        ],
    )
    assert project.budget is not None
    for section in project.budget.sections:
        if section.kind == BudgetSectionKind.BODY:
            section.title = "Analysis"

    def responder(payload, _count):
        return json.dumps(
            {
                "section_id": payload["section_budget"]["id"],
                "markdown": f"{payload['section_budget']['id']} draft.",
                "footnotes": [],
            },
            ensure_ascii=False,
        )

    calls, _resets = _patch_llm(monkeypatch, responder)
    _updated, report = await generate_section_drafts(project, section_ids=["body-1", "body-2"])

    assert report.valid is True
    payloads = {
        json.loads(call["prompt"])["section_budget"]["id"]: json.loads(call["prompt"])
        for call in calls
    }
    assert [row["id"] for row in payloads["body-1"]["checklist_entries"]] == ["check-first"]
    assert [row["id"] for row in payloads["body-2"]["checklist_entries"]] == ["check-second"]
    assert [row["id"] for row in payloads["body-1"]["digest_outline"]] == ["logic-first"]
    assert [row["id"] for row in payloads["body-2"]["digest_outline"]] == ["logic-second"]


@pytest.mark.asyncio
async def test_generation_retries_schema_correction_once_then_succeeds(monkeypatch) -> None:
    project = _project(body_count=1)

    def responder(payload, count):
        if count == 1:
            return json.dumps({"section_id": "body-1"}, ensure_ascii=False)
        assert payload["retry_reason"] == "schema_validation_failed"
        return json.dumps(
            {"section_id": "body-1", "markdown": "Corrected draft.", "footnotes": []},
            ensure_ascii=False,
        )

    calls, resets = _patch_llm(monkeypatch, responder)

    updated, report = await generate_section_drafts(project, section_ids=["body-1"])

    assert len(calls) == 2
    assert resets == ["scoped-token", "scoped-token"]
    assert report.valid is True
    assert updated.section_drafts[0].markdown == "Corrected draft."


@pytest.mark.asyncio
async def test_generation_rejects_invalid_citation_after_bounded_retry(monkeypatch) -> None:
    project = _project(body_count=1, checklist=[_checklist_item("check-pending")])

    def responder(_payload, _count):
        return json.dumps(
            {
                "section_id": "body-1",
                "markdown": "正文。[^1]",
                "footnotes": [
                    {
                        "text": "把未核验内容伪装成第一手来源。",
                        "checklist_item_id": "check-pending",
                        "citation_kind": "primary",
                    }
                ],
            },
            ensure_ascii=False,
        )

    calls, _resets = _patch_llm(monkeypatch, responder)

    with pytest.raises(WritingVerifyDraftError) as raised:
        await generate_section_drafts(project, section_ids=["body-1"])
    assert raised.value.code == "invalid_citation"
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_generation_rejects_malformed_footnote_anchors_and_unknown_sections(
    monkeypatch,
) -> None:
    project = _project(body_count=1)

    def malformed(_payload, _count):
        return json.dumps(
            {
                "section_id": "body-1",
                "markdown": "正文没有锚点。",
                "footnotes": [
                    {
                        "text": "原文脚注。",
                        "checklist_item_id": "check-statute",
                        "citation_kind": "primary",
                    }
                ],
            },
            ensure_ascii=False,
        )

    item = _checklist_item("check-statute", state=VerificationState.VERIFIED_PRIMARY)
    project = project.model_copy(update={"checklist": [item]})
    calls, _resets = _patch_llm(monkeypatch, malformed)
    with pytest.raises(WritingVerifyDraftError) as malformed_error:
        await generate_section_drafts(project, section_ids=["body-1"])
    assert malformed_error.value.code == "malformed_footnotes"
    assert len(calls) == 2

    calls.clear()
    with pytest.raises(WritingVerifyDraftError) as unknown:
        await generate_section_drafts(project, section_ids=["title"])
    assert unknown.value.code == "invalid_section_id"
    assert calls == []


@pytest.mark.asyncio
async def test_selective_regeneration_renumbers_existing_and_new_footnotes(monkeypatch) -> None:
    existing_item = _local_verified_item("check-existing", owning_section_id="body-1")
    generated_item = _local_verified_item("check-generated", owning_section_id="body-2").model_copy(
        update={"locator": "src-course page 3", "verified_excerpt": "另一处精确原文。"}
    )
    project = _complete_project(checklist=[existing_item, generated_item])
    existing_note = _footnote(
        "note-existing",
        number=7,
        text="第一手核验来源：src-course page 2。",
        checklist_item_id="check-existing",
    )
    drafts = []
    for draft in project.section_drafts:
        if draft.section_id == "body-1":
            draft = draft.model_copy(
                update={"markdown": "保留第一节。[^7]", "footnote_ids": ["note-existing"]}
            )
        drafts.append(draft)
    project = project.model_copy(update={"section_drafts": drafts, "footnotes": [existing_note]})
    _patch_llm(
        monkeypatch,
        lambda payload, _count: json.dumps(
            {
                "section_id": payload["section_budget"]["id"],
                "markdown": "重新生成第二节。[^1]",
                "footnotes": [
                    {
                        "checklist_item_id": "check-generated",
                        "citation_kind": "primary",
                    }
                ],
            },
            ensure_ascii=False,
        ),
    )

    updated, report = await generate_section_drafts(project, section_ids=["body-2"])

    assert report.valid is True
    assert [footnote.number for footnote in updated.footnotes] == [1, 2]
    assert [footnote.id for footnote in updated.footnotes] == ["note-existing", "fn-body-2-1"]
    assert next(d for d in updated.section_drafts if d.section_id == "body-1").markdown == (
        "保留第一节。[^1]"
    )
    assert next(d for d in updated.section_drafts if d.section_id == "body-2").markdown == (
        "重新生成第二节。[^2]"
    )


def test_manual_section_update_after_export_marks_docx_and_measurement_stale_in_response() -> None:
    project = _complete_project()
    project = project.model_copy(update=_fresh_layout_artifact_update(project))

    updated, report = update_section_draft(project, "body-1", "人工改写后的正文。", [])

    assert report.valid is True
    assert updated.docx_export is not None
    assert updated.layout_measurement is not None
    assert updated.docx_export.stale is True
    assert updated.docx_export.stale_reason == "content_changed_by_manual_section_update"
    assert updated.layout_measurement.stale is True
    assert updated.layout_measurement.stale_reason == "content_changed_by_manual_section_update"
    response = updated.model_dump(mode="json")
    assert response["docx_export"]["stale"] is True
    assert response["layout_measurement"]["stale"] is True


@pytest.mark.asyncio
async def test_section_regeneration_after_export_marks_docx_and_measurement_stale(
    monkeypatch,
) -> None:
    project = _complete_project()
    project = project.model_copy(update=_fresh_layout_artifact_update(project))
    _patch_llm(
        monkeypatch,
        lambda payload, _count: json.dumps(
            {
                "section_id": payload["section_budget"]["id"],
                "markdown": "重新生成的正文。",
                "footnotes": [],
            },
            ensure_ascii=False,
        ),
    )

    updated, report = await generate_section_drafts(project, section_ids=["body-1"])

    assert report.valid is True
    assert updated.docx_export is not None
    assert updated.layout_measurement is not None
    assert updated.docx_export.stale is True
    assert updated.docx_export.stale_reason == "content_changed_by_section_regeneration"
    assert updated.layout_measurement.stale is True
    assert updated.layout_measurement.stale_reason == "content_changed_by_section_regeneration"


def test_update_section_draft_replaces_one_section_recomputes_and_reports() -> None:
    verified = _local_verified_item()
    project = _complete_project(checklist=[verified])
    other = next(draft for draft in project.section_drafts if draft.section_id == "body-2")
    replacement_note = _footnote(
        "manual-note",
        number=7,
        text="第一手核验来源：src-course page 2。",
        checklist_item_id="check-verified",
    )
    markdown = "人工修订本节，引用证据。[^manual-note]"

    updated, report = update_section_draft(
        project,
        "body-1",
        markdown,
        [replacement_note],
    )

    draft = next(row for row in updated.section_drafts if row.section_id == "body-1")
    assert draft.markdown == markdown
    assert draft.char_count == len(markdown)
    assert draft.budget_status is BudgetStatus.WITHIN
    assert draft.footnote_ids == ["manual-note"]
    assert next(row for row in updated.section_drafts if row.section_id == "body-2") == other
    assert [footnote.id for footnote in updated.footnotes] == ["manual-note"]
    assert report.valid is True
    assert report.per_section_distribution["body-1"] == 1
    assert "[^manual-note]: 第一手核验来源：src-course page 2。" in assemble_full_markdown(updated)


def test_update_section_draft_rejects_locked_gate2_unknown_section_and_invalid_citation() -> None:
    verified = _checklist_item("check-verified", state=VerificationState.VERIFIED_PRIMARY)
    project = _complete_project(checklist=[verified])
    locked = _gate2_locked(project)
    with pytest.raises(WritingVerifyDraftError) as gate_error:
        update_section_draft(locked, "body-1", "text", [])
    assert gate_error.value.code == "gate2_locked"

    with pytest.raises(WritingVerifyDraftError) as unknown:
        update_section_draft(project, "not-a-section", "text", [])
    assert unknown.value.code == "unknown_section_id"

    bad_note = _footnote(
        "bad-note",
        number=1,
        text="不存在的核验项。",
        checklist_item_id="missing-check",
    )
    with pytest.raises(WritingVerifyDraftError) as invalid:
        update_section_draft(project, "body-1", "text[^bad-note]", [bad_note])
    assert invalid.value.code == "invalid_citation"


def test_assemble_full_markdown_is_budget_ordered_with_bottom_definitions() -> None:
    item = _checklist_item("check-verified", state=VerificationState.VERIFIED_PRIMARY)
    footnote = _footnote("note-1", number=1, checklist_item_id=item.id)
    project = _project(checklist=[item], footnotes=[footnote])
    sections = {section.id: section for section in _draftable_sections(project)}
    body = sections["body-1"]
    conclusion = sections["conclusion"]
    abstract = sections["abstract"]
    body2 = sections["body-2"]
    drafts = [
        _draft(
            conclusion.id,
            conclusion.title,
            "结论。",
            minimum=conclusion.min_chars,
            maximum=conclusion.max_chars,
        ),
        _draft(
            body.id,
            body.title,
            "正文。[^1]",
            minimum=body.min_chars,
            maximum=body.max_chars,
            footnote_ids=["note-1"],
        ),
        _draft(
            body2.id,
            body2.title,
            "第二部分。",
            minimum=body2.min_chars,
            maximum=body2.max_chars,
        ),
        _draft(
            abstract.id,
            abstract.title,
            "摘要。",
            minimum=abstract.min_chars,
            maximum=abstract.max_chars,
        ),
    ]
    project = project.model_copy(update={"section_drafts": drafts})

    assert assemble_full_markdown(project) == (
        "# Original evidence in student writing\n\n"
        "## Abstract\n\n摘要。\n\n"
        "## Issue and facts\n\n正文。[^1]\n\n"
        "## Rule application\n\n第二部分。\n\n"
        "## Conclusion\n\n结论。\n\n"
        "[^1]: Original judgment page 3.\n"
    )


def test_assemble_full_markdown_uses_writing_workbench_one_million_cap() -> None:
    within_previous_board_cap = _project_with_assembled_length(80_010)
    assert len(assemble_full_markdown(within_previous_board_cap)) == 80_010

    over_workbench_cap = _project_with_assembled_length(MAX_FULL_MARKDOWN_CHARS + 10)
    with pytest.raises(WritingVerifyDraftError) as raised:
        assemble_full_markdown(over_workbench_cap)
    assert raised.value.code == "artifact_too_large"
    assert "1000000" in raised.value.message.replace(",", "")


@pytest.mark.parametrize("target_length", [79_990, 80_000, 80_010])
def test_task_board_snapshot_boundary_preserves_short_fulltext_and_marks_long_snapshot(
    target_length: int,
) -> None:
    project = _project_with_assembled_length(target_length)
    full_markdown = assemble_full_markdown(project)
    snapshot = build_task_board_snapshot(project, full_markdown)

    assert len(full_markdown) == target_length
    assert len(snapshot) <= TASK_BOARD_ARTIFACT_MAX_CHARS
    if target_length <= TASK_BOARD_ARTIFACT_MAX_CHARS:
        assert snapshot == full_markdown
        return

    fingerprint = hashlib.sha256(full_markdown.encode("utf-8")).hexdigest()
    assert snapshot != full_markdown
    assert snapshot.startswith("> 写作工作台快照：这不是完整正文。")
    assert "完整全文与全部脚注保存在 6 阶段写作工作台" in snapshot
    assert f"完整全文真实字符数: {len(full_markdown)}" in snapshot
    assert f"完整全文 SHA-256 指纹: {fingerprint}" in snapshot
    assert "Sections / 总章节数: 1" in snapshot
    assert "Footnotes / 总脚注数: 1" in snapshot
    assert f"Issue and facts: {len(project.section_drafts[0].markdown)} characters" in snapshot
    assert "受控截断的前导节选" in snapshot
    assert full_markdown[:120] in snapshot


def test_task_board_snapshot_hash_changes_when_only_truncated_tail_changes() -> None:
    project = _project_with_assembled_length(80_010)
    full_markdown = assemble_full_markdown(project)
    first = build_task_board_snapshot(project, full_markdown)

    changed_note = project.footnotes[0].model_copy(
        update={"text": "X" + project.footnotes[0].text[1:]}
    )
    changed = project.model_copy(update={"footnotes": [changed_note]})
    changed_full = assemble_full_markdown(changed)
    second = build_task_board_snapshot(changed, changed_full)

    assert len(changed_full) == len(full_markdown)
    assert changed_full[:1000] == full_markdown[:1000]
    assert second != first
    assert hashlib.sha256(changed_full.encode("utf-8")).hexdigest() in second


def test_validate_gate2_collects_every_structured_missing_reason() -> None:
    pending = _checklist_item("check-pending")
    project = _project(gates=default_gates(), checklist=[pending])
    sections = {section.id: section for section in _draftable_sections(project)}
    abstract = sections["abstract"]
    body = sections["body-1"]
    drafts = [
        _draft(
            abstract.id,
            abstract.title,
            "",
            minimum=0,
            maximum=abstract.max_chars,
        ),
        _draft(
            body.id,
            body.title,
            "正文 [待核验: check-pending] 缺脚注。[^99]",
            minimum=body.min_chars,
            maximum=body.max_chars,
        ),
    ]
    project = project.model_copy(update={"section_drafts": drafts})

    reasons = validate_gate2(project, False)
    codes = {reason.code for reason in reasons}

    assert "gate1_not_locked" in codes
    assert "checklist_needs_human_check" in codes
    assert "empty_section_draft" in codes
    assert "missing_section_draft" in codes
    assert "unresolved_verification_placeholder" in codes
    assert "footnote_consistency_invalid" in codes
    assert "confirmation_required" in codes
    assert all(reason.message for reason in reasons)
    assert all(reason.field for reason in reasons)


def test_validate_gate2_accepts_complete_confirmed_project() -> None:
    project = _complete_project()

    assert validate_gate2(project, True) == []
    reasons = validate_gate2(project, False)
    assert [reason.code for reason in reasons] == ["confirmation_required"]


def test_lock_gate2_state_errors_and_confirmation_validation() -> None:
    project = _complete_project()
    locked = _gate2_locked(project)
    with pytest.raises(WritingVerifyDraftError) as already:
        lock_gate2(locked, confirmed=True)
    assert already.value.code == "gate2_already_locked"

    incomplete = _project(checklist=[_checklist_item()])
    with pytest.raises(Gate2LockError) as rejected:
        lock_gate2(incomplete, confirmed=False)
    assert rejected.value.code == "gate2_lock_rejected"
    assert rejected.value.confirmation_required is True
    assert {reason.code for reason in rejected.value.missing_reasons} >= {
        "checklist_needs_human_check",
        "missing_section_draft",
        "confirmation_required",
    }


@pytest.fixture()
def board_workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("DEEPTUTOR_WORKSPACE_ROOT", raising=False)
    user = CurrentUser(
        "writing-phase34-test",
        "writing-phase34-test",
        "admin",
        UserScope("admin", "writing-phase34-test", tmp_path),
    )
    with user_context(user):
        get_account_path_service().ensure_all_directories()
        workspaces = ContentWorkspaceService()
        primary = workspaces.create_workspace("Primary writing")
        store = TaskBoardStore(tmp_path / "tasks.sqlite")
        monkeypatch.setattr(
            phase34_verify_draft,
            "get_task_board_store",
            lambda *args, **kwargs: store,
        )
        yield SimpleNamespace(root=tmp_path, workspaces=workspaces, primary=primary, store=store)


def test_lock_gate2_syncs_agent_confirmed_snapshot_to_real_task_board(board_workspace) -> None:
    workspace_id = board_workspace.primary["workspace_id"]
    created = board_workspace.store.create(
        CreateCard(
            title="写作任务",
            kind="coursework",
            workspace_id=workspace_id,
            artifact="Learner existing draft",
        )
    )
    card = board_workspace.store.card(created.created_card_id)
    project = _complete_project(task_id=card.id, workspace_id=workspace_id)
    expected = assemble_full_markdown(project)

    locked = lock_gate2(project, confirmed=True)

    assert locked.gates[GateId.GATE2].state is GateState.LOCKED
    assert locked.gates[GateId.GATE2].locked_at is not None
    assert locked.phase is WritingPhase.PHASE_5_POLISH
    assert locked.gates[GateId.GATE2].downstream_state is GateDownstreamState.CURRENT
    card_after = board_workspace.store.card(card.id)
    assert card_after.artifact == expected
    versions = board_workspace.store.artifact_versions(card.id, limit=10).items
    assert versions[0].version == 2
    assert versions[0].origin == "agent_confirmed"
    assert versions[0].artifact == expected
    assert versions[1].version == 1
    assert versions[1].origin == "learner"
    assert versions[1].artifact == "Learner existing draft"


def test_sync_gate2_snapshot_is_idempotent_on_repeated_call(board_workspace) -> None:
    workspace_id = board_workspace.primary["workspace_id"]
    created = board_workspace.store.create(
        CreateCard(
            title="写作任务",
            kind="coursework",
            workspace_id=workspace_id,
            artifact="Learner existing draft",
        )
    )
    card = board_workspace.store.card(created.created_card_id)
    project = _complete_project(task_id=card.id, workspace_id=workspace_id)
    snapshot = assemble_full_markdown(project)

    first = phase34_verify_draft.sync_gate2_snapshot_to_task_board(project, snapshot)
    revision_after_write = board_workspace.store.revision()
    second = phase34_verify_draft.sync_gate2_snapshot_to_task_board(project, snapshot)

    assert second == first
    assert board_workspace.store.revision() == revision_after_write
    versions = board_workspace.store.artifact_versions(card.id, limit=10).items
    assert len(versions) == 2
    assert [version.artifact for version in versions] == [snapshot, "Learner existing draft"]
    assert versions[0].origin == "agent_confirmed"


def test_sync_gate2_snapshot_long_document_is_explicit_deterministic_and_idempotent(
    board_workspace,
) -> None:
    workspace_id = board_workspace.primary["workspace_id"]
    created = board_workspace.store.create(
        CreateCard(title="写作任务", kind="coursework", workspace_id=workspace_id)
    )
    card = board_workspace.store.card(created.created_card_id)
    project = _project_with_assembled_length(80_010).model_copy(
        update={"task_id": card.id, "workspace_id": workspace_id}
    )
    full_markdown = assemble_full_markdown(project)
    expected_snapshot = build_task_board_snapshot(project, full_markdown)

    first = phase34_verify_draft.sync_gate2_snapshot_to_task_board(project, full_markdown)
    revision_after_write = board_workspace.store.revision()
    second = phase34_verify_draft.sync_gate2_snapshot_to_task_board(project, full_markdown)

    assert second == first
    assert board_workspace.store.revision() == revision_after_write
    artifact = board_workspace.store.card(card.id).artifact
    assert artifact == expected_snapshot
    assert len(artifact) <= TASK_BOARD_ARTIFACT_MAX_CHARS
    assert artifact != full_markdown
    assert hashlib.sha256(full_markdown.encode("utf-8")).hexdigest() in artifact
    assert "完整全文与全部脚注保存在 6 阶段写作工作台" in artifact
    versions = board_workspace.store.artifact_versions(card.id, limit=10).items
    assert len(versions) == 1
    assert versions[0].artifact == expected_snapshot
    assert versions[0].origin == "agent_confirmed"


def test_sync_gate2_snapshot_records_confirmed_provenance_once_for_identical_text(
    board_workspace,
) -> None:
    workspace_id = board_workspace.primary["workspace_id"]
    project = _complete_project(workspace_id=workspace_id)
    snapshot = assemble_full_markdown(project)
    created = board_workspace.store.create(
        CreateCard(
            title="写作任务",
            kind="coursework",
            workspace_id=workspace_id,
            artifact=snapshot,
        )
    )
    card = board_workspace.store.card(created.created_card_id)
    project = project.model_copy(update={"task_id": card.id})

    first = phase34_verify_draft.sync_gate2_snapshot_to_task_board(project, snapshot)
    revision_after_write = board_workspace.store.revision()
    second = phase34_verify_draft.sync_gate2_snapshot_to_task_board(project, snapshot)

    assert first.origin == "agent_confirmed"
    assert second == first
    assert board_workspace.store.revision() == revision_after_write
    versions = board_workspace.store.artifact_versions(card.id, limit=10).items
    assert len(versions) == 2
    assert versions[0].origin == "agent_confirmed"
    assert versions[0].artifact == snapshot
    assert versions[1].origin == "learner"
    assert versions[1].artifact == snapshot


def test_lock_gate2_retry_after_post_sync_failure_does_not_duplicate_snapshot(
    board_workspace, monkeypatch
) -> None:
    workspace_id = board_workspace.primary["workspace_id"]
    created = board_workspace.store.create(
        CreateCard(title="写作任务", kind="coursework", workspace_id=workspace_id)
    )
    card = board_workspace.store.card(created.created_card_id)
    project = _complete_project(task_id=card.id, workspace_id=workspace_id)
    snapshot = assemble_full_markdown(project)
    real_validate = phase34_verify_draft._validate_project
    injected = False

    def fail_first_project_validation(candidate):
        nonlocal injected
        if not injected:
            injected = True
            raise RuntimeError("simulated post-sync project persistence failure")
        return real_validate(candidate)

    monkeypatch.setattr(phase34_verify_draft, "_validate_project", fail_first_project_validation)

    with pytest.raises(RuntimeError, match="post-sync project persistence"):
        lock_gate2(project, confirmed=True)

    assert board_workspace.store.card(card.id).artifact == snapshot
    revision_after_failure = board_workspace.store.revision()

    locked = lock_gate2(project, confirmed=True)

    assert locked.gates[GateId.GATE2].state is GateState.LOCKED
    assert board_workspace.store.revision() == revision_after_failure
    versions = board_workspace.store.artifact_versions(card.id, limit=10).items
    assert len(versions) == 1
    assert versions[0].artifact == snapshot
    assert versions[0].origin == "agent_confirmed"


def test_unlock_gate2_marks_downstream_stale_and_preserves_polish_run() -> None:
    polish = VoiceClarityPolishRun(
        anchored_to_class_a=True,
        paragraphs=[
            PolishedParagraph(
                section_id="body-1",
                paragraph_index=0,
                original_text="原文段落。",
                polished_text="润色段落。",
                diff_text="diff",
            )
        ],
    )
    project = _gate2_locked(_complete_project(polish_run=polish))
    project = project.model_copy(update=_fresh_layout_artifact_update(project))

    unlocked = unlock_gate2(project, "学生要求改正文")

    gate = unlocked.gates[GateId.GATE2]
    assert gate.state is GateState.UNLOCKED
    assert gate.locked_at is None
    assert gate.unlocked_at is not None
    assert gate.unlock_reason == "学生要求改正文"
    assert gate.downstream_state is GateDownstreamState.NEEDS_REFRESH
    assert unlocked.phase is WritingPhase.PHASE_34_VERIFY_DRAFT
    assert unlocked.polish_run is not None
    assert unlocked.polish_run.stale is True
    assert unlocked.polish_run.stale_reason
    assert unlocked.polish_run.paragraphs == polish.paragraphs
    assert unlocked.docx_export is not None
    assert unlocked.layout_measurement is not None
    assert unlocked.docx_export.stale is True
    assert unlocked.docx_export.stale_reason == "gate2_unlocked_requires_layout_refresh"
    assert unlocked.layout_measurement.stale is True
    assert unlocked.layout_measurement.stale_reason == "gate2_unlocked_requires_layout_refresh"

    with pytest.raises(WritingVerifyDraftError) as not_locked:
        unlock_gate2(unlocked, "again")
    assert not_locked.value.code == "gate2_not_locked"


def test_unlock_gate2_rejects_while_gate3_is_locked() -> None:
    project = _gate2_locked(_complete_project())
    signed_off = project.model_copy(deep=True)
    signed_off.gates[GateId.GATE3].state = GateState.LOCKED
    signed_off.gates[GateId.GATE3].locked_at = TS2

    with pytest.raises(WritingVerifyDraftError) as blocked:
        unlock_gate2(signed_off, "学生要求改正文")

    assert blocked.value.code == "gate3_locked"
    assert blocked.value.field == "gates.gate3"
    assert "unlock Gate 3" in blocked.value.message
    assert signed_off.gates[GateId.GATE2].state is GateState.LOCKED


def test_auto_verify_whitespace_mismatch_is_not_verbatim(monkeypatch) -> None:
    _install_course_source(monkeypatch, {1: "原判决写明  关键事实，并连接争议焦点。"})
    item = _checklist_item(candidate_excerpt="原判决写明 关键事实，并连接争议焦点。")
    project = _project(checklist=[item], selected_sources=[_selected_source()])
    calls, _resets = _patch_candidate_extraction(monkeypatch, [])

    updated, _coverage = auto_verify_checklist(project)

    assert len(calls) == 1
    assert updated.checklist[0].state is VerificationState.NEEDS_HUMAN_CHECK
    assert updated.checklist[0].verified_excerpt is None
    assert updated.checklist[0].verification_method is None


def test_validate_gate2_rejects_malformed_verified_primary_evidence() -> None:
    malformed_local = _checklist_item("check-local", state=VerificationState.VERIFIED_PRIMARY)
    malformed_human = _checklist_item(
        "check-human",
        state=VerificationState.VERIFIED_PRIMARY,
        owning_section_id="body-2",
    ).model_copy(
        update={
            "locator": "src-course page 2",
            "verified_excerpt": "原判决的精确原文。",
            "verification_method": VerificationMethod.HUMAN_PRIMARY,
        }
    )
    project = _complete_project(checklist=[malformed_local, malformed_human])

    reasons = validate_gate2(project, True)
    fields = {reason.field for reason in reasons}

    assert "checklist.check-local.locator" in fields
    assert "checklist.check-local.verified_excerpt" in fields
    assert "checklist.check-local.verification_method" in fields
    assert "checklist.check-human.primary_details.required" in fields


def test_validate_gate2_accepts_local_basic_evidence_and_complete_human_details() -> None:
    local = _local_verified_item("check-local")
    human = _human_verified_item("check-human", owning_section_id="body-2")
    project = _complete_project(checklist=[local, human])

    assert validate_gate2(project, True) == []


@pytest.mark.asyncio
async def test_generation_deterministically_renders_linked_citation_text(monkeypatch) -> None:
    details = PrimaryVerificationDetails(
        case_number="(2024)京01民终1号",
        court="北京市第一中级人民法院",
        presiding_judge="张三",
        verbatim_excerpt="原判决的精确原文。",
        original_page_numbers="第 5 页",
    )
    primary = _human_verified_item(
        "check-primary",
        source_type=ChecklistSourceType.JUDGMENT_OR_CASE,
        details=details,
    )
    secondary = _checklist_item(
        "check-secondary",
        state=VerificationState.SECONDARY_CITED,
        source_type=ChecklistSourceType.JOURNAL_ARTICLE,
    ).model_copy(update={"secondary_source_note": "转引自课堂讲义第 8 页。"})
    project = _project(body_count=1, checklist=[primary, secondary])

    def responder(payload, _count):
        entries = payload.get("checklist_entries")
        if entries is not None:
            assert entries[0]["primary_details"]["case_number"] == "(2024)京01民终1号"
            assert entries[0]["primary_details"]["court"] == "北京市第一中级人民法院"
        return json.dumps(
            {
                "section_id": payload["section_budget"]["id"]
                if "section_budget" in payload
                else "body-1",
                "markdown": "正文引用。[^1] 二手材料。[^2]",
                "footnotes": [
                    {
                        "text": "编造：(1999)完全不存在的案号。",
                        "checklist_item_id": "check-primary",
                        "citation_kind": "primary",
                    },
                    {
                        "checklist_item_id": "check-secondary",
                        "citation_kind": "secondary",
                    },
                ],
            },
            ensure_ascii=False,
        )

    calls, _resets = _patch_llm(monkeypatch, responder)
    updated, report = await generate_section_drafts(project, section_ids=["body-1"])

    assert len(calls) == 1
    assert report.valid is True
    assert [footnote.text for footnote in updated.footnotes] == [
        "第一手核验来源：src-course page 2；案号：(2024)京01民终1号；法院：北京市第一中级人民法院；审判长：张三；原始页码：第 5 页。",
        "二手来源说明：转引自课堂讲义第 8 页。",
    ]


def test_update_section_draft_rejects_linked_manual_footnote_text_that_contradicts_details() -> (
    None
):
    item = _human_verified_item()
    project = _complete_project(checklist=[item])
    note = _footnote(
        "manual-note",
        number=1,
        text="编造的不一致案号。",
        checklist_item_id=item.id,
    )

    with pytest.raises(WritingVerifyDraftError) as raised:
        update_section_draft(project, "body-1", "正文。[^manual-note]", [note])

    assert raised.value.code == "invalid_citation"


def test_update_section_draft_accepts_exact_deterministic_manual_citation_text() -> None:
    item = _human_verified_item()
    project = _complete_project(checklist=[item])
    deterministic_text = (
        "第一手核验来源：src-course page 2；法规版本：2021 年修正本；原始页码：第 3-4 页。"
    )
    note = _footnote(
        "manual-note",
        number=1,
        text=deterministic_text,
        checklist_item_id=item.id,
    )

    updated, report = update_section_draft(project, "body-1", "正文。[^manual-note]", [note])

    assert report.valid is True
    assert updated.footnotes[0].text == deterministic_text


def test_footnote_definition_inside_section_does_not_count_as_anchor() -> None:
    item = _local_verified_item()
    footnote = _footnote("note-1", number=1, checklist_item_id=item.id)
    draft = _draft(
        "body-1",
        "Issue and facts",
        "正文，没有独立引用锚点。\n\n[^1]: Original judgment page 3.",
        footnote_ids=["note-1"],
    )
    project = _project(checklist=[item], section_drafts=[draft], footnotes=[footnote])

    report = validate_footnote_consistency(project)

    assert report.valid is False
    assert report.unused_footnotes == ["note-1"]
    assert report.orphan_anchors == []


def test_update_section_draft_rejects_footnote_definition_lines() -> None:
    item = _local_verified_item()
    project = _complete_project(checklist=[item])
    note = _footnote(
        "manual-note",
        number=1,
        text="第一手核验来源：src-course page 2。",
        checklist_item_id=item.id,
    )
    markdown = "正文。[^manual-note]\n\n[^manual-note]: 第一节内不应自带定义。"

    with pytest.raises(WritingVerifyDraftError) as raised:
        update_section_draft(project, "body-1", markdown, [note])

    assert raised.value.code == "malformed_footnotes"


@pytest.mark.asyncio
async def test_generation_rejects_citation_outside_section_scoped_prompt(monkeypatch) -> None:
    item = _local_verified_item("check-other-section", owning_section_id="body-2")
    project = _project(body_count=2, checklist=[item])

    def responder(_payload, _count):
        return json.dumps(
            {
                "section_id": "body-1",
                "markdown": "正文。[^1]",
                "footnotes": [
                    {
                        "checklist_item_id": "check-other-section",
                        "citation_kind": "primary",
                    }
                ],
            },
            ensure_ascii=False,
        )

    calls, _resets = _patch_llm(monkeypatch, responder)

    with pytest.raises(WritingVerifyDraftError) as raised:
        await generate_section_drafts(project, section_ids=["body-1"])

    assert raised.value.code == "invalid_citation"
    assert len(calls) == 2
    first_entries = calls[0]["payload"]["checklist_entries"]
    assert all(entry["id"] != item.id for entry in first_entries)


@pytest.mark.asyncio
async def test_generation_cancels_and_awaits_sibling_model_calls_after_failure(monkeypatch) -> None:
    project = _project(body_count=2)
    sibling_started = asyncio.Event()
    sibling_cancelled = asyncio.Event()

    def fake_activate(selection):
        assert selection is None
        return SimpleNamespace(model="scripted-phase34-model"), "scoped-token"

    async def fake_complete(*, prompt: str, **_kwargs):
        payload = json.loads(prompt)
        section_id = payload["section_budget"]["id"]
        if section_id == "body-2":
            sibling_started.set()
            try:
                await asyncio.sleep(0.5)
            except asyncio.CancelledError:
                sibling_cancelled.set()
                raise
            return json.dumps(
                {"section_id": "body-2", "markdown": "第二节。", "footnotes": []},
                ensure_ascii=False,
            )
        if section_id == "body-1":
            await asyncio.wait_for(sibling_started.wait(), timeout=1)
            raise RuntimeError("scripted sibling failure")
        return json.dumps(
            {"section_id": section_id, "markdown": "其他节。", "footnotes": []},
            ensure_ascii=False,
        )

    monkeypatch.setattr(phase34_verify_draft, "_selection_for_request", lambda: None)
    monkeypatch.setattr(phase34_verify_draft, "activate_llm_selection", fake_activate)
    monkeypatch.setattr(phase34_verify_draft, "reset_llm_selection", lambda _token: None)
    monkeypatch.setattr(phase34_verify_draft, "complete", fake_complete)

    with pytest.raises(RuntimeError, match="scripted sibling failure"):
        await generate_section_drafts(project, section_ids=["body-1", "body-2"])

    assert sibling_cancelled.is_set()


def test_candidate_extraction_prompt_discloses_bounded_coverage(monkeypatch) -> None:
    page_texts = {number: f"第 {number} 页原文。" for number in range(1, 22)}
    page_texts[1] = "长" * 3100
    _install_course_source(monkeypatch, page_texts)
    item = _checklist_item(candidate_excerpt="")
    project = _project(checklist=[item], selected_sources=[_selected_source()])
    calls, _resets = _patch_candidate_extraction(monkeypatch, [])

    _updated, response_coverage = auto_verify_checklist(project)

    payload = calls[0]["payload"]
    assert len(payload["source_segments"]) == 20
    coverage = payload["coverage"]
    assert coverage["segment_limit"] == 20
    assert coverage["total_segment_count"] == 21
    assert coverage["included_segment_count"] == 20
    assert coverage["omitted_segment_count"] == 1
    assert coverage["truncated_segment_count"] == 1
    assert payload["source_segments"][0]["truncated"] is True
    assert coverage["complete"] is False
    assert response_coverage.complete is False
    assert response_coverage.total_segment_count == 21
    assert response_coverage.included_segment_count == 20
    assert response_coverage.omitted_segment_count == 1
    assert response_coverage.truncated_segment_count == 1


def test_auto_verify_web_candidates_all_malformed_raise_structured_error(monkeypatch) -> None:
    _install_course_source(monkeypatch, {1: "本地原文。"})
    item = _checklist_item(candidate_excerpt="无法命中的原文。")
    project = _project(checklist=[item], selected_sources=[_selected_source()])
    _patch_candidate_extraction(monkeypatch, [])

    def malformed_web_search(*_args, **_kwargs):
        return {
            "search_results": [
                {"title": "Invalid URL", "url": "not-a-url", "snippet": "snippet"},
                "not-a-row",
            ]
        }

    monkeypatch.setattr(phase34_verify_draft, "web_search", malformed_web_search)
    with pytest.raises(WritingVerifyDraftError) as raised:
        auto_verify_checklist(project, allow_web_search=True)

    assert raised.value.code == "web_search_error"
    assert "malformed" in raised.value.message


def test_auto_verify_web_candidates_any_malformed_row_raises_structured_error(monkeypatch) -> None:
    _install_course_source(monkeypatch, {1: "本地原文。"})
    item = _checklist_item(candidate_excerpt="无法命中的原文。")
    project = _project(checklist=[item], selected_sources=[_selected_source()])
    _patch_candidate_extraction(monkeypatch, [])

    def mixed_web_search(*_args, **_kwargs):
        return {
            "search_results": [
                {
                    "title": "Valid result",
                    "url": "https://example.edu/valid",
                    "snippet": "Useful snippet",
                },
                {"title": "Missing URL", "snippet": "invalid"},
                "not-a-row",
                {
                    "title": "Second valid",
                    "url": "https://example.edu/second",
                    "snippet": "Second snippet",
                },
            ]
        }

    monkeypatch.setattr(phase34_verify_draft, "web_search", mixed_web_search)
    with pytest.raises(WritingVerifyDraftError) as raised:
        auto_verify_checklist(project, allow_web_search=True)

    assert raised.value.code == "web_search_error"
    assert "partial schema drift" in raised.value.message


def _complete_project_with_linked_note(note_text: str) -> WritingProject:
    item = _human_verified_item()
    project = _complete_project(checklist=[item])
    note = _footnote("note-1", number=1, text=note_text, checklist_item_id=item.id)
    sections = {section.id: section for section in _draftable_sections(project)}
    body = sections["body-1"]
    drafts = []
    for draft in project.section_drafts:
        if draft.section_id == "body-1":
            draft = _draft(
                body.id,
                body.title,
                "正文。[^1]",
                minimum=body.min_chars,
                maximum=body.max_chars,
                footnote_ids=["note-1"],
            )
        drafts.append(draft)
    return project.model_copy(update={"section_drafts": drafts, "footnotes": [note]})


def test_validate_gate2_rejects_linked_footnote_text_that_contradicts_details() -> None:
    project = _complete_project_with_linked_note("编造的过时脚注。")

    reasons = validate_gate2(project, True)

    assert any(
        reason.code == "invalid_citation" and reason.field == "footnotes.note-1.text"
        for reason in reasons
    )


def test_validate_gate2_accepts_current_deterministic_linked_footnote() -> None:
    project = _complete_project_with_linked_note(
        "第一手核验来源：src-course page 2；法规版本：2021 年修正本；原始页码：第 3-4 页。"
    )

    assert validate_gate2(project, True) == []
