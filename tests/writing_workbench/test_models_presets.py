"""Deterministic contract tests for the Wave 1 writing workbench slice."""

from __future__ import annotations

import hashlib
import json

from pydantic import ValidationError
import pytest

from deeptutor.services.writing_workbench import (
    ApplyPolishDecisionsRequest,
    ApplyPolishDecisionsResponse,
    ApplyTargetedRevisionRequest,
    ApplyTargetedRevisionResponse,
    AutoVerificationCoverage,
    AutoVerifyChecklistRequest,
    AutoVerifyChecklistResponse,
    BrainstormCard,
    BrainstormCardKind,
    BrainstormDecision,
    BrainstormDecisionSubmission,
    BrainstormOption,
    BudgetSectionKind,
    BudgetStatus,
    BuildDocxRequest,
    BuildDocxResponse,
    CharacterBudget,
    ChecklistSourceType,
    CitationKind,
    CreateFromLibraryRequest,
    CrossPageWarning,
    DigestOutlineItem,
    DigestSourceManifestEntry,
    DigestSourceType,
    DisciplinePresetId,
    DocxExportRecord,
    DriftWarning,
    DriftWarningCategory,
    FootnoteConsistencyReport,
    FootnoteEntry,
    FormatSpecB,
    GateDownstreamState,
    GateId,
    GateMissingReason,
    GateRecord,
    GateState,
    GenerateSectionDraftsRequest,
    GenerateSectionDraftsResponse,
    HeadingFormat,
    InitWritingProjectRequest,
    LayoutMeasurementMode,
    LayoutMeasurementRecord,
    LayoutMeasurementReport,
    LayoutSpec,
    LockGate1Request,
    LockGate2Request,
    LockGate2Response,
    LockGate3Request,
    LockGate3Response,
    ManualBudgetAdjustment,
    MeasureLayoutRequest,
    MeasureLayoutResponse,
    MeasureWordPdfRequest,
    MeasureWordPdfResponse,
    PageMargins,
    PolishDecisionState,
    PolishDecisionSubmission,
    PolishedParagraph,
    PreviewLayoutRequest,
    PrimaryVerificationDetails,
    PromptMappingEntry,
    ProposeTargetedRevisionRequest,
    ProposeTargetedRevisionResponse,
    RevisionSnapshot,
    RollbackRevisionRequest,
    RollbackRevisionResponse,
    RunVoiceClarityPolishRequest,
    RunVoiceClarityPolishResponse,
    SampleClassification,
    SaveBrainstormDecisionsRequest,
    ScanDraftStyleRequest,
    ScanDraftStyleResponse,
    SectionCharacterBudget,
    SectionDraft,
    SentenceLengthStatistics,
    ShortTailLineEntry,
    StyleEvidenceExcerpt,
    StyleProfileA,
    StyleScanCategory,
    StyleScanFinding,
    SupplementaryMaterialInput,
    TailPageMarginStatus,
    TargetedRevisionProposal,
    UnlockGate2Request,
    UnlockGate2Response,
    UnlockGate3Request,
    UnlockGate3Response,
    UpdateChecklistItemRequest,
    UpdateChecklistItemResponse,
    UpdateSectionDraftRequest,
    UpdateSectionDraftResponse,
    VerificationChecklistItem,
    VerificationMethod,
    VerificationState,
    VoiceClarityPolishRun,
    WebSourceCandidate,
    WritingDigest,
    WritingDigestRequest,
    WritingPhase,
    WritingProject,
    WritingSample,
    WritingSourceRef,
    build_custom_layout,
    calculate_per_page_capacity,
    default_gates,
    get_preset,
    list_presets,
)

TS1 = "2026-01-01T00:00:00+00:00"
TS2 = "2026-01-02T00:00:00+00:00"
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64


def _sample(sample_id: str = "sample-a") -> WritingSample:
    return WritingSample(
        id=sample_id,
        classification=SampleClassification.CLASS_A_HANDWRITTEN,
        original_filename="old-coursework-scan.pdf",
        stored_relative_filename=f"{sample_id}.pdf",
        media_type="application/pdf",
        extension=".pdf",
        size_bytes=1024,
        sha256=SHA_A,
        uploaded_at=TS1,
    )


def _card() -> BrainstormCard:
    return BrainstormCard(
        id="title-card",
        kind=BrainstormCardKind.TITLE,
        prompt="Choose the paper title direction.",
        options=[
            BrainstormOption(id="option-a", text="A narrow statute-focused title"),
            BrainstormOption(id="option-b", text="A broader case-comparison title"),
        ],
        recommended_option_id="option-a",
        recommendation_reason="It fits the available primary sources most closely.",
        required=True,
        decision=BrainstormDecision(selected_option_id="option-a"),
    )


def _digest() -> WritingDigest:
    return WritingDigest(
        source_manifest=[
            DigestSourceManifestEntry(
                source_id="source-1",
                source_type=DigestSourceType.CLASS_A_SAMPLE,
                label="Student handwritten sample",
                locator="sample-a.pdf",
                sha256=SHA_A,
            )
        ],
        logic_outline=[
            DigestOutlineItem(
                id="logic-1",
                position=0,
                title="Issue and conclusion",
                summary="Open with the legal issue, then close the conflict.",
                source_ids=["source-1"],
            )
        ],
        knowledge_outline=[
            DigestOutlineItem(
                id="knowledge-1",
                position=0,
                title="Statutory elements",
                source_ids=["source-1"],
            )
        ],
        prompt_mapping=[
            PromptMappingEntry(
                prompt_excerpt="Analyse the case with current statutes.",
                requirement="Use current statutes and original case facts.",
                source_ids=["source-1"],
                outline_item_ids=["logic-1"],
            )
        ],
        style_profile_a=StyleProfileA(
            sentence_length=SentenceLengthStatistics(
                sample_count=20,
                minimum=8,
                maximum=42,
                mean=21.5,
                median=20,
            ),
            paragraph_opening_traits=["Starts with the dispute before the rule"],
            connective_habits=["因此", "但是"],
            evidence_excerpts=[
                StyleEvidenceExcerpt(
                    sample_id="sample-a",
                    excerpt="本案的争议焦点首先是合同解释。",
                    note="Short issue-first opening",
                )
            ],
        ),
        format_spec_b=FormatSpecB(
            heading_styles=[
                HeadingFormat(
                    level=1,
                    style_name="一级标题",
                    chinese_font_family="黑体",
                    font_size_pt=16,
                    bold=True,
                    alignment="left",
                )
            ],
            body_chinese_font_family="宋体",
            body_western_font_family="Times New Roman",
            body_font_size_pt=12,
            body_fixed_line_spacing_pt=20,
            footnote_convention="Sequential footnotes with original pinpoint pages.",
        ),
    )


def _budget() -> CharacterBudget:
    return CharacterBudget(
        target_pages=10,
        per_page_capacity_min=920,
        per_page_capacity_max=960,
        tail_page_safety_margin_ratio_min=0.15,
        tail_page_safety_margin_ratio_max=0.20,
        total_min_chars=7360,
        total_max_chars=8640,
        sections=[
            SectionCharacterBudget(
                id="title",
                kind=BudgetSectionKind.TITLE,
                title="Title",
                min_chars=10,
                max_chars=40,
            ),
            SectionCharacterBudget(
                id="abstract",
                kind=BudgetSectionKind.ABSTRACT,
                title="Abstract",
                min_chars=150,
                max_chars=300,
            ),
            SectionCharacterBudget(
                id="body-1",
                kind=BudgetSectionKind.BODY,
                title="Case and statute analysis",
                min_chars=6000,
                max_chars=7200,
            ),
            SectionCharacterBudget(
                id="conclusion",
                kind=BudgetSectionKind.CONCLUSION,
                title="Conclusion",
                min_chars=300,
                max_chars=600,
            ),
            SectionCharacterBudget(
                id="notes",
                kind=BudgetSectionKind.FOOTNOTE_REFERENCE_SHARE,
                title="Footnotes and references",
                min_chars=500,
                max_chars=900,
            ),
        ],
        manual_adjustments=[
            ManualBudgetAdjustment(
                section_id="body-1",
                min_chars=6000,
                max_chars=7200,
                note="The case facts need additional room.",
                adjusted_at=TS1,
            )
        ],
        estimated_min_pages=8.5,
        estimated_max_pages=10.0,
        cross_page_warnings=[
            CrossPageWarning(
                code="tail_page_risk",
                message="The conclusion may start too close to the final page tail.",
                section_id="conclusion",
            )
        ],
    )


