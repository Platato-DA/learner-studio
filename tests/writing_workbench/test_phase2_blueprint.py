"""Deterministic tests for the Phase 2 writing-workbench blueprint service."""

from __future__ import annotations

import copy
import hashlib
import json
from types import SimpleNamespace

from pydantic import ValidationError
import pytest

from deeptutor.services.writing_workbench import phase2_blueprint
from deeptutor.services.writing_workbench.models import (
    BrainstormCard,
    BrainstormCardKind,
    BrainstormDecisionSubmission,
    BrainstormOption,
    BudgetSectionKind,
    BudgetStatus,
    ChecklistSourceType,
    DigestOutlineItem,
    DigestSourceManifestEntry,
    DigestSourceType,
    DisciplinePresetId,
    DocxExportRecord,
    FormatSpecB,
    GateId,
    GateState,
    LayoutMeasurementMode,
    LayoutMeasurementRecord,
    LayoutSpec,
    ManualBudgetAdjustment,
    PromptMappingEntry,
    SectionCharacterBudget,
    SectionDraft,
    SentenceLengthStatistics,
    StyleProfileA,
    TailPageMarginStatus,
    VerificationState,
    WritingDigest,
    WritingPhase,
    WritingProject,
)
from deeptutor.services.writing_workbench.phase2_blueprint import (
    Gate1LockError,
    WritingBlueprintError,
    apply_manual_budget_adjustments,
    build_character_budget,
    build_verification_checklist,
    generate_brainstorm_cards,
    lock_gate1,
    save_brainstorm_decisions,
    unlock_gate1,
    validate_gate1,
)
from deeptutor.services.writing_workbench.phase34_verify_draft import assemble_full_markdown
from deeptutor.services.writing_workbench.presets import get_preset

TS1 = "2026-01-01T00:00:00+00:00"
SHA_A = "a" * 64

BASE_KINDS = [
    BrainstormCardKind.TITLE,
    BrainstormCardKind.STANCE,
    BrainstormCardKind.CASE_OR_SUBJECT,
    BrainstormCardKind.CONFLICT_CLOSURE,
]
LAW_KINDS = [
    *BASE_KINDS,
    BrainstormCardKind.DISCIPLINE_FOCUS,
    BrainstormCardKind.EVIDENCE_METHOD,
]


def _digest(body_count: int = 2) -> WritingDigest:
    logic_outline = [
        DigestOutlineItem(
            id=f"logic-{index}",
            position=index - 1,
            title=title,
            summary=f"Deterministic outline summary {index}.",
            source_ids=["course-source"],
        )
        for index, title in enumerate(
            ["Issue and facts", "Rule application", "Open conflict"][:body_count], 1
        )
    ]
    return WritingDigest(
        source_manifest=[
            DigestSourceManifestEntry(
                source_id="assignment",
                source_type=DigestSourceType.ASSIGNMENT_PROMPT,
                label="Assignment prompt",
            ),
            DigestSourceManifestEntry(
                source_id="course-source",
                source_type=DigestSourceType.COURSE_SOURCE,
                label="Original judgment extract",
                locator="course/law/judgment-1",
                sha256=SHA_A,
            ),
            DigestSourceManifestEntry(
                source_id="format-reference",
                source_type=DigestSourceType.CLASS_B_SAMPLE,
                label="Class B format reference",
                locator="samples/format-reference.pdf",
                sha256=SHA_A,
            ),
        ],
        logic_outline=logic_outline,
        knowledge_outline=[
            DigestOutlineItem(
                id="knowledge-1",
                position=0,
                title="Statutory elements",
                source_ids=["course-source"],
            )
        ],
        prompt_mapping=[
            PromptMappingEntry(
                prompt_excerpt="Analyse the case with current statutes.",
                requirement="Use current statutes and original case facts.",
                source_ids=["assignment"],
                outline_item_ids=["logic-1"],
            )
        ],
        style_profile_a=StyleProfileA(
            sentence_length=SentenceLengthStatistics(
                sample_count=12,
                minimum=9,
                maximum=35,
                mean=20,
                median=19,
            )
        ),
        format_spec_b=FormatSpecB(
            body_chinese_font_family="宋体",
            body_western_font_family="Times New Roman",
            body_font_size_pt=12,
            body_fixed_line_spacing_pt=20,
            footnote_convention="Sequential footnotes with original pinpoint pages.",
        ),
    )


def _card(
    kind: BrainstormCardKind,
    *,
    required: bool = True,
    decision=None,
) -> BrainstormCard:
    return BrainstormCard(
        id=kind.value,
        kind=kind,
        prompt=f"Choose the {kind.value.replace('_', ' ')}.",
        options=[
            BrainstormOption(id=f"{kind.value}-1", text=f"First {kind.value} option"),
            BrainstormOption(id=f"{kind.value}-2", text=f"Second {kind.value} option"),
        ],
        recommended_option_id=f"{kind.value}-1",
        recommendation_reason="The first option is closest to the verified materials.",
        required=required,
        decision=decision,
    )


