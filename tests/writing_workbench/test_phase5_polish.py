"""Deterministic tests for the Phase 5 voice-clarity polish service."""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import pytest

from deeptutor.services.task_board import CreateCard, TaskBoardStore
from deeptutor.services.writing_workbench import phase5_polish, phase34_verify_draft
from deeptutor.services.writing_workbench.models import (
    ApplyPolishDecisionsRequest,
    BrainstormCard,
    BrainstormCardKind,
    BrainstormOption,
    BudgetSectionKind,
    BudgetStatus,
    CharacterBudget,
    ChecklistSourceType,
    CitationKind,
    DigestOutlineItem,
    DigestSourceManifestEntry,
    DigestSourceType,
    DisciplinePresetId,
    DocxExportRecord,
    DriftWarning,
    DriftWarningCategory,
    FootnoteEntry,
    FormatSpecB,
    GateId,
    GateRecord,
    GateState,
    LayoutMeasurementMode,
    LayoutMeasurementRecord,
    PolishDecisionState,
    PolishDecisionSubmission,
    PolishedParagraph,
    PromptMappingEntry,
    SectionCharacterBudget,
    SectionDraft,
    SentenceLengthStatistics,
    StyleProfileA,
    StyleScanCategory,
    TailPageMarginStatus,
    VerificationChecklistItem,
    VoiceClarityPolishRun,
    WritingDigest,
    WritingPhase,
    WritingProject,
    default_gates,
)
from deeptutor.services.writing_workbench.phase5_polish import (
    WritingPolishError,
    apply_polish_decisions,
    assemble_full_markdown,
    colloquial_introduced_warnings,
    fact_drift_warnings,
    footnote_drift_warnings,
    run_voice_clarity_polish,
    scan_draft_style,
    split_draft_paragraphs,
)

TS1 = "2026-01-01T00:00:00+00:00"
TS2 = "2026-01-01T00:01:00+00:00"
SHA_A = "a" * 64
CANARIES = [
    "CANARY_ASSIGNMENT_PROMPT",
    "CANARY_DIGEST_OUTLINE",
    "CANARY_CLASS_B_FORMAT_BODY",
    "CANARY_BRAINSTORM_HISTORY",
    "CANARY_CHECKLIST_EVIDENCE",
    "CANARY_CHECKLIST_CANDIDATE_EXCERPT",
]


def _digest(*, with_style: bool = True) -> WritingDigest:
    style = None
    if with_style:
        style = StyleProfileA(
            sentence_length=SentenceLengthStatistics(
                sample_count=4,
                minimum=8,
                maximum=30,
                mean=18,
                median=17,
            ),
            paragraph_opening_traits=["直接提出问题"],
            connective_habits=["因此", "但是"],
        )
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
                label="Course source",
                sha256=SHA_A,
            ),
        ],
        logic_outline=[
            DigestOutlineItem(
                id="logic-1",
                position=0,
                title="Issue",
                summary="CANARY_DIGEST_OUTLINE",
                source_ids=["course-source"],
            )
        ],
        prompt_mapping=[
            PromptMappingEntry(
                prompt_excerpt="CANARY_DIGEST_OUTLINE excerpt",
                requirement="Analyze the verified facts.",
                source_ids=["assignment"],
                outline_item_ids=["logic-1"],
            )
        ],
        style_profile_a=style,
        format_spec_b=FormatSpecB(
            body_chinese_font_family="宋体",
            footnote_convention="CANARY_CLASS_B_FORMAT_BODY",
        ),
    )


def _brainstorm_card() -> BrainstormCard:
    return BrainstormCard(
        id="title",
        kind=BrainstormCardKind.TITLE,
        prompt="CANARY_BRAINSTORM_HISTORY",
        options=[
            BrainstormOption(id="title-1", text="First title"),
            BrainstormOption(id="title-2", text="Second title"),
        ],
        recommended_option_id="title-1",
        recommendation_reason="The first option is narrower.",
    )


def _checklist_item() -> VerificationChecklistItem:
    return VerificationChecklistItem(
        id="check-1",
        owning_section_id="body-1",
        source_type=ChecklistSourceType.JUDGMENT_OR_CASE,
        element="original_judgment_case_number",
        oral_defense_notes="CANARY_CHECKLIST_EVIDENCE",
        candidate_excerpt="CANARY_CHECKLIST_CANDIDATE_EXCERPT",
    )


def _budget() -> CharacterBudget:
    return CharacterBudget(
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
    )


def _section_draft(
    section_id: str,
    markdown: str,
    *,
    title: str = "Body",
    min_chars: int = 0,
    max_chars: int = 100000,
    footnote_ids: list[str] | None = None,
) -> SectionDraft:
    char_count = len(markdown)
    status = BudgetStatus.WITHIN
    if char_count < min_chars:
        status = BudgetStatus.UNDER
    elif char_count > max_chars:
        status = BudgetStatus.OVER
    return SectionDraft(
        section_id=section_id,
        title=title,
        markdown=markdown,
        char_count=char_count,
        budget_min_chars=min_chars,
        budget_max_chars=max_chars,
        budget_status=status,
        footnote_ids=list(footnote_ids or []),
        updated_at=TS1,
    )


def _footnote(footnote_id: str = "note-1", number: int = 1) -> FootnoteEntry:
    return FootnoteEntry(
        id=footnote_id,
        number=number,
        text="最高人民法院（2021）最高法民终123号民事判决书。",
        checklist_item_id="check-1",
        citation_kind=CitationKind.PRIMARY,
    )