def _project() -> WritingProject:
    gates = default_gates()
    gates[GateId.GATE1] = GateRecord(
        id=GateId.GATE1,
        state=GateState.LOCKED,
        locked_at=TS1,
        missing_reasons=[
            GateMissingReason(
                code="previous_failure_recorded",
                message="A previous validation failure is retained for audit.",
                field="brainstorm_cards",
            )
        ],
        downstream_state=GateDownstreamState.CURRENT,
    )
    return WritingProject(
        task_id="contract-task",
        workspace_id="study-workspace",
        library_id="course:law",
        phase=WritingPhase.PHASE_2_BLUEPRINT,
        gates=gates,
        discipline_preset=DisciplinePresetId.LAW_CASE_ANALYSIS,
        layout=get_preset("law_case_analysis").layout,
        target_pages=10,
        assignment_prompt="围绕指定案例完成一份法律分析报告。",
        selected_sources=[
            WritingSourceRef(
                kind="course_material",
                library_id="course:law",
                source_key="course_material:law:judgment-1",
                label="Original judgment",
                course_id="law",
                version="v1",
            )
        ],
        samples=[_sample()],
        digest=_digest(),
        brainstorm_cards=[_card()],
        budget=_budget(),
        checklist=[
            VerificationChecklistItem(
                id="check-statute",
                owning_section_id="body-1",
                source_type=ChecklistSourceType.STATUTE,
                element="current_statute_version",
                oral_defense_notes="Be ready to explain why the 2021 amendment applies.",
            )
        ],
        created_at=TS1,
        updated_at=TS2,
    )


def _footnote(footnote_id: str = "note-1", number: int = 1) -> FootnoteEntry:
    return FootnoteEntry(
        id=footnote_id,
        number=number,
        text="最高人民法院（2021）最高法民终123号民事判决书，第175页。",
        checklist_item_id="check-statute",
        citation_kind=CitationKind.PRIMARY,
    )


def _section_draft() -> SectionDraft:
    return SectionDraft(
        section_id="body-1",
        title="Case and statute analysis",
        markdown="本案应先确认现行法版本，再核对原判决原文。[^note-1]",
        char_count=6200,
        budget_min_chars=6000,
        budget_max_chars=7200,
        budget_status=BudgetStatus.WITHIN,
        footnote_ids=["note-1"],
        updated_at=TS2,
    )


def _project_with_drafting() -> WritingProject:
    payload = json.loads(_project().model_dump_json())
    payload["section_drafts"] = [json.loads(_section_draft().model_dump_json())]
    payload["footnotes"] = [json.loads(_footnote().model_dump_json())]
    return WritingProject.model_validate(payload)


def _polish_paragraph(
    *,
    section_id: str = "body-1",
    paragraph_index: int = 0,
    decision: PolishDecisionState = PolishDecisionState.PENDING,
    edited_text: str | None = None,
) -> PolishedParagraph:
    return PolishedParagraph(
        section_id=section_id,
        paragraph_index=paragraph_index,
        original_text="本文认为，这个案子首先要看法律怎么规定。",
        polished_text="本案首先应确认现行法的适用范围。",
        diff_text="-本文认为，这个案子首先要看法律怎么规定。\n+本案首先应确认现行法的适用范围。",
        drift_warnings=[
            DriftWarning(
                category=DriftWarningCategory.COLLOQUIAL_INTRODUCED,
                message="The polish must not introduce conversational filler.",
                expected="本案",
                actual="这个案子",
            )
        ],
        decision=decision,
        edited_text=edited_text,
    )


def _polish_run() -> VoiceClarityPolishRun:
    return VoiceClarityPolishRun(
        created_at=TS2,
        anchored_to_class_a=True,
        findings=[
            StyleScanFinding(
                section_id="body-1",
                paragraph_index=0,
                category=StyleScanCategory.COLLOQUIAL_REDLINE,
                pattern="这个案子",
                matched_text="这个案子",
                suggestion="改为“本案”或“该争议”。",
            )
        ],
        paragraphs=[_polish_paragraph()],
    )


def test_root_models_reject_unknown_fields() -> None:
    project_payload = {
        "task_id": "task",
        "workspace_id": "workspace",
        "created_at": TS1,
        "updated_at": TS1,
    }
    with pytest.raises(ValidationError):
        WritingProject.model_validate({**project_payload, "unexpected": True})
    with pytest.raises(ValidationError):
        CreateFromLibraryRequest.model_validate(
            {
                "workspace_id": "workspace",
                "library_id": "course:law",
                "assignment_prompt": "Write the report.",
                "unexpected": True,
            }
        )
    with pytest.raises(ValidationError):
        CreateFromLibraryRequest.model_validate(
            {
                "workspace_id": "workspace",
                "library_id": "course:law",
                "assignment_prompt": "Write the report.",
                "samples": [],
            }
        )
    with pytest.raises(ValidationError):
        InitWritingProjectRequest.model_validate(
            {
                "task_id": "task",
                "workspace_id": "workspace",
                "assignment_prompt": "Write the report.",
                "samples": [],
            }
        )
    with pytest.raises(ValidationError):
        WritingDigestRequest.model_validate(
            {
                "task_id": "task",
                "workspace_id": "workspace",
                "expected_updated_at": TS1,
                "unexpected": True,
            }
        )
    with pytest.raises(ValidationError):
        LayoutSpec.model_validate({"unexpected": True})


def test_required_enum_values_are_exact() -> None:
    assert [phase.value for phase in WritingPhase] == [
        "phase_01_digest",
        "phase_2_blueprint",
        "phase_34_verify_draft",
        "phase_5_polish",
        "phase_6_layout",
        "phase_65_revision",
        "signed_off",
    ]
    assert [gate.value for gate in GateId] == ["gate1", "gate2", "gate3"]
    assert [state.value for state in GateState] == ["unlocked", "locked"]
    assert [preset.value for preset in DisciplinePresetId] == [
        "general_academic",
        "law_case_analysis",
        "social_business_report",
        "custom",
    ]
    assert [kind.value for kind in SampleClassification] == [
        "class_a_handwritten",
        "class_b_format_ref",
    ]
    assert [state.value for state in VerificationState] == [
        "needs_human_check",
        "verified_primary",
        "secondary_cited",
    ]
    assert {
        "title",
        "stance",
        "case_or_subject",
        "conflict_closure",
    }.issubset({kind.value for kind in BrainstormCardKind})


def test_gate1_lock_state_missing_reasons_and_downstream_staleness() -> None:
    unlocked = GateRecord(id=GateId.GATE1)
    assert unlocked.state == GateState.UNLOCKED
    assert unlocked.downstream_state == GateDownstreamState.CURRENT
    locked = GateRecord(
        id=GateId.GATE1,
        state=GateState.LOCKED,
        locked_at="2026-01-01T08:00:00+08:00",
        missing_reasons=[
            GateMissingReason(
                code="missing_required_decision",
                message="A required brainstorm card is undecided.",
                field="brainstorm_cards.title-card",
            )
        ],
        downstream_state=GateDownstreamState.NEEDS_REFRESH,
    )
    assert locked.locked_at == "2026-01-01T00:00:00+00:00"
    assert locked.missing_reasons[0].code == "missing_required_decision"
    stale = GateRecord(id=GateId.GATE1, downstream_state=GateDownstreamState.STALE)
    assert stale.downstream_state == GateDownstreamState.STALE
    unlocked_with_metadata = GateRecord(
        id=GateId.GATE1,
        unlocked_at=TS2,
        unlock_reason="The student changed the outline decision.",
    )
    assert unlocked_with_metadata.unlocked_at == TS2
    with pytest.raises(ValidationError):
        GateRecord(id=GateId.GATE1, state=GateState.LOCKED)
    with pytest.raises(ValidationError):
        GateRecord(
            id=GateId.GATE1,
            state=GateState.LOCKED,
            locked_at=TS1,
            unlocked_at=TS2,
        )
    with pytest.raises(ValidationError):
        GateRecord(id=GateId.GATE1, unlock_reason="bad\x00reason")


