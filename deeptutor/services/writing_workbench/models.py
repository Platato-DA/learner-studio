"""Wave 1 contracts for the structured academic writing workbench."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
import hashlib
from pathlib import PurePosixPath
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)


def _no_nul(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Text cannot contain NUL characters.")
    return value


def _required_bounded_text(value: str, *, label: str) -> str:
    if not value.strip():
        raise ValueError(f"{label} requires text.")
    return _no_nul(value)


def _optional_bounded_text(value: str | None, *, label: str) -> str | None:
    if value is None:
        return None
    if not value.strip():
        raise ValueError(f"{label} requires text when present.")
    return _no_nul(value)


def _web_url(value: str) -> str:
    value = _required_bounded_text(value.strip(), label="A web source URL")
    parsed = urlsplit(value)
    if (
        any(character.isspace() for character in value)
        or parsed.scheme not in {"http", "https"}
        or not parsed.netloc
    ):
        raise ValueError("Web source URLs must be absolute http(s) URLs.")
    return value


def _utc_iso(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("Use a timezone-aware ISO timestamp.") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Use a timezone-aware ISO timestamp.")
    try:
        return parsed.astimezone(timezone.utc).isoformat()
    except OverflowError as exc:
        raise ValueError("Use a representable ISO timestamp.") from exc


def _workspace_id(value: str) -> str:
    if "/" in value or "\\" in value or "\x00" in value:
        raise ValueError("Invalid workspace id.")
    return value.strip()


def _library_id(value: str) -> str:
    if not value.strip() or "/" in value or "\\" in value or "\x00" in value:
        raise ValueError("Invalid library id.")
    return value.strip()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


UtcIsoTimestamp = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
    AfterValidator(_utc_iso),
]
SafeId = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$"
    ),
]
TaskId = SafeId
WorkspaceId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=0, max_length=200),
    AfterValidator(_workspace_id),
]
LibraryId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
    AfterValidator(_library_id),
]
ShortText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=240),
    AfterValidator(_no_nul),
]
LongText = Annotated[str, StringConstraints(max_length=20000), AfterValidator(_no_nul)]
RequiredLongText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=20000),
    AfterValidator(_no_nul),
]
DraftMarkdown = Annotated[str, StringConstraints(max_length=1000000), AfterValidator(_no_nul)]
Sha256Hex = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class WritingWorkbenchModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class WritingPhase(str, Enum):
    PHASE_01_DIGEST = "phase_01_digest"
    PHASE_2_BLUEPRINT = "phase_2_blueprint"
    PHASE_34_VERIFY_DRAFT = "phase_34_verify_draft"
    PHASE_5_POLISH = "phase_5_polish"
    PHASE_6_LAYOUT = "phase_6_layout"
    PHASE_65_REVISION = "phase_65_revision"
    SIGNED_OFF = "signed_off"


class GateId(str, Enum):
    GATE1 = "gate1"
    GATE2 = "gate2"
    GATE3 = "gate3"


class GateState(str, Enum):
    UNLOCKED = "unlocked"
    LOCKED = "locked"


class GateDownstreamState(str, Enum):
    """Freshness of work derived from a gate.

    ``STALE`` records that inputs no longer match the downstream artifact;
    ``NEEDS_REFRESH`` is the stronger operational state used when the learner
    must rerun the downstream step before the project can advance.
    """

    CURRENT = "current"
    STALE = "stale"
    NEEDS_REFRESH = "needs_refresh"


class DisciplinePresetId(str, Enum):
    GENERAL_ACADEMIC = "general_academic"
    LAW_CASE_ANALYSIS = "law_case_analysis"
    SOCIAL_BUSINESS_REPORT = "social_business_report"
    CUSTOM = "custom"


class GateMissingReason(WritingWorkbenchModel):
    code: ShortText
    message: ShortText
    field: str = Field(default="", max_length=240)


class GateRecord(WritingWorkbenchModel):
    id: GateId
    state: GateState = GateState.UNLOCKED
    locked_at: UtcIsoTimestamp | None = None
    unlocked_at: UtcIsoTimestamp | None = None
    unlock_reason: str | None = Field(default=None, max_length=1000)
    missing_reasons: list[GateMissingReason] = Field(default_factory=list, max_length=50)
    downstream_state: GateDownstreamState = GateDownstreamState.CURRENT

    @field_validator("unlock_reason")
    @classmethod
    def unlock_reason_is_bounded_plain_text(cls, value: str | None) -> str | None:
        if value is not None:
            if not value.strip():
                raise ValueError("unlock_reason requires text when present.")
            _no_nul(value)
        return value

    @model_validator(mode="after")
    def lock_time_when_locked(self):
        if self.state == GateState.LOCKED:
            if self.locked_at is None:
                raise ValueError("A locked gate requires locked_at.")
            if self.unlocked_at is not None or self.unlock_reason is not None:
                raise ValueError("A locked gate must have unlock metadata cleared.")
        return self


def default_gates() -> dict[GateId, GateRecord]:
    return {gate_id: GateRecord(id=gate_id) for gate_id in GateId}


class PageMargins(WritingWorkbenchModel):
    top_mm: float = Field(default=25.4, gt=0, le=80)
    bottom_mm: float = Field(default=25.4, gt=0, le=80)
    left_mm: float = Field(default=31.8, gt=0, le=80)
    right_mm: float = Field(default=31.8, gt=0, le=80)


class LayoutSpec(WritingWorkbenchModel):
    """Print-layout measurements in millimetres/points, with ratios stored as fractions."""

    chinese_font_family: ShortText = "宋体"
    western_font_family: ShortText = "Times New Roman"
    font_size_pt: float = Field(default=12, ge=6, le=36)
    fixed_line_spacing_pt: float = Field(default=20, ge=8, le=72)
    page_width_mm: float = Field(default=210, ge=100, le=500)
    page_height_mm: float = Field(default=297, ge=100, le=500)
    margins: PageMargins = Field(default_factory=PageMargins)
    chars_per_page_min: int = Field(default=850, ge=1, le=10000)
    chars_per_page_max: int = Field(default=1000, ge=1, le=10000)
    tail_page_safety_margin_ratio_min: float = Field(default=0.10, ge=0, le=0.60)
    tail_page_safety_margin_ratio_max: float = Field(default=0.20, ge=0, le=0.60)

    @model_validator(mode="after")
    def sane_layout(self):
        if self.fixed_line_spacing_pt < self.font_size_pt:
            raise ValueError("Fixed line spacing must be at least the font size.")
        if self.chars_per_page_min > self.chars_per_page_max:
            raise ValueError("chars_per_page_min cannot exceed chars_per_page_max.")
        if self.tail_page_safety_margin_ratio_min > self.tail_page_safety_margin_ratio_max:
            raise ValueError("The tail-page safety margin range is inverted.")
        if self.margins.left_mm + self.margins.right_mm >= self.page_width_mm - 20:
            raise ValueError("Page margins leave too little usable width.")
        if self.margins.top_mm + self.margins.bottom_mm >= self.page_height_mm - 20:
            raise ValueError("Page margins leave too little usable height.")
        return self


class SampleClassification(str, Enum):
    CLASS_A_HANDWRITTEN = "class_a_handwritten"
    CLASS_B_FORMAT_REF = "class_b_format_ref"


class WritingSample(WritingWorkbenchModel):
    """Safe sample metadata; file bytes live only under the project-owned relative path."""

    id: SafeId
    classification: SampleClassification
    original_filename: str = Field(min_length=1, max_length=500)
    stored_relative_filename: str = Field(min_length=1, max_length=500)
    media_type: str = Field(min_length=1, max_length=200)
    extension: str = Field(min_length=2, max_length=17, pattern=r"^\.[A-Za-z0-9]+$")
    size_bytes: int = Field(gt=0)
    sha256: Sha256Hex
    uploaded_at: UtcIsoTimestamp

    @field_validator("original_filename")
    @classmethod
    def original_name_is_not_a_path(cls, value: str) -> str:
        if not value.strip() or "/" in value or "\\" in value or "\x00" in value:
            raise ValueError("Store only the original file name, not a path.")
        return value.strip()

    @field_validator("stored_relative_filename")
    @classmethod
    def stored_name_is_safe_relative_path(cls, value: str) -> str:
        path = PurePosixPath(value)
        if (
            value != str(path)
            or "\\" in value
            or "\x00" in value
            or path.is_absolute()
            or any(part in {"", ".", ".."} for part in path.parts)
            or ":" in path.parts[0]
        ):
            raise ValueError("Use a safe relative file name inside the writing project store.")
        return value

    @field_validator("extension")
    @classmethod
    def lowercase_extension(cls, value: str) -> str:
        return value.lower()

    @model_validator(mode="after")
    def extension_matches_storage(self):
        if PurePosixPath(self.stored_relative_filename).suffix.lower() != self.extension:
            raise ValueError("The stored file extension does not match its metadata.")
        if self.stored_relative_filename != f"{self.id}{self.extension}":
            raise ValueError("Schema v1 stores samples as '<sample id><extension>'.")
        return self


class WritingSourceRef(WritingWorkbenchModel):
    kind: Literal["course_material", "web_link"]
    library_id: LibraryId
    source_key: str = Field(min_length=1, max_length=1000)
    label: str = Field(default="", max_length=500)
    course_id: str | None = Field(default=None, max_length=200)
    version: str | None = Field(default=None, max_length=200)

    @field_validator("library_id", "source_key", "label", "course_id", "version")
    @classmethod
    def no_nul_characters(cls, value: str | None) -> str | None:
        if value is not None:
            _no_nul(value)
        return value


class DigestSourceType(str, Enum):
    ASSIGNMENT_PROMPT = "assignment_prompt"
    COURSE_SOURCE = "course_source"
    STUDY_LIBRARY_SOURCE = "study_library_source"
    CLASS_A_SAMPLE = "class_a_sample"
    CLASS_B_SAMPLE = "class_b_sample"
    SUPPLEMENTARY_MATERIAL = "supplementary_material"


class DigestSourceManifestEntry(WritingWorkbenchModel):
    source_id: SafeId
    source_type: DigestSourceType
    label: ShortText
    locator: str = Field(default="", max_length=1000)
    sha256: Sha256Hex | None = None
    truncated: bool = False

    @field_validator("locator")
    @classmethod
    def locator_is_not_absolute(cls, value: str) -> str:
        _no_nul(value)
        path = PurePosixPath(value)
        if path.is_absolute() or (len(value) > 1 and value[1] == ":"):
            raise ValueError(
                "Digest source locators must be stable relative keys, never absolute paths."
            )
        return value


class DigestOutlineItem(WritingWorkbenchModel):
    id: SafeId
    parent_id: SafeId | None = None
    position: int = Field(ge=0)
    title: ShortText
    summary: str = Field(default="", max_length=2000)
    source_ids: list[SafeId] = Field(default_factory=list, max_length=20)

    @field_validator("summary")
    @classmethod
    def summary_without_nul(cls, value: str) -> str:
        return _no_nul(value)


class PromptMappingEntry(WritingWorkbenchModel):
    prompt_excerpt: str = Field(min_length=1, max_length=2000)
    requirement: str = Field(min_length=1, max_length=2000)
    source_ids: list[SafeId] = Field(default_factory=list, max_length=20)
    outline_item_ids: list[SafeId] = Field(default_factory=list, max_length=20)

    @field_validator("prompt_excerpt", "requirement")
    @classmethod
    def prompt_mapping_text_without_nul(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Prompt mapping entries require text.")
        return _no_nul(value)


class SentenceLengthStatistics(WritingWorkbenchModel):
    sample_count: int = Field(ge=1, le=100000)
    minimum: float = Field(ge=0)
    maximum: float = Field(ge=0)
    mean: float = Field(ge=0)
    median: float = Field(ge=0)

    @model_validator(mode="after")
    def ordered_statistics(self):
        if self.minimum > self.maximum:
            raise ValueError("minimum cannot exceed maximum.")
        if not self.minimum <= self.mean <= self.maximum:
            raise ValueError("mean must lie inside the observed minimum/maximum range.")
        if not self.minimum <= self.median <= self.maximum:
            raise ValueError("median must lie inside the observed minimum/maximum range.")
        return self


class StyleEvidenceExcerpt(WritingWorkbenchModel):
    sample_id: SafeId
    excerpt: str = Field(min_length=1, max_length=500)
    note: str = Field(default="", max_length=500)

    @field_validator("excerpt", "note")
    @classmethod
    def evidence_text_without_nul(cls, value: str) -> str:
        return _no_nul(value)


class StyleProfileA(WritingWorkbenchModel):
    sentence_length: SentenceLengthStatistics
    paragraph_opening_traits: list[ShortText] = Field(default_factory=list, max_length=20)
    connective_habits: list[ShortText] = Field(default_factory=list, max_length=30)
    evidence_excerpts: list[StyleEvidenceExcerpt] = Field(default_factory=list, max_length=20)


class HeadingFormat(WritingWorkbenchModel):
    level: int = Field(ge=1, le=6)
    style_name: ShortText
    chinese_font_family: str | None = Field(default=None, max_length=120)
    western_font_family: str | None = Field(default=None, max_length=120)
    font_size_pt: float | None = Field(default=None, ge=6, le=36)
    fixed_line_spacing_pt: float | None = Field(default=None, ge=8, le=72)
    bold: bool | None = None
    alignment: Literal["left", "center", "right", "justified"] | None = None

    @model_validator(mode="after")
    def line_spacing_does_not_clip_font(self):
        if (
            self.font_size_pt is not None
            and self.fixed_line_spacing_pt is not None
            and self.fixed_line_spacing_pt < self.font_size_pt
        ):
            raise ValueError("Heading fixed line spacing must be at least its font size.")
        return self


class FormatSpecB(WritingWorkbenchModel):
    heading_styles: list[HeadingFormat] = Field(default_factory=list, max_length=12)
    body_chinese_font_family: str | None = Field(default=None, max_length=120)
    body_western_font_family: str | None = Field(default=None, max_length=120)
    body_font_size_pt: float | None = Field(default=None, ge=6, le=36)
    body_fixed_line_spacing_pt: float | None = Field(default=None, ge=8, le=72)
    margins: PageMargins | None = None
    footnote_convention: str = Field(default="", max_length=1000)

    @field_validator("footnote_convention")
    @classmethod
    def footnote_without_nul(cls, value: str) -> str:
        return _no_nul(value)


def _validate_outline(items: list[DigestOutlineItem], *, label: str) -> None:
    ids = [item.id for item in items]
    if len(ids) != len(set(ids)):
        raise ValueError(f"Duplicate item id in {label}.")
    known = set(ids)
    for item in items:
        if item.parent_id is not None and item.parent_id not in known:
            raise ValueError(f"A parent id in {label} does not refer to an outline item.")
        if item.parent_id == item.id:
            raise ValueError(f"An outline item in {label} cannot be its own parent.")


class WritingDigest(WritingWorkbenchModel):
    """Complete phase-01 digest artifact; absent source material means no digest, not a partial one."""

    source_manifest: list[DigestSourceManifestEntry] = Field(min_length=1, max_length=100)
    logic_outline: list[DigestOutlineItem] = Field(default_factory=list, max_length=200)
    knowledge_outline: list[DigestOutlineItem] = Field(default_factory=list, max_length=200)
    prompt_mapping: list[PromptMappingEntry] = Field(default_factory=list, max_length=100)
    style_profile_a: StyleProfileA | None = None
    format_spec_b: FormatSpecB
    warnings: list[ShortText] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def internally_consistent_digest(self):
        source_ids = [entry.source_id for entry in self.source_manifest]
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("Duplicate source id in the digest source manifest.")
        known_sources = set(source_ids)
        _validate_outline(self.logic_outline, label="the logic outline")
        _validate_outline(self.knowledge_outline, label="the knowledge outline")
        outline_ids = {item.id for item in [*self.logic_outline, *self.knowledge_outline]}
        for item in [*self.logic_outline, *self.knowledge_outline]:
            if any(source_id not in known_sources for source_id in item.source_ids):
                raise ValueError("An outline item refers to a source absent from the manifest.")
        for mapping in self.prompt_mapping:
            if any(source_id not in known_sources for source_id in mapping.source_ids):
                raise ValueError("A prompt mapping refers to a source absent from the manifest.")
            if any(item_id not in outline_ids for item_id in mapping.outline_item_ids):
                raise ValueError("A prompt mapping refers to an absent outline item.")
        return self


class BrainstormCardKind(str, Enum):
    TITLE = "title"
    STANCE = "stance"
    CASE_OR_SUBJECT = "case_or_subject"
    CONFLICT_CLOSURE = "conflict_closure"
    DISCIPLINE_FOCUS = "discipline_focus"
    EVIDENCE_METHOD = "evidence_method"


class BrainstormOption(WritingWorkbenchModel):
    id: SafeId
    text: str = Field(min_length=1, max_length=1000)
    detail: str = Field(default="", max_length=1000)

    @field_validator("text", "detail")
    @classmethod
    def option_text_without_nul(cls, value: str) -> str:
        return _no_nul(value)


class BrainstormDecision(WritingWorkbenchModel):
    selected_option_id: SafeId | None = None
    custom_text: str | None = Field(default=None, min_length=1, max_length=2000)

    @field_validator("custom_text")
    @classmethod
    def custom_text_without_nul(cls, value: str | None) -> str | None:
        if value is not None:
            if not value.strip():
                raise ValueError("Custom answers require text.")
            _no_nul(value)
        return value

    @model_validator(mode="after")
    def exactly_one_answer_form(self):
        if (self.selected_option_id is None) == (self.custom_text is None):
            raise ValueError("Choose exactly one option id or custom text.")
        return self


class BrainstormCard(WritingWorkbenchModel):
    id: SafeId
    kind: BrainstormCardKind
    prompt: str = Field(min_length=1, max_length=1000)
    options: list[BrainstormOption] = Field(min_length=2, max_length=4)
    recommended_option_id: SafeId
    recommendation_reason: str = Field(min_length=1, max_length=500)
    required: bool = True
    decision: BrainstormDecision | None = None

    @field_validator("prompt", "recommendation_reason")
    @classmethod
    def card_text_without_nul(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Brainstorm cards require text.")
        return _no_nul(value)

    @model_validator(mode="after")
    def options_and_decision_are_consistent(self):
        option_ids = [option.id for option in self.options]
        if len(option_ids) != len(set(option_ids)):
            raise ValueError("Duplicate option id in a brainstorm card.")
        known = set(option_ids)
        if self.recommended_option_id not in known:
            raise ValueError("recommended_option_id must refer to a real option.")
        if (
            self.decision is not None
            and self.decision.selected_option_id is not None
            and self.decision.selected_option_id not in known
        ):
            raise ValueError("selected_option_id must refer to a real option.")
        return self


class BudgetSectionKind(str, Enum):
    TITLE = "title"
    ABSTRACT = "abstract"
    BODY = "body"
    CONCLUSION = "conclusion"
    FOOTNOTE_REFERENCE_SHARE = "footnote_reference_share"
    OTHER = "other"


class SectionCharacterBudget(WritingWorkbenchModel):
    id: SafeId
    kind: BudgetSectionKind
    title: ShortText
    min_chars: int = Field(ge=0, le=1000000)
    max_chars: int = Field(ge=0, le=1000000)
    share_ratio: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def ordered_budget(self):
        if self.min_chars > self.max_chars:
            raise ValueError("min_chars cannot exceed max_chars.")
        return self


class ManualBudgetAdjustment(WritingWorkbenchModel):
    section_id: SafeId
    min_chars: int | None = Field(default=None, ge=0, le=1000000)
    max_chars: int | None = Field(default=None, ge=0, le=1000000)
    note: str = Field(default="", max_length=1000)
    adjusted_at: UtcIsoTimestamp = Field(default_factory=utc_now_iso)

    @model_validator(mode="after")
    def meaningful_adjustment(self):
        if self.min_chars is None and self.max_chars is None:
            raise ValueError("A manual adjustment records min_chars, max_chars, or both.")
        if (
            self.min_chars is not None
            and self.max_chars is not None
            and self.min_chars > self.max_chars
        ):
            raise ValueError("The manual adjustment range is inverted.")
        return self


class CrossPageWarning(WritingWorkbenchModel):
    code: ShortText
    message: ShortText
    section_id: SafeId | None = None


class CharacterBudget(WritingWorkbenchModel):
    target_pages: int = Field(ge=1, le=200)
    per_page_capacity_min: int = Field(ge=1, le=10000)
    per_page_capacity_max: int = Field(ge=1, le=10000)
    tail_page_safety_margin_ratio_min: float = Field(ge=0, le=0.60)
    tail_page_safety_margin_ratio_max: float = Field(ge=0, le=0.60)
    total_min_chars: int = Field(ge=1, le=2000000)
    total_max_chars: int = Field(ge=1, le=2000000)
    sections: list[SectionCharacterBudget] = Field(min_length=1, max_length=100)
    manual_adjustments: list[ManualBudgetAdjustment] = Field(default_factory=list, max_length=100)
    estimated_min_pages: float = Field(ge=0, le=1000)
    estimated_max_pages: float = Field(ge=0, le=1000)
    cross_page_warnings: list[CrossPageWarning] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def ordered_ranges_and_references(self):
        if self.per_page_capacity_min > self.per_page_capacity_max:
            raise ValueError("The per-page capacity range is inverted.")
        if self.tail_page_safety_margin_ratio_min > self.tail_page_safety_margin_ratio_max:
            raise ValueError("The tail-page safety margin ratio range is inverted.")
        if self.total_min_chars > self.total_max_chars:
            raise ValueError("The total character range is inverted.")
        if self.estimated_min_pages > self.estimated_max_pages:
            raise ValueError("The estimated page range is inverted.")
        section_ids = [section.id for section in self.sections]
        if len(section_ids) != len(set(section_ids)):
            raise ValueError("Duplicate section id in the character budget.")
        known_sections = set(section_ids)
        for adjustment in self.manual_adjustments:
            if adjustment.section_id is not None and adjustment.section_id not in known_sections:
                raise ValueError("A manual adjustment refers to an absent budget section.")
        for warning in self.cross_page_warnings:
            if warning.section_id is not None and warning.section_id not in known_sections:
                raise ValueError("A cross-page warning refers to an absent budget section.")
        return self


class VerificationState(str, Enum):
    NEEDS_HUMAN_CHECK = "needs_human_check"
    VERIFIED_PRIMARY = "verified_primary"
    SECONDARY_CITED = "secondary_cited"


class ChecklistSourceType(str, Enum):
    STATUTE = "statute"
    JUDGMENT_OR_CASE = "judgment_or_case"
    JOURNAL_ARTICLE = "journal_article"
    STANDARD = "standard"
    DATASET = "dataset"
    COURSE_MATERIAL = "course_material"
    FORMAT_REFERENCE = "format_reference"
    STUDENT_WORK = "student_work"
    OTHER = "other"


class VerificationMethod(str, Enum):
    LOCAL_PRIMARY = "local_primary"
    HUMAN_PRIMARY = "human_primary"


class PrimaryVerificationDetails(WritingWorkbenchModel):
    statute_version: str | None = Field(default=None, max_length=240)
    case_number: str | None = Field(default=None, max_length=240)
    court: str | None = Field(default=None, max_length=240)
    presiding_judge: str | None = Field(default=None, max_length=240)
    key_numbers: list[ShortText] = Field(default_factory=list, max_length=50)
    verbatim_excerpt: str | None = Field(default=None, max_length=4000)
    original_page_numbers: str | None = Field(default=None, max_length=240)
    standard_number: str | None = Field(default=None, max_length=240)
    original_data_reference: str | None = Field(default=None, max_length=1000)
    other_reference: str | None = Field(default=None, max_length=1000)

    @field_validator(
        "statute_version",
        "case_number",
        "court",
        "presiding_judge",
        "verbatim_excerpt",
        "original_page_numbers",
        "standard_number",
        "original_data_reference",
        "other_reference",
    )
    @classmethod
    def optional_details_are_nonempty_without_nul(cls, value: str | None) -> str | None:
        return _optional_bounded_text(value, label="Primary verification detail fields")


class WebSourceCandidate(WritingWorkbenchModel):
    id: SafeId
    title: ShortText
    url: str = Field(min_length=1, max_length=2000)
    snippet: str = Field(min_length=1, max_length=2000)

    @field_validator("url")
    @classmethod
    def url_is_absolute_web_url(cls, value: str) -> str:
        return _web_url(value)

    @field_validator("snippet")
    @classmethod
    def snippet_is_nonempty_without_nul(cls, value: str) -> str:
        return _required_bounded_text(value, label="Web source snippets")


class VerificationChecklistItem(WritingWorkbenchModel):
    id: SafeId
    owning_section_id: ShortText = Field(
        description="Stable budget section id that owns this checklist item."
    )
    source_type: ChecklistSourceType
    element: ShortText
    state: VerificationState = VerificationState.NEEDS_HUMAN_CHECK
    oral_defense_notes: str = Field(default="", max_length=4000)
    source_ids: list[SafeId] = Field(default_factory=list, max_length=100)
    candidate_excerpt: str = Field(default="", max_length=4000)
    locator: str | None = Field(default=None, max_length=1000)
    verified_excerpt: str | None = Field(default=None, max_length=4000)
    verification_method: VerificationMethod | None = None
    primary_details: PrimaryVerificationDetails | None = None
    secondary_source_note: str | None = Field(default=None, max_length=2000)
    web_candidates: list[WebSourceCandidate] = Field(default_factory=list, max_length=20)

    @field_validator("oral_defense_notes", "candidate_excerpt")
    @classmethod
    def defense_notes_without_nul(cls, value: str) -> str:
        return _no_nul(value)

    @field_validator("locator", "verified_excerpt", "secondary_source_note")
    @classmethod
    def optional_evidence_is_nonempty_without_nul(cls, value: str | None) -> str | None:
        return _optional_bounded_text(value, label="Verification evidence fields")

    @model_validator(mode="after")
    def web_candidate_ids_are_unique(self):
        if len(self.source_ids) != len(set(self.source_ids)):
            raise ValueError("Duplicate source id in a checklist item.")
        candidate_ids = [candidate.id for candidate in self.web_candidates]
        if len(candidate_ids) != len(set(candidate_ids)):
            raise ValueError("Duplicate web source candidate id in a checklist item.")
        return self


class BudgetStatus(str, Enum):
    WITHIN = "within"
    UNDER = "under"
    OVER = "over"


class CitationKind(str, Enum):
    PRIMARY = "primary"
    SECONDARY = "secondary"


class FootnoteEntry(WritingWorkbenchModel):
    id: SafeId
    number: int = Field(gt=0, le=100000)
    text: str = Field(min_length=1, max_length=4000)
    checklist_item_id: SafeId | None = None
    citation_kind: CitationKind

    @field_validator("text")
    @classmethod
    def footnote_text_is_nonempty_without_nul(cls, value: str) -> str:
        return _required_bounded_text(value, label="Footnote text")


class SectionDraft(WritingWorkbenchModel):
    section_id: SafeId
    title: ShortText
    markdown: DraftMarkdown
    char_count: int = Field(ge=0, le=1000000)
    budget_min_chars: int = Field(ge=0, le=1000000)
    budget_max_chars: int = Field(ge=0, le=1000000)
    budget_status: BudgetStatus
    footnote_ids: list[SafeId] = Field(default_factory=list, max_length=500)
    updated_at: UtcIsoTimestamp = Field(default_factory=utc_now_iso)

    @model_validator(mode="after")
    def budget_and_footnotes_are_consistent(self):
        if self.budget_min_chars > self.budget_max_chars:
            raise ValueError("The section draft budget range is inverted.")
        expected_status = BudgetStatus.WITHIN
        if self.char_count < self.budget_min_chars:
            expected_status = BudgetStatus.UNDER
        elif self.char_count > self.budget_max_chars:
            expected_status = BudgetStatus.OVER
        if self.budget_status != expected_status:
            raise ValueError("budget_status must match char_count and the budget range.")
        footnote_ids = list(self.footnote_ids)
        if len(footnote_ids) != len(set(footnote_ids)):
            raise ValueError("Duplicate footnote id in a section draft.")
        return self


_NonNegativeReportCount = Annotated[int, Field(ge=0, le=100000)]


class FootnoteConsistencyReport(WritingWorkbenchModel):
    orphan_anchors: list[ShortText] = Field(default_factory=list, max_length=500)
    unused_footnotes: list[SafeId] = Field(default_factory=list, max_length=500)
    empty_footnotes: list[SafeId] = Field(default_factory=list, max_length=500)
    duplicate_footnotes: list[SafeId] = Field(default_factory=list, max_length=500)
    per_section_distribution: dict[SafeId, _NonNegativeReportCount] = Field(
        default_factory=dict,
        max_length=100,
    )
    valid: bool = True

    @model_validator(mode="after")
    def report_valid_flag_matches_findings(self):
        has_findings = any(
            (
                self.orphan_anchors,
                self.unused_footnotes,
                self.empty_footnotes,
                self.duplicate_footnotes,
            )
        )
        if has_findings and self.valid:
            raise ValueError("valid must be false when footnote consistency findings exist.")
        if not has_findings and not self.valid:
            raise ValueError("valid must be true when no footnote consistency findings exist.")
        return self


class StyleScanCategory(str, Enum):
    META_NARRATION = "meta_narration"
    SYMMETRIC_CLICHE = "symmetric_cliche"
    COLLOQUIAL_REDLINE = "colloquial_redline"


class StyleScanFinding(WritingWorkbenchModel):
    section_id: SafeId
    paragraph_index: int = Field(ge=0, le=100000)
    category: StyleScanCategory
    pattern: str = Field(min_length=1, max_length=500)
    matched_text: str = Field(min_length=1, max_length=2000)
    suggestion: str = Field(min_length=1, max_length=2000)

    @field_validator("pattern", "matched_text", "suggestion")
    @classmethod
    def finding_text_is_nonempty_without_nul(cls, value: str) -> str:
        return _required_bounded_text(value, label="Style scan finding fields")


class DriftWarningCategory(str, Enum):
    FOOTNOTE_DRIFT = "footnote_drift"
    FACT_DRIFT = "fact_drift"
    COLLOQUIAL_INTRODUCED = "colloquial_introduced"


class DriftWarning(WritingWorkbenchModel):
    category: DriftWarningCategory
    message: str = Field(min_length=1, max_length=1000)
    expected: str | None = Field(default=None, max_length=2000)
    actual: str | None = Field(default=None, max_length=2000)

    @field_validator("message")
    @classmethod
    def message_is_nonempty_without_nul(cls, value: str) -> str:
        return _required_bounded_text(value, label="Drift warning messages")

    @field_validator("expected", "actual")
    @classmethod
    def optional_drift_text_is_nonempty_without_nul(cls, value: str | None) -> str | None:
        return _optional_bounded_text(value, label="Drift warning evidence")


class PolishDecisionState(str, Enum):
    PENDING = "pending"
    ACCEPT = "accept"
    REJECT = "reject"
    EDIT = "edit"


class PolishedParagraph(WritingWorkbenchModel):
    section_id: SafeId
    paragraph_index: int = Field(ge=0, le=100000)
    original_text: str = Field(min_length=1, max_length=20000)
    polished_text: str = Field(min_length=1, max_length=20000)
    diff_text: str = Field(max_length=50000)
    drift_warnings: list[DriftWarning] = Field(default_factory=list, max_length=50)
    decision: PolishDecisionState = PolishDecisionState.PENDING
    edited_text: str | None = Field(default=None, max_length=20000)

    @field_validator("original_text", "polished_text")
    @classmethod
    def paragraph_text_is_nonempty_without_nul(cls, value: str) -> str:
        return _required_bounded_text(value, label="Polished paragraph text")

    @field_validator("diff_text")
    @classmethod
    def diff_text_without_nul(cls, value: str) -> str:
        return _no_nul(value)

    @field_validator("edited_text")
    @classmethod
    def edited_text_is_nonempty_without_nul(cls, value: str | None) -> str | None:
        return _optional_bounded_text(value, label="edited_text")

    @model_validator(mode="after")
    def edit_decision_matches_edited_text(self):
        if self.decision == PolishDecisionState.EDIT and self.edited_text is None:
            raise ValueError("edited_text is required when the polish decision is edit.")
        if self.decision != PolishDecisionState.EDIT and self.edited_text is not None:
            raise ValueError("edited_text is allowed only when the polish decision is edit.")
        return self


class VoiceClarityPolishRun(WritingWorkbenchModel):
    created_at: UtcIsoTimestamp = Field(default_factory=utc_now_iso)
    anchored_to_class_a: bool
    findings: list[StyleScanFinding] = Field(default_factory=list, max_length=1000)
    paragraphs: list[PolishedParagraph] = Field(default_factory=list, max_length=1000)
    stale: bool = False
    stale_reason: str | None = Field(default=None, max_length=1000)

    @field_validator("stale_reason")
    @classmethod
    def stale_reason_is_nonempty_without_nul(cls, value: str | None) -> str | None:
        return _optional_bounded_text(value, label="stale_reason")

    @model_validator(mode="after")
    def stale_metadata_and_paragraph_identities_are_consistent(self):
        if self.stale and self.stale_reason is None:
            raise ValueError("stale_reason is required when the polish run is stale.")
        if not self.stale and self.stale_reason is not None:
            raise ValueError("stale_reason is allowed only when the polish run is stale.")
        identities = [
            (paragraph.section_id, paragraph.paragraph_index) for paragraph in self.paragraphs
        ]
        if len(identities) != len(set(identities)):
            raise ValueError("Duplicate polished paragraph identity in the polish run.")
        return self


class DocxExportRecord(WritingWorkbenchModel):
    """Metadata for the fixed workspace-local DOCX artifact; paths are never persisted."""

    docx_sha256: Sha256Hex
    content_fingerprint: Sha256Hex = Field(
        description="SHA-256 of the canonical UTF-8 Markdown assembled by assemble_full_markdown."
    )
    built_at: UtcIsoTimestamp
    polish_applied: bool
    stale: bool = False
    stale_reason: str | None = Field(default=None, max_length=1000)

    @field_validator("stale_reason")
    @classmethod
    def export_stale_reason_is_nonempty_without_nul(cls, value: str | None) -> str | None:
        return _optional_bounded_text(value, label="stale_reason")

    @model_validator(mode="after")
    def export_stale_metadata_is_coherent(self):
        if self.stale and self.stale_reason is None:
            raise ValueError("stale_reason is required when the docx export is stale.")
        if not self.stale and self.stale_reason is not None:
            raise ValueError("stale_reason is allowed only when the docx export is stale.")
        return self


class LayoutMeasurementMode(str, Enum):
    LIBREOFFICE_MEASURED = "libreoffice_measured"
    WORD_PDF_MEASURED = "word_pdf_measured"
    ESTIMATED_ONLY = "estimated_only"


class TailPageMarginStatus(str, Enum):
    WITHIN_TARGET = "within_target"
    TOO_TIGHT_OVERFLOW_RISK = "too_tight_overflow_risk"
    TOO_SPARSE = "too_sparse"


class ShortTailLineEntry(WritingWorkbenchModel):
    """One measured short final line, with best-effort mapping back to draft structure."""

    page_number: int = Field(ge=1, le=10000)
    line_text: str = Field(min_length=1, max_length=1000)
    char_count: int = Field(ge=1, le=10000)
    width_ratio: float = Field(ge=0, le=1)
    section_id: SafeId | None = None
    paragraph_index: int | None = Field(default=None, ge=0, le=100000)

    @field_validator("line_text")
    @classmethod
    def line_text_is_nonempty_without_nul(cls, value: str) -> str:
        return _required_bounded_text(value, label="Short tail line text")

    @model_validator(mode="after")
    def short_tail_line_is_coherent(self):
        if self.char_count != len(self.line_text):
            raise ValueError("char_count must equal the exact line_text length.")
        if self.paragraph_index is not None and self.section_id is None:
            raise ValueError("section_id is required when paragraph_index is present.")
        return self


class LayoutMeasurementRecord(WritingWorkbenchModel):
    """Small persisted summary of the latest honest layout measurement."""

    mode: LayoutMeasurementMode
    actual_pages: int = Field(ge=1, le=10000)
    target_pages: int = Field(ge=1, le=200)
    page_delta: int = Field(ge=-200, le=10000)
    target_font_matched: bool
    font_substitution_warning: str | None = Field(default=None, max_length=1000)
    tail_page_margin_ratio: float = Field(ge=0, le=1)
    tail_page_margin_status: TailPageMarginStatus
    unavailable_reason: str | None = Field(default=None, max_length=1000)
    measured_pdf_sha256: Sha256Hex | None = None
    content_fingerprint: Sha256Hex = Field(
        description="SHA-256 of the canonical UTF-8 Markdown assembled by assemble_full_markdown."
    )
    measured_at: UtcIsoTimestamp
    stale: bool = False
    stale_reason: str | None = Field(default=None, max_length=1000)

    @field_validator("font_substitution_warning", "unavailable_reason", "stale_reason")
    @classmethod
    def measurement_optional_text_is_nonempty_without_nul(cls, value: str | None) -> str | None:
        return _optional_bounded_text(value, label="Layout measurement text fields")

    @model_validator(mode="after")
    def measurement_summary_is_coherent(self):
        if self.page_delta != self.actual_pages - self.target_pages:
            raise ValueError("page_delta must equal actual_pages minus target_pages.")
        if self.target_font_matched and self.font_substitution_warning is not None:
            raise ValueError("font_substitution_warning is allowed only when fonts do not match.")
        if not self.target_font_matched and self.font_substitution_warning is None:
            raise ValueError("font_substitution_warning is required when fonts do not match.")
        if self.mode == LayoutMeasurementMode.ESTIMATED_ONLY:
            if self.target_font_matched:
                raise ValueError("An estimated-only measurement cannot claim a target font match.")
            if self.unavailable_reason is None:
                raise ValueError("unavailable_reason is required for estimated-only measurement.")
            if self.measured_pdf_sha256 is not None:
                raise ValueError("measured_pdf_sha256 is allowed only for measured PDF reports.")
        else:
            if self.unavailable_reason is not None:
                raise ValueError(
                    "unavailable_reason is allowed only for estimated-only measurement."
                )
            if self.measured_pdf_sha256 is None:
                raise ValueError("measured_pdf_sha256 is required for measured PDF reports.")
        if self.stale and self.stale_reason is None:
            raise ValueError("stale_reason is required when the layout measurement is stale.")
        if not self.stale and self.stale_reason is not None:
            raise ValueError("stale_reason is allowed only when the layout measurement is stale.")
        return self


class LayoutMeasurementReport(LayoutMeasurementRecord):
    """Full measurement report; only the fixed-size base record is persisted."""

    embedded_fonts: list[ShortText] = Field(default_factory=list, max_length=100)
    short_tail_lines: list[ShortTailLineEntry] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def measurement_details_are_coherent(self):
        if len(self.embedded_fonts) != len(set(self.embedded_fonts)):
            raise ValueError("Duplicate embedded font name in the measurement report.")
        if self.mode == LayoutMeasurementMode.ESTIMATED_ONLY and (
            self.embedded_fonts or self.short_tail_lines
        ):
            raise ValueError(
                "estimated-only measurement cannot include measured font or line details."
            )
        return self

    def to_record(self) -> LayoutMeasurementRecord:
        """Return the small persisted summary without page/font detail lists."""

        return LayoutMeasurementRecord.model_validate(
            self.model_dump(include=set(LayoutMeasurementRecord.model_fields))
        )


class TargetedRevisionProposal(WritingWorkbenchModel):
    """Persisted exact-target revision proposal with freshness and drift evidence."""

    proposal_id: SafeId
    section_id: SafeId
    paragraph_index: int = Field(ge=0, le=100000)
    target_excerpt: str = Field(min_length=1, max_length=20000)
    occurrence_index: int = Field(default=0, ge=0, le=10000)
    instruction: str = Field(min_length=1, max_length=4000)
    revised_text: str = Field(max_length=20000)
    original_chars: int = Field(ge=1, le=20000)
    revised_chars: int = Field(ge=0, le=20000)
    char_delta: int = Field(ge=-20000, le=20000)
    char_tolerance: int = Field(ge=0, le=20000)
    within_tolerance: bool
    footnote_drift: list[DriftWarning] = Field(default_factory=list, max_length=50)
    colloquial_warnings: list[DriftWarning] = Field(default_factory=list, max_length=50)
    source_content_fingerprint: Sha256Hex = Field(
        description="Canonical assembled-Markdown content fingerprint captured when the proposal was created."
    )
    created_at: UtcIsoTimestamp = Field(default_factory=utc_now_iso)

    @field_validator("target_excerpt", "instruction")
    @classmethod
    def revision_input_is_nonempty_without_nul(cls, value: str) -> str:
        return _required_bounded_text(value, label="Targeted revision input fields")

    @field_validator("revised_text")
    @classmethod
    def revised_text_without_nul(cls, value: str) -> str:
        return _no_nul(value)

    @model_validator(mode="after")
    def revision_counts_and_warnings_are_coherent(self):
        if self.original_chars != len(self.target_excerpt):
            raise ValueError("original_chars must equal the exact target_excerpt length.")
        if self.revised_chars != len(self.revised_text):
            raise ValueError("revised_chars must equal the exact revised_text length.")
        if self.char_delta != self.revised_chars - self.original_chars:
            raise ValueError("char_delta must equal revised_chars minus original_chars.")
        if self.within_tolerance != (abs(self.char_delta) <= self.char_tolerance):
            raise ValueError("within_tolerance must match char_delta and char_tolerance.")
        if any(
            warning.category != DriftWarningCategory.FOOTNOTE_DRIFT
            for warning in self.footnote_drift
        ):
            raise ValueError("footnote_drift entries must use the footnote_drift category.")
        if any(
            warning.category != DriftWarningCategory.COLLOQUIAL_INTRODUCED
            for warning in self.colloquial_warnings
        ):
            raise ValueError(
                "colloquial_warnings entries must use the colloquial_introduced category."
            )
        return self


class RevisionSnapshot(WritingWorkbenchModel):
    """Full-section before/after data needed for exact targeted-revision rollback."""

    snapshot_id: SafeId
    proposal_id: SafeId
    section_id: SafeId
    paragraph_index: int = Field(ge=0, le=100000)
    before_markdown: DraftMarkdown
    after_markdown: DraftMarkdown
    before_markdown_sha256: Sha256Hex
    after_markdown_sha256: Sha256Hex
    created_at: UtcIsoTimestamp = Field(default_factory=utc_now_iso)
    rolled_back_at: UtcIsoTimestamp | None = None

    @model_validator(mode="after")
    def snapshot_fingerprints_and_timestamps_are_coherent(self):
        if self.before_markdown_sha256 != _sha256_text(self.before_markdown):
            raise ValueError("before_markdown_sha256 must be the UTF-8 SHA-256 of before_markdown.")
        if self.after_markdown_sha256 != _sha256_text(self.after_markdown):
            raise ValueError("after_markdown_sha256 must be the UTF-8 SHA-256 of after_markdown.")
        if self.rolled_back_at is not None and datetime.fromisoformat(
            self.rolled_back_at
        ) < datetime.fromisoformat(self.created_at):
            raise ValueError("rolled_back_at cannot precede created_at.")
        return self


class WritingProject(WritingWorkbenchModel):
    """Persisted root for ``<workspace>/writing-projects/<task_id>.json``."""

    schema_version: Literal[1] = 1
    task_id: TaskId
    workspace_id: WorkspaceId
    library_id: LibraryId | None = Field(
        default=None,
        description="Study library this writing project was created from; selected sources may span libraries.",
    )
    phase: WritingPhase = WritingPhase.PHASE_01_DIGEST
    gates: dict[GateId, GateRecord] = Field(default_factory=default_gates)
    discipline_preset: DisciplinePresetId = DisciplinePresetId.GENERAL_ACADEMIC
    layout: LayoutSpec = Field(default_factory=LayoutSpec)
    target_pages: int = Field(default=10, ge=1, le=200)
    assignment_prompt: LongText = ""
    selected_sources: list[WritingSourceRef] = Field(default_factory=list, max_length=100)
    samples: list[WritingSample] = Field(default_factory=list, max_length=20)
    digest: WritingDigest | None = None
    brainstorm_cards: list[BrainstormCard] = Field(default_factory=list, max_length=8)
    budget: CharacterBudget | None = None
    checklist: list[VerificationChecklistItem] = Field(default_factory=list, max_length=300)
    section_drafts: list[SectionDraft] = Field(default_factory=list, max_length=100)
    footnotes: list[FootnoteEntry] = Field(default_factory=list, max_length=1000)
    polish_run: VoiceClarityPolishRun | None = None
    docx_export: DocxExportRecord | None = None
    layout_measurement: LayoutMeasurementRecord | None = None
    revision_proposals: list[TargetedRevisionProposal] = Field(default_factory=list, max_length=100)
    revision_history: list[RevisionSnapshot] = Field(default_factory=list, max_length=100)
    created_at: UtcIsoTimestamp = Field(default_factory=utc_now_iso)
    updated_at: UtcIsoTimestamp = Field(default_factory=utc_now_iso)

    @model_validator(mode="before")
    @classmethod
    def migrate_legacy_checklist_section_owner(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        checklist = data.get("checklist")
        if not isinstance(checklist, list):
            return data
        has_legacy_owner = any(
            isinstance(item, dict) and "owning_section" in item and "owning_section_id" not in item
            for item in checklist
        )
        if not has_legacy_owner:
            return data

        migrated = dict(data)
        migrated_rows = []
        section_ids: set[str] = set()
        ids_by_title: dict[str, list[str]] = {}
        budget = data.get("budget")
        if isinstance(budget, dict) and isinstance(budget.get("sections"), list):
            for section in budget["sections"]:
                if not isinstance(section, dict):
                    continue
                section_id = section.get("id")
                title = section.get("title")
                if isinstance(section_id, str):
                    section_ids.add(section_id)
                    if isinstance(title, str):
                        ids_by_title.setdefault(title, []).append(section_id)

        for item in checklist:
            if not (
                isinstance(item, dict)
                and "owning_section" in item
                and "owning_section_id" not in item
            ):
                migrated_rows.append(item)
                continue
            migrated_item = dict(item)
            legacy_owner = migrated_item.pop("owning_section")
            if isinstance(legacy_owner, str) and legacy_owner in section_ids:
                migrated_item["owning_section_id"] = legacy_owner
            elif isinstance(legacy_owner, str) and len(ids_by_title.get(legacy_owner, [])) == 1:
                migrated_item["owning_section_id"] = ids_by_title[legacy_owner][0]
            else:
                migrated_item["owning_section_id"] = legacy_owner
            migrated_rows.append(migrated_item)
        migrated["checklist"] = migrated_rows
        return migrated

    @model_validator(mode="after")
    def internally_consistent_project(self):
        if set(self.gates) != set(GateId):
            raise ValueError("A writing project requires exactly gate1, gate2 and gate3.")
        for gate_id, gate in self.gates.items():
            if gate.id != gate_id:
                raise ValueError("A gate record id does not match its key.")
        stored_filenames = [sample.stored_relative_filename for sample in self.samples]
        if len(stored_filenames) != len(set(stored_filenames)):
            raise ValueError("Duplicate stored sample filename in the writing project.")
        sample_ids = [sample.id for sample in self.samples]
        if len(sample_ids) != len(set(sample_ids)):
            raise ValueError("Duplicate sample id in the writing project.")
        card_ids = [card.id for card in self.brainstorm_cards]
        if len(card_ids) != len(set(card_ids)):
            raise ValueError("Duplicate brainstorm card id in the writing project.")
        checklist_ids = [item.id for item in self.checklist]
        if len(checklist_ids) != len(set(checklist_ids)):
            raise ValueError("Duplicate checklist item id in the writing project.")
        if self.digest is not None:
            digest_source_ids = {entry.source_id for entry in self.digest.source_manifest}
            for item in self.checklist:
                if any(source_id not in digest_source_ids for source_id in item.source_ids):
                    raise ValueError(
                        "A checklist item refers to a source absent from the digest manifest."
                    )

        section_ids = [draft.section_id for draft in self.section_drafts]
        if len(section_ids) != len(set(section_ids)):
            raise ValueError("Duplicate section draft id in the writing project.")
        if self.budget is not None:
            budget_section_ids = {section.id for section in self.budget.sections}
            if any(section_id not in budget_section_ids for section_id in section_ids):
                raise ValueError("A section draft refers to an absent budget section.")
            if any(item.owning_section_id not in budget_section_ids for item in self.checklist):
                raise ValueError("A checklist item refers to an absent budget section.")
        elif self.checklist:
            raise ValueError("A verification checklist requires a character budget.")

        footnote_ids = [footnote.id for footnote in self.footnotes]
        if len(footnote_ids) != len(set(footnote_ids)):
            raise ValueError("Duplicate footnote id in the writing project.")
        footnote_numbers = [footnote.number for footnote in self.footnotes]
        if len(footnote_numbers) != len(set(footnote_numbers)):
            raise ValueError("Duplicate footnote number in the writing project.")
        known_footnote_ids = set(footnote_ids)
        for draft in self.section_drafts:
            if any(footnote_id not in known_footnote_ids for footnote_id in draft.footnote_ids):
                raise ValueError("A section draft refers to an unknown footnote.")
        known_checklist_ids = set(checklist_ids)
        for footnote in self.footnotes:
            if (
                footnote.checklist_item_id is not None
                and footnote.checklist_item_id not in known_checklist_ids
            ):
                raise ValueError("A footnote refers to an unknown checklist item.")

        if (
            self.docx_export is not None
            and self.layout_measurement is not None
            and not self.docx_export.stale
            and not self.layout_measurement.stale
            and self.docx_export.content_fingerprint != self.layout_measurement.content_fingerprint
        ):
            raise ValueError(
                "A fresh layout measurement must match the fresh docx export content fingerprint."
            )

        proposal_ids = [proposal.proposal_id for proposal in self.revision_proposals]
        if len(proposal_ids) != len(set(proposal_ids)):
            raise ValueError("Duplicate targeted revision proposal id in the writing project.")
        proposals_by_id = {proposal.proposal_id: proposal for proposal in self.revision_proposals}
        snapshot_ids = [snapshot.snapshot_id for snapshot in self.revision_history]
        if len(snapshot_ids) != len(set(snapshot_ids)):
            raise ValueError("Duplicate revision snapshot id in the writing project.")
        for snapshot in self.revision_history:
            proposal = proposals_by_id.get(snapshot.proposal_id)
            if proposal is None:
                raise ValueError(
                    "A revision snapshot refers to an unknown targeted revision proposal."
                )
            if (
                snapshot.section_id != proposal.section_id
                or snapshot.paragraph_index != proposal.paragraph_index
            ):
                raise ValueError("A revision snapshot does not match its proposal target identity.")
        return self


class CreateFromLibraryRequest(WritingWorkbenchModel):
    workspace_id: WorkspaceId
    library_id: LibraryId
    task_id: TaskId | None = None
    assignment_prompt: RequiredLongText
    target_pages: int = Field(default=10, ge=1, le=200)
    discipline_preset: DisciplinePresetId = DisciplinePresetId.GENERAL_ACADEMIC
    layout: LayoutSpec | None = None
    selected_sources: list[WritingSourceRef] = Field(default_factory=list, max_length=100)


class CreateFromLibraryResponse(WritingWorkbenchModel):
    project: WritingProject
    created: bool = True


class InitWritingProjectRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    library_id: LibraryId | None = None
    assignment_prompt: RequiredLongText
    target_pages: int = Field(default=10, ge=1, le=200)
    discipline_preset: DisciplinePresetId = DisciplinePresetId.GENERAL_ACADEMIC
    layout: LayoutSpec | None = None
    selected_sources: list[WritingSourceRef] = Field(default_factory=list, max_length=100)


class InitWritingProjectResponse(WritingWorkbenchModel):
    project: WritingProject
    created: bool


class ReadWritingProjectRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId


class WritingProjectResponse(WritingWorkbenchModel):
    project: WritingProject


class ReadWritingProjectResponse(WritingProjectResponse):
    """Read response kept as a separate wire contract even though it currently wraps only the project."""


class PatchWritingProjectConfigRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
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
        if not mutable.intersection(self.model_fields_set):
            raise ValueError("Patch at least one writing project configuration field.")
        return self


class PatchWritingProjectConfigResponse(WritingWorkbenchModel):
    project: WritingProject


class SupplementaryMaterialInput(WritingWorkbenchModel):
    label: ShortText
    text: RequiredLongText


class WritingDigestRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp
    supplementary_materials: list[SupplementaryMaterialInput] = Field(
        default_factory=list,
        max_length=20,
    )


class WritingDigestResponse(WritingWorkbenchModel):
    project: WritingProject
    digest: WritingDigest


class WritingBrainstormRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp


class WritingBrainstormResponse(WritingWorkbenchModel):
    project: WritingProject
    cards: list[BrainstormCard] = Field(min_length=1, max_length=8)


class BrainstormDecisionSubmission(WritingWorkbenchModel):
    card_id: SafeId
    selected_option_id: SafeId | None = None
    custom_text: str | None = Field(default=None, min_length=1, max_length=2000)

    @field_validator("custom_text")
    @classmethod
    def submitted_custom_text_without_nul(cls, value: str | None) -> str | None:
        if value is not None:
            if not value.strip():
                raise ValueError("Custom answers require text.")
            _no_nul(value)
        return value

    @model_validator(mode="after")
    def exactly_one_submitted_answer(self):
        if (self.selected_option_id is None) == (self.custom_text is None):
            raise ValueError("Choose exactly one option id or custom text.")
        return self


class SaveBrainstormDecisionsRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp
    decisions: list[BrainstormDecisionSubmission] = Field(min_length=1, max_length=8)
    budget_adjustments: list[ManualBudgetAdjustment] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def one_decision_per_card(self):
        card_ids = [decision.card_id for decision in self.decisions]
        if len(card_ids) != len(set(card_ids)):
            raise ValueError("Only one decision can be saved per brainstorm card.")
        return self


class SaveBrainstormDecisionsResponse(WritingWorkbenchModel):
    project: WritingProject


class LockGate1Request(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp
    confirmed: bool = Field(
        description="Explicit student confirmation; gate1 locking is permitted only when true."
    )


class LockGate1Response(WritingWorkbenchModel):
    project: WritingProject
    gate: GateRecord
    locked: bool
    missing_reasons: list[GateMissingReason] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def gate1_result_is_consistent(self):
        if self.gate.id != GateId.GATE1:
            raise ValueError("LockGate1Response requires the gate1 record.")
        if self.locked != (self.gate.state == GateState.LOCKED):
            raise ValueError("locked must match the gate1 state.")
        return self


class UnlockGate1Request(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp
    reason: str = Field(default="", max_length=1000)

    @field_validator("reason")
    @classmethod
    def unlock_reason_without_nul(cls, value: str) -> str:
        return _no_nul(value)


class UnlockGate1Response(WritingWorkbenchModel):
    project: WritingProject
    gate: GateRecord
    downstream_state: GateDownstreamState = GateDownstreamState.NEEDS_REFRESH

    @model_validator(mode="after")
    def gate1_unlock_is_consistent(self):
        if self.gate.id != GateId.GATE1:
            raise ValueError("UnlockGate1Response requires the gate1 record.")
        if self.gate.downstream_state != self.downstream_state:
            raise ValueError("downstream_state must match the gate1 record.")
        return self


class AutoVerifyChecklistRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp
    allow_web_search: bool = False
    item_ids: list[SafeId] | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def item_ids_are_unique_when_scoped(self):
        if self.item_ids is not None:
            if len(self.item_ids) != len(set(self.item_ids)):
                raise ValueError("Duplicate checklist item id in item_ids.")
        return self


class AutoVerificationCoverage(WritingWorkbenchModel):
    complete: bool
    segment_limit: int = Field(ge=1, le=1000)
    segment_character_limit: int = Field(ge=1, le=100000)
    total_segment_count: int = Field(ge=0, le=100000)
    included_segment_count: int = Field(ge=0, le=100000)
    omitted_segment_count: int = Field(ge=0, le=100000)
    truncated_segment_count: int = Field(ge=0, le=100000)
    items_excluded_by_segment_limit: int = Field(ge=0, le=300)
    items_partially_covered_by_segment_limit: int = Field(ge=0, le=300)
    items_without_source_segments: int = Field(ge=0, le=300)


class AutoVerifyChecklistResponse(WritingWorkbenchModel):
    project: WritingProject
    items: list[VerificationChecklistItem] = Field(default_factory=list, max_length=300)
    coverage: AutoVerificationCoverage


class UpdateChecklistItemRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp
    item_id: SafeId
    target_state: VerificationState
    locator: str | None = Field(default=None, max_length=1000)
    verified_excerpt: str | None = Field(default=None, max_length=4000)
    verification_method: VerificationMethod | None = None
    primary_details: PrimaryVerificationDetails | None = None
    secondary_source_note: str | None = Field(default=None, max_length=2000)
    web_candidates: list[WebSourceCandidate] | None = Field(default=None, max_length=20)
    secondary_confirmed: bool = False

    @field_validator("locator", "verified_excerpt", "secondary_source_note")
    @classmethod
    def optional_update_evidence_is_nonempty_without_nul(cls, value: str | None) -> str | None:
        return _optional_bounded_text(value, label="Verification evidence fields")

    @model_validator(mode="after")
    def web_candidate_ids_are_unique_when_submitted(self):
        if self.web_candidates is not None:
            candidate_ids = [candidate.id for candidate in self.web_candidates]
            if len(candidate_ids) != len(set(candidate_ids)):
                raise ValueError("Duplicate web source candidate id in web_candidates.")
        return self


class UpdateChecklistItemResponse(WritingWorkbenchModel):
    project: WritingProject
    item: VerificationChecklistItem


class GenerateSectionDraftsRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp
    section_ids: list[SafeId] | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def section_ids_are_unique_when_scoped(self):
        if self.section_ids is not None and len(self.section_ids) != len(set(self.section_ids)):
            raise ValueError("Duplicate section id in section_ids.")
        return self


class GenerateSectionDraftsResponse(WritingWorkbenchModel):
    project: WritingProject
    drafts: list[SectionDraft] = Field(default_factory=list, max_length=100)
    footnote_report: FootnoteConsistencyReport


class UpdateSectionDraftRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp
    section_id: SafeId
    markdown: DraftMarkdown
    footnotes: list[FootnoteEntry] = Field(max_length=500)

    @model_validator(mode="after")
    def replacement_footnotes_are_unique(self):
        footnote_ids = [footnote.id for footnote in self.footnotes]
        if len(footnote_ids) != len(set(footnote_ids)):
            raise ValueError("Duplicate footnote id in the section replacement.")
        footnote_numbers = [footnote.number for footnote in self.footnotes]
        if len(footnote_numbers) != len(set(footnote_numbers)):
            raise ValueError("Duplicate footnote number in the section replacement.")
        return self


class UpdateSectionDraftResponse(WritingWorkbenchModel):
    project: WritingProject
    draft: SectionDraft
    footnote_report: FootnoteConsistencyReport


class LockGate2Request(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp
    confirmed: bool = Field(
        description="Explicit student confirmation; gate2 locking is permitted only when true."
    )


class LockGate2Response(WritingWorkbenchModel):
    project: WritingProject
    gate: GateRecord
    locked: bool
    missing_reasons: list[GateMissingReason] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def gate2_result_is_consistent(self):
        if self.gate.id != GateId.GATE2:
            raise ValueError("LockGate2Response requires the gate2 record.")
        if self.locked != (self.gate.state == GateState.LOCKED):
            raise ValueError("locked must match the gate2 state.")
        return self


class UnlockGate2Request(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp
    reason: str = Field(default="", max_length=1000)

    @field_validator("reason")
    @classmethod
    def unlock_reason_without_nul(cls, value: str) -> str:
        return _no_nul(value)


class UnlockGate2Response(WritingWorkbenchModel):
    project: WritingProject
    gate: GateRecord
    downstream_state: GateDownstreamState = GateDownstreamState.NEEDS_REFRESH

    @model_validator(mode="after")
    def gate2_unlock_is_consistent(self):
        if self.gate.id != GateId.GATE2:
            raise ValueError("UnlockGate2Response requires the gate2 record.")
        if self.gate.downstream_state != self.downstream_state:
            raise ValueError("downstream_state must match the gate2 record.")
        return self


class ScanDraftStyleRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId


class ScanDraftStyleResponse(WritingWorkbenchModel):
    findings: list[StyleScanFinding] = Field(default_factory=list, max_length=1000)


class RunVoiceClarityPolishRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp


class RunVoiceClarityPolishResponse(WritingWorkbenchModel):
    project: WritingProject
    polish_run: VoiceClarityPolishRun


class PolishDecisionSubmission(WritingWorkbenchModel):
    section_id: SafeId
    paragraph_index: int = Field(ge=0, le=100000)
    decision: PolishDecisionState
    edited_text: str | None = Field(default=None, max_length=20000)

    @field_validator("edited_text")
    @classmethod
    def submitted_edited_text_is_nonempty_without_nul(cls, value: str | None) -> str | None:
        return _optional_bounded_text(value, label="edited_text")

    @model_validator(mode="after")
    def submitted_edit_decision_matches_edited_text(self):
        if self.decision == PolishDecisionState.EDIT and self.edited_text is None:
            raise ValueError("edited_text is required when submitting an edit decision.")
        if self.decision != PolishDecisionState.EDIT and self.edited_text is not None:
            raise ValueError("edited_text is allowed only for an edit decision.")
        return self


class ApplyPolishDecisionsRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp
    decisions: list[PolishDecisionSubmission] = Field(min_length=1, max_length=1000)
    advance_to_layout: bool = True

    @model_validator(mode="after")
    def one_decision_per_paragraph(self):
        identities = [
            (decision.section_id, decision.paragraph_index) for decision in self.decisions
        ]
        if len(identities) != len(set(identities)):
            raise ValueError("Duplicate polish decision for a paragraph.")
        return self


class ApplyPolishDecisionsResponse(WritingWorkbenchModel):
    project: WritingProject
    polish_run: VoiceClarityPolishRun


class BuildDocxRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp
    measure_after_build: bool = False


class BuildDocxResponse(WritingWorkbenchModel):
    project: WritingProject
    docx_export: DocxExportRecord
    measurement: LayoutMeasurementReport | None = None


class MeasureLayoutRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp


class MeasureLayoutResponse(WritingWorkbenchModel):
    project: WritingProject
    measurement: LayoutMeasurementReport


class MeasureWordPdfRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp


class MeasureWordPdfResponse(WritingWorkbenchModel):
    project: WritingProject
    measurement: LayoutMeasurementReport


class PreviewLayoutRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    page_number: int = Field(ge=1, le=10000)


class ProposeTargetedRevisionRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp
    section_id: SafeId
    paragraph_index: int = Field(ge=0, le=100000)
    target_excerpt: str = Field(min_length=1, max_length=20000)
    occurrence_index: int | None = Field(default=None, ge=0, le=10000)
    instruction: str = Field(min_length=1, max_length=4000)
    char_tolerance: int | None = Field(default=None, ge=0, le=20000)

    @field_validator("target_excerpt", "instruction")
    @classmethod
    def proposed_revision_input_is_nonempty_without_nul(cls, value: str) -> str:
        return _required_bounded_text(value, label="Targeted revision request fields")


class ProposeTargetedRevisionResponse(WritingWorkbenchModel):
    project: WritingProject
    proposal: TargetedRevisionProposal


class ApplyTargetedRevisionRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp
    proposal_id: SafeId
    override_text: str | None = Field(default=None, max_length=20000)

    @field_validator("override_text")
    @classmethod
    def override_text_without_nul(cls, value: str | None) -> str | None:
        if value is not None:
            _no_nul(value)
        return value


class ApplyTargetedRevisionResponse(WritingWorkbenchModel):
    project: WritingProject
    snapshot: RevisionSnapshot


class RollbackRevisionRequest(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp
    snapshot_id: SafeId


class RollbackRevisionResponse(WritingWorkbenchModel):
    project: WritingProject
    snapshot: RevisionSnapshot


class LockGate3Request(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp
    confirmed: bool = Field(
        description="Explicit student confirmation; gate3 locking is permitted only when true."
    )


class LockGate3Response(WritingWorkbenchModel):
    project: WritingProject
    gate: GateRecord
    locked: bool
    missing_reasons: list[GateMissingReason] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def gate3_result_is_consistent(self):
        if self.gate.id != GateId.GATE3:
            raise ValueError("LockGate3Response requires the gate3 record.")
        if self.locked != (self.gate.state == GateState.LOCKED):
            raise ValueError("locked must match the gate3 state.")
        return self


class UnlockGate3Request(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    expected_updated_at: UtcIsoTimestamp
    reason: str = Field(default="", max_length=1000)

    @field_validator("reason")
    @classmethod
    def unlock_reason_without_nul(cls, value: str) -> str:
        return _no_nul(value)


class UnlockGate3Response(WritingWorkbenchModel):
    project: WritingProject
    gate: GateRecord
    downstream_state: GateDownstreamState = GateDownstreamState.NEEDS_REFRESH

    @model_validator(mode="after")
    def gate3_unlock_is_consistent(self):
        if self.gate.id != GateId.GATE3:
            raise ValueError("UnlockGate3Response requires the gate3 record.")
        if self.gate.downstream_state != self.downstream_state:
            raise ValueError("downstream_state must match the gate3 record.")
        return self


class ListLibraryProjectsRequest(WritingWorkbenchModel):
    workspace_id: WorkspaceId
    library_id: LibraryId
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class WritingProjectSummary(WritingWorkbenchModel):
    task_id: TaskId
    workspace_id: WorkspaceId
    library_id: LibraryId | None = None
    title: ShortText
    phase: WritingPhase
    discipline_preset: DisciplinePresetId
    target_pages: int = Field(ge=1, le=200)
    gate1_state: GateState
    gate2_state: GateState
    gate3_state: GateState
    updated_at: UtcIsoTimestamp


class ListLibraryProjectsResponse(WritingWorkbenchModel):
    items: list[WritingProjectSummary] = Field(default_factory=list, max_length=200)
    total: int = Field(ge=0)