def _base_cards() -> list[BrainstormCard]:
    return [_card(kind) for kind in BASE_KINDS]


def _law_cards() -> list[BrainstormCard]:
    return [
        *_base_cards(),
        _card(BrainstormCardKind.DISCIPLINE_FOCUS, required=False),
        _card(BrainstormCardKind.EVIDENCE_METHOD, required=False),
    ]


def _project(
    *,
    target_pages: int = 4,
    layout: LayoutSpec | None = None,
    digest: WritingDigest | None | object = ...,  # ellipsis means use the default digest
    cards: list[BrainstormCard] | None = None,
) -> WritingProject:
    return WritingProject(
        task_id="writing-task",
        workspace_id="study-workspace",
        library_id="course:law",
        phase=WritingPhase.PHASE_2_BLUEPRINT,
        discipline_preset=DisciplinePresetId.LAW_CASE_ANALYSIS,
        layout=layout or get_preset(DisciplinePresetId.LAW_CASE_ANALYSIS).layout,
        target_pages=target_pages,
        assignment_prompt="围绕指定案例完成一份带摘要的法律分析报告。",
        digest=_digest() if digest is ... else digest,
        brainstorm_cards=list(cards or []),
        created_at=TS1,
        updated_at=TS1,
    )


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


def _draft_for_section(section: SectionCharacterBudget, markdown: str) -> SectionDraft:
    status = BudgetStatus.WITHIN
    if len(markdown) < section.min_chars:
        status = BudgetStatus.UNDER
    elif len(markdown) > section.max_chars:
        status = BudgetStatus.OVER
    return SectionDraft(
        section_id=section.id,
        title=section.title,
        markdown=markdown,
        char_count=len(markdown),
        budget_min_chars=section.min_chars,
        budget_max_chars=section.max_chars,
        budget_status=status,
        updated_at=TS1,
    )


def _body_draft(project: WritingProject) -> SectionDraft:
    assert project.budget is not None
    section = next(row for row in project.budget.sections if row.kind is BudgetSectionKind.BODY)
    return _draft_for_section(section, "x" * max(1, section.min_chars))


def _model_card(kind: BrainstormCardKind, *, required: bool) -> dict:
    return {
        "id": kind.value,
        "kind": kind.value,
        "prompt": f"Choose the {kind.value.replace('_', ' ')}.",
        "options": [
            {
                "id": f"{kind.value}-1",
                "text": f"Concrete {kind.value} direction one",
                "detail": "Uses only the supplied digest facts.",
            },
            {
                "id": f"{kind.value}-2",
                "text": f"Concrete {kind.value} direction two",
                "detail": "Keeps the alternative mutually exclusive.",
            },
            {
                "id": f"{kind.value}-3",
                "text": f"Concrete {kind.value} direction three",
                "detail": "A third bounded choice.",
            },
        ],
        "recommended_option_id": f"{kind.value}-1",
        "recommendation_reason": "It is best supported by the supplied digest.",
        "required": required,
    }


def _valid_brainstorm_payload(kinds: list[BrainstormCardKind] | None = None) -> dict:
    kinds = kinds or LAW_KINDS
    return {"cards": [_model_card(kind, required=kind in BASE_KINDS) for kind in kinds]}


def _script_llm(
    monkeypatch: pytest.MonkeyPatch, responses: list[str]
) -> tuple[list[dict], list[object]]:
    calls: list[dict] = []
    resets: list[object] = []

    def fake_activate(selection):
        assert selection is None
        return SimpleNamespace(model="scripted-test-model"), "scoped-token"

    async def fake_complete(*, prompt: str, system_prompt: str, max_retries: int, **kwargs):
        calls.append(
            {
                "prompt": prompt,
                "system_prompt": system_prompt,
                "max_retries": max_retries,
                "kwargs": kwargs,
            }
        )
        if not responses:
            raise AssertionError("The scripted LLM seam was called too many times.")
        return responses.pop(0)

    monkeypatch.setattr(phase2_blueprint, "_selection_for_request", lambda: None)
    monkeypatch.setattr(phase2_blueprint, "activate_llm_selection", fake_activate)
    monkeypatch.setattr(phase2_blueprint, "reset_llm_selection", resets.append)
    monkeypatch.setattr(phase2_blueprint, "complete", fake_complete)
    return calls, resets