def test_lock_gate1_request_requires_and_distinguishes_confirmation() -> None:
    with pytest.raises(ValidationError):
        LockGate1Request(
            task_id="task",
            workspace_id="workspace",
            expected_updated_at=TS1,
        )
    unconfirmed = LockGate1Request(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        confirmed=False,
    )
    confirmed = LockGate1Request(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        confirmed=True,
    )
    assert unconfirmed.confirmed is False
    assert confirmed.confirmed is True
    assert unconfirmed.model_dump()["confirmed"] != confirmed.model_dump()["confirmed"]


def test_canonical_builtin_workspace_id_is_representable() -> None:
    exact = WritingProject(task_id="task", workspace_id="")
    trimmed = WritingDigestRequest(
        task_id="task",
        workspace_id="   ",
        expected_updated_at=TS1,
    )
    assert exact.workspace_id == ""
    assert trimmed.workspace_id == ""
    with pytest.raises(ValidationError):
        WritingProject(task_id="task", workspace_id="bad/workspace")


def test_digest_request_accepts_bounded_supplementary_materials() -> None:
    request = WritingDigestRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        supplementary_materials=[
            SupplementaryMaterialInput(
                label="Teacher correction sheet",
                text="Use the second judgment as the controlling case.",
            )
        ],
    )
    assert request.supplementary_materials[0].label == "Teacher correction sheet"
    assert (
        WritingDigestRequest(
            task_id="task",
            workspace_id="workspace",
            expected_updated_at=TS1,
        ).supplementary_materials
        == []
    )
    with pytest.raises(ValidationError):
        SupplementaryMaterialInput.model_validate(
            {"label": "Notes", "text": "Useful text", "unexpected": True}
        )
    with pytest.raises(ValidationError):
        SupplementaryMaterialInput(label="Notes", text="   ")


def test_law_preset_exact_layout_and_required_check_elements() -> None:
    preset = get_preset(DisciplinePresetId.LAW_CASE_ANALYSIS)
    layout = preset.layout
    assert layout.chinese_font_family == "宋体"
    assert layout.font_size_pt == 12
    assert layout.fixed_line_spacing_pt == 20
    assert (layout.chars_per_page_min, layout.chars_per_page_max) == (920, 960)
    assert (
        layout.tail_page_safety_margin_ratio_min,
        layout.tail_page_safety_margin_ratio_max,
    ) == (0.15, 0.20)
    keys = {element.key for element in preset.checklist_elements}
    assert {
        "current_statute_version",
        "original_judgment_case_number",
        "original_judgment_court",
        "original_judgment_presiding_judge",
        "original_judgment_key_numbers",
        "original_judgment_verbatim_wording",
        "original_journal_page_numbers",
    }.issubset(keys)
    assert [preset.id for preset in list_presets()] == [
        DisciplinePresetId.GENERAL_ACADEMIC,
        DisciplinePresetId.LAW_CASE_ANALYSIS,
        DisciplinePresetId.SOCIAL_BUSINESS_REPORT,
        DisciplinePresetId.CUSTOM,
    ]


def test_custom_layout_capacity_math_is_deterministic() -> None:
    margins = PageMargins(top_mm=25.4, bottom_mm=25.4, left_mm=25.4, right_mm=25.4)
    first = build_custom_layout(
        font_size_pt=12,
        fixed_line_spacing_pt=20,
        margins=margins,
        tail_page_safety_margin_ratio_min=0.12,
        tail_page_safety_margin_ratio_max=0.18,
    )
    second = build_custom_layout(
        font_size_pt=12,
        fixed_line_spacing_pt=20,
        margins=margins,
        tail_page_safety_margin_ratio_min=0.12,
        tail_page_safety_margin_ratio_max=0.18,
    )
    assert (first.chars_per_page_min, first.chars_per_page_max) == (1195, 1321)
    assert first == second
    assert calculate_per_page_capacity(
        page_width_mm=210,
        page_height_mm=297,
        margin_top_mm=25.4,
        margin_bottom_mm=25.4,
        margin_left_mm=25.4,
        margin_right_mm=25.4,
        font_size_pt=12,
        fixed_line_spacing_pt=20,
    ) == (1195, 1321)


@pytest.mark.parametrize(
    "overrides",
    [
        {"font_size_pt": 0},
        {"fixed_line_spacing_pt": 0},
        {"font_size_pt": 20, "fixed_line_spacing_pt": 12},
        {"tail_page_safety_margin_ratio_min": 0.30, "tail_page_safety_margin_ratio_max": 0.20},
    ],
)
def test_custom_layout_rejects_invalid_measurement_boundaries(overrides) -> None:
    with pytest.raises((ValidationError, ValueError)):
        build_custom_layout(**overrides)
    with pytest.raises(ValidationError):
        PageMargins(top_mm=0)


def test_brainstorm_recommendation_and_selection_validation() -> None:
    options = [
        BrainstormOption(id="option-a", text="First concrete option"),
        BrainstormOption(id="option-b", text="Second concrete option"),
    ]
    with pytest.raises(ValidationError, match="recommended_option_id"):
        BrainstormCard(
            id="card",
            kind=BrainstormCardKind.STANCE,
            prompt="Choose a stance.",
            options=options,
            recommended_option_id="missing",
            recommendation_reason="Invalid recommendations are rejected.",
        )
    with pytest.raises(ValidationError, match="selected_option_id"):
        BrainstormCard(
            id="card",
            kind=BrainstormCardKind.STANCE,
            prompt="Choose a stance.",
            options=options,
            recommended_option_id="option-a",
            recommendation_reason="The first option is better supported.",
            decision=BrainstormDecision(selected_option_id="missing"),
        )
    custom = BrainstormCard(
        id="card",
        kind=BrainstormCardKind.STANCE,
        prompt="Choose a stance.",
        options=options,
        recommended_option_id="option-a",
        recommendation_reason="The first option is better supported.",
        decision=BrainstormDecision(custom_text="I will compare both positions before choosing."),
    )
    assert custom.decision is not None
    assert custom.decision.custom_text is not None
    with pytest.raises(ValidationError):
        BrainstormDecision(selected_option_id="option-a", custom_text="both forms")
    with pytest.raises(ValidationError):
        BrainstormDecision()


def test_sample_storage_is_exact_safe_schema_v1_filename() -> None:
    valid = WritingSample(
        id="sample",
        classification=SampleClassification.CLASS_B_FORMAT_REF,
        original_filename="reference.pdf",
        stored_relative_filename="sample.pdf",
        media_type="application/pdf",
        extension=".pdf",
        size_bytes=1,
        sha256=SHA_A,
        uploaded_at=TS1,
    )
    assert valid.stored_relative_filename == "sample.pdf"
    for stored in (
        "/tmp/sample.pdf",
        "../sample.pdf",
        "samples\\sample.pdf",
        "samples//sample.pdf",
        "samples/./sample.pdf",
        "samples/sample.pdf",
        "other.pdf",
    ):
        with pytest.raises(ValidationError):
            WritingSample(
                id="sample",
                classification=SampleClassification.CLASS_B_FORMAT_REF,
                original_filename="reference.pdf",
                stored_relative_filename=stored,
                media_type="application/pdf",
                extension=".pdf",
                size_bytes=1,
                sha256=SHA_A,
                uploaded_at=TS1,
            )
    with pytest.raises(ValidationError):
        WritingSample(
            id="sample",
            classification=SampleClassification.CLASS_B_FORMAT_REF,
            original_filename="reference.pdf",
            stored_relative_filename="sample.pdf",
            media_type="application/pdf",
            extension=".pdf",
            size_bytes=0,
            sha256=SHA_A,
            uploaded_at=TS1,
        )
    with pytest.raises(ValidationError, match="Duplicate stored sample filename"):
        WritingProject(
            task_id="task",
            workspace_id="workspace",
            samples=[_sample("sample-a"), _sample("sample-a")],
        )


