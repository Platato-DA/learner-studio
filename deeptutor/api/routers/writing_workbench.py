"""HTTP boundary for the structured academic writing workbench."""

from __future__ import annotations

import asyncio
import logging
from pathlib import PurePosixPath
from typing import Annotated
import unicodedata
from uuid import uuid4

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi import (
    Path as ApiPath,
)
from pydantic import Field, StrictBool, ValidationError, field_validator, model_validator
from starlette.datastructures import UploadFile as StarletteUploadFile

from deeptutor.api.routers.auth import require_learning_surface
from deeptutor.api.utils.http_headers import file_headers
from deeptutor.services.course_materials import (
    CourseMaterialError,
    MaterialConflictError,
    MaterialNotFoundError,
    MaterialRejectedError,
)
from deeptutor.services.llm.exceptions import LLMConfigError, LLMError, LLMTimeoutError
from deeptutor.services.study_library import (
    LibraryAccessError,
    LibraryAmbiguousError,
    LibraryIdError,
    LibraryNotFoundError,
    LibraryUnsupportedError,
)
from deeptutor.services.task_board import TaskBoardConflict
from deeptutor.services.workspace.context import current_workspace_id
from deeptutor.services.writing_workbench.models import (
    ApplyPolishDecisionsRequest,
    ApplyPolishDecisionsResponse,
    ApplyTargetedRevisionRequest,
    ApplyTargetedRevisionResponse,
    AutoVerifyChecklistRequest,
    AutoVerifyChecklistResponse,
    BrainstormDecisionSubmission,
    BuildDocxRequest,
    BuildDocxResponse,
    CreateFromLibraryRequest,
    CreateFromLibraryResponse,
    DisciplinePresetId,
    DocxExportRecord,
    FootnoteConsistencyReport,
    FootnoteEntry,
    GateId,
    GateState,
    GenerateSectionDraftsRequest,
    GenerateSectionDraftsResponse,
    InitWritingProjectRequest,
    InitWritingProjectResponse,
    LayoutMeasurementReport,
    LayoutSpec,
    LibraryId,
    ListLibraryProjectsRequest,
    ListLibraryProjectsResponse,
    LockGate1Response,
    LockGate2Request,
    LockGate2Response,
    LockGate3Request,
    LockGate3Response,
    LongText,
    ManualBudgetAdjustment,
    MeasureLayoutRequest,
    MeasureLayoutResponse,
    MeasureWordPdfRequest,
    MeasureWordPdfResponse,
    PatchWritingProjectConfigResponse,
    PolishDecisionSubmission,
    PreviewLayoutRequest,
    PrimaryVerificationDetails,
    ProposeTargetedRevisionRequest,
    ProposeTargetedRevisionResponse,
    ReadWritingProjectResponse,
    RequiredLongText,
    RevisionSnapshot,
    RollbackRevisionRequest,
    RollbackRevisionResponse,
    RunVoiceClarityPolishRequest,
    RunVoiceClarityPolishResponse,
    SafeId,
    SampleClassification,
    SaveBrainstormDecisionsResponse,
    ScanDraftStyleRequest,
    ScanDraftStyleResponse,
    SupplementaryMaterialInput,
    TaskId,
    UnlockGate1Response,
    UnlockGate2Request,
    UnlockGate2Response,
    UnlockGate3Request,
    UnlockGate3Response,
    UpdateChecklistItemRequest,
    UpdateChecklistItemResponse,
    UpdateSectionDraftRequest,
    UpdateSectionDraftResponse,
    UtcIsoTimestamp,
    VerificationMethod,
    VerificationState,
    WebSourceCandidate,
    WritingBrainstormResponse,
    WritingDigestResponse,
    WritingPhase,
    WritingProject,
    WritingProjectResponse,
    WritingSourceRef,
    WritingWorkbenchModel,
)
from deeptutor.services.writing_workbench.phase01_digest import (
    DigestError,
    DigestProseError,
    DigestSourceError,
    generate_digest,
)
from deeptutor.services.writing_workbench.phase2_blueprint import (
    Gate1LockError,
    WritingBlueprintError,
    generate_brainstorm_cards,
    lock_gate1,
    save_brainstorm_decisions,
    unlock_gate1,
)
from deeptutor.services.writing_workbench.phase5_polish import (
    WritingPolishError,
    apply_polish_decisions,
    run_voice_clarity_polish,
    scan_draft_style,
)
from deeptutor.services.writing_workbench.phase6_layout_docx import (
    MAX_MEASURED_PDF_BYTES,
    WritingLayoutError,
    build_docx,
    convert_docx_to_pdf_sync,
    discover_soffice,
    measure_layout,
    measure_word_pdf,
    preview_layout,
    read_docx_export,
)
from deeptutor.services.writing_workbench.phase34_verify_draft import (
    Gate2LockError,
    WritingVerifyDraftError,
    auto_verify_checklist,
    generate_section_drafts,
    lock_gate2,
    unlock_gate2,
    update_checklist_item,
    update_section_draft,
)
from deeptutor.services.writing_workbench.phase65_revision import (
    Gate3LockError,
    WritingRevisionError,
    apply_targeted_revision,
    lock_gate3,
    propose_targeted_revision,
    rollback_revision,
    unlock_gate3,
)
from deeptutor.services.writing_workbench.presets import list_presets
from deeptutor.services.writing_workbench.storage import (
    ALLOWED_SAMPLE_EXTENSIONS,
    MAX_SAMPLE_BYTES,
    WritingWorkbenchError,
    add_sample,
    create_project_from_library,
    delete_sample,
    init_project,
    list_library_projects,
    load_project,
    mutate_project,
    read_sample_bytes,
    save_project,
)

logger = logging.getLogger(__name__)

router = APIRouter()

_UPLOAD_CHUNK_BYTES = 1024 * 1024
_WORD_PDF_MULTIPART_OVERHEAD_BYTES = 8 * 1024

_GENERATED_DOCX_ERROR_CODES = frozenset(
    {
        "docx_invalid",
        "docx_validation_failed",
        "docx_footnote_reference_mismatch",
        "docx_footnote_definition_mismatch",
        "docx_missing_footnotes_relationship",
        "docx_missing_footnotes_content_type",
        "docx_reopen_failed",
        "docx_too_large",
    }
)

_BRAINSTORM_MODEL_SCHEMA_CODES = frozenset(
    {
        "brainstorm_card_kinds_mismatch",
        "unstable_brainstorm_card_id",
        "unstable_brainstorm_option_id",
        "invalid_recommended_option",
        "invalid_required_flag",
        "unexpected_brainstorm_decision",
    }
)

_VERIFY_DRAFT_MODEL_SCHEMA_CODES = frozenset(
    {
        "invalid_candidate_extraction",
        "invalid_section_payload",
        "empty_section_markdown",
        "malformed_footnotes",
        "invalid_citation",
    }
)

_POLISH_MODEL_SCHEMA_CODES = frozenset(
    {
        "duplicate_polished_paragraph_identity",
        "invalid_polish_payload",
        "polished_text_contains_paragraph_separator",
        "polish_paragraph_identity_mismatch",
    }
)


class CreateFromLibraryPayload(WritingWorkbenchModel):
    library_id: LibraryId
    assignment_prompt: RequiredLongText
    target_pages: int = Field(default=10, ge=1, le=200)
    discipline_preset: DisciplinePresetId = DisciplinePresetId.GENERAL_ACADEMIC
    layout: LayoutSpec | None = None
    selected_sources: list[WritingSourceRef] = Field(default_factory=list, max_length=100)


class InitWritingProjectPayload(WritingWorkbenchModel):
    library_id: LibraryId | None = None
    assignment_prompt: RequiredLongText
    target_pages: int = Field(default=10, ge=1, le=200)
    discipline_preset: DisciplinePresetId = DisciplinePresetId.GENERAL_ACADEMIC
    layout: LayoutSpec | None = None
    selected_sources: list[WritingSourceRef] = Field(default_factory=list, max_length=100)