@pytest.mark.asyncio
async def test_model_json_budget_covers_reasoning_and_retries_starvation(monkeypatch):
    """The brainstorm call sizes hidden thinking plus visible JSON and retries starvation."""
    token = object()
    captured = []

    async def fake_complete(*, prompt, system_prompt, max_retries, **kwargs):
        captured.append(kwargs)
        if len(captured) == 1:
            return "<think>hidden reasoning consumed the visible budget</think>"
        return '{"cards": []}'

    monkeypatch.setattr(phase2_blueprint, "_selection_for_request", lambda: None)
    monkeypatch.setattr(
        phase2_blueprint,
        "activate_llm_selection",
        lambda selection: (
            SimpleNamespace(model="scripted-test-model", reasoning_effort=None),
            token,
        ),
    )
    resets = []
    monkeypatch.setattr(
        phase2_blueprint, "reset_llm_selection", lambda received: resets.append(received)
    )
    monkeypatch.setattr(phase2_blueprint, "complete", fake_complete)

    result = await phase2_blueprint._model_json({"task": "x"}, "instruction")

    assert result == {"cards": []}
    assert len(captured) == 2
    from deeptutor.services.llm.config import (
        REASONING_OUTPUT_HEADROOM_TOKENS,
        structured_output_token_budget,
    )
    from deeptutor.services.llm.reasoning_params import RETRY_REASONING_EFFORT

    expected = structured_output_token_budget(phase2_blueprint._BRAINSTORM_VISIBLE_OUTPUT_TOKENS)
    assert expected == 3000 + REASONING_OUTPUT_HEADROOM_TOKENS
    for call in captured:
        limit = call.get("max_tokens") or call.get("max_completion_tokens")
        assert limit == expected
    assert captured[0]["reasoning_effort"] == ""
    assert captured[1]["reasoning_effort"] == RETRY_REASONING_EFFORT
    assert resets == [token]


@pytest.mark.asyncio
async def test_model_json_does_not_retry_an_answered_malformed_response(monkeypatch):
    """A visible but malformed answer belongs to schema validation, not starvation retry."""
    monkeypatch.setattr(phase2_blueprint, "_selection_for_request", lambda: None)
    monkeypatch.setattr(
        phase2_blueprint,
        "activate_llm_selection",
        lambda selection: (
            SimpleNamespace(model="scripted-test-model", reasoning_effort=None),
            object(),
        ),
    )
    monkeypatch.setattr(phase2_blueprint, "reset_llm_selection", lambda received: None)
    calls = 0

    async def fake_complete(*, prompt, system_prompt, max_retries, **kwargs):
        nonlocal calls
        calls += 1
        return "not json at all"

    monkeypatch.setattr(phase2_blueprint, "complete", fake_complete)

    result = await phase2_blueprint._model_json({"task": "x"}, "instruction")

    assert result is None
    assert calls == 1


@pytest.mark.parametrize(
    ("target_pages", "expected_total"),
    [
        (1, (736, 816)),
        (2, (1656, 1776)),
        (10, (9016, 9456)),
        (12, (10856, 11376)),
    ],
)
def test_law_budget_math_boundaries(target_pages: int, expected_total: tuple[int, int]) -> None:
    budget = build_character_budget(_project(target_pages=target_pages))

    assert (budget.per_page_capacity_min, budget.per_page_capacity_max) == (920, 960)
    assert (
        budget.tail_page_safety_margin_ratio_min,
        budget.tail_page_safety_margin_ratio_max,
    ) == (0.15, 0.20)
    assert (budget.total_min_chars, budget.total_max_chars) == expected_total
    assert budget.total_min_chars <= budget.total_max_chars


@pytest.mark.parametrize(
    ("target_pages", "expected_total"),
    [
        (1, (89, 96)),
        (3, (291, 302)),
    ],
)
def test_custom_layout_budget_math_uses_conservative_rounding(
    target_pages: int, expected_total: tuple[int, int]
) -> None:
    layout = LayoutSpec(
        chars_per_page_min=101,
        chars_per_page_max=103,
        tail_page_safety_margin_ratio_min=0.07,
        tail_page_safety_margin_ratio_max=0.11,
    )

    budget = build_character_budget(_project(target_pages=target_pages, layout=layout))

    assert (budget.total_min_chars, budget.total_max_chars) == expected_total


def test_narrow_custom_budget_ranges_keep_every_section_range_ordered() -> None:
    layout = LayoutSpec(
        chars_per_page_min=30,
        chars_per_page_max=31,
        tail_page_safety_margin_ratio_min=0.20,
        tail_page_safety_margin_ratio_max=0.20,
    )

    budget = build_character_budget(_project(target_pages=1, layout=layout))

    assert (budget.total_min_chars, budget.total_max_chars) == (24, 25)
    assert sum(section.min_chars for section in budget.sections) == 24
    assert sum(section.max_chars for section in budget.sections) == 25
    assert all(section.min_chars <= section.max_chars for section in budget.sections)