def test_source_and_digest_manifest_wave1_boundaries() -> None:
    material = WritingSourceRef(
        kind="course_material",
        library_id="course:law",
        source_key="course_material:law:one",
    )
    link = WritingSourceRef(
        kind="web_link",
        library_id="course:law",
        source_key="web_link:link-1",
    )
    assert (material.kind, link.kind) == ("course_material", "web_link")
    with pytest.raises(ValidationError):
        WritingSourceRef(
            kind="knowledge_base",
            library_id="course:law",
            source_key="kb:one",
        )
    entry = DigestSourceManifestEntry(
        source_id="supp-1",
        source_type=DigestSourceType.SUPPLEMENTARY_MATERIAL,
        label="Teacher supplementary note",
    )
    assert entry.source_type.value == "supplementary_material"
    assert entry.truncated is False
    truncated = entry.model_copy(update={"truncated": True})
    assert truncated.truncated is True


def test_manual_budget_adjustment_contract_and_save_request_payload() -> None:
    with pytest.raises(ValidationError):
        ManualBudgetAdjustment(min_chars=100)
    adjustment = ManualBudgetAdjustment(
        section_id="body-1",
        max_chars=7200,
        note="Keep the case analysis within ten pages.",
        adjusted_at=TS1,
    )
    request = SaveBrainstormDecisionsRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        decisions=[
            BrainstormDecisionSubmission(
                card_id="title-card",
                selected_option_id="option-a",
            )
        ],
        budget_adjustments=[adjustment],
    )
    assert request.budget_adjustments == [adjustment]
    assert (
        SaveBrainstormDecisionsRequest(
            task_id="task",
            workspace_id="workspace",
            expected_updated_at=TS1,
            decisions=[
                BrainstormDecisionSubmission(
                    card_id="title-card",
                    selected_option_id="option-a",
                )
            ],
        ).budget_adjustments
        == []
    )


def test_writing_project_json_round_trip() -> None:
    project = _project()
    encoded = project.model_dump_json()
    restored = WritingProject.model_validate_json(encoded)
    assert restored == project
    raw = json.loads(encoded)
    assert raw["schema_version"] == 1
    assert raw["phase"] == "phase_2_blueprint"
    assert raw["gates"]["gate1"]["state"] == "locked"
    assert raw["samples"][0]["classification"] == "class_a_handwritten"
    assert raw["digest"]["style_profile_a"]["sentence_length"]["mean"] == 21.5
    assert raw["budget"]["sections"][2]["kind"] == "body"
    assert raw["checklist"][0]["state"] == "needs_human_check"


def test_wave2_enum_values_are_exact() -> None:
    assert [method.value for method in VerificationMethod] == [
        "local_primary",
        "human_primary",
    ]
    assert [status.value for status in BudgetStatus] == ["within", "under", "over"]
    assert [kind.value for kind in CitationKind] == ["primary", "secondary"]
    assert [category.value for category in StyleScanCategory] == [
        "meta_narration",
        "symmetric_cliche",
        "colloquial_redline",
    ]
    assert [category.value for category in DriftWarningCategory] == [
        "footnote_drift",
        "fact_drift",
        "colloquial_introduced",
    ]
    assert [state.value for state in PolishDecisionState] == [
        "pending",
        "accept",
        "reject",
        "edit",
    ]


def test_digest_style_profile_is_optional_with_bounded_warnings() -> None:
    payload = json.loads(_digest().model_dump_json())
    payload["style_profile_a"] = None
    payload["warnings"] = [
        "No readable class-A handwritten sample was available; voice anchoring is disabled."
    ]

    digest = WritingDigest.model_validate(payload)

    assert digest.style_profile_a is None
    assert digest.warnings == [
        "No readable class-A handwritten sample was available; voice anchoring is disabled."
    ]
    assert _digest().warnings == []

    inconsistent = json.loads(digest.model_dump_json())
    inconsistent["logic_outline"][0]["source_ids"] = ["missing-source"]
    with pytest.raises(ValidationError, match="absent from the manifest"):
        WritingDigest.model_validate(inconsistent)
    for bad_warning in ("", "bad\x00warning"):
        invalid = json.loads(digest.model_dump_json())
        invalid["warnings"] = [bad_warning]
        with pytest.raises(ValidationError):
            WritingDigest.model_validate(invalid)


def test_verification_evidence_contracts_are_bounded_and_structured() -> None:
    details = PrimaryVerificationDetails(
        statute_version="2021 amendment",
        case_number="（2021）最高法民终123号",
        court="最高人民法院",
        presiding_judge="张三",
        key_numbers=["合同解除", "违约责任"],
        verbatim_excerpt="本院认为，合同解除条件已经成就。",
        original_page_numbers="175-176",
    )
    assert details.standard_number is None
    assert details.original_data_reference is None
    assert details.other_reference is None

    candidate = WebSourceCandidate(
        id="web-1",
        title="Supreme court judgment database entry",
        url="https://example.edu.cn/judgments/123",
        snippet="The snippet quotes the official case number and court.",
    )
    item = VerificationChecklistItem(
        id="check-case",
        owning_section_id="body-1",
        source_type=ChecklistSourceType.JUDGMENT_OR_CASE,
        element="original_judgment_case_number",
        state=VerificationState.VERIFIED_PRIMARY,
        source_ids=["source-1"],
        candidate_excerpt="本院认为，合同解除条件已经成就。",
        locator="judgment.pdf#page=3",
        verified_excerpt="（2021）最高法民终123号",
        verification_method=VerificationMethod.HUMAN_PRIMARY,
        primary_details=details,
        web_candidates=[candidate],
    )
    assert item.primary_details is not None
    assert item.primary_details.key_numbers == ["合同解除", "违约责任"]
    assert item.source_ids == ["source-1"]
    assert item.candidate_excerpt == "本院认为，合同解除条件已经成就。"
    assert item.web_candidates[0].url == "https://example.edu.cn/judgments/123"
    assert (
        VerificationChecklistItem(
            id="check-empty",
            owning_section_id="body-1",
            source_type=ChecklistSourceType.JUDGMENT_OR_CASE,
            element="original_judgment_case_number",
        ).source_ids
        == []
    )

    with pytest.raises(ValidationError):
        PrimaryVerificationDetails(case_number="bad\x00number")
    with pytest.raises(ValidationError):
        PrimaryVerificationDetails(key_numbers=[""])
    with pytest.raises(ValidationError):
        WebSourceCandidate(
            id="web-1",
            title="Candidate",
            url="not-a-web-url",
            snippet="Snippet",
        )
    with pytest.raises(ValidationError):
        VerificationChecklistItem(
            id="check-case",
            owning_section_id="body-1",
            source_type=ChecklistSourceType.JUDGMENT_OR_CASE,
            element="original_judgment_case_number",
            locator="   ",
        )
    with pytest.raises(ValidationError, match="Duplicate source id"):
        VerificationChecklistItem(
            id="check-case",
            owning_section_id="body-1",
            source_type=ChecklistSourceType.JUDGMENT_OR_CASE,
            element="original_judgment_case_number",
            source_ids=["source-1", "source-1"],
        )
    with pytest.raises(ValidationError):
        VerificationChecklistItem(
            id="check-case",
            owning_section_id="body-1",
            source_type=ChecklistSourceType.JUDGMENT_OR_CASE,
            element="original_judgment_case_number",
            candidate_excerpt="bad\x00excerpt",
        )
    with pytest.raises(ValidationError, match="Duplicate web source candidate id"):
        VerificationChecklistItem(
            id="check-case",
            owning_section_id="body-1",
            source_type=ChecklistSourceType.JUDGMENT_OR_CASE,
            element="original_judgment_case_number",
            web_candidates=[candidate, candidate],
        )