class PatchWritingProjectConfigPayload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp
    discipline_preset: DisciplinePresetId | None = None
    layout: LayoutSpec | None = None
    target_pages: int | None = Field(default=None, ge=1, le=200)
    assignment_prompt: LongText | None = None
    selected_sources: list[WritingSourceRef] | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def at_least_one_config_change(self):
        mutable = {
            "discipline_preset",
            "layout",
            "target_pages",
            "assignment_prompt",
            "selected_sources",
        }
        changed = mutable.intersection(self.model_fields_set)
        if not changed:
            raise ValueError("Patch at least one writing project configuration field.")
        null_fields = sorted(field for field in changed if getattr(self, field) is None)
        if null_fields:
            raise ValueError(
                "Patch values cannot be null; omit unchanged fields instead: "
                + ", ".join(null_fields)
            )
        return self


class WritingDigestPayload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp
    supplementary_materials: list[SupplementaryMaterialInput] = Field(
        default_factory=list,
        max_length=20,
    )


class WritingBrainstormPayload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp


class SaveBrainstormDecisionsPayload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp
    decisions: list[BrainstormDecisionSubmission] = Field(min_length=1, max_length=8)
    budget_adjustments: list[ManualBudgetAdjustment] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def one_decision_per_card(self):
        card_ids = [decision.card_id for decision in self.decisions]
        if len(card_ids) != len(set(card_ids)):
            raise ValueError("Only one decision can be saved per brainstorm card.")
        return self


class LockGate1Payload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp
    confirmed: StrictBool = Field(
        description="Explicit student confirmation; gate1 locking is permitted only when true."
    )