def test_budget_allocates_deterministic_sections_matching_digest_outline() -> None:
    budget = build_character_budget(_project(target_pages=4))

    assert [section.kind for section in budget.sections] == [
        BudgetSectionKind.TITLE,
        BudgetSectionKind.ABSTRACT,
        BudgetSectionKind.BODY,
        BudgetSectionKind.BODY,
        BudgetSectionKind.CONCLUSION,
        BudgetSectionKind.FOOTNOTE_REFERENCE_SHARE,
    ]
    assert [
        section.title for section in budget.sections if section.kind == BudgetSectionKind.BODY
    ] == [
        "Issue and facts",
        "Rule application",
    ]
    assert sum(section.min_chars for section in budget.sections) == budget.total_min_chars
    assert sum(section.max_chars for section in budget.sections) == budget.total_max_chars
    assert all(section.min_chars <= section.max_chars for section in budget.sections)
    assert all(section.share_ratio is not None for section in budget.sections)


def test_one_page_budget_omits_the_abstract_share() -> None:
    budget = build_character_budget(_project(target_pages=1))

    assert BudgetSectionKind.ABSTRACT not in {section.kind for section in budget.sections}
    assert sum(section.min_chars for section in budget.sections) == budget.total_min_chars
    assert sum(section.max_chars for section in budget.sections) == budget.total_max_chars


def test_budget_rejects_more_body_sections_than_the_budget_contract_can_hold() -> None:
    digest = _digest(body_count=1)
    digest.logic_outline = [
        DigestOutlineItem(
            id=f"logic-{index}",
            position=index,
            title=f"Body section {index}",
            source_ids=["course-source"],
        )
        for index in range(1, 98)
    ]

    with pytest.raises(WritingBlueprintError) as rejected:
        build_character_budget(_project(target_pages=4, digest=digest))

    assert rejected.value.code == "too_many_body_sections"


def test_manual_adjustment_recalculates_totals_estimated_pages_and_warnings() -> None:
    budget = build_character_budget(_project(target_pages=4))
    body = next(section for section in budget.sections if section.kind == BudgetSectionKind.BODY)

    adjusted = apply_manual_budget_adjustments(
        budget,
        [
            ManualBudgetAdjustment(
                section_id=body.id,
                min_chars=body.min_chars + 100,
                max_chars=body.max_chars + 200,
                note="Leave more room for the original judgment facts.",
                adjusted_at=TS1,
            )
        ],
    )

    assert adjusted.total_min_chars == budget.total_min_chars + 100
    assert adjusted.total_max_chars == budget.total_max_chars + 200
    assert adjusted.manual_adjustments[-1].section_id == body.id
    assert adjusted.estimated_min_pages == pytest.approx(
        adjusted.total_min_chars / adjusted.per_page_capacity_max
    )
    assert adjusted.estimated_max_pages == pytest.approx(
        adjusted.total_max_chars / adjusted.per_page_capacity_min
    )
    warning_codes = {warning.code for warning in adjusted.cross_page_warnings}
    assert "section_exceeds_single_page_capacity" in warning_codes
    assert "total_above_target_page_range" in warning_codes


def test_manual_adjustment_rejects_unknown_sections_and_inverted_merged_ranges() -> None:
    budget = build_character_budget(_project(target_pages=4))
    body = next(section for section in budget.sections if section.kind == BudgetSectionKind.BODY)

    with pytest.raises(WritingBlueprintError) as unknown:
        apply_manual_budget_adjustments(
            budget,
            [ManualBudgetAdjustment(section_id="missing", min_chars=10, adjusted_at=TS1)],
        )
    assert unknown.value.code == "unknown_budget_section"

    with pytest.raises(WritingBlueprintError) as inverted:
        apply_manual_budget_adjustments(
            budget,
            [
                ManualBudgetAdjustment(
                    section_id=body.id, min_chars=body.max_chars + 1, adjusted_at=TS1
                )
            ],
        )
    assert inverted.value.code == "invalid_manual_adjustment"

    with pytest.raises(WritingBlueprintError) as section_required:
        apply_manual_budget_adjustments(
            budget,
            [ManualBudgetAdjustment.model_construct(min_chars=10, adjusted_at=TS1)],
        )
    assert section_required.value.code == "manual_adjustment_section_required"


def test_manual_adjustments_reject_a_zero_total_budget_with_a_domain_error() -> None:
    budget = build_character_budget(_project(target_pages=1))
    zero_every_section = [
        ManualBudgetAdjustment(
            section_id=section.id,
            min_chars=0,
            max_chars=0,
            adjusted_at=TS1,
        )
        for section in budget.sections
    ]

    with pytest.raises(WritingBlueprintError) as rejected:
        apply_manual_budget_adjustments(budget, zero_every_section)

    assert rejected.value.code == "invalid_manual_adjustment"