def test_drafting_contracts_validate_budget_status_and_footnote_report() -> None:
    footnote = _footnote()
    draft = _section_draft()
    assert footnote.citation_kind is CitationKind.PRIMARY
    assert draft.budget_status is BudgetStatus.WITHIN
    assert draft.footnote_ids == ["note-1"]

    report = FootnoteConsistencyReport(
        per_section_distribution={"body-1": 1},
        valid=True,
    )
    assert report.orphan_anchors == []
    assert report.unused_footnotes == []
    assert report.empty_footnotes == []
    assert report.duplicate_footnotes == []

    with pytest.raises(ValidationError):
        FootnoteEntry(
            id="note-0",
            number=0,
            text="Invalid zero-numbered footnote.",
            citation_kind=CitationKind.SECONDARY,
        )
    with pytest.raises(ValidationError):
        FootnoteEntry(
            id="note-empty",
            number=2,
            text="   ",
            citation_kind=CitationKind.SECONDARY,
        )
    with pytest.raises(ValidationError, match="budget range is inverted"):
        SectionDraft(
            section_id="body-1",
            title="Case and statute analysis",
            markdown="Draft",
            char_count=100,
            budget_min_chars=200,
            budget_max_chars=100,
            budget_status=BudgetStatus.WITHIN,
            updated_at=TS2,
        )
    with pytest.raises(ValidationError, match="budget_status"):
        SectionDraft(
            section_id="body-1",
            title="Case and statute analysis",
            markdown="Draft",
            char_count=50,
            budget_min_chars=100,
            budget_max_chars=200,
            budget_status=BudgetStatus.WITHIN,
            updated_at=TS2,
        )
    with pytest.raises(ValidationError, match="Duplicate footnote id"):
        SectionDraft(
            section_id="body-1",
            title="Case and statute analysis",
            markdown="Draft",
            char_count=100,
            budget_min_chars=50,
            budget_max_chars=150,
            budget_status=BudgetStatus.WITHIN,
            footnote_ids=["note-1", "note-1"],
            updated_at=TS2,
        )
    with pytest.raises(ValidationError, match="valid must be false"):
        FootnoteConsistencyReport(unused_footnotes=["note-1"], valid=True)
    with pytest.raises(ValidationError, match="valid must be true"):
        FootnoteConsistencyReport(valid=False)


def test_project_migrates_unique_legacy_title_owner_and_rejects_unresolvable_owner() -> None:
    project = _project()
    payload = json.loads(project.model_dump_json())

    legacy_owner = json.loads(json.dumps(payload))
    legacy_item = legacy_owner["checklist"][0]
    legacy_item.pop("owning_section_id")
    legacy_item["owning_section"] = "Case and statute analysis"
    migrated = WritingProject.model_validate(legacy_owner)
    assert migrated.checklist[0].owning_section_id == "body-1"

    absent_owner = json.loads(json.dumps(payload))
    absent_owner["checklist"][0]["owning_section_id"] = "legacy-title"
    with pytest.raises(ValidationError, match="absent budget section"):
        WritingProject.model_validate(absent_owner)

    ambiguous_owner = json.loads(json.dumps(legacy_owner))
    ambiguous_owner["budget"]["sections"][3]["title"] = "Case and statute analysis"
    with pytest.raises(ValidationError, match="absent budget section"):
        WritingProject.model_validate(ambiguous_owner)


def test_project_drafting_references_are_unique_and_structurally_consistent() -> None:
    project = _project_with_drafting()
    assert project.section_drafts[0].section_id == "body-1"
    assert project.footnotes[0].id == "note-1"

    def mutated(**changes) -> dict:
        payload = json.loads(project.model_dump_json())
        payload.update(changes)
        return payload

    duplicate_sections = json.loads(project.model_dump_json())
    duplicate_sections["section_drafts"].append(json.loads(_section_draft().model_dump_json()))
    with pytest.raises(ValidationError, match="Duplicate section draft id"):
        WritingProject.model_validate(duplicate_sections)

    duplicate_footnote_ids = mutated(
        footnotes=[
            json.loads(_footnote("note-1", 1).model_dump_json()),
            json.loads(_footnote("note-1", 2).model_dump_json()),
        ]
    )
    with pytest.raises(ValidationError, match="Duplicate footnote id"):
        WritingProject.model_validate(duplicate_footnote_ids)

    duplicate_footnote_numbers = mutated(
        footnotes=[
            json.loads(_footnote("note-1", 1).model_dump_json()),
            json.loads(_footnote("note-2", 1).model_dump_json()),
        ]
    )
    with pytest.raises(ValidationError, match="Duplicate footnote number"):
        WritingProject.model_validate(duplicate_footnote_numbers)

    missing_footnote = json.loads(project.model_dump_json())
    missing_footnote["section_drafts"][0]["footnote_ids"] = ["missing-note"]
    with pytest.raises(ValidationError, match="unknown footnote"):
        WritingProject.model_validate(missing_footnote)

    missing_checklist_item = json.loads(project.model_dump_json())
    missing_checklist_item["footnotes"][0]["checklist_item_id"] = "missing-check"
    with pytest.raises(ValidationError, match="unknown checklist item"):
        WritingProject.model_validate(missing_checklist_item)

    missing_digest_source = json.loads(project.model_dump_json())
    missing_digest_source["checklist"][0]["source_ids"] = ["missing-source"]
    with pytest.raises(ValidationError, match="absent from the digest manifest"):
        WritingProject.model_validate(missing_digest_source)

    unknown_budget_section = json.loads(project.model_dump_json())
    unknown_budget_section["section_drafts"][0]["section_id"] = "not-in-budget"
    with pytest.raises(ValidationError, match="absent budget section"):
        WritingProject.model_validate(unknown_budget_section)


def test_phase5_polish_contracts_validate_drift_decisions_staleness_and_identity() -> None:
    paragraph = _polish_paragraph()
    assert paragraph.decision is PolishDecisionState.PENDING
    assert paragraph.edited_text is None
    run = _polish_run()
    assert run.stale is False
    assert run.stale_reason is None
    assert run.findings[0].category is StyleScanCategory.COLLOQUIAL_REDLINE
    assert run.paragraphs[0].drift_warnings[0].expected == "本案"

    edited = _polish_paragraph(
        decision=PolishDecisionState.EDIT,
        edited_text="本案首先应核对现行法条文。",
    )
    assert edited.edited_text == "本案首先应核对现行法条文。"
    with pytest.raises(ValidationError, match="edited_text"):
        _polish_paragraph(decision=PolishDecisionState.EDIT)
    with pytest.raises(ValidationError, match="edited_text"):
        _polish_paragraph(
            decision=PolishDecisionState.ACCEPT,
            edited_text="An edit cannot accompany acceptance.",
        )
    with pytest.raises(ValidationError):
        DriftWarning(
            category=DriftWarningCategory.FACT_DRIFT,
            message="bad\x00message",
        )
    with pytest.raises(ValidationError):
        StyleScanFinding(
            section_id="body-1",
            paragraph_index=0,
            category=StyleScanCategory.META_NARRATION,
            pattern="本文认为",
            matched_text="",
            suggestion="Remove the meta-narration.",
        )
    with pytest.raises(ValidationError, match="stale_reason"):
        VoiceClarityPolishRun(anchored_to_class_a=True, stale=True)
    with pytest.raises(ValidationError, match="stale_reason"):
        VoiceClarityPolishRun(
            anchored_to_class_a=True,
            stale=False,
            stale_reason="A reason cannot accompany a fresh run.",
        )
    with pytest.raises(ValidationError, match="Duplicate polished paragraph identity"):
        VoiceClarityPolishRun(
            anchored_to_class_a=True,
            paragraphs=[_polish_paragraph(), _polish_paragraph()],
        )

    payload = json.loads(_project_with_drafting().model_dump_json())
    payload["polish_run"] = json.loads(run.model_dump_json())
    project = WritingProject.model_validate(payload)
    assert project.polish_run is not None
    assert project.polish_run.paragraphs[0].paragraph_index == 0
    strict_restored = WritingProject.model_validate_json(project.model_dump_json(), strict=True)
    assert strict_restored == project