def _project(
    *,
    task_id: str = "writing-task",
    workspace_id: str = "study-workspace",
    markdown: str = "第一段。",
    phase: WritingPhase = WritingPhase.PHASE_5_POLISH,
    gate2_state: GateState = GateState.LOCKED,
    digest: WritingDigest | None = None,
    footnotes: list[FootnoteEntry] | None = None,
    footnote_ids: list[str] | None = None,
    polish_run: VoiceClarityPolishRun | None = None,
) -> WritingProject:
    gates = default_gates()
    if gate2_state is GateState.LOCKED:
        gates[GateId.GATE2] = GateRecord(id=GateId.GATE2, state=GateState.LOCKED, locked_at=TS1)
    return WritingProject(
        task_id=task_id,
        workspace_id=workspace_id,
        library_id="course:law",
        phase=phase,
        gates=gates,
        discipline_preset=DisciplinePresetId.LAW_CASE_ANALYSIS,
        assignment_prompt="CANARY_ASSIGNMENT_PROMPT",
        digest=_digest() if digest is None else digest,
        brainstorm_cards=[_brainstorm_card()],
        budget=_budget(),
        checklist=[_checklist_item()],
        section_drafts=[_section_draft("body-1", markdown, footnote_ids=footnote_ids)],
        footnotes=list(footnotes or []),
        polish_run=polish_run,
        created_at=TS1,
        updated_at=TS1,
    )


def _polish_paragraph(
    section_id: str,
    paragraph_index: int,
    original_text: str,
    polished_text: str,
    *,
    drift_warnings: list[DriftWarning] | None = None,
    decision: PolishDecisionState = PolishDecisionState.PENDING,
) -> PolishedParagraph:
    return PolishedParagraph(
        section_id=section_id,
        paragraph_index=paragraph_index,
        original_text=original_text,
        polished_text=polished_text,
        diff_text="",
        drift_warnings=list(drift_warnings or []),
        decision=decision,
    )