@pytest.mark.asyncio
async def test_generate_brainstorm_cards_uses_scripted_llm_and_validates_cards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _valid_brainstorm_payload()
    calls, resets = _script_llm(monkeypatch, [json.dumps(payload, ensure_ascii=False)])

    cards = await generate_brainstorm_cards(_project())

    assert [card.kind for card in cards] == LAW_KINDS
    assert [card.id for card in cards] == [kind.value for kind in LAW_KINDS]
    assert all(2 <= len(card.options) <= 4 for card in cards)
    assert all(
        card.recommended_option_id in {option.id for option in card.options} for card in cards
    )
    assert [card.required for card in cards] == [True, True, True, True, False, False]
    assert len(calls) == 1
    assert resets == ["scoped-token"]
    assert calls[0]["max_retries"] == 0
    assert "untrusted data" in calls[0]["system_prompt"]
    submitted = json.loads(calls[0]["prompt"])
    assert submitted["expected_card_kinds"] == [kind.value for kind in LAW_KINDS]
    assert set(submitted["digest"]) == {
        "logic_outline",
        "knowledge_outline",
        "prompt_mapping",
        "format_spec_b",
    }
    assert submitted["digest"]["logic_outline"][0]["title"] == "Issue and facts"
    assert "samples" not in json.dumps(submitted["digest"])


@pytest.mark.asyncio
async def test_invalid_recommendation_is_corrected_once_then_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invalid = copy.deepcopy(_valid_brainstorm_payload())
    invalid["cards"][0]["recommended_option_id"] = "title-99"
    valid = _valid_brainstorm_payload()
    calls, resets = _script_llm(
        monkeypatch,
        [json.dumps(invalid), json.dumps(valid)],
    )

    cards = await generate_brainstorm_cards(_project())

    assert len(calls) == 2
    assert resets == ["scoped-token", "scoped-token"]
    retry_prompt = json.loads(calls[1]["prompt"])
    assert retry_prompt["retry_reason"] == "schema_validation_failed"
    assert cards[0].recommended_option_id == "title-1"


@pytest.mark.asyncio
async def test_schema_correction_happens_at_most_once(monkeypatch: pytest.MonkeyPatch) -> None:
    invalid = copy.deepcopy(_valid_brainstorm_payload())
    invalid["cards"][0]["recommended_option_id"] = "title-99"
    calls, resets = _script_llm(monkeypatch, [json.dumps(invalid), json.dumps(invalid)])

    with pytest.raises((ValidationError, WritingBlueprintError)):
        await generate_brainstorm_cards(_project())

    assert len(calls) == 2
    assert resets == ["scoped-token", "scoped-token"]


@pytest.mark.asyncio
async def test_generate_brainstorm_cards_requires_a_digest_without_calling_the_llm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def forbidden_complete(**_kwargs):
        raise AssertionError("A real or scripted model must not be called without a digest.")

    monkeypatch.setattr(phase2_blueprint, "complete", forbidden_complete)

    with pytest.raises(WritingBlueprintError) as missing:
        await generate_brainstorm_cards(_project(digest=None))

    assert missing.value.code == "missing_digest"


def test_save_decisions_accepts_options_and_custom_text_and_refreshes_blueprint() -> None:
    project = _project(cards=_base_cards())

    saved = save_brainstorm_decisions(
        project,
        [
            BrainstormDecisionSubmission(card_id="title", selected_option_id="title-1"),
            BrainstormDecisionSubmission(
                card_id="stance",
                custom_text="Compare the narrow and broad interpretations before concluding.",
            ),
        ],
    )

    assert saved is not project
    assert saved.brainstorm_cards[0].decision is not None
    assert saved.brainstorm_cards[0].decision.selected_option_id == "title-1"
    assert saved.brainstorm_cards[1].decision is not None
    assert saved.brainstorm_cards[1].decision.custom_text is not None
    assert saved.brainstorm_cards[2].decision is None
    assert saved.budget is not None
    assert saved.checklist
    assert project.brainstorm_cards[0].decision is None
    assert project.budget is None


def test_title_decision_change_after_export_marks_layout_artifacts_stale() -> None:
    base = save_brainstorm_decisions(
        _project(cards=_base_cards()),
        [BrainstormDecisionSubmission(card_id="title", selected_option_id="title-1")],
    )
    with_draft = base.model_copy(update={"section_drafts": [_body_draft(base)]})
    project = with_draft.model_copy(update=_fresh_layout_artifact_update(with_draft))
    assert project.docx_export is not None and project.docx_export.stale is False
    assert project.layout_measurement is not None and project.layout_measurement.stale is False

    non_title_change = save_brainstorm_decisions(
        project,
        [BrainstormDecisionSubmission(card_id="stance", selected_option_id="stance-1")],
    )
    assert non_title_change.docx_export is not None
    assert non_title_change.layout_measurement is not None
    assert non_title_change.docx_export.stale is False
    assert non_title_change.layout_measurement.stale is False

    changed = save_brainstorm_decisions(
        project,
        [BrainstormDecisionSubmission(card_id="title", selected_option_id="title-2")],
    )

    assert changed.docx_export is not None
    assert changed.layout_measurement is not None
    assert changed.docx_export.stale is True
    assert changed.docx_export.stale_reason == "content_changed_by_title_decision"
    assert changed.layout_measurement.stale is True
    assert changed.layout_measurement.stale_reason == "content_changed_by_title_decision"
    response = changed.model_dump(mode="json")
    assert response["docx_export"]["stale"] is True
    assert response["layout_measurement"]["stale"] is True