def test_phase3_verification_request_response_contracts() -> None:
    project = _project()
    auto = AutoVerifyChecklistRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
    )
    assert auto.allow_web_search is False
    assert auto.item_ids is None
    with pytest.raises(ValidationError, match="Duplicate checklist item id"):
        AutoVerifyChecklistRequest(
            task_id="task",
            workspace_id="workspace",
            expected_updated_at=TS1,
            item_ids=["check-statute", "check-statute"],
        )
    coverage = AutoVerificationCoverage(
        complete=False,
        segment_limit=20,
        segment_character_limit=3000,
        total_segment_count=21,
        included_segment_count=20,
        omitted_segment_count=1,
        truncated_segment_count=1,
        items_excluded_by_segment_limit=0,
        items_partially_covered_by_segment_limit=1,
        items_without_source_segments=0,
    )
    auto_response = AutoVerifyChecklistResponse(
        project=project,
        items=project.checklist,
        coverage=coverage,
    )
    assert auto_response.items[0].id == "check-statute"
    assert auto_response.coverage.complete is False
    assert auto_response.coverage.omitted_segment_count == 1

    details = PrimaryVerificationDetails(statute_version="2021 amendment")
    update = UpdateChecklistItemRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        item_id="check-statute",
        target_state=VerificationState.VERIFIED_PRIMARY,
        locator="statute.pdf#page=2",
        verified_excerpt="现行条文原文",
        verification_method=VerificationMethod.LOCAL_PRIMARY,
        primary_details=details,
    )
    assert update.secondary_confirmed is False
    assert update.web_candidates is None
    update_response = UpdateChecklistItemResponse(project=project, item=project.checklist[0])
    assert update_response.item.id == "check-statute"

    secondary = UpdateChecklistItemRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        item_id="check-statute",
        target_state=VerificationState.SECONDARY_CITED,
        secondary_source_note="The student could not access the original and cites a secondary source.",
        secondary_confirmed=True,
    )
    assert secondary.secondary_confirmed is True
    unconfirmed = UpdateChecklistItemRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        item_id="check-statute",
        target_state=VerificationState.SECONDARY_CITED,
        secondary_confirmed=False,
    )
    assert unconfirmed.secondary_confirmed is False
    with pytest.raises(ValidationError):
        UpdateChecklistItemRequest(
            task_id="task",
            workspace_id="workspace",
            expected_updated_at=TS1,
            item_id="check-statute",
            target_state=VerificationState.VERIFIED_PRIMARY,
            unexpected=True,
        )


def test_phase3_drafting_request_response_contracts() -> None:
    project = _project_with_drafting()
    report = FootnoteConsistencyReport(
        per_section_distribution={"body-1": 1},
        valid=True,
    )
    generate = GenerateSectionDraftsRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
    )
    assert generate.section_ids is None
    with pytest.raises(ValidationError, match="Duplicate section id"):
        GenerateSectionDraftsRequest(
            task_id="task",
            workspace_id="workspace",
            expected_updated_at=TS1,
            section_ids=["body-1", "body-1"],
        )
    generate_response = GenerateSectionDraftsResponse(
        project=project,
        drafts=project.section_drafts,
        footnote_report=report,
    )
    assert generate_response.drafts[0].footnote_ids == ["note-1"]

    update = UpdateSectionDraftRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        section_id="body-1",
        markdown="修订后的正文。[^note-1]",
        footnotes=[_footnote()],
    )
    assert update.footnotes[0].number == 1
    update_response = UpdateSectionDraftResponse(
        project=project,
        draft=project.section_drafts[0],
        footnote_report=report,
    )
    assert update_response.draft.section_id == "body-1"
    with pytest.raises(ValidationError):
        UpdateSectionDraftRequest(
            task_id="task",
            workspace_id="workspace",
            expected_updated_at=TS1,
            section_id="body-1",
            markdown="Missing the replacement footnote list.",
        )


def test_gate2_lock_and_unlock_contracts_mirror_gate1() -> None:
    with pytest.raises(ValidationError):
        LockGate2Request(
            task_id="task",
            workspace_id="workspace",
            expected_updated_at=TS1,
        )
    unconfirmed = LockGate2Request(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        confirmed=False,
    )
    confirmed = LockGate2Request(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        confirmed=True,
    )
    assert unconfirmed.confirmed is False
    assert confirmed.confirmed is True
    assert unconfirmed.model_dump()["confirmed"] != confirmed.model_dump()["confirmed"]

    project = _project()
    gate = GateRecord(id=GateId.GATE2, state=GateState.LOCKED, locked_at=TS1)
    lock_response = LockGate2Response(project=project, gate=gate, locked=True)
    assert lock_response.gate.id is GateId.GATE2
    with pytest.raises(ValidationError, match="gate2"):
        LockGate2Response(project=project, gate=GateRecord(id=GateId.GATE1), locked=False)

    unlock = UnlockGate2Request(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        reason="A verified fact changed after drafting.",
    )
    assert unlock.reason == "A verified fact changed after drafting."
    with pytest.raises(ValidationError):
        UnlockGate2Request(
            task_id="task",
            workspace_id="workspace",
            expected_updated_at=TS1,
            reason="bad\x00reason",
        )
    unlocked_gate = GateRecord(
        id=GateId.GATE2,
        unlocked_at=TS2,
        unlock_reason=unlock.reason,
        downstream_state=GateDownstreamState.NEEDS_REFRESH,
    )
    unlock_response = UnlockGate2Response(project=project, gate=unlocked_gate)
    assert unlock_response.downstream_state is GateDownstreamState.NEEDS_REFRESH


def test_phase5_scan_polish_and_decision_request_response_contracts() -> None:
    project_payload = json.loads(_project_with_drafting().model_dump_json())
    project_payload["polish_run"] = json.loads(_polish_run().model_dump_json())
    project = WritingProject.model_validate(project_payload)
    assert project.polish_run is not None

    scan = ScanDraftStyleRequest(task_id="task", workspace_id="workspace")
    assert scan.task_id == "task"
    scan_response = ScanDraftStyleResponse(findings=project.polish_run.findings)
    assert scan_response.findings[0].matched_text == "这个案子"

    run_request = RunVoiceClarityPolishRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
    )
    assert run_request.expected_updated_at == TS1
    run_response = RunVoiceClarityPolishResponse(project=project, polish_run=project.polish_run)
    assert run_response.polish_run.anchored_to_class_a is True

    submission = PolishDecisionSubmission(
        section_id="body-1",
        paragraph_index=0,
        decision=PolishDecisionState.EDIT,
        edited_text="本案首先应核对现行法条文。",
    )
    apply = ApplyPolishDecisionsRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        decisions=[submission],
    )
    assert apply.decisions[0].edited_text == "本案首先应核对现行法条文。"
    assert apply.advance_to_layout is True
    revision_pass = ApplyPolishDecisionsRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        decisions=[submission],
        advance_to_layout=False,
    )
    assert revision_pass.advance_to_layout is False
    apply_response = ApplyPolishDecisionsResponse(project=project, polish_run=project.polish_run)
    assert apply_response.polish_run.paragraphs[0].section_id == "body-1"
    with pytest.raises(ValidationError, match="Duplicate polish decision"):
        ApplyPolishDecisionsRequest(
            task_id="task",
            workspace_id="workspace",
            expected_updated_at=TS1,
            decisions=[submission, submission],
        )
    with pytest.raises(ValidationError, match="edited_text"):
        PolishDecisionSubmission(
            section_id="body-1",
            paragraph_index=0,
            decision=PolishDecisionState.EDIT,
        )