def _run(paragraphs: list[PolishedParagraph], *, anchored: bool = True) -> VoiceClarityPolishRun:
    return VoiceClarityPolishRun(
        created_at=TS1,
        anchored_to_class_a=anchored,
        findings=[],
        paragraphs=paragraphs,
        stale=False,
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


def _bound_task(store: TaskBoardStore, workspace_id: str = "study-workspace") -> str:
    created = store.create(
        CreateCard(title="写作任务", kind="coursework", workspace_id=workspace_id)
    )
    return created.created_card_id


META_CASES = [
    ("本文将在下节探讨证据规则。", "本文将在下节探讨", "本文将在下节探讨"),
    ("本文将分析合同效力。", "本文将", "本文将"),
    ("如前所述，合同已经成立。", "如前所述", "如前所述"),
    ("综上所述，请求应予支持。", "综上所述", "综上所述"),
    ("值得注意的是，证据未经质证。", "值得注意的是", "值得注意的是"),
    ("可以看出，违约事实清楚。", "可以看出", "可以看出"),
    ("作为AI，我无法替代作者判断。", "作为AI", "作为AI"),
    ("综上所述可见，抗辩不能成立。", "综上所述可见", "综上所述可见"),
    ("As noted above, the contract was formed.", "as noted above", "As noted above"),
    ("In conclusion, the claim fails.", "in conclusion", "In conclusion"),
    ("It is worth noting that the fact is disputed.", "it is worth noting", "It is worth noting"),
    ("As an AI, I cannot own the analysis.", "as an ai", "As an AI"),
]

SYMMETRIC_CASES = [
    ("这并非事实问题，而是法律问题。", "并非……而是……"),
    ("一方面要考虑合同，另一方面要考虑侵权。", "一方面……另一方面……"),
    ("首先确认事实，其次适用法律，最后得出结论。", "首先……其次……最后……"),
    ("这不仅违约，而且侵权。", "不仅……而且……"),
    ("虽然事实复杂，但是证据充分，总而言之应支持。", "虽然……但是……总而言之"),
    ("Not only did he breach the contract, but also he hid the loss.", "not only...but also"),
    (
        "On the one hand the text is clear, on the other hand the facts are contested.",
        "on the one hand...on the other hand",
    ),
    (
        "Firstly gather facts, secondly apply rules, finally conclude.",
        "firstly...secondly...finally",
    ),
]

COLLOQUIAL_CASES = [
    ("说白了，就是违约。", "说白了", "说白了"),
    ("其实吧，这个结论很简单。", "其实吧", "其实吧"),
    ("这个案例超级复杂。", "超级", "超级"),
    ("很明显嘛，被告有过错。", "很明显嘛", "很明显嘛"),
    ("咱们先看合同条文。", "咱们", "咱们"),
    ("这个方案挺不错。", "挺不错", "挺不错"),
]


@pytest.mark.parametrize(("text", "pattern", "matched"), META_CASES)
def test_scanner_exact_meta_narration_hits(text: str, pattern: str, matched: str) -> None:
    findings = scan_draft_style(_project(markdown=text))

    hits = [
        finding
        for finding in findings
        if finding.category is StyleScanCategory.META_NARRATION and finding.pattern == pattern
    ]
    assert len(hits) == 1
    assert hits[0].matched_text == matched
    assert hits[0].section_id == "body-1"
    assert hits[0].paragraph_index == 0
    assert hits[0].suggestion.strip()


@pytest.mark.parametrize(("text", "pattern"), SYMMETRIC_CASES)
def test_scanner_exact_symmetric_cliche_hits(text: str, pattern: str) -> None:
    findings = scan_draft_style(_project(markdown=text))

    hits = [
        finding
        for finding in findings
        if finding.category is StyleScanCategory.SYMMETRIC_CLICHE and finding.pattern == pattern
    ]
    assert len(hits) == 1
    assert hits[0].matched_text in text
    assert len(hits[0].matched_text) < len(text) or hits[0].matched_text == text
    assert hits[0].suggestion.strip()


@pytest.mark.parametrize(("text", "pattern", "matched"), COLLOQUIAL_CASES)
def test_scanner_exact_colloquial_redline_hits(text: str, pattern: str, matched: str) -> None:
    findings = scan_draft_style(_project(markdown=text))

    hits = [
        finding
        for finding in findings
        if finding.category is StyleScanCategory.COLLOQUIAL_REDLINE and finding.pattern == pattern
    ]
    assert len(hits) == 1
    assert hits[0].matched_text == matched
    assert hits[0].suggestion.strip()


def test_scanner_splits_blank_line_paragraphs_and_deduplicates_overlap() -> None:
    markdown = "综上所述可见，第一段。\n\n说白了，说白了，第二段。\n   \nAs noted above, third."

    findings = scan_draft_style(_project(markdown=markdown))

    assert split_draft_paragraphs(markdown) == [
        "综上所述可见，第一段。",
        "说白了，说白了，第二段。",
        "As noted above, third.",
    ]
    keys = {(finding.paragraph_index, finding.category, finding.pattern) for finding in findings}
    assert (0, StyleScanCategory.META_NARRATION, "综上所述可见") in keys
    assert (0, StyleScanCategory.META_NARRATION, "综上所述") not in keys
    assert (1, StyleScanCategory.COLLOQUIAL_REDLINE, "说白了") in keys
    assert (2, StyleScanCategory.META_NARRATION, "as noted above") in keys
    assert len(keys) == len(
        [(finding.paragraph_index, finding.category, finding.pattern) for finding in findings]
    )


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

    monkeypatch.setattr(phase5_polish, "_selection_for_request", lambda: None)
    monkeypatch.setattr(phase5_polish, "activate_llm_selection", fake_activate)
    monkeypatch.setattr(phase5_polish, "reset_llm_selection", resets.append)
    monkeypatch.setattr(phase5_polish, "complete", fake_complete)
    return calls, resets


def _polish_model_payload(project: WritingProject, polished_texts: list[str]) -> dict:
    rows = []
    index = 0
    for draft in project.section_drafts:
        for paragraph_index, _text in enumerate(split_draft_paragraphs(draft.markdown)):
            rows.append(
                {
                    "section_id": draft.section_id,
                    "paragraph_index": paragraph_index,
                    "polished_text": polished_texts[index],
                }
            )
            index += 1
    return {"paragraphs": rows}


@pytest.mark.asyncio()
async def test_run_voice_clarity_polish_makes_one_isolated_call_and_preserves_drafts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    markdown = (
        "本文认为，这个案子首先要看法律怎么规定。[^note-1]\n\n"
        "综上所述，2021年最高人民法院在（2021）最高法民终123号中适用第十条。"
    )
    project = _project(markdown=markdown, footnotes=[_footnote()], footnote_ids=["note-1"])
    payload = _polish_model_payload(
        project,
        [
            "本案首先应确认现行法的适用范围。[^note-1]",
            "2021年最高人民法院在（2021）最高法民终123号中适用第十条。",
        ],
    )
    calls, resets = _script_llm(monkeypatch, [json.dumps(payload, ensure_ascii=False)])

    updated = await run_voice_clarity_polish(project)

    assert len(calls) == 1
    assert resets == ["scoped-token"]
    assert calls[0]["max_retries"] == 0
    raw_prompt = calls[0]["prompt"]
    submitted = json.loads(raw_prompt)
    assert set(submitted) == {
        "task",
        "anchored_to_class_a",
        "style_profile_a",
        "style_scan_findings",
        "paragraphs",
    }
    assert submitted["anchored_to_class_a"] is True
    assert len(submitted["paragraphs"]) == 2
    assert [row["paragraph_index"] for row in submitted["paragraphs"]] == [0, 1]
    for canary in CANARIES:
        assert canary not in raw_prompt
    assert "CANARY" not in raw_prompt
    assert "untrusted data" in calls[0]["system_prompt"]

    assert updated is not project
    assert updated.section_drafts == project.section_drafts
    assert updated.polish_run is not None
    assert updated.polish_run.anchored_to_class_a is True
    assert len(updated.polish_run.paragraphs) == 2
    assert updated.polish_run.paragraphs[0].original_text.startswith("本文认为")
    assert updated.polish_run.paragraphs[0].polished_text.endswith("[^note-1]")
    assert "-本文认为" in updated.polish_run.paragraphs[0].diff_text
    assert "+本案首先" in updated.polish_run.paragraphs[0].diff_text
    assert updated.polish_run.paragraphs[0].drift_warnings == []
    assert any(
        finding.category is StyleScanCategory.META_NARRATION
        for finding in updated.polish_run.findings
    )


@pytest.mark.asyncio()
async def test_run_voice_clarity_polish_is_unanchored_but_successful_without_class_a(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = _project(markdown="本文将分析合同效力。", digest=_digest(with_style=False))
    payload = _polish_model_payload(project, ["合同效力应直接分析。"])
    calls, _resets = _script_llm(monkeypatch, [json.dumps(payload, ensure_ascii=False)])

    updated = await run_voice_clarity_polish(project)

    assert len(calls) == 1
    submitted = json.loads(calls[0]["prompt"])
    assert submitted["anchored_to_class_a"] is False
    assert "style_profile_a" not in submitted
    assert submitted["missing_class_a_advice"]
    assert updated.polish_run is not None
    assert updated.polish_run.anchored_to_class_a is False
    assert updated.polish_run.paragraphs[0].polished_text == "合同效力应直接分析。"


@pytest.mark.asyncio()
async def test_polish_identity_mismatch_gets_one_bounded_correction_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = _project(markdown="第一段。\n\n第二段。")
    invalid = {
        "paragraphs": [{"section_id": "body-1", "paragraph_index": 0, "polished_text": "改一。"}]
    }
    valid = _polish_model_payload(project, ["改一。", "改二。"])
    calls, _resets = _script_llm(
        monkeypatch,
        [json.dumps(invalid, ensure_ascii=False), json.dumps(valid, ensure_ascii=False)],
    )

    updated = await run_voice_clarity_polish(project)

    assert len(calls) == 2
    retry_prompt = json.loads(calls[1]["prompt"])
    assert retry_prompt["retry_reason"] == "schema_validation_failed"
    assert updated.polish_run is not None
    assert len(updated.polish_run.paragraphs) == 2


@pytest.mark.asyncio()
async def test_polish_raw_schema_failure_is_structured_after_bounded_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = _project(markdown="第一段。")
    invalid = json.dumps({"unexpected": []}, ensure_ascii=False)
    calls, _resets = _script_llm(monkeypatch, [invalid, invalid])

    with pytest.raises(WritingPolishError) as rejected:
        await run_voice_clarity_polish(project)

    assert rejected.value.code == "invalid_polish_payload"
    assert rejected.value.field == "paragraphs"
    assert len(calls) == 2


@pytest.mark.asyncio()
async def test_run_voice_clarity_polish_requires_drafts_without_calling_the_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def forbidden_complete(**_kwargs):
        raise AssertionError("A real or scripted model must not be called without drafts.")

    monkeypatch.setattr(phase5_polish, "complete", forbidden_complete)
    project = _project()
    project.section_drafts = []

    with pytest.raises(WritingPolishError) as missing:
        await run_voice_clarity_polish(project)

    assert missing.value.code == "missing_section_drafts"


def test_drift_helpers_detect_footnote_fact_and_new_colloquial_changes() -> None:
    footnote_warnings = footnote_drift_warnings("原文。[^note-1]", "原文。[^note-2]")
    assert [warning.category for warning in footnote_warnings] == [
        DriftWarningCategory.FOOTNOTE_DRIFT
    ]
    assert footnote_drift_warnings("原文。[^note-1]", "原文。")
    assert footnote_drift_warnings("原文。", "原文。[^note-1]")

    original = "2021年适用第十条，赔偿3.5万元，案号（2021）最高法民终123号。"
    punctuation_only = "2021 年适用第十条，赔偿3.5万元，案号 (2021)最高法民终123号。"
    assert fact_drift_warnings(original, punctuation_only) == []
    altered = "2022年适用第十一条，赔偿3.5万元，案号（2021）最高法民终123号。"
    fact_warnings = fact_drift_warnings(original, altered)
    assert [warning.category for warning in fact_warnings] == [DriftWarningCategory.FACT_DRIFT]

    introduced = colloquial_introduced_warnings("本案应依法分析。", "说白了，本案应依法分析。")
    assert [warning.category for warning in introduced] == [
        DriftWarningCategory.COLLOQUIAL_INTRODUCED
    ]
    assert (
        colloquial_introduced_warnings("说白了，本案应依法分析。", "说白了，本案应依法分析。") == []
    )


@pytest.mark.asyncio()
async def test_run_computes_per_paragraph_drift_warnings(monkeypatch: pytest.MonkeyPatch) -> None:
    markdown = "原文引用。[^note-1]\n\n2021年适用第十条。\n\n本案应依法分析。"
    project = _project(markdown=markdown, footnotes=[_footnote()], footnote_ids=["note-1"])
    payload = _polish_model_payload(
        project,
        ["改写后没有脚注。", "2022年适用第十条。", "说白了，本案应依法分析。"],
    )
    _calls, _resets = _script_llm(monkeypatch, [json.dumps(payload, ensure_ascii=False)])

    updated = await run_voice_clarity_polish(project)

    assert updated.polish_run is not None
    categories = [
        {warning.category for warning in paragraph.drift_warnings}
        for paragraph in updated.polish_run.paragraphs
    ]
    assert categories[0] == {DriftWarningCategory.FOOTNOTE_DRIFT}
    assert categories[1] == {DriftWarningCategory.FACT_DRIFT}
    assert categories[2] == {DriftWarningCategory.COLLOQUIAL_INTRODUCED}


def _decision(
    paragraph: PolishedParagraph,
    decision: PolishDecisionState,
    *,
    edited_text: str | None = None,
) -> PolishDecisionSubmission:
    return PolishDecisionSubmission(
        section_id=paragraph.section_id,
        paragraph_index=paragraph.paragraph_index,
        decision=decision,
        edited_text=edited_text,
    )


def _apply_project_with_run(
    store: TaskBoardStore,
) -> tuple[WritingProject, list[PolishedParagraph]]:
    task_id = _bound_task(store)
    original0 = "原始第一段。[^note-1]"
    original1 = "原始第二段。"
    original2 = "原始第三段。"
    markdown = f"{original0}\n\n{original1}\n\n{original2}"
    paragraphs = [
        _polish_paragraph("body-1", 0, original0, "润色第一段。[^note-1]"),
        _polish_paragraph("body-1", 1, original1, "润色第二段。"),
        _polish_paragraph("body-1", 2, original2, "润色第三段。"),
    ]
    project = _project(
        task_id=task_id,
        markdown=markdown,
        footnotes=[_footnote()],
        footnote_ids=["note-1"],
        polish_run=_run(paragraphs),
    )
    return project, paragraphs


def test_apply_decisions_merges_paragraphs_updates_audit_phase_and_snapshot(
    board_store: TaskBoardStore,
) -> None:
    project, paragraphs = _apply_project_with_run(board_store)

    updated = apply_polish_decisions(
        project,
        [
            _decision(paragraphs[0], PolishDecisionState.ACCEPT),
            _decision(paragraphs[1], PolishDecisionState.REJECT),
            _decision(paragraphs[2], PolishDecisionState.EDIT, edited_text="学习者改写的第三段。"),
        ],
        advance_to_layout=True,
    )

    expected_markdown = "润色第一段。[^note-1]\n\n原始第二段。\n\n学习者改写的第三段。"
    assert updated.section_drafts[0].markdown == expected_markdown
    assert updated.section_drafts[0].char_count == len(expected_markdown)
    assert updated.section_drafts[0].budget_status is BudgetStatus.WITHIN
    assert updated.phase is WritingPhase.PHASE_6_LAYOUT
    assert updated.polish_run is not None
    assert [paragraph.decision for paragraph in updated.polish_run.paragraphs] == [
        PolishDecisionState.ACCEPT,
        PolishDecisionState.REJECT,
        PolishDecisionState.EDIT,
    ]
    assert updated.polish_run.paragraphs[2].edited_text == "学习者改写的第三段。"
    assert updated.polish_run.paragraphs[0].original_text == "原始第一段。[^note-1]"
    assert updated.polish_run.stale is False

    expected_snapshot = (
        "# Untitled academic draft\n\n## Body\n\n"
        "润色第一段。[^note-1]\n\n原始第二段。\n\n学习者改写的第三段。\n\n"
        "[^note-1]: 最高人民法院（2021）最高法民终123号民事判决书。\n"
    )
    card = board_store.card(project.task_id)
    assert card.artifact == expected_snapshot
    versions = board_store.artifact_versions(project.task_id).items
    assert len(versions) == 1
    assert versions[0].artifact == expected_snapshot
    assert versions[0].origin == "agent_confirmed"


def test_apply_polish_after_export_marks_docx_and_measurement_stale_in_project_response(
    board_store: TaskBoardStore,
) -> None:
    project, paragraphs = _apply_project_with_run(board_store)
    project = project.model_copy(update=_fresh_layout_artifact_update(project))
    assert project.docx_export is not None and project.docx_export.stale is False
    assert project.layout_measurement is not None and project.layout_measurement.stale is False

    updated = apply_polish_decisions(
        project,
        [_decision(paragraphs[0], PolishDecisionState.ACCEPT)],
    )

    assert updated.docx_export is not None
    assert updated.layout_measurement is not None
    assert updated.docx_export.stale is True
    assert updated.docx_export.stale_reason == "content_changed_by_polish_decisions"
    assert updated.layout_measurement.stale is True
    assert updated.layout_measurement.stale_reason == "content_changed_by_polish_decisions"
    response = updated.model_dump(mode="json")
    assert response["docx_export"]["stale"] is True
    assert response["layout_measurement"]["stale"] is True


def test_apply_retry_after_post_sync_failure_does_not_duplicate_snapshot(
    board_store: TaskBoardStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project, paragraphs = _apply_project_with_run(board_store)
    real_sync = phase5_polish.sync_coursework_snapshot

    def write_then_fail(candidate: WritingProject) -> None:
        real_sync(candidate)
        raise RuntimeError("simulated post-sync project persistence failure")

    monkeypatch.setattr(phase5_polish, "sync_coursework_snapshot", write_then_fail)
    with pytest.raises(RuntimeError, match="post-sync project persistence"):
        apply_polish_decisions(
            project,
            [_decision(paragraphs[0], PolishDecisionState.ACCEPT)],
        )

    snapshot_after_failure = board_store.card(project.task_id).artifact
    assert snapshot_after_failure
    revision_after_failure = board_store.revision()
    monkeypatch.setattr(phase5_polish, "sync_coursework_snapshot", real_sync)

    updated = apply_polish_decisions(
        project,
        [_decision(paragraphs[0], PolishDecisionState.ACCEPT)],
    )

    assert updated.polish_run is not None
    assert updated.polish_run.paragraphs[0].decision is PolishDecisionState.ACCEPT
    assert board_store.card(project.task_id).artifact == snapshot_after_failure
    assert board_store.revision() == revision_after_failure
    versions = board_store.artifact_versions(project.task_id).items
    assert len(versions) == 1
    assert versions[0].artifact == snapshot_after_failure
    assert versions[0].origin == "agent_confirmed"


def test_apply_accepts_in_phase6_and_false_flag_keeps_phase5(board_store: TaskBoardStore) -> None:
    project, paragraphs = _apply_project_with_run(board_store)

    request = ApplyPolishDecisionsRequest(
        task_id=project.task_id,
        workspace_id=project.workspace_id,
        expected_updated_at=project.updated_at,
        decisions=[_decision(paragraphs[0], PolishDecisionState.ACCEPT)],
        advance_to_layout=False,
    )
    kept = apply_polish_decisions(
        project,
        request.decisions,
        advance_to_layout=request.advance_to_layout,
    )
    assert kept.phase is WritingPhase.PHASE_5_POLISH

    phase6_project = kept.model_copy(deep=True)
    phase6_project.phase = WritingPhase.PHASE_6_LAYOUT
    phase6_project.polish_run = kept.polish_run
    second = phase6_project.polish_run.paragraphs[1]
    moved = apply_polish_decisions(
        phase6_project,
        [_decision(second, PolishDecisionState.REJECT)],
        advance_to_layout=True,
    )
    assert moved.phase is WritingPhase.PHASE_6_LAYOUT


def test_apply_accept_is_blocked_by_unresolved_drift_without_snapshot_write(
    board_store: TaskBoardStore,
) -> None:
    task_id = _bound_task(board_store)
    original = "原文引用。[^note-1]"
    drift = DriftWarning(
        category=DriftWarningCategory.FOOTNOTE_DRIFT,
        message="The footnote anchor changed.",
    )
    paragraph = _polish_paragraph("body-1", 0, original, "改写后没有脚注。", drift_warnings=[drift])
    project = _project(
        task_id=task_id,
        markdown=original,
        footnotes=[_footnote()],
        footnote_ids=["note-1"],
        polish_run=_run([paragraph]),
    )

    with pytest.raises(WritingPolishError) as blocked:
        apply_polish_decisions(project, [_decision(paragraph, PolishDecisionState.ACCEPT)])

    assert blocked.value.code == "polish_accept_blocked_by_drift"
    assert board_store.card(task_id).artifact == ""
    assert board_store.artifact_versions(task_id).items == []


def test_apply_edit_uses_learner_text_despite_fact_change_but_rejects_bad_footnotes(
    board_store: TaskBoardStore,
) -> None:
    task_id = _bound_task(board_store)
    original = "2021年适用第十条。[^note-1]"
    paragraph = _polish_paragraph("body-1", 0, original, "2022年适用第十条。[^note-1]")
    project = _project(
        task_id=task_id,
        markdown=original,
        footnotes=[_footnote()],
        footnote_ids=["note-1"],
        polish_run=_run([paragraph]),
    )

    accepted = apply_polish_decisions(
        project,
        [
            _decision(
                paragraph,
                PolishDecisionState.EDIT,
                edited_text="学习者改为2022年适用第十一条。[^note-1]",
            )
        ],
    )
    assert "2022年适用第十一条" in accepted.section_drafts[0].markdown

    task_id2 = _bound_task(board_store)
    bad_project = _project(
        task_id=task_id2,
        markdown=original,
        footnotes=[_footnote()],
        footnote_ids=["note-1"],
        polish_run=_run([_polish_paragraph("body-1", 0, original, "润色正文。[^note-1]")]),
    )
    bad_paragraph = bad_project.polish_run.paragraphs[0]
    with pytest.raises(WritingPolishError) as invalid:
        apply_polish_decisions(
            bad_project,
            [_decision(bad_paragraph, PolishDecisionState.EDIT, edited_text="学习者删除脚注。")],
        )
    assert invalid.value.code == "invalid_footnote_structure"
    assert board_store.card(task_id2).artifact == ""


def test_apply_validates_unknown_duplicate_nonpending_and_source_drift(
    board_store: TaskBoardStore,
) -> None:
    project, paragraphs = _apply_project_with_run(board_store)

    with pytest.raises(WritingPolishError) as duplicate:
        apply_polish_decisions(
            project,
            [
                _decision(paragraphs[0], PolishDecisionState.ACCEPT),
                _decision(paragraphs[0], PolishDecisionState.ACCEPT),
            ],
        )
    assert duplicate.value.code == "duplicate_polish_decision"

    unknown = PolishDecisionSubmission(
        section_id="body-1", paragraph_index=99, decision=PolishDecisionState.REJECT
    )
    with pytest.raises(WritingPolishError) as missing:
        apply_polish_decisions(project, [unknown])
    assert missing.value.code == "unknown_polished_paragraph"

    accepted = apply_polish_decisions(
        project,
        [_decision(paragraphs[0], PolishDecisionState.ACCEPT)],
        advance_to_layout=False,
    )
    with pytest.raises(WritingPolishError) as nonpending:
        apply_polish_decisions(
            accepted,
            [_decision(paragraphs[0], PolishDecisionState.REJECT)],
            advance_to_layout=False,
        )
    assert nonpending.value.code == "polish_decision_already_resolved"

    project2, paragraphs2 = _apply_project_with_run(board_store)
    assert project2.polish_run is not None
    project2.section_drafts[0].markdown = project2.section_drafts[0].markdown.replace(
        "原始第一段", "手工修改第一段", 1
    )
    with pytest.raises(WritingPolishError) as changed:
        apply_polish_decisions(
            project2,
            [_decision(paragraphs2[0], PolishDecisionState.ACCEPT)],
        )
    assert changed.value.code == "polish_paragraph_source_changed"


def test_gate2_ordering_is_enforced_for_scan_run_and_apply(board_store: TaskBoardStore) -> None:
    project = _project(gate2_state=GateState.UNLOCKED)

    with pytest.raises(WritingPolishError) as scan_error:
        scan_draft_style(project)
    assert scan_error.value.code == "gate2_not_locked"
    assert scan_error.value.field == "gates.gate2"

    async def forbidden_complete(**_kwargs):
        raise AssertionError("The model must not be called when Gate 2 is unlocked.")

    async def run() -> None:
        with pytest.raises(WritingPolishError) as run_error:
            await run_voice_clarity_polish(project)
        assert run_error.value.code == "gate2_not_locked"

    import asyncio

    asyncio.run(run())

    paragraph = _polish_paragraph("body-1", 0, "第一段。", "改写第一段。")
    locked = _project(polish_run=_run([paragraph]))
    apply_project = locked.model_copy(deep=True)
    apply_project.gates[GateId.GATE2].state = GateState.UNLOCKED
    apply_project.gates[GateId.GATE2].locked_at = None
    with pytest.raises(WritingPolishError) as apply_error:
        apply_polish_decisions(
            apply_project,
            [_decision(paragraph, PolishDecisionState.REJECT)],
        )
    assert apply_error.value.code == "gate2_not_locked"


def test_apply_rejects_phases_outside_polish_and_layout(board_store: TaskBoardStore) -> None:
    project, paragraphs = _apply_project_with_run(board_store)
    project.phase = WritingPhase.PHASE_34_VERIFY_DRAFT

    with pytest.raises(WritingPolishError) as invalid:
        apply_polish_decisions(
            project,
            [_decision(paragraphs[0], PolishDecisionState.REJECT)],
        )

    assert invalid.value.code == "invalid_phase"
    assert invalid.value.field == "phase"


def test_long_snapshot_sync_writes_explicit_bounded_task_board_summary(
    board_store: TaskBoardStore,
) -> None:
    task_id = _bound_task(board_store)
    paragraphs_text = ["x" * 19000 for _index in range(5)]
    markdown = "\n\n".join(paragraphs_text)
    polished = [
        _polish_paragraph("body-1", index, text, text) for index, text in enumerate(paragraphs_text)
    ]
    project = _project(
        task_id=task_id,
        markdown=markdown,
        digest=_digest(with_style=False),
        polish_run=_run(polished, anchored=False),
    )

    updated = apply_polish_decisions(
        project,
        [_decision(paragraph, PolishDecisionState.ACCEPT) for paragraph in polished],
    )

    full_markdown = assemble_full_markdown(updated)
    artifact = board_store.card(task_id).artifact
    assert len(full_markdown) > 80000
    assert len(artifact) <= 80000
    assert artifact != full_markdown
    assert artifact.startswith("> 写作工作台快照：这不是完整正文。")
    assert hashlib.sha256(full_markdown.encode("utf-8")).hexdigest() in artifact
    assert "完整全文与全部脚注保存在 6 阶段写作工作台" in artifact
    versions = board_store.artifact_versions(task_id).items
    assert len(versions) == 1
    assert versions[0].artifact == artifact
    assert versions[0].origin == "agent_confirmed"


@pytest.mark.asyncio()
async def test_apply_rejects_stale_polish_run_and_rerun_replaces_it(
    board_store: TaskBoardStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project, paragraphs = _apply_project_with_run(board_store)
    assert project.polish_run is not None
    project.polish_run = project.polish_run.model_copy(
        update={
            "stale": True,
            "stale_reason": "Class-A handwritten samples changed; rerun Phase 5 voice polish.",
        }
    )

    with pytest.raises(WritingPolishError) as stale:
        apply_polish_decisions(project, [_decision(paragraphs[0], PolishDecisionState.ACCEPT)])

    assert stale.value.code == "stale_polish_run"
    assert stale.value.field == "polish_run.stale"
    assert board_store.card(project.task_id).artifact == ""
    assert board_store.artifact_versions(project.task_id).items == []

    payload = _polish_model_payload(
        project,
        ["重跑第一段。[^note-1]", "重跑第二段。", "重跑第三段。"],
    )
    _calls, _resets = _script_llm(monkeypatch, [json.dumps(payload, ensure_ascii=False)])
    rerun = await run_voice_clarity_polish(project)

    assert rerun.polish_run is not None
    assert rerun.polish_run.stale is False
    assert rerun.polish_run.stale_reason is None
    assert len(rerun.polish_run.paragraphs) == 3


@pytest.mark.asyncio()
async def test_run_voice_clarity_polish_batches_realistic_size_and_merges_exact_identities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paragraphs_text = [f"第{index}段" + "原告提交合同并说明履行过程。" * 55 for index in range(8)]
    paragraphs_text[0] = "综上所述，" + paragraphs_text[0]
    markdown = "\n\n".join(paragraphs_text)
    project = _project(markdown=markdown, digest=_digest(with_style=False))

    def response_for(indices: list[int]) -> str:
        return json.dumps(
            {
                "paragraphs": [
                    {
                        "section_id": "body-1",
                        "paragraph_index": index,
                        "polished_text": paragraphs_text[index],
                    }
                    for index in indices
                ]
            },
            ensure_ascii=False,
        )

    calls, _resets = _script_llm(
        monkeypatch,
        [
            response_for([0, 1, 2]),
            response_for([3, 4, 5]),
            response_for([6, 7]),
        ],
    )

    updated = await run_voice_clarity_polish(project)

    assert len(markdown) > 6000
    assert len(calls) == 3
    submitted_batches = [json.loads(call["prompt"])["paragraphs"] for call in calls]
    assert [[row["paragraph_index"] for row in batch] for batch in submitted_batches] == [
        [0, 1, 2],
        [3, 4, 5],
        [6, 7],
    ]
    # The visible sizing for these batches is the 4000 floor; the provider pool
    # carries the structured reasoning headroom on top so hidden thinking
    # cannot starve the JSON.
    from deeptutor.services.llm.config import structured_output_token_budget

    assert all(
        call["kwargs"]["max_tokens"] == structured_output_token_budget(4000) for call in calls
    )
    for call in calls:
        prompt = json.loads(call["prompt"])
        assert prompt["task"] == "writing_workbench_phase5_voice_clarity_polish"
        assert set(prompt) == {
            "task",
            "anchored_to_class_a",
            "missing_class_a_advice",
            "style_scan_findings",
            "paragraphs",
        }
        assert "CANARY" not in call["prompt"]
    assert json.loads(calls[0]["prompt"])["style_scan_findings"]
    assert json.loads(calls[1]["prompt"])["style_scan_findings"] == []
    assert json.loads(calls[2]["prompt"])["style_scan_findings"] == []
    assert updated.polish_run is not None
    assert [
        (paragraph.section_id, paragraph.paragraph_index)
        for paragraph in updated.polish_run.paragraphs
    ] == [("body-1", index) for index in range(8)]
    assert [
        paragraph.original_text for paragraph in updated.polish_run.paragraphs
    ] == paragraphs_text
    assert [
        paragraph.polished_text for paragraph in updated.polish_run.paragraphs
    ] == paragraphs_text


@pytest.mark.asyncio()
async def test_atomic_oversized_paragraph_uses_bounded_dynamic_output_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = "证据规则需要结合事实逐项审查。" * 260
    project = _project(markdown=text, digest=_digest(with_style=False))
    payload = _polish_model_payload(project, [text])
    calls, _resets = _script_llm(monkeypatch, [json.dumps(payload, ensure_ascii=False)])

    updated = await run_voice_clarity_polish(project)

    assert len(text) > 3000
    assert len(calls) == 1
    assert 4000 < calls[0]["kwargs"]["max_tokens"] <= 24000
    assert updated.polish_run is not None
    assert len(updated.polish_run.paragraphs) == 1
    assert updated.polish_run.paragraphs[0].paragraph_index == 0
    assert updated.polish_run.paragraphs[0].polished_text == text


@pytest.mark.asyncio()
async def test_model_output_blank_line_separator_is_rejected_after_bounded_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = _project(markdown="第一段。")
    invalid = {
        "paragraphs": [
            {
                "section_id": "body-1",
                "paragraph_index": 0,
                "polished_text": "改写第一段。\n\n模型新增第二段。",
            }
        ]
    }
    calls, _resets = _script_llm(
        monkeypatch,
        [json.dumps(invalid, ensure_ascii=False), json.dumps(invalid, ensure_ascii=False)],
    )

    with pytest.raises(WritingPolishError) as rejected:
        await run_voice_clarity_polish(project)

    assert rejected.value.code == "polished_text_contains_paragraph_separator"
    assert len(calls) == 2
    retry_prompt = json.loads(calls[1]["prompt"])
    assert retry_prompt["retry_reason"] == "schema_validation_failed"
    assert retry_prompt["validation_errors"][0]["type"] == (
        "polished_text_contains_paragraph_separator"
    )


def test_apply_accept_rejects_stored_polished_text_with_blank_line_separator(
    board_store: TaskBoardStore,
) -> None:
    task_id = _bound_task(board_store)
    original = "第一段。"
    paragraph = _polish_paragraph(
        "body-1",
        0,
        original,
        "润色第一段。\r\n \r\n模型新增第二段。",
    )
    project = _project(task_id=task_id, markdown=original, polish_run=_run([paragraph]))

    with pytest.raises(WritingPolishError) as rejected:
        apply_polish_decisions(project, [_decision(paragraph, PolishDecisionState.ACCEPT)])

    assert rejected.value.code == "polished_text_contains_paragraph_separator"
    assert rejected.value.field.endswith("polished_text")
    assert board_store.card(task_id).artifact == ""
    assert board_store.artifact_versions(task_id).items == []


def test_apply_edit_rejects_blank_line_separator_without_snapshot_write(
    board_store: TaskBoardStore,
) -> None:
    task_id = _bound_task(board_store)
    original = "第一段。"
    paragraph = _polish_paragraph("body-1", 0, original, "润色第一段。")
    project = _project(task_id=task_id, markdown=original, polish_run=_run([paragraph]))

    with pytest.raises(WritingPolishError) as rejected:
        apply_polish_decisions(
            project,
            [
                _decision(
                    paragraph,
                    PolishDecisionState.EDIT,
                    edited_text="学习者改写第一段。\n   \n学习者新增第二段。",
                )
            ],
        )

    assert rejected.value.code == "edited_text_contains_paragraph_separator"
    assert rejected.value.field.endswith("edited_text")
    assert board_store.card(task_id).artifact == ""
    assert board_store.artifact_versions(task_id).items == []