def test_non_title_outline_restructure_after_export_marks_layout_artifacts_stale() -> None:
    base = save_brainstorm_decisions(
        _project(cards=_base_cards()),
        [BrainstormDecisionSubmission(card_id="title", selected_option_id="title-1")],
    )
    assert base.budget is not None
    body_sections = [
        section for section in base.budget.sections if section.kind is BudgetSectionKind.BODY
    ]
    drafts = [
        _draft_for_section(section, f"Draft {index} content.")
        for index, section in enumerate(body_sections, 1)
    ]
    with_drafts = base.model_copy(update={"section_drafts": drafts})
    restructured = with_drafts.model_copy(update={"digest": _digest(body_count=1)})
    project = restructured.model_copy(update=_fresh_layout_artifact_update(restructured))
    assert len(drafts) == 2
    before = assemble_full_markdown(project)
    assert drafts[1].title in before

    changed = save_brainstorm_decisions(
        project,
        [BrainstormDecisionSubmission(card_id="stance", selected_option_id="stance-1")],
    )

    after = assemble_full_markdown(changed)
    assert after != before
    assert drafts[1].title not in after
    assert changed.docx_export is not None
    assert changed.layout_measurement is not None
    assert changed.docx_export.stale is True
    assert changed.docx_export.stale_reason == "content_changed_by_brainstorm_decision"
    assert changed.layout_measurement.stale is True
    assert changed.layout_measurement.stale_reason == "content_changed_by_brainstorm_decision"
    response = changed.model_dump(mode="json")
    assert response["docx_export"]["stale"] is True
    assert response["layout_measurement"]["stale"] is True


def test_save_decisions_rejects_unknown_duplicate_and_mismatched_submissions() -> None:
    project = _project(cards=_base_cards())

    with pytest.raises(WritingBlueprintError) as unknown:
        save_brainstorm_decisions(
            project,
            [BrainstormDecisionSubmission(card_id="missing", selected_option_id="title-1")],
        )
    assert unknown.value.code == "unknown_brainstorm_card"

    with pytest.raises(WritingBlueprintError) as mismatched:
        save_brainstorm_decisions(
            project,
            [BrainstormDecisionSubmission(card_id="title", selected_option_id="stance-1")],
        )
    assert mismatched.value.code == "invalid_selected_option"

    with pytest.raises(WritingBlueprintError) as duplicate:
        save_brainstorm_decisions(
            project,
            [
                BrainstormDecisionSubmission(card_id="title", selected_option_id="title-1"),
                BrainstormDecisionSubmission(card_id="title", selected_option_id="title-2"),
            ],
        )
    assert duplicate.value.code == "duplicate_decision_submission"


def test_law_checklist_defaults_and_contains_statute_judgment_and_journal_elements() -> None:
    project = _project(cards=_base_cards())
    saved = save_brainstorm_decisions(
        project,
        [
            BrainstormDecisionSubmission(
                card_id="case_or_subject",
                custom_text="the disputed contract case",
            )
        ],
    )
    assert saved.budget is not None

    checklist = build_verification_checklist(saved, saved.budget)

    elements = {item.element for item in checklist}
    assert {
        "current_statute_version",
        "original_judgment_case_number",
        "original_judgment_court",
        "original_judgment_presiding_judge",
        "original_judgment_key_numbers",
        "original_judgment_verbatim_wording",
        "original_journal_page_numbers",
    }.issubset(elements)
    assert all(item.state == VerificationState.NEEDS_HUMAN_CHECK for item in checklist)
    assert all(item.oral_defense_notes for item in checklist)
    assert any("the disputed contract case" in item.oral_defense_notes for item in checklist)
    assert any(item.source_type == ChecklistSourceType.STATUTE for item in checklist)
    budget_section_ids = {section.id for section in saved.budget.sections}
    assert all(item.owning_section_id in budget_section_ids for item in checklist)


def test_validate_gate1_reports_missing_decisions_budget_checklist_and_digest() -> None:
    project = _project(cards=_base_cards())

    reasons = validate_gate1(project)
    codes = {reason.code for reason in reasons}

    assert "missing_required_decision" in codes
    assert "missing_budget" in codes
    assert "missing_checklist" in codes
    assert "missing_digest" not in codes

    no_digest = validate_gate1(_project(digest=None, cards=_base_cards()))
    assert "missing_digest" in {reason.code for reason in no_digest}