def _dump(model) -> dict:
    return json.loads(model.model_dump_json())


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _docx_export(**overrides) -> DocxExportRecord:
    payload = {
        "docx_sha256": SHA_A,
        "content_fingerprint": SHA_B,
        "built_at": TS2,
        "polish_applied": True,
    }
    payload.update(overrides)
    return DocxExportRecord(**payload)


def _measurement_record(**overrides) -> LayoutMeasurementRecord:
    payload = {
        "mode": LayoutMeasurementMode.ESTIMATED_ONLY,
        "actual_pages": 9,
        "target_pages": 10,
        "page_delta": -1,
        "target_font_matched": False,
        "font_substitution_warning": "Fonts were not measured because rendering was unavailable.",
        "tail_page_margin_ratio": 0.17,
        "tail_page_margin_status": TailPageMarginStatus.WITHIN_TARGET,
        "unavailable_reason": "LibreOffice is unavailable.",
        "content_fingerprint": SHA_B,
        "measured_at": TS2,
    }
    payload.update(overrides)
    return LayoutMeasurementRecord(**payload)


def _short_tail_line() -> ShortTailLineEntry:
    return ShortTailLineEntry(
        page_number=9,
        line_text="适用",
        char_count=2,
        width_ratio=0.08,
        section_id="body-1",
        paragraph_index=0,
    )


def _measurement_report(**overrides) -> LayoutMeasurementReport:
    payload = _dump(
        _measurement_record(
            mode=LayoutMeasurementMode.LIBREOFFICE_MEASURED,
            target_font_matched=True,
            font_substitution_warning=None,
            unavailable_reason=None,
            measured_pdf_sha256=SHA_C,
        )
    )
    payload.update(
        {
            "embedded_fonts": ["SimSun", "Times New Roman"],
            "short_tail_lines": [_dump(_short_tail_line())],
        }
    )
    payload.update(overrides)
    return LayoutMeasurementReport(**payload)


def _revision_proposal(proposal_id: str = "proposal-1", **overrides) -> TargetedRevisionProposal:
    target = overrides.pop("target_excerpt", "原判决原文")
    revised = overrides.pop("revised_text", "原裁判文书原文")
    payload = {
        "proposal_id": proposal_id,
        "section_id": "body-1",
        "paragraph_index": 0,
        "target_excerpt": target,
        "occurrence_index": 0,
        "instruction": "将表述改得更正式，保持字数基本不变。",
        "revised_text": revised,
        "original_chars": len(target),
        "revised_chars": len(revised),
        "char_delta": len(revised) - len(target),
        "char_tolerance": 3,
        "within_tolerance": abs(len(revised) - len(target)) <= 3,
        "source_content_fingerprint": SHA_B,
        "created_at": TS2,
    }
    payload.update(overrides)
    return TargetedRevisionProposal(**payload)


def _revision_snapshot(snapshot_id: str = "snapshot-1", **overrides) -> RevisionSnapshot:
    before = overrides.pop("before_markdown", "修改前正文，包含原判决原文。")
    after = overrides.pop("after_markdown", "修改后正文，包含原裁判文书原文。")
    payload = {
        "snapshot_id": snapshot_id,
        "proposal_id": "proposal-1",
        "section_id": "body-1",
        "paragraph_index": 0,
        "before_markdown": before,
        "after_markdown": after,
        "before_markdown_sha256": _sha256_text(before),
        "after_markdown_sha256": _sha256_text(after),
        "created_at": TS2,
    }
    payload.update(overrides)
    return RevisionSnapshot(**payload)


def _project_with_wave3() -> WritingProject:
    payload = _dump(_project_with_drafting())
    payload["docx_export"] = _dump(_docx_export())
    payload["layout_measurement"] = _dump(_measurement_record())
    payload["revision_proposals"] = [_dump(_revision_proposal())]
    payload["revision_history"] = [_dump(_revision_snapshot())]
    return WritingProject.model_validate(payload)


def test_wave3_measurement_enums_report_roundtrip_and_detail_coherence() -> None:
    assert [mode.value for mode in LayoutMeasurementMode] == [
        "libreoffice_measured",
        "word_pdf_measured",
        "estimated_only",
    ]
    assert [status.value for status in TailPageMarginStatus] == [
        "within_target",
        "too_tight_overflow_risk",
        "too_sparse",
    ]

    report = _measurement_report()
    assert report.embedded_fonts == ["SimSun", "Times New Roman"]
    assert report.short_tail_lines[0].line_text == "适用"
    assert (
        LayoutMeasurementReport.model_validate_json(report.model_dump_json(), strict=True) == report
    )
    record = report.to_record()
    assert not hasattr(record, "embedded_fonts")
    assert not hasattr(record, "short_tail_lines")
    assert (
        LayoutMeasurementRecord.model_validate_json(record.model_dump_json(), strict=True) == record
    )

    with pytest.raises(ValidationError, match="char_count"):
        ShortTailLineEntry(
            page_number=1,
            line_text="尾行",
            char_count=3,
            width_ratio=0.1,
        )
    with pytest.raises(ValidationError, match="section_id"):
        ShortTailLineEntry(
            page_number=1,
            line_text="尾行",
            char_count=2,
            width_ratio=0.1,
            paragraph_index=0,
        )
    with pytest.raises(ValidationError, match="Duplicate embedded font"):
        _measurement_report(embedded_fonts=["SimSun", "SimSun"])
    with pytest.raises(ValidationError, match="estimated-only"):
        _measurement_report(
            mode=LayoutMeasurementMode.ESTIMATED_ONLY,
            target_font_matched=False,
            font_substitution_warning="Fonts were not measured.",
            unavailable_reason="LibreOffice is unavailable.",
            measured_pdf_sha256=None,
        )


def test_wave3_export_measurement_freshness_stale_and_mode_coherence() -> None:
    export = _docx_export()
    assert DocxExportRecord.model_validate_json(export.model_dump_json(), strict=True) == export
    assert not any("path" in name or "filename" in name for name in DocxExportRecord.model_fields)
    with pytest.raises(ValidationError, match="stale_reason"):
        _docx_export(stale=True)
    with pytest.raises(ValidationError, match="stale_reason"):
        _docx_export(stale=False, stale_reason="A fresh export cannot carry a stale reason.")
    with pytest.raises(ValidationError, match="stale_reason"):
        _measurement_record(stale=True)
    with pytest.raises(ValidationError, match="page_delta"):
        _measurement_record(page_delta=0)
    with pytest.raises(ValidationError, match="font_substitution_warning"):
        _measurement_record(font_substitution_warning=None)
    with pytest.raises(ValidationError, match="unavailable_reason"):
        _measurement_record(unavailable_reason=None)
    with pytest.raises(ValidationError, match="measured_pdf_sha256"):
        _measurement_record(measured_pdf_sha256=SHA_C)
    with pytest.raises(ValidationError, match="measured_pdf_sha256"):
        _measurement_record(
            mode=LayoutMeasurementMode.LIBREOFFICE_MEASURED,
            target_font_matched=True,
            font_substitution_warning=None,
            unavailable_reason=None,
        )