class UnlockGate1Payload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp
    reason: str = Field(default="", max_length=1000)

    @field_validator("reason", mode="after")
    @classmethod
    def no_nul_reason(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("The unlock reason cannot contain NUL bytes.")
        return value


class AutoVerifyChecklistPayload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp
    allow_web_search: StrictBool = False
    item_ids: list[SafeId] | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def item_ids_are_unique_when_scoped(self):
        if self.item_ids is not None and len(self.item_ids) != len(set(self.item_ids)):
            raise ValueError("Duplicate checklist item id in item_ids.")
        return self


class UpdateChecklistItemPayload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp
    target_state: VerificationState
    locator: str | None = Field(default=None, max_length=1000)
    verified_excerpt: str | None = Field(default=None, max_length=4000)
    verification_method: VerificationMethod | None = None
    primary_details: PrimaryVerificationDetails | None = None
    secondary_source_note: str | None = Field(default=None, max_length=2000)
    web_candidates: list[WebSourceCandidate] | None = Field(default=None, max_length=20)
    secondary_confirmed: StrictBool = False

    @field_validator("locator", "verified_excerpt", "secondary_source_note", mode="after")
    @classmethod
    def optional_evidence_is_nonempty_without_nul(cls, value: str | None) -> str | None:
        if value is not None and (not value.strip() or "\x00" in value):
            raise ValueError("Verification evidence fields require NUL-free text when present.")
        return value

    @model_validator(mode="after")
    def web_candidate_ids_are_unique_when_submitted(self):
        if self.web_candidates is not None:
            candidate_ids = [candidate.id for candidate in self.web_candidates]
            if len(candidate_ids) != len(set(candidate_ids)):
                raise ValueError("Duplicate web source candidate id in web_candidates.")
        return self


class GenerateSectionDraftsPayload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp
    section_ids: list[SafeId] | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def section_ids_are_unique_when_scoped(self):
        if self.section_ids is not None and len(self.section_ids) != len(set(self.section_ids)):
            raise ValueError("Duplicate section id in section_ids.")
        return self


class UpdateSectionDraftPayload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp
    markdown: str = Field(max_length=1_000_000)
    footnotes: list[FootnoteEntry] = Field(max_length=500)

    @field_validator("markdown", mode="after")
    @classmethod
    def markdown_without_nul(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Section markdown cannot contain NUL bytes.")
        return value

    @model_validator(mode="after")
    def replacement_footnotes_are_unique(self):
        footnote_ids = [footnote.id for footnote in self.footnotes]
        if len(footnote_ids) != len(set(footnote_ids)):
            raise ValueError("Duplicate footnote id in the section replacement.")
        footnote_numbers = [footnote.number for footnote in self.footnotes]
        if len(footnote_numbers) != len(set(footnote_numbers)):
            raise ValueError("Duplicate footnote number in the section replacement.")
        return self


class LockGate2Payload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp
    confirmed: StrictBool = Field(
        description="Explicit student confirmation; gate2 locking is permitted only when true."
    )


class UnlockGate2Payload(UnlockGate1Payload):
    pass


class RunVoiceClarityPolishPayload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp


class ApplyPolishDecisionsPayload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp
    decisions: list[PolishDecisionSubmission] = Field(min_length=1, max_length=1000)
    advance_to_layout: StrictBool = True

    @model_validator(mode="after")
    def one_decision_per_paragraph(self):
        identities = [
            (decision.section_id, decision.paragraph_index) for decision in self.decisions
        ]
        if len(identities) != len(set(identities)):
            raise ValueError("Duplicate polish decision for a paragraph.")
        return self


class BuildDocxPayload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp
    measure_after_build: StrictBool = False


class MeasureLayoutPayload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp


class ProposeTargetedRevisionPayload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp
    section_id: SafeId
    paragraph_index: int = Field(ge=0, le=100000)
    target_excerpt: str = Field(min_length=1, max_length=20000)
    occurrence_index: int | None = Field(default=None, ge=0, le=10000)
    instruction: str = Field(min_length=1, max_length=4000)
    char_tolerance: int | None = Field(default=None, ge=0, le=20000)

    @field_validator("target_excerpt", "instruction", mode="after")
    @classmethod
    def revision_input_without_nul(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Targeted revision input fields require text.")
        if "\x00" in value:
            raise ValueError("Targeted revision input fields cannot contain NUL bytes.")
        return value


class ApplyTargetedRevisionPayload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp
    proposal_id: SafeId
    override_text: str | None = Field(default=None, max_length=20000)

    @field_validator("override_text", mode="after")
    @classmethod
    def override_text_without_nul(cls, value: str | None) -> str | None:
        if value is not None and "\x00" in value:
            raise ValueError("override_text cannot contain NUL bytes.")
        return value


class RollbackRevisionPayload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp


class LockGate3Payload(WritingWorkbenchModel):
    expected_updated_at: UtcIsoTimestamp
    confirmed: StrictBool = Field(
        description="Explicit student confirmation; gate3 locking is permitted only when true."
    )


class UnlockGate3Payload(UnlockGate1Payload):
    pass


def _error(
    status: int,
    reason: str,
    message: str,
    *,
    details: dict | None = None,
    **extra: object,
) -> HTTPException:
    detail: dict[str, object] = {"reason": reason, "message": message}
    if details:
        detail["details"] = details
    detail.update(extra)
    return HTTPException(status_code=status, detail=detail)


def _log_failure(exc: Exception, level: int) -> str:
    """Keep the failing location without logging provider data or local paths."""
    trace_id = uuid4().hex
    trace = exc.__traceback__
    while trace is not None and trace.tb_next is not None:
        trace = trace.tb_next
    logger.log(
        level,
        "Writing workbench failure trace_id=%s exception_type=%s in %s line %s",
        trace_id,
        type(exc).__name__,
        trace.tb_frame.f_code.co_name if trace else "<unknown>",
        trace.tb_lineno if trace else 0,
    )
    return trace_id


def _unexpected_error(exc: Exception) -> HTTPException:
    return _error(
        500,
        "internal_error",
        "An unexpected writing-workbench error occurred.",
        trace_id=_log_failure(exc, logging.ERROR),
    )


def _safe_storage_details(details: dict) -> dict:
    return {
        key: value for key, value in details.items() if key not in {"error", "message", "traceback"}
    }


def _storage_error(exc: WritingWorkbenchError) -> HTTPException:
    status = exc.status if 400 <= exc.status < 500 else 500
    message = str(exc) or exc.reason
    details = _safe_storage_details(exc.details) if status < 500 else {}
    return _error(status, exc.reason, message, details=details)


def _translate_error(
    exc: Exception,
    *,
    model_operation: bool = False,
    path_item: bool = False,
    path_section: bool = False,
    not_locked_conflict: bool = False,
    pdf_upload: bool = False,
    pdf_conversion: bool = False,
    path_snapshot: bool = False,
) -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, WritingWorkbenchError):
        return _storage_error(exc)
    if isinstance(exc, Gate1LockError):
        return _error(
            400,
            exc.code,
            exc.message,
            field=exc.field,
            confirmation_required=exc.confirmation_required,
            missing_reasons=[reason.model_dump(mode="json") for reason in exc.missing_reasons],
        )
    if isinstance(exc, Gate2LockError):
        return _error(
            400,
            exc.code,
            exc.message,
            field=exc.field,
            confirmation_required=exc.confirmation_required,
            missing_reasons=[reason.model_dump(mode="json") for reason in exc.missing_reasons],
        )
    if isinstance(exc, Gate3LockError):
        return _error(
            400,
            exc.code,
            exc.message,
            field=exc.field,
            confirmation_required=exc.confirmation_required,
            missing_reasons=[reason.model_dump(mode="json") for reason in exc.missing_reasons],
        )
    if isinstance(exc, WritingLayoutError):
        if exc.code == "layout_engine_unavailable":
            return _error(503, exc.code, exc.message, field=exc.field)
        if exc.code == "pdf_glyphs_unreadable":
            return _error(422, exc.code, exc.message, field=exc.field)
        if exc.code == "libreoffice_timeout":
            return _error(504, exc.code, exc.message, field=exc.field)
        if exc.code in {"libreoffice_start_failed", "libreoffice_conversion_failed"} or (
            pdf_conversion and exc.code in {"invalid_pdf", "pdf_too_large"}
        ):
            return _error(502, exc.code, exc.message, field=exc.field)
        if exc.code in _GENERATED_DOCX_ERROR_CODES:
            return _error(
                500,
                exc.code,
                "The server-generated writing artifact failed validation.",
                field=exc.field,
            )
        if exc.code in {"invalid_pdf", "pdf_too_large"}:
            if pdf_upload:
                return _error(400, exc.code, exc.message, field=exc.field)
            return _error(
                500,
                exc.code,
                "The stored layout measurement artifact failed validation.",
                field=exc.field,
            )
        if exc.code in {
            "artifact_missing",
            "artifact_invalid",
            "artifact_hash_mismatch",
            "artifact_size_invalid",
            "measurement_pdf_hash_mismatch",
            "insecure_path",
        }:
            return _error(
                500,
                exc.code,
                "The stored writing artifact failed integrity validation.",
                field=exc.field,
            )
        return _error(400, exc.code, exc.message, field=exc.field)
    if isinstance(exc, WritingRevisionError):
        if exc.code == "task_not_found":
            return _error(404, exc.code, exc.message, field=exc.field)
        if exc.code in {"workspace_archived", "task_workspace_mismatch", "task_archived"}:
            return _error(403, exc.code, exc.message, field=exc.field)
        if (exc.code == "unknown_revision_snapshot" and path_snapshot) or exc.code in {
            "unknown_revision_snapshot",
            "unknown_revision_proposal",
        }:
            return _error(404, exc.code, exc.message, field=exc.field)
        if model_operation and exc.code in {
            "revision_replacement_contains_footnote_definition",
            "revision_replacement_splits_paragraph",
        }:
            return _error(
                422,
                "model_response_invalid",
                "The model response did not match the required writing-workbench format. Try again.",
            )
        if exc.code in {
            "gate3_locked",
            "gate3_already_locked",
            "gate3_not_locked",
            "revision_proposal_already_applied",
            "stale_revision_proposal",
            "revision_snapshot_already_rolled_back",
            "revision_rollback_source_changed",
        }:
            return _error(409, exc.code, exc.message, field=exc.field)
        if exc.missing_reasons:
            return _error(
                400,
                exc.code,
                exc.message,
                field=exc.field,
                missing_reasons=[reason.model_dump(mode="json") for reason in exc.missing_reasons],
            )
        return _error(400, exc.code, exc.message, field=exc.field)
    if isinstance(exc, WritingVerifyDraftError):
        if exc.code in {"gate2_already_locked", "gate3_locked"} or (
            not_locked_conflict and exc.code == "gate2_not_locked"
        ):
            return _error(409, exc.code, exc.message, field=exc.field)
        if (exc.code == "unknown_checklist_item" and path_item) or (
            exc.code == "unknown_section_id" and path_section
        ):
            return _error(404, exc.code, exc.message, field=exc.field)
        if exc.code == "task_not_found":
            return _error(404, exc.code, exc.message, field=exc.field)
        if exc.code in {"workspace_archived", "task_workspace_mismatch", "task_archived"}:
            return _error(403, exc.code, exc.message, field=exc.field)
        model_schema_failure = exc.code in _VERIFY_DRAFT_MODEL_SCHEMA_CODES or (
            exc.code == "unknown_section_id" and exc.field.startswith("section_payload")
        )
        if model_operation and model_schema_failure:
            return _error(
                422,
                "model_response_invalid",
                "The model response did not match the required writing-workbench format. Try again.",
            )
        if exc.code == "web_search_error":
            return _error(502, exc.code, exc.message, field=exc.field)
        if exc.missing_reasons:
            return _error(
                400,
                exc.code,
                exc.message,
                field=exc.field,
                missing_reasons=[reason.model_dump(mode="json") for reason in exc.missing_reasons],
            )
        return _error(400, exc.code, exc.message, field=exc.field)
    if isinstance(exc, WritingPolishError):
        if exc.code == "task_not_found":
            return _error(404, exc.code, exc.message, field=exc.field)
        if exc.code in {"workspace_archived", "task_workspace_mismatch", "task_archived"}:
            return _error(403, exc.code, exc.message, field=exc.field)
        if model_operation and exc.code in _POLISH_MODEL_SCHEMA_CODES:
            return _error(
                422,
                "model_response_invalid",
                "The model response did not match the required writing-workbench format. Try again.",
            )
        if exc.code in {
            "polish_decision_already_resolved",
            "polish_paragraph_source_changed",
            "stale_polish_run",
        }:
            return _error(409, exc.code, exc.message, field=exc.field)
        return _error(400, exc.code, exc.message, field=exc.field)
    if isinstance(exc, WritingBlueprintError):
        if exc.code in {"gate1_already_locked", "gate1_not_locked", "gate3_locked"}:
            return _error(409, exc.code, exc.message, field=exc.field)
        if model_operation and exc.code in _BRAINSTORM_MODEL_SCHEMA_CODES:
            return _error(
                422,
                "model_response_invalid",
                "The model response did not match the required writing-workbench format. Try again.",
            )
        return _error(400, exc.code, exc.message, field=exc.field)
    if isinstance(exc, TaskBoardConflict):
        return _error(409, "task_board_conflict", str(exc) or "The task board changed.")
    if isinstance(exc, LibraryAmbiguousError):
        return _error(
            400,
            "library_ambiguous",
            "The library id is ambiguous; choose one of the candidate ids.",
            details={"candidates": list(exc.candidates)},
        )
    if isinstance(exc, LibraryIdError):
        return _error(400, "invalid_library_id", "The library id is invalid.")
    if isinstance(exc, LibraryNotFoundError):
        return _error(404, "library_not_found", "The library does not exist in this scope.")
    if isinstance(exc, LibraryAccessError):
        return _error(403, "library_access_denied", "This account cannot read that library.")
    if isinstance(exc, LibraryUnsupportedError):
        return _error(
            400, "unsupported_library_kind", "This library cannot supply writing sources."
        )
    if isinstance(exc, MaterialNotFoundError):
        return _error(
            404, "source_material_not_found", "A selected writing source no longer exists."
        )
    if isinstance(exc, MaterialConflictError):
        return _error(
            409,
            "source_material_conflict",
            "A selected writing source changed. Read the project again before retrying.",
        )
    if isinstance(exc, MaterialRejectedError):
        return _error(400, "digest_source_error", "A selected writing source cannot be read.")
    if isinstance(exc, CourseMaterialError):
        return _error(400, "digest_source_error", "A selected writing source cannot be read.")
    if isinstance(exc, DigestSourceError):
        cause = exc.__cause__
        if isinstance(cause, WritingWorkbenchError):
            return _storage_error(cause)
        return _error(400, "digest_source_error", str(exc) or "A digest source is unreadable.")
    if isinstance(exc, PermissionError):
        return _error(
            403,
            "model_access_denied",
            "A study model is unavailable for this account.",
        )
    if isinstance(exc, LLMConfigError):
        return _error(
            503,
            "model_not_configured",
            "Set up or assign a study model before running this writing step.",
        )
    if isinstance(exc, (TimeoutError, LLMTimeoutError)):
        return _error(504, "model_timeout", "The study model timed out. Try again.")
    if isinstance(exc, (ValidationError, DigestProseError)):
        return _error(
            422,
            "model_response_invalid",
            "The model response did not match the required writing-workbench format. Try again.",
        )
    if isinstance(exc, LLMError):
        return _error(
            502,
            "model_upstream_failed",
            "The study model could not complete this writing step. Try again.",
        )
    if model_operation and isinstance(exc, DigestError):
        return _error(
            502,
            "digest_generation_failed",
            "The digest could not be completed. Try again.",
        )
    return _unexpected_error(exc)


def _workspace_id() -> str:
    return current_workspace_id()


def _assert_current_version(project: WritingProject, expected_updated_at: str) -> None:
    if project.updated_at != expected_updated_at:
        raise WritingWorkbenchError(
            "stale_project_version",
            409,
            "This writing project changed. Read its latest version before saving.",
        )


def _assert_gate1_unlocked(project: WritingProject) -> None:
    if project.gates[GateId.GATE1].state == GateState.LOCKED:
        raise WritingBlueprintError(
            "gate1_locked",
            "Unlock Gate 1 before revising the digest, blueprint, samples, or project configuration.",
            field="gates.gate1",
        )


def _lock_gate1_once(stored: WritingProject, *, confirmed: bool) -> WritingProject:
    was_locked = stored.gates[GateId.GATE1].state == GateState.LOCKED
    updated = lock_gate1(stored, confirmed=confirmed)
    if was_locked:
        raise WritingBlueprintError(
            "gate1_already_locked",
            "Gate 1 is already locked. Unlock it explicitly before locking it again.",
            field="gates.gate1",
        )
    return updated


def _unlock_gate1_once(stored: WritingProject, *, reason: str) -> WritingProject:
    was_locked = stored.gates[GateId.GATE1].state == GateState.LOCKED
    updated = unlock_gate1(stored, reason=reason)
    if not was_locked:
        raise WritingBlueprintError(
            "gate1_not_locked",
            "Gate 1 is not locked.",
            field="gates.gate1",
        )
    return updated


def _has_control_characters(value: str) -> bool:
    return any(
        ord(character) < 32
        or ord(character) == 127
        or unicodedata.category(character) in {"Cc", "Cf"}
        for character in value
    )


def _validated_upload_filename(filename: str | None) -> str:
    name = str(filename or "").strip()
    if (
        not name
        or len(name) > 500
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
        or _has_control_characters(name)
    ):
        raise _error(
            400,
            "invalid_original_filename",
            "Pass only the original file basename, without a path or control characters.",
        )
    extension = PurePosixPath(name).suffix.lower()
    if extension not in ALLOWED_SAMPLE_EXTENSIONS:
        raise _error(
            400,
            "unsupported_sample_extension",
            "Samples must use one of: .docx, .pdf, .md, .txt.",
            details={"extension": extension},
        )
    return name


async def _read_bounded_upload(file: UploadFile) -> bytes:
    payload = bytearray()
    while len(payload) <= MAX_SAMPLE_BYTES:
        remaining = MAX_SAMPLE_BYTES + 1 - len(payload)
        chunk = await file.read(min(_UPLOAD_CHUNK_BYTES, remaining))
        if not chunk:
            break
        payload.extend(chunk)
    if not payload:
        raise _error(400, "empty_sample", "Empty sample files are not accepted.")
    if len(payload) > MAX_SAMPLE_BYTES:
        raise _error(
            400,
            "sample_too_large",
            "Sample files must be at most 10 MiB.",
            details={"size_bytes": len(payload), "max_bytes": MAX_SAMPLE_BYTES},
        )
    return bytes(payload)


async def _validate_single_sample_form(request: Request) -> None:
    form = await request.form()
    expected_keys = {"classification", "expected_updated_at", "file"}
    if (
        set(form.keys()) != expected_keys
        or len(form.getlist("classification")) != 1
        or len(form.getlist("expected_updated_at")) != 1
        or len(form.getlist("file")) != 1
    ):
        raise _error(
            400,
            "invalid_multipart_form",
            "Submit exactly one classification, one expected_updated_at value, and one sample file.",
        )


async def _close_multipart_uploads(request: Request, fallback: UploadFile) -> None:
    try:
        form = await request.form()
        uploads = [value for value in form.values() if isinstance(value, StarletteUploadFile)]
    except Exception:
        uploads = []
    if not uploads:
        uploads = [fallback]
    seen: set[int] = set()
    for upload in uploads:
        if id(upload) in seen:
            continue
        seen.add(id(upload))
        try:
            await upload.close()
        except Exception as exc:
            _log_failure(exc, logging.WARNING)


_WORD_PDF_FORM_KEYS = {"expected_updated_at", "file"}


def _reject_oversized_word_pdf_multipart(request: Request) -> None:
    content_length = request.headers.get("content-length")
    if content_length is None:
        raise _error(
            400,
            "invalid_multipart_form",
            "Word measurement PDF uploads require a bounded Content-Length.",
        )
    try:
        content_length_bytes = int(content_length)
    except ValueError as exc:
        raise _error(
            400,
            "invalid_multipart_form",
            "Word measurement PDF uploads require a bounded Content-Length.",
        ) from exc
    max_content_length = MAX_MEASURED_PDF_BYTES + _WORD_PDF_MULTIPART_OVERHEAD_BYTES
    if content_length_bytes > max_content_length:
        raise _error(
            400,
            "pdf_too_large",
            "The Word measurement PDF is too large.",
            details={
                "content_length_bytes": content_length_bytes,
                "max_content_length_bytes": max_content_length,
            },
        )


async def _validate_single_word_pdf_form(request: Request):
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        raise _error(
            400,
            "invalid_multipart_form",
            "Submit the Word measurement upload as multipart form data.",
        )
    _reject_oversized_word_pdf_multipart(request)
    form = await request.form()
    if (
        set(form.keys()) != _WORD_PDF_FORM_KEYS
        or len(form.getlist("expected_updated_at")) != 1
        or len(form.getlist("file")) != 1
    ):
        for value in form.values():
            if isinstance(value, StarletteUploadFile):
                try:
                    await value.close()
                except Exception as exc:
                    _log_failure(exc, logging.WARNING)
        raise _error(
            400,
            "invalid_multipart_form",
            "Submit exactly one expected_updated_at value and one Word-exported PDF file.",
        )
    return form


def _validated_word_pdf_filename(filename: str | None) -> str:
    name = str(filename or "").strip()
    if (
        not name
        or len(name) > 500
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
        or _has_control_characters(name)
    ):
        raise _error(
            400,
            "invalid_original_filename",
            "Pass only the original PDF basename, without a path or control characters.",
        )
    if PurePosixPath(name).suffix.lower() != ".pdf":
        raise _error(
            400,
            "unsupported_pdf_extension",
            "The Word measurement upload must be a .pdf file.",
            details={"extension": PurePosixPath(name).suffix.lower()},
        )
    return name


async def _read_bounded_word_pdf_upload(file: StarletteUploadFile) -> bytes:
    payload = bytearray()
    while len(payload) <= MAX_MEASURED_PDF_BYTES:
        remaining = MAX_MEASURED_PDF_BYTES + 1 - len(payload)
        chunk = await file.read(min(_UPLOAD_CHUNK_BYTES, remaining))
        if not chunk:
            break
        payload.extend(chunk)
    if not payload:
        raise _error(400, "empty_pdf", "Empty PDF files are not accepted.")
    if len(payload) > MAX_MEASURED_PDF_BYTES:
        raise _error(
            400,
            "pdf_too_large",
            "The Word measurement PDF is too large.",
            details={"size_bytes": len(payload), "max_bytes": MAX_MEASURED_PDF_BYTES},
        )
    data = bytes(payload)
    if not data.startswith(b"%PDF-"):
        raise _error(400, "invalid_pdf", "The uploaded Word PDF does not have a PDF header.")
    return data


@router.get("/presets")
def get_writing_presets(_user=Depends(require_learning_surface)) -> dict[str, object]:
    return {"presets": [preset.model_dump(mode="json") for preset in list_presets()]}


@router.post("/projects/from-library")
async def post_project_from_library(
    payload: CreateFromLibraryPayload,
    _user=Depends(require_learning_surface),
) -> CreateFromLibraryResponse:
    try:
        request = CreateFromLibraryRequest.model_validate(
            {
                **payload.model_dump(),
                "workspace_id": _workspace_id(),
                "task_id": None,
            }
        )
        return await create_project_from_library(request)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/projects/{task_id}")
def get_project(
    task_id: TaskId,
    _user=Depends(require_learning_surface),
) -> ReadWritingProjectResponse:
    try:
        return ReadWritingProjectResponse(project=load_project(task_id, _workspace_id()))
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/projects/{task_id}/init")
def post_project_init(
    task_id: TaskId,
    payload: InitWritingProjectPayload,
    _user=Depends(require_learning_surface),
) -> InitWritingProjectResponse:
    try:
        request = InitWritingProjectRequest.model_validate(
            {
                **payload.model_dump(),
                "task_id": task_id,
                "workspace_id": _workspace_id(),
            }
        )
        return init_project(request)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.patch("/projects/{task_id}/config")
def patch_project_config(
    task_id: TaskId,
    payload: PatchWritingProjectConfigPayload,
    _user=Depends(require_learning_surface),
) -> PatchWritingProjectConfigResponse:
    try:
        fields = set(payload.model_fields_set)

        def mutate(stored: WritingProject) -> WritingProject:
            _assert_gate1_unlocked(stored)
            candidate = stored.model_copy(deep=True)
            if "discipline_preset" in fields:
                discipline_preset = payload.discipline_preset
                assert discipline_preset is not None
                candidate.discipline_preset = discipline_preset
            if "layout" in fields and payload.layout is not None:
                candidate.layout = payload.layout.model_copy(deep=True)
            if "target_pages" in fields:
                target_pages = payload.target_pages
                assert target_pages is not None
                candidate.target_pages = target_pages
            if "assignment_prompt" in fields:
                assignment_prompt = payload.assignment_prompt
                assert assignment_prompt is not None
                candidate.assignment_prompt = assignment_prompt
            if "selected_sources" in fields and payload.selected_sources is not None:
                candidate.selected_sources = [
                    source.model_copy(deep=True) for source in payload.selected_sources
                ]

            content_changed = any(
                field in fields and getattr(candidate, field) != getattr(stored, field)
                for field in ("assignment_prompt", "selected_sources", "discipline_preset")
            )
            budget_shape_changed = any(
                field in fields and getattr(candidate, field) != getattr(stored, field)
                for field in ("target_pages", "layout")
            )
            if content_changed:
                candidate.phase = WritingPhase.PHASE_01_DIGEST
                candidate.digest = None
                candidate.brainstorm_cards = []
                candidate.budget = None
                candidate.checklist = []
            elif budget_shape_changed:
                candidate.budget = None
                candidate.checklist = []
            return candidate

        project = mutate_project(
            task_id,
            _workspace_id(),
            payload.expected_updated_at,
            mutate,
        )
        return PatchWritingProjectConfigResponse(project=project)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/projects/{task_id}/samples")
async def post_project_sample(
    request: Request,
    task_id: TaskId,
    classification: Annotated[SampleClassification, Form(...)],
    expected_updated_at: Annotated[UtcIsoTimestamp, Form(...)],
    file: Annotated[UploadFile, File(...)],
    _user=Depends(require_learning_surface),
) -> WritingProjectResponse:
    try:
        await _validate_single_sample_form(request)
        filename = _validated_upload_filename(file.filename)
        payload = await _read_bounded_upload(file)
        workspace_id = _workspace_id()
        current = await asyncio.to_thread(load_project, task_id, workspace_id)
        _assert_current_version(current, expected_updated_at)
        media_type = (file.content_type or "application/octet-stream").strip() or (
            "application/octet-stream"
        )
        project = await asyncio.to_thread(
            add_sample,
            task_id,
            workspace_id,
            classification,
            filename,
            payload,
            media_type,
            expected_updated_at,
        )
        return WritingProjectResponse(project=project)
    except Exception as exc:
        raise _translate_error(exc) from exc
    finally:
        await _close_multipart_uploads(request, file)


@router.delete("/projects/{task_id}/samples/{sample_id}")
def delete_project_sample(
    task_id: TaskId,
    sample_id: SafeId,
    expected_updated_at: Annotated[UtcIsoTimestamp, Query(...)],
    _user=Depends(require_learning_surface),
) -> WritingProjectResponse:
    try:
        workspace_id = _workspace_id()
        current = load_project(task_id, workspace_id)
        _assert_current_version(current, expected_updated_at)
        project = delete_sample(task_id, workspace_id, sample_id, expected_updated_at)
        return WritingProjectResponse(project=project)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/projects/{task_id}/phase01/digest")
async def post_phase01_digest(
    task_id: TaskId,
    payload: WritingDigestPayload,
    _user=Depends(require_learning_surface),
) -> WritingDigestResponse:
    try:
        workspace_id = _workspace_id()
        project = await asyncio.to_thread(load_project, task_id, workspace_id)
        _assert_current_version(project, payload.expected_updated_at)
        _assert_gate1_unlocked(project)

        def stored_sample_reader(current_project: WritingProject, sample) -> bytes:
            return read_sample_bytes(
                current_project,
                sample.id,
                workspace_id=workspace_id,
            )

        digest = await generate_digest(
            project,
            sample_reader=stored_sample_reader,
            supplementary_materials=payload.supplementary_materials,
        )
        candidate = project.model_copy(deep=True)
        candidate.digest = digest
        candidate.phase = WritingPhase.PHASE_2_BLUEPRINT
        candidate.brainstorm_cards = []
        candidate.budget = None
        candidate.checklist = []
        updated = await asyncio.to_thread(
            save_project,
            candidate,
            expected_updated_at=payload.expected_updated_at,
            workspace_id=workspace_id,
        )
        return WritingDigestResponse(project=updated, digest=digest)
    except Exception as exc:
        raise _translate_error(exc, model_operation=True) from exc


@router.post("/projects/{task_id}/phase2/brainstorm")
async def post_phase2_brainstorm(
    task_id: TaskId,
    payload: WritingBrainstormPayload,
    _user=Depends(require_learning_surface),
) -> WritingBrainstormResponse:
    try:
        workspace_id = _workspace_id()
        project = await asyncio.to_thread(load_project, task_id, workspace_id)
        _assert_current_version(project, payload.expected_updated_at)
        _assert_gate1_unlocked(project)
        cards = await generate_brainstorm_cards(project)
        candidate = project.model_copy(deep=True)
        candidate.brainstorm_cards = list(cards)
        candidate.budget = None
        candidate.checklist = []
        updated = await asyncio.to_thread(
            save_project,
            candidate,
            expected_updated_at=payload.expected_updated_at,
            workspace_id=workspace_id,
        )
        return WritingBrainstormResponse(project=updated, cards=cards)
    except Exception as exc:
        raise _translate_error(exc, model_operation=True) from exc


@router.put("/projects/{task_id}/phase2/decisions")
def put_phase2_decisions(
    task_id: TaskId,
    payload: SaveBrainstormDecisionsPayload,
    _user=Depends(require_learning_surface),
) -> SaveBrainstormDecisionsResponse:
    try:
        workspace_id = _workspace_id()
        project = load_project(task_id, workspace_id)
        _assert_current_version(project, payload.expected_updated_at)
        _assert_gate1_unlocked(project)
        candidate = save_brainstorm_decisions(
            project,
            payload.decisions,
            budget_adjustments=payload.budget_adjustments,
        )
        updated = save_project(
            candidate,
            expected_updated_at=payload.expected_updated_at,
            workspace_id=workspace_id,
        )
        return SaveBrainstormDecisionsResponse(project=updated)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/projects/{task_id}/gates/gate1/lock")
def post_gate1_lock(
    task_id: TaskId,
    payload: LockGate1Payload,
    _user=Depends(require_learning_surface),
) -> LockGate1Response:
    try:
        project = mutate_project(
            task_id,
            _workspace_id(),
            payload.expected_updated_at,
            lambda stored: _lock_gate1_once(stored, confirmed=payload.confirmed),
        )
        gate = project.gates[GateId.GATE1]
        return LockGate1Response(
            project=project,
            gate=gate,
            locked=gate.state == GateState.LOCKED,
            missing_reasons=[],
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/projects/{task_id}/gates/gate1/unlock")
def post_gate1_unlock(
    task_id: TaskId,
    payload: UnlockGate1Payload,
    _user=Depends(require_learning_surface),
) -> UnlockGate1Response:
    try:
        project = mutate_project(
            task_id,
            _workspace_id(),
            payload.expected_updated_at,
            lambda stored: _unlock_gate1_once(stored, reason=payload.reason),
        )
        gate = project.gates[GateId.GATE1]
        return UnlockGate1Response(
            project=project,
            gate=gate,
            downstream_state=gate.downstream_state,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/projects/{task_id}/phase34/verify/auto")
async def post_phase34_verify_auto(
    task_id: TaskId,
    payload: AutoVerifyChecklistPayload,
    _user=Depends(require_learning_surface),
) -> AutoVerifyChecklistResponse:
    try:
        workspace_id = _workspace_id()
        contract = AutoVerifyChecklistRequest.model_validate(
            {**payload.model_dump(), "task_id": task_id, "workspace_id": workspace_id}
        )
        project = await asyncio.to_thread(load_project, task_id, workspace_id)
        _assert_current_version(project, contract.expected_updated_at)
        candidate, coverage = await asyncio.to_thread(
            auto_verify_checklist,
            project,
            allow_web_search=contract.allow_web_search,
            item_ids=contract.item_ids,
        )
        updated = await asyncio.to_thread(
            save_project,
            candidate,
            expected_updated_at=contract.expected_updated_at,
            workspace_id=workspace_id,
        )
        if contract.item_ids is None:
            items = list(updated.checklist)
        else:
            items_by_id = {item.id: item for item in updated.checklist}
            items = [items_by_id[item_id] for item_id in contract.item_ids]
        return AutoVerifyChecklistResponse(project=updated, items=items, coverage=coverage)
    except Exception as exc:
        raise _translate_error(exc, model_operation=True) from exc


@router.put("/projects/{task_id}/phase34/checklist/{item_id}")
def put_phase34_checklist_item(
    task_id: TaskId,
    item_id: SafeId,
    payload: UpdateChecklistItemPayload,
    _user=Depends(require_learning_surface),
) -> UpdateChecklistItemResponse:
    try:
        workspace_id = _workspace_id()
        contract = UpdateChecklistItemRequest.model_validate(
            {
                **payload.model_dump(),
                "task_id": task_id,
                "workspace_id": workspace_id,
                "item_id": item_id,
            }
        )

        def mutate(stored: WritingProject) -> WritingProject:
            return update_checklist_item(
                stored,
                contract.item_id,
                target_state=contract.target_state,
                locator=contract.locator,
                verified_excerpt=contract.verified_excerpt,
                verification_method=contract.verification_method,
                primary_details=contract.primary_details,
                secondary_source_note=contract.secondary_source_note,
                web_candidates=contract.web_candidates,
                secondary_confirmed=contract.secondary_confirmed,
            )

        project = mutate_project(
            task_id,
            workspace_id,
            contract.expected_updated_at,
            mutate,
        )
        item = next(row for row in project.checklist if row.id == contract.item_id)
        return UpdateChecklistItemResponse(project=project, item=item)
    except Exception as exc:
        raise _translate_error(exc, path_item=True) from exc


@router.post("/projects/{task_id}/phase34/draft")
async def post_phase34_draft(
    task_id: TaskId,
    payload: GenerateSectionDraftsPayload,
    _user=Depends(require_learning_surface),
) -> GenerateSectionDraftsResponse:
    try:
        workspace_id = _workspace_id()
        contract = GenerateSectionDraftsRequest.model_validate(
            {**payload.model_dump(), "task_id": task_id, "workspace_id": workspace_id}
        )
        project = await asyncio.to_thread(load_project, task_id, workspace_id)
        _assert_current_version(project, contract.expected_updated_at)
        candidate, footnote_report = await generate_section_drafts(
            project,
            section_ids=contract.section_ids,
        )
        updated = await asyncio.to_thread(
            save_project,
            candidate,
            expected_updated_at=contract.expected_updated_at,
            workspace_id=workspace_id,
        )
        if contract.section_ids is None:
            drafts = list(updated.section_drafts)
        else:
            drafts_by_id = {draft.section_id: draft for draft in updated.section_drafts}
            drafts = [drafts_by_id[section_id] for section_id in contract.section_ids]
        return GenerateSectionDraftsResponse(
            project=updated,
            drafts=drafts,
            footnote_report=footnote_report,
        )
    except Exception as exc:
        raise _translate_error(exc, model_operation=True) from exc


@router.put("/projects/{task_id}/phase34/sections/{section_id}")
def put_phase34_section(
    task_id: TaskId,
    section_id: SafeId,
    payload: UpdateSectionDraftPayload,
    _user=Depends(require_learning_surface),
) -> UpdateSectionDraftResponse:
    try:
        workspace_id = _workspace_id()
        contract = UpdateSectionDraftRequest.model_validate(
            {
                **payload.model_dump(),
                "task_id": task_id,
                "workspace_id": workspace_id,
                "section_id": section_id,
            }
        )
        footnote_report_outcome: list[FootnoteConsistencyReport] = []

        def mutate(stored: WritingProject) -> WritingProject:
            candidate, footnote_report = update_section_draft(
                stored,
                contract.section_id,
                contract.markdown,
                contract.footnotes,
            )
            footnote_report_outcome.append(footnote_report)
            return candidate

        project = mutate_project(
            task_id,
            workspace_id,
            contract.expected_updated_at,
            mutate,
        )
        draft = next(row for row in project.section_drafts if row.section_id == contract.section_id)
        return UpdateSectionDraftResponse(
            project=project,
            draft=draft,
            footnote_report=footnote_report_outcome[0],
        )
    except Exception as exc:
        raise _translate_error(exc, path_section=True) from exc


@router.post("/projects/{task_id}/gates/gate2/lock")
def post_gate2_lock(
    task_id: TaskId,
    payload: LockGate2Payload,
    _user=Depends(require_learning_surface),
) -> LockGate2Response:
    try:
        contract = LockGate2Request.model_validate(
            {**payload.model_dump(), "task_id": task_id, "workspace_id": _workspace_id()}
        )
        project = mutate_project(
            task_id,
            contract.workspace_id,
            contract.expected_updated_at,
            lambda stored: lock_gate2(stored, confirmed=contract.confirmed),
        )
        gate = project.gates[GateId.GATE2]
        return LockGate2Response(
            project=project,
            gate=gate,
            locked=gate.state == GateState.LOCKED,
            missing_reasons=[],
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/projects/{task_id}/gates/gate2/unlock")
def post_gate2_unlock(
    task_id: TaskId,
    payload: UnlockGate2Payload,
    _user=Depends(require_learning_surface),
) -> UnlockGate2Response:
    try:
        contract = UnlockGate2Request.model_validate(
            {**payload.model_dump(), "task_id": task_id, "workspace_id": _workspace_id()}
        )
        project = mutate_project(
            task_id,
            contract.workspace_id,
            contract.expected_updated_at,
            lambda stored: unlock_gate2(stored, reason=contract.reason),
        )
        gate = project.gates[GateId.GATE2]
        return UnlockGate2Response(
            project=project,
            gate=gate,
            downstream_state=gate.downstream_state,
        )
    except Exception as exc:
        raise _translate_error(exc, not_locked_conflict=True) from exc


@router.post("/projects/{task_id}/phase5/scan")
def post_phase5_scan(
    task_id: TaskId,
    _user=Depends(require_learning_surface),
) -> ScanDraftStyleResponse:
    try:
        contract = ScanDraftStyleRequest(task_id=task_id, workspace_id=_workspace_id())
        project = load_project(contract.task_id, contract.workspace_id)
        return ScanDraftStyleResponse(findings=scan_draft_style(project))
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/projects/{task_id}/phase5/polish")
async def post_phase5_polish(
    task_id: TaskId,
    payload: RunVoiceClarityPolishPayload,
    _user=Depends(require_learning_surface),
) -> RunVoiceClarityPolishResponse:
    try:
        workspace_id = _workspace_id()
        contract = RunVoiceClarityPolishRequest.model_validate(
            {**payload.model_dump(), "task_id": task_id, "workspace_id": workspace_id}
        )
        project = await asyncio.to_thread(load_project, task_id, workspace_id)
        _assert_current_version(project, contract.expected_updated_at)
        candidate = await run_voice_clarity_polish(project)
        updated = await asyncio.to_thread(
            save_project,
            candidate,
            expected_updated_at=contract.expected_updated_at,
            workspace_id=workspace_id,
        )
        assert updated.polish_run is not None
        return RunVoiceClarityPolishResponse(project=updated, polish_run=updated.polish_run)
    except Exception as exc:
        raise _translate_error(exc, model_operation=True) from exc


@router.put("/projects/{task_id}/phase5/apply")
def put_phase5_apply(
    task_id: TaskId,
    payload: ApplyPolishDecisionsPayload,
    _user=Depends(require_learning_surface),
) -> ApplyPolishDecisionsResponse:
    try:
        contract = ApplyPolishDecisionsRequest.model_validate(
            {**payload.model_dump(), "task_id": task_id, "workspace_id": _workspace_id()}
        )
        project = mutate_project(
            task_id,
            contract.workspace_id,
            contract.expected_updated_at,
            lambda stored: apply_polish_decisions(
                stored,
                contract.decisions,
                advance_to_layout=contract.advance_to_layout,
            ),
        )
        assert project.polish_run is not None
        return ApplyPolishDecisionsResponse(project=project, polish_run=project.polish_run)
    except Exception as exc:
        raise _translate_error(exc) from exc


_DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_PDF_MEDIA_TYPE = "application/pdf"
_PNG_MEDIA_TYPE = "image/png"


def _artifact_response(data: bytes, filename: str, media_type: str, *, download: bool) -> Response:
    return Response(
        content=data,
        media_type=media_type,
        headers={
            **file_headers(filename, media_type, download=download),
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/projects/{task_id}/phase6/build-docx")
def post_phase6_build_docx(
    task_id: TaskId,
    payload: BuildDocxPayload,
    _user=Depends(require_learning_surface),
) -> BuildDocxResponse:
    try:
        contract = BuildDocxRequest.model_validate(
            {**payload.model_dump(), "task_id": task_id, "workspace_id": _workspace_id()}
        )
        export_outcome: list[DocxExportRecord] = []
        measurement_outcome: list[LayoutMeasurementReport | None] = []

        def mutate(stored: WritingProject) -> WritingProject:
            updated, export, measurement = build_docx(
                stored,
                measure_after_build=contract.measure_after_build,
            )
            export_outcome.append(export)
            measurement_outcome.append(measurement)
            return updated

        project = mutate_project(
            task_id,
            contract.workspace_id,
            contract.expected_updated_at,
            mutate,
        )
        return BuildDocxResponse(
            project=project,
            docx_export=export_outcome[0],
            measurement=measurement_outcome[0],
        )
    except Exception as exc:
        raise _translate_error(exc, pdf_conversion=True) from exc


@router.post("/projects/{task_id}/phase6/measure")
def post_phase6_measure(
    task_id: TaskId,
    payload: MeasureLayoutPayload,
    _user=Depends(require_learning_surface),
) -> MeasureLayoutResponse:
    try:
        contract = MeasureLayoutRequest.model_validate(
            {**payload.model_dump(), "task_id": task_id, "workspace_id": _workspace_id()}
        )
        outcome: list[LayoutMeasurementReport] = []

        def mutate(stored: WritingProject) -> WritingProject:
            updated, report = measure_layout(stored)
            outcome.append(report)
            return updated

        project = mutate_project(
            task_id,
            contract.workspace_id,
            contract.expected_updated_at,
            mutate,
        )
        return MeasureLayoutResponse(project=project, measurement=outcome[0])
    except Exception as exc:
        raise _translate_error(exc, pdf_conversion=True) from exc


@router.post("/projects/{task_id}/phase6/measure-word-pdf")
async def post_phase6_measure_word_pdf(
    request: Request,
    task_id: TaskId,
    _user=Depends(require_learning_surface),
) -> MeasureWordPdfResponse:
    upload: StarletteUploadFile | None = None
    try:
        form = await _validate_single_word_pdf_form(request)
        candidate_upload = form["file"]
        if not isinstance(candidate_upload, StarletteUploadFile):
            raise _error(
                400,
                "invalid_multipart_form",
                "The file part must be an uploaded PDF file.",
            )
        upload = candidate_upload
        _validated_word_pdf_filename(upload.filename)
        pdf = await _read_bounded_word_pdf_upload(upload)
        contract = MeasureWordPdfRequest.model_validate(
            {
                "expected_updated_at": form["expected_updated_at"],
                "task_id": task_id,
                "workspace_id": _workspace_id(),
            }
        )
        outcome: list[LayoutMeasurementReport] = []

        def mutate(stored: WritingProject) -> WritingProject:
            updated, report = measure_word_pdf(stored, pdf)
            outcome.append(report)
            return updated

        project = await asyncio.to_thread(
            mutate_project,
            task_id,
            contract.workspace_id,
            contract.expected_updated_at,
            mutate,
        )
        return MeasureWordPdfResponse(project=project, measurement=outcome[0])
    except Exception as exc:
        raise _translate_error(exc, pdf_upload=True) from exc
    finally:
        if upload is not None:
            await upload.close()


@router.get("/projects/{task_id}/phase6/export/docx")
async def get_phase6_export_docx(
    task_id: TaskId,
    _user=Depends(require_learning_surface),
) -> Response:
    try:
        workspace_id = _workspace_id()
        project = await asyncio.to_thread(load_project, task_id, workspace_id)
        data = await asyncio.to_thread(read_docx_export, project)
        return _artifact_response(data, "writing-export.docx", _DOCX_MEDIA_TYPE, download=True)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/projects/{task_id}/phase6/export/pdf")
async def get_phase6_export_pdf(
    task_id: TaskId,
    _user=Depends(require_learning_surface),
) -> Response:
    try:
        workspace_id = _workspace_id()
        project = await asyncio.to_thread(load_project, task_id, workspace_id)
        docx = await asyncio.to_thread(read_docx_export, project)
        soffice = await asyncio.to_thread(discover_soffice)
        if soffice is None:
            raise WritingLayoutError(
                "layout_engine_unavailable",
                "LibreOffice is unavailable, so the DOCX cannot be converted to PDF.",
                field="measurement",
            )
        pdf = await asyncio.to_thread(convert_docx_to_pdf_sync, docx, soffice)
        return _artifact_response(pdf, "writing-export.pdf", _PDF_MEDIA_TYPE, download=True)
    except Exception as exc:
        raise _translate_error(exc, pdf_conversion=True) from exc


@router.get("/projects/{task_id}/phase6/preview/{page_number}")
async def get_phase6_preview(
    task_id: TaskId,
    page_number: Annotated[int, ApiPath(ge=1, le=10000)],
    _user=Depends(require_learning_surface),
) -> Response:
    try:
        contract = PreviewLayoutRequest(
            task_id=task_id,
            workspace_id=_workspace_id(),
            page_number=page_number,
        )
        project = await asyncio.to_thread(load_project, contract.task_id, contract.workspace_id)
        png = await asyncio.to_thread(preview_layout, project, contract.page_number)
        return _artifact_response(
            png,
            f"writing-preview-page-{contract.page_number}.png",
            _PNG_MEDIA_TYPE,
            download=False,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/projects/{task_id}/phase65/revisions/propose")
async def post_phase65_revision_propose(
    task_id: TaskId,
    payload: ProposeTargetedRevisionPayload,
    _user=Depends(require_learning_surface),
) -> ProposeTargetedRevisionResponse:
    try:
        workspace_id = _workspace_id()
        contract = ProposeTargetedRevisionRequest.model_validate(
            {**payload.model_dump(), "task_id": task_id, "workspace_id": workspace_id}
        )
        project = await asyncio.to_thread(load_project, task_id, workspace_id)
        _assert_current_version(project, contract.expected_updated_at)
        candidate, proposal = await propose_targeted_revision(
            project,
            section_id=contract.section_id,
            paragraph_index=contract.paragraph_index,
            target_excerpt=contract.target_excerpt,
            occurrence_index=contract.occurrence_index,
            instruction=contract.instruction,
            char_tolerance=contract.char_tolerance,
        )
        updated = await asyncio.to_thread(
            save_project,
            candidate,
            expected_updated_at=contract.expected_updated_at,
            workspace_id=workspace_id,
        )
        return ProposeTargetedRevisionResponse(project=updated, proposal=proposal)
    except Exception as exc:
        raise _translate_error(exc, model_operation=True) from exc


@router.post("/projects/{task_id}/phase65/revisions/apply")
def post_phase65_revision_apply(
    task_id: TaskId,
    payload: ApplyTargetedRevisionPayload,
    _user=Depends(require_learning_surface),
) -> ApplyTargetedRevisionResponse:
    try:
        contract = ApplyTargetedRevisionRequest.model_validate(
            {**payload.model_dump(), "task_id": task_id, "workspace_id": _workspace_id()}
        )
        outcome: list[RevisionSnapshot] = []

        def mutate(stored: WritingProject) -> WritingProject:
            updated, snapshot = apply_targeted_revision(
                stored,
                contract.proposal_id,
                override_text=contract.override_text,
            )
            outcome.append(snapshot)
            return updated

        project = mutate_project(
            task_id,
            contract.workspace_id,
            contract.expected_updated_at,
            mutate,
        )
        return ApplyTargetedRevisionResponse(project=project, snapshot=outcome[0])
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/projects/{task_id}/phase65/revisions/{snapshot_id}/rollback")
def post_phase65_revision_rollback(
    task_id: TaskId,
    snapshot_id: SafeId,
    payload: RollbackRevisionPayload,
    _user=Depends(require_learning_surface),
) -> RollbackRevisionResponse:
    try:
        contract = RollbackRevisionRequest.model_validate(
            {
                **payload.model_dump(),
                "task_id": task_id,
                "workspace_id": _workspace_id(),
                "snapshot_id": snapshot_id,
            }
        )
        outcome: list[RevisionSnapshot] = []

        def mutate(stored: WritingProject) -> WritingProject:
            updated, snapshot = rollback_revision(stored, contract.snapshot_id)
            outcome.append(snapshot)
            return updated

        project = mutate_project(
            task_id,
            contract.workspace_id,
            contract.expected_updated_at,
            mutate,
        )
        return RollbackRevisionResponse(project=project, snapshot=outcome[0])
    except Exception as exc:
        raise _translate_error(exc, path_snapshot=True) from exc


@router.post("/projects/{task_id}/gates/gate3/lock")
def post_gate3_lock(
    task_id: TaskId,
    payload: LockGate3Payload,
    _user=Depends(require_learning_surface),
) -> LockGate3Response:
    try:
        contract = LockGate3Request.model_validate(
            {**payload.model_dump(), "task_id": task_id, "workspace_id": _workspace_id()}
        )
        project = mutate_project(
            task_id,
            contract.workspace_id,
            contract.expected_updated_at,
            lambda stored: lock_gate3(stored, confirmed=contract.confirmed),
        )
        gate = project.gates[GateId.GATE3]
        return LockGate3Response(
            project=project,
            gate=gate,
            locked=gate.state == GateState.LOCKED,
            missing_reasons=[],
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/projects/{task_id}/gates/gate3/unlock")
def post_gate3_unlock(
    task_id: TaskId,
    payload: UnlockGate3Payload,
    _user=Depends(require_learning_surface),
) -> UnlockGate3Response:
    try:
        contract = UnlockGate3Request.model_validate(
            {**payload.model_dump(), "task_id": task_id, "workspace_id": _workspace_id()}
        )
        project = mutate_project(
            task_id,
            contract.workspace_id,
            contract.expected_updated_at,
            lambda stored: unlock_gate3(stored, reason=contract.reason),
        )
        gate = project.gates[GateId.GATE3]
        return UnlockGate3Response(
            project=project,
            gate=gate,
            downstream_state=gate.downstream_state,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/libraries/{library_id}/projects")
def get_library_projects(
    library_id: LibraryId,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(require_learning_surface),
) -> ListLibraryProjectsResponse:
    try:
        return list_library_projects(
            ListLibraryProjectsRequest(
                workspace_id=_workspace_id(),
                library_id=library_id,
                limit=limit,
                offset=offset,
            )
        )
    except Exception as exc:
        raise _translate_error(exc) from exc