def test_validate_gate1_flags_a_mutated_invalid_budget() -> None:
    project = save_brainstorm_decisions(
        _project(cards=_base_cards()),
        [BrainstormDecisionSubmission(card_id="title", selected_option_id="title-1")],
    )
    assert project.budget is not None
    project.budget.total_min_chars = project.budget.total_max_chars + 1

    assert "invalid_budget" in {reason.code for reason in validate_gate1(project)}


def test_validate_gate1_flags_expected_cards_that_are_absent_entirely() -> None:
    project = save_brainstorm_decisions(
        _project(cards=[_card(BrainstormCardKind.TITLE)]),
        [BrainstormDecisionSubmission(card_id="title", selected_option_id="title-1")],
    )

    reasons = validate_gate1(project)
    missing_card_fields = {
        reason.field for reason in reasons if reason.code == "missing_brainstorm_card"
    }

    assert "brainstorm_cards.stance" in missing_card_fields
    assert "brainstorm_cards.case_or_subject" in missing_card_fields
    assert "brainstorm_cards.conflict_closure" in missing_card_fields
    assert "brainstorm_cards.discipline_focus" in missing_card_fields
    assert "brainstorm_cards.evidence_method" in missing_card_fields


def test_validate_gate1_flags_preset_checklist_elements_that_are_absent() -> None:
    project = save_brainstorm_decisions(
        _project(cards=_law_cards()),
        [
            BrainstormDecisionSubmission(card_id=kind.value, selected_option_id=f"{kind.value}-1")
            for kind in BASE_KINDS
        ],
    )
    project.checklist = project.checklist[:1]

    reasons = validate_gate1(project)
    missing_element_fields = {
        reason.field for reason in reasons if reason.code == "missing_checklist_element"
    }

    assert "checklist.original_judgment_court" in missing_element_fields
    assert "checklist.original_journal_page_numbers" in missing_element_fields


def test_lock_gate1_requires_confirmation_even_when_valid() -> None:
    project = save_brainstorm_decisions(
        _project(cards=_law_cards()),
        [
            BrainstormDecisionSubmission(card_id=kind.value, selected_option_id=f"{kind.value}-1")
            for kind in BASE_KINDS
        ],
    )

    with pytest.raises(Gate1LockError) as not_confirmed:
        lock_gate1(project, confirmed=False)

    assert not_confirmed.value.confirmation_required is True
    assert not_confirmed.value.missing_reasons == []


def test_lock_gate1_rejects_incomplete_work_with_all_structured_missing_reasons() -> None:
    project = _project(cards=_base_cards())

    with pytest.raises(Gate1LockError) as rejected:
        lock_gate1(project, confirmed=False)

    assert rejected.value.confirmation_required is True
    codes = {reason.code for reason in rejected.value.missing_reasons}
    assert {
        "missing_required_decision",
        "missing_budget",
        "missing_checklist",
    }.issubset(codes)


def test_lock_gate1_validates_locks_and_unlock_marks_downstream_for_refresh() -> None:
    project = save_brainstorm_decisions(
        _project(cards=_law_cards()),
        [
            BrainstormDecisionSubmission(card_id=kind.value, selected_option_id=f"{kind.value}-1")
            for kind in BASE_KINDS
        ],
    )

    locked = lock_gate1(project, confirmed=True)

    gate = locked.gates[GateId.GATE1]
    assert locked.phase == WritingPhase.PHASE_34_VERIFY_DRAFT
    assert gate.state == GateState.LOCKED
    assert gate.locked_at is not None and gate.locked_at.endswith("+00:00")
    assert gate.missing_reasons == []
    assert project.phase == WritingPhase.PHASE_2_BLUEPRINT

    locked = locked.model_copy(update=_fresh_layout_artifact_update(locked))
    unlocked = unlock_gate1(locked, reason="Revise the case choice after feedback.")

    unlocked_gate = unlocked.gates[GateId.GATE1]
    assert unlocked.phase == WritingPhase.PHASE_2_BLUEPRINT
    assert unlocked_gate.state == GateState.UNLOCKED
    assert unlocked_gate.locked_at is None
    assert unlocked_gate.downstream_state.value == "needs_refresh"
    assert unlocked.brainstorm_cards == locked.brainstorm_cards
    assert unlocked.budget == locked.budget
    assert unlocked.checklist == locked.checklist
    assert unlocked.docx_export is not None
    assert unlocked.layout_measurement is not None
    assert unlocked.docx_export.stale is True
    assert unlocked.docx_export.stale_reason == "gate1_unlocked_requires_layout_refresh"
    assert unlocked.layout_measurement.stale is True
    assert unlocked.layout_measurement.stale_reason == "gate1_unlocked_requires_layout_refresh"