def test_wave3_project_legacy_defaults_roundtrip_bounds_and_referential_integrity() -> None:
    legacy_payload = _dump(_project_with_drafting())
    for key in ("docx_export", "layout_measurement", "revision_proposals", "revision_history"):
        legacy_payload.pop(key, None)
    legacy = WritingProject.model_validate(legacy_payload)
    assert legacy.docx_export is None
    assert legacy.layout_measurement is None
    assert legacy.revision_proposals == []
    assert legacy.revision_history == []

    project = _project_with_wave3()
    assert WritingProject.model_validate_json(project.model_dump_json(), strict=True) == project

    too_many_proposals = _dump(project)
    too_many_proposals["revision_proposals"] = [
        _dump(_revision_proposal(proposal_id=f"proposal-{index}")) for index in range(101)
    ]
    with pytest.raises(ValidationError):
        WritingProject.model_validate(too_many_proposals)
    too_many_snapshots = _dump(project)
    too_many_snapshots["revision_history"] = [
        _dump(_revision_snapshot(snapshot_id=f"snapshot-{index}")) for index in range(101)
    ]
    with pytest.raises(ValidationError):
        WritingProject.model_validate(too_many_snapshots)

    duplicate_proposals = _dump(project)
    duplicate_proposals["revision_proposals"].append(_dump(_revision_proposal()))
    with pytest.raises(ValidationError, match="Duplicate targeted revision proposal id"):
        WritingProject.model_validate(duplicate_proposals)

    unknown_proposal = _dump(project)
    unknown_proposal["revision_history"][0]["proposal_id"] = "missing-proposal"
    with pytest.raises(ValidationError, match="unknown targeted revision proposal"):
        WritingProject.model_validate(unknown_proposal)

    historical_section = _dump(project)
    historical_section["revision_proposals"][0]["section_id"] = "removed-section"
    historical_section["revision_history"][0]["section_id"] = "removed-section"
    historical = WritingProject.model_validate(historical_section)
    assert historical.revision_proposals[0].section_id == "removed-section"

    mismatched_snapshot = _dump(project)
    mismatched_snapshot["revision_history"][0]["paragraph_index"] = 1
    with pytest.raises(ValidationError, match="proposal target identity"):
        WritingProject.model_validate(mismatched_snapshot)

    mismatched_freshness = _dump(project)
    mismatched_freshness["layout_measurement"]["content_fingerprint"] = SHA_A
    with pytest.raises(ValidationError, match="fresh layout measurement"):
        WritingProject.model_validate(mismatched_freshness)


def test_wave3_revision_proposal_and_rollback_snapshot_coherence() -> None:
    proposal = _revision_proposal()
    assert (
        TargetedRevisionProposal.model_validate_json(proposal.model_dump_json(), strict=True)
        == proposal
    )
    deletion = _revision_proposal(
        revised_text="", revised_chars=0, char_delta=-5, char_tolerance=5, within_tolerance=True
    )
    assert deletion.within_tolerance is True
    snapshot = _revision_snapshot()
    assert RevisionSnapshot.model_validate_json(snapshot.model_dump_json(), strict=True) == snapshot

    with pytest.raises(ValidationError, match="original_chars"):
        _revision_proposal(original_chars=1)
    with pytest.raises(ValidationError, match="char_delta"):
        _revision_proposal(char_delta=0)
    with pytest.raises(ValidationError, match="within_tolerance"):
        _revision_proposal(within_tolerance=False)
    with pytest.raises(ValidationError, match="footnote_drift category"):
        _revision_proposal(
            footnote_drift=[
                DriftWarning(
                    category=DriftWarningCategory.COLLOQUIAL_INTRODUCED,
                    message="Wrong category.",
                )
            ]
        )
    with pytest.raises(ValidationError, match="colloquial_introduced"):
        _revision_proposal(
            colloquial_warnings=[
                DriftWarning(
                    category=DriftWarningCategory.FOOTNOTE_DRIFT,
                    message="Wrong category.",
                )
            ]
        )
    with pytest.raises(ValidationError, match="before_markdown_sha256"):
        _revision_snapshot(before_markdown_sha256=SHA_A)
    with pytest.raises(ValidationError, match="rolled_back_at"):
        _revision_snapshot(rolled_back_at=TS1)


def test_wave3_request_response_contracts() -> None:
    project = _project_with_wave3()
    build = BuildDocxRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        measure_after_build=True,
    )
    assert build.measure_after_build is True
    build_response = BuildDocxResponse(
        project=project,
        docx_export=project.docx_export,
        measurement=_measurement_report(),
    )
    assert build_response.measurement is not None

    measure = MeasureLayoutRequest(
        task_id="task", workspace_id="workspace", expected_updated_at=TS1
    )
    assert measure.expected_updated_at == TS1
    measure_response = MeasureLayoutResponse(project=project, measurement=_measurement_report())
    assert measure_response.measurement.mode is LayoutMeasurementMode.LIBREOFFICE_MEASURED
    word_measure = MeasureWordPdfRequest(
        task_id="task", workspace_id="workspace", expected_updated_at=TS1
    )
    assert word_measure.task_id == "task"
    assert (
        MeasureWordPdfResponse(project=project, measurement=_measurement_report()).project
        == project
    )

    preview = PreviewLayoutRequest(task_id="task", workspace_id="workspace", page_number=1)
    assert preview.page_number == 1
    with pytest.raises(ValidationError):
        PreviewLayoutRequest(task_id="task", workspace_id="workspace", page_number=0)

    propose = ProposeTargetedRevisionRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        section_id="body-1",
        paragraph_index=0,
        target_excerpt="原判决原文",
        instruction="改得更正式。",
    )
    assert propose.occurrence_index is None
    assert propose.char_tolerance is None
    explicit_first = ProposeTargetedRevisionRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        section_id="body-1",
        paragraph_index=0,
        target_excerpt="原判决原文",
        occurrence_index=0,
        instruction="改得更正式。",
    )
    assert explicit_first.occurrence_index == 0
    exact_excerpt = ProposeTargetedRevisionRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        section_id="body-1",
        paragraph_index=0,
        target_excerpt="  原判决原文  ",
        instruction="保留外侧空格并精确替换。",
    )
    assert exact_excerpt.target_excerpt == "  原判决原文  "
    assert (
        ProposeTargetedRevisionResponse(
            project=project, proposal=project.revision_proposals[0]
        ).proposal.proposal_id
        == "proposal-1"
    )
    with pytest.raises(ValidationError):
        ProposeTargetedRevisionRequest(
            task_id="task",
            workspace_id="workspace",
            expected_updated_at=TS1,
            section_id="body-1",
            paragraph_index=0,
            target_excerpt="bad\x00excerpt",
            instruction="改得更正式。",
        )

    apply = ApplyTargetedRevisionRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        proposal_id="proposal-1",
        override_text="手工微调后的文本。",
    )
    assert apply.override_text == "手工微调后的文本。"
    assert (
        ApplyTargetedRevisionResponse(
            project=project, snapshot=project.revision_history[0]
        ).snapshot.snapshot_id
        == "snapshot-1"
    )
    deletion_override = ApplyTargetedRevisionRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        proposal_id="proposal-1",
        override_text="",
    )
    assert deletion_override.override_text == ""

    rollback = RollbackRevisionRequest(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        snapshot_id="snapshot-1",
    )
    assert rollback.snapshot_id == "snapshot-1"
    assert (
        RollbackRevisionResponse(project=project, snapshot=project.revision_history[0]).project
        == project
    )

    with pytest.raises(ValidationError):
        LockGate3Request(task_id="task", workspace_id="workspace", expected_updated_at=TS1)
    confirmed = LockGate3Request(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        confirmed=True,
    )
    assert confirmed.confirmed is True
    gate = GateRecord(id=GateId.GATE3, state=GateState.LOCKED, locked_at=TS2)
    assert LockGate3Response(project=project, gate=gate, locked=True).gate.id is GateId.GATE3
    with pytest.raises(ValidationError, match="gate3"):
        LockGate3Response(project=project, gate=GateRecord(id=GateId.GATE2), locked=False)
    unlock = UnlockGate3Request(
        task_id="task",
        workspace_id="workspace",
        expected_updated_at=TS1,
        reason="需要继续定点返修。",
    )
    assert unlock.reason == "需要继续定点返修。"
    unlocked_gate = GateRecord(
        id=GateId.GATE3,
        unlocked_at=TS2,
        unlock_reason=unlock.reason,
        downstream_state=GateDownstreamState.NEEDS_REFRESH,
    )
    assert UnlockGate3Response(project=project, gate=unlocked_gate).gate.id is GateId.GATE3