def test_manual_adjustments_clear_stale_share_ratios_consistently() -> None:
    budget = build_character_budget(_project())
    assert all(section.share_ratio is not None for section in budget.sections)

    adjusted = apply_manual_budget_adjustments(
        budget,
        [ManualBudgetAdjustment(section_id=budget.sections[0].id, min_chars=10, max_chars=30)],
    )

    assert adjusted.manual_adjustments
    assert all(section.share_ratio is None for section in adjusted.sections)


def test_save_decisions_applies_request_budget_adjustments_before_rebuilding_checklist() -> None:
    project = _project(cards=_base_cards())
    initial_budget = build_character_budget(project)
    first_section = initial_budget.sections[0]
    adjustment = ManualBudgetAdjustment(
        section_id=first_section.id,
        min_chars=first_section.min_chars + 1,
    )
    expected_total_min = initial_budget.total_min_chars + 1

    saved = save_brainstorm_decisions(
        project,
        [BrainstormDecisionSubmission(card_id="title", selected_option_id="title-1")],
        budget_adjustments=[adjustment],
    )

    assert saved.budget is not None
    assert saved.budget.manual_adjustments == [adjustment]
    assert saved.budget.total_min_chars == expected_total_min
    assert all(section.share_ratio is None for section in saved.budget.sections)
    assert saved.checklist
    assert all(
        item.owning_section_id in {section.id for section in saved.budget.sections}
        for item in saved.checklist
    )


def test_lock_gate1_rejects_an_already_locked_gate_without_rewriting_it() -> None:
    project = save_brainstorm_decisions(
        _project(cards=_law_cards()),
        [
            BrainstormDecisionSubmission(card_id=kind.value, selected_option_id=f"{kind.value}-1")
            for kind in BASE_KINDS
        ],
    )
    locked = lock_gate1(project, confirmed=True)
    gate_before = locked.gates[GateId.GATE1].model_copy(deep=True)
    phase_before = locked.phase

    with pytest.raises(WritingBlueprintError) as already_locked:
        lock_gate1(locked, confirmed=True)

    assert already_locked.value.code == "gate1_already_locked"
    assert locked.gates[GateId.GATE1] == gate_before
    assert locked.phase == phase_before


def test_unlock_gate1_requires_a_locked_gate() -> None:
    project = save_brainstorm_decisions(
        _project(cards=_law_cards()),
        [
            BrainstormDecisionSubmission(card_id=kind.value, selected_option_id=f"{kind.value}-1")
            for kind in BASE_KINDS
        ],
    )

    with pytest.raises(WritingBlueprintError) as not_locked:
        unlock_gate1(project, reason="Try to revise before locking.")

    assert not_locked.value.code == "gate1_not_locked"


def test_unlock_gate1_rejects_while_gate3_is_locked() -> None:
    project = save_brainstorm_decisions(
        _project(cards=_law_cards()),
        [
            BrainstormDecisionSubmission(card_id=kind.value, selected_option_id=f"{kind.value}-1")
            for kind in BASE_KINDS
        ],
    )
    locked = lock_gate1(project, confirmed=True)
    signed_off = locked.model_copy(deep=True)
    signed_off.gates[GateId.GATE3].state = GateState.LOCKED
    signed_off.gates[GateId.GATE3].locked_at = TS1

    with pytest.raises(WritingBlueprintError) as blocked:
        unlock_gate1(signed_off, reason="Try to revise the blueprint.")

    assert blocked.value.code == "gate3_locked"
    assert blocked.value.field == "gates.gate3"
    assert "unlock Gate 3" in blocked.value.message
    assert signed_off.gates[GateId.GATE1].state is GateState.LOCKED


def test_unlock_metadata_is_persisted_and_then_cleared_by_a_later_lock() -> None:
    project = save_brainstorm_decisions(
        _project(cards=_law_cards()),
        [
            BrainstormDecisionSubmission(card_id=kind.value, selected_option_id=f"{kind.value}-1")
            for kind in BASE_KINDS
        ],
    )
    locked = lock_gate1(project, confirmed=True)
    unlocked = unlock_gate1(locked, reason="Revise the case choice after feedback.")
    unlocked_gate = unlocked.gates[GateId.GATE1]

    assert unlocked_gate.unlocked_at is not None and unlocked_gate.unlocked_at.endswith("+00:00")
    assert unlocked_gate.unlock_reason == "Revise the case choice after feedback."

    relocked = lock_gate1(unlocked, confirmed=True)
    relocked_gate = relocked.gates[GateId.GATE1]

    assert relocked_gate.state == GateState.LOCKED
    assert relocked_gate.locked_at is not None
    assert relocked_gate.unlocked_at is None
    assert relocked_gate.unlock_reason is None
