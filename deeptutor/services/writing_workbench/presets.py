"""Deterministic discipline presets and typography helpers for writing projects."""

from __future__ import annotations

import math

from pydantic import Field

from deeptutor.services.writing_workbench.models import (
    BrainstormCardKind,
    ChecklistSourceType,
    DisciplinePresetId,
    LayoutSpec,
    PageMargins,
    ShortText,
    WritingWorkbenchModel,
)

PT_TO_MM = 25.4 / 72.0
A4_WIDTH_MM = 210.0
A4_HEIGHT_MM = 297.0

# The grid calculation below treats one Chinese character as one em square. Real
# academic prose mixes in half-width Latin letters, digits and punctuation, so the
# saved capacity is a narrow deterministic band around the full-width grid result.
MIXED_TEXT_MIN_FACTOR = 0.95
MIXED_TEXT_MAX_FACTOR = 1.05


class ChecklistElementSpec(WritingWorkbenchModel):
    key: ShortText
    label: ShortText
    source_type: ChecklistSourceType
    primary_source_required: bool = True
    oral_defense_prompt: str = Field(default="", max_length=1000)


class DisciplinePresetDefinition(WritingWorkbenchModel):
    id: DisciplinePresetId
    display_name_zh: ShortText
    display_name_en: ShortText
    description: str = Field(min_length=1, max_length=1000)
    default_target_pages: int = Field(ge=1, le=200)
    layout: LayoutSpec
    brainstorm_extra_card_kinds: list[BrainstormCardKind] = Field(
        default_factory=list,
        max_length=2,
    )
    checklist_elements: list[ChecklistElementSpec] = Field(default_factory=list, max_length=100)


def _require_finite_positive(value: float, name: str) -> None:
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive finite measurement.")


def calculate_per_page_capacity(
    *,
    page_width_mm: float,
    page_height_mm: float,
    margin_top_mm: float,
    margin_bottom_mm: float,
    margin_left_mm: float,
    margin_right_mm: float,
    font_size_pt: float,
    fixed_line_spacing_pt: float,
) -> tuple[int, int]:
    """Approximate mixed Chinese/Western page capacity as a deterministic range.

    The nominal grid is ``floor(usable_width / 1em)`` characters per line times
    ``floor(usable_height / fixed_line_height)`` lines per page. Multiplying that
    grid by the two module constants accounts for ordinary mixed-width prose
    without trying to perform font shaping or depending on a typesetting library.
    """

    measurements = {
        "page_width_mm": page_width_mm,
        "page_height_mm": page_height_mm,
        "margin_top_mm": margin_top_mm,
        "margin_bottom_mm": margin_bottom_mm,
        "margin_left_mm": margin_left_mm,
        "margin_right_mm": margin_right_mm,
        "font_size_pt": font_size_pt,
        "fixed_line_spacing_pt": fixed_line_spacing_pt,
    }
    converted: dict[str, float] = {}
    for name, value in measurements.items():
        try:
            converted[name] = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} must be a positive finite measurement.") from exc
        _require_finite_positive(converted[name], name)
    if converted["fixed_line_spacing_pt"] < converted["font_size_pt"]:
        raise ValueError("fixed_line_spacing_pt must be at least font_size_pt.")

    usable_width_mm = (
        converted["page_width_mm"] - converted["margin_left_mm"] - converted["margin_right_mm"]
    )
    usable_height_mm = (
        converted["page_height_mm"] - converted["margin_top_mm"] - converted["margin_bottom_mm"]
    )
    if usable_width_mm <= 0 or usable_height_mm <= 0:
        raise ValueError("Page margins must leave positive usable width and height.")

    em_width_mm = converted["font_size_pt"] * PT_TO_MM
    line_height_mm = converted["fixed_line_spacing_pt"] * PT_TO_MM
    chars_per_line = math.floor(usable_width_mm / em_width_mm)
    lines_per_page = math.floor(usable_height_mm / line_height_mm)
    if chars_per_line < 1 or lines_per_page < 1:
        raise ValueError("The layout cannot fit even one line of text.")

    nominal_capacity = chars_per_line * lines_per_page
    minimum = max(1, math.floor(nominal_capacity * MIXED_TEXT_MIN_FACTOR))
    maximum = max(minimum, math.ceil(nominal_capacity * MIXED_TEXT_MAX_FACTOR))
    return minimum, maximum


def build_custom_layout(
    *,
    chinese_font_family: str = "宋体",
    western_font_family: str = "Times New Roman",
    font_size_pt: float = 12,
    fixed_line_spacing_pt: float = 20,
    page_width_mm: float = A4_WIDTH_MM,
    page_height_mm: float = A4_HEIGHT_MM,
    margins: PageMargins | None = None,
    tail_page_safety_margin_ratio_min: float = 0.10,
    tail_page_safety_margin_ratio_max: float = 0.20,
) -> LayoutSpec:
    margins = margins or PageMargins()
    chars_min, chars_max = calculate_per_page_capacity(
        page_width_mm=page_width_mm,
        page_height_mm=page_height_mm,
        margin_top_mm=margins.top_mm,
        margin_bottom_mm=margins.bottom_mm,
        margin_left_mm=margins.left_mm,
        margin_right_mm=margins.right_mm,
        font_size_pt=font_size_pt,
        fixed_line_spacing_pt=fixed_line_spacing_pt,
    )
    return LayoutSpec(
        chinese_font_family=chinese_font_family,
        western_font_family=western_font_family,
        font_size_pt=font_size_pt,
        fixed_line_spacing_pt=fixed_line_spacing_pt,
        page_width_mm=page_width_mm,
        page_height_mm=page_height_mm,
        margins=margins,
        chars_per_page_min=chars_min,
        chars_per_page_max=chars_max,
        tail_page_safety_margin_ratio_min=tail_page_safety_margin_ratio_min,
        tail_page_safety_margin_ratio_max=tail_page_safety_margin_ratio_max,
    )


def _element(
    key: str,
    label: str,
    source_type: ChecklistSourceType,
    prompt: str,
) -> ChecklistElementSpec:
    return ChecklistElementSpec(
        key=key,
        label=label,
        source_type=source_type,
        primary_source_required=True,
        oral_defense_prompt=prompt,
    )


_GENERAL_ACADEMIC_LAYOUT = LayoutSpec(
    chinese_font_family="宋体",
    western_font_family="Times New Roman",
    font_size_pt=12,
    fixed_line_spacing_pt=22,
    chars_per_page_min=850,
    chars_per_page_max=1000,
    tail_page_safety_margin_ratio_min=0.10,
    tail_page_safety_margin_ratio_max=0.20,
)

_LAW_CASE_ANALYSIS_LAYOUT = LayoutSpec(
    chinese_font_family="宋体",
    western_font_family="Times New Roman",
    font_size_pt=12,
    fixed_line_spacing_pt=20,
    chars_per_page_min=920,
    chars_per_page_max=960,
    tail_page_safety_margin_ratio_min=0.15,
    tail_page_safety_margin_ratio_max=0.20,
)

_SOCIAL_BUSINESS_REPORT_LAYOUT = LayoutSpec(
    chinese_font_family="宋体",
    western_font_family="Times New Roman",
    font_size_pt=12,
    fixed_line_spacing_pt=22,
    chars_per_page_min=850,
    chars_per_page_max=1000,
    tail_page_safety_margin_ratio_min=0.10,
    tail_page_safety_margin_ratio_max=0.20,
)

_PRESETS: dict[DisciplinePresetId, DisciplinePresetDefinition] = {
    DisciplinePresetId.GENERAL_ACADEMIC: DisciplinePresetDefinition(
        id=DisciplinePresetId.GENERAL_ACADEMIC,
        display_name_zh="通用学术报告",
        display_name_en="General academic report",
        description="Default course paper and academic report structure with Chinese and Western typography.",
        default_target_pages=10,
        layout=_GENERAL_ACADEMIC_LAYOUT,
        brainstorm_extra_card_kinds=[BrainstormCardKind.EVIDENCE_METHOD],
        checklist_elements=[
            _element(
                "original_journal_page_numbers",
                "Original journal page numbers",
                ChecklistSourceType.JOURNAL_ARTICLE,
                "Point to the exact original journal page for each borrowed claim.",
            ),
            _element(
                "standards",
                "Standard edition and clause",
                ChecklistSourceType.STANDARD,
                "Name the current standard edition and clause before relying on it.",
            ),
            _element(
                "data_checks",
                "Data table, unit and calculation checks",
                ChecklistSourceType.DATASET,
                "Explain where each number came from and how it was checked.",
            ),
        ],
    ),
    DisciplinePresetId.LAW_CASE_ANALYSIS: DisciplinePresetDefinition(
        id=DisciplinePresetId.LAW_CASE_ANALYSIS,
        display_name_zh="法律案例分析",
        display_name_en="Legal case analysis",
        description="Statute and judgment analysis using 宋体小四, fixed line spacing and original-source verification.",
        default_target_pages=12,
        layout=_LAW_CASE_ANALYSIS_LAYOUT,
        brainstorm_extra_card_kinds=[
            BrainstormCardKind.DISCIPLINE_FOCUS,
            BrainstormCardKind.EVIDENCE_METHOD,
        ],
        checklist_elements=[
            _element(
                "current_statute_version",
                "Current statute version",
                ChecklistSourceType.STATUTE,
                "Identify the effective statute version and amendment date.",
            ),
            _element(
                "original_judgment_case_number",
                "Original judgment case number",
                ChecklistSourceType.JUDGMENT_OR_CASE,
                "Read the case number in the original judgment, not a secondary summary.",
            ),
            _element(
                "original_judgment_court",
                "Original judgment court",
                ChecklistSourceType.JUDGMENT_OR_CASE,
                "Name the court exactly as the original judgment does.",
            ),
            _element(
                "original_judgment_presiding_judge",
                "Original judgment presiding judge",
                ChecklistSourceType.JUDGMENT_OR_CASE,
                "Check the presiding judge in the original judgment.",
            ),
            _element(
                "original_judgment_key_numbers",
                "Original judgment key numbers",
                ChecklistSourceType.JUDGMENT_OR_CASE,
                "Check dates, amounts and other key numbers against the original judgment.",
            ),
            _element(
                "original_judgment_verbatim_wording",
                "Original judgment verbatim wording",
                ChecklistSourceType.JUDGMENT_OR_CASE,
                "Compare quoted holding and reasoning wording verbatim with the original judgment.",
            ),
            _element(
                "original_journal_page_numbers",
                "Original journal page numbers",
                ChecklistSourceType.JOURNAL_ARTICLE,
                "Point to the exact original journal page for each borrowed claim.",
            ),
        ],
    ),
    DisciplinePresetId.SOCIAL_BUSINESS_REPORT: DisciplinePresetDefinition(
        id=DisciplinePresetId.SOCIAL_BUSINESS_REPORT,
        display_name_zh="社科商科报告",
        display_name_en="Social and business report",
        description="Literature review and case report structure for social science and business writing.",
        default_target_pages=10,
        layout=_SOCIAL_BUSINESS_REPORT_LAYOUT,
        brainstorm_extra_card_kinds=[
            BrainstormCardKind.DISCIPLINE_FOCUS,
            BrainstormCardKind.EVIDENCE_METHOD,
        ],
        checklist_elements=[
            _element(
                "original_journal_page_numbers",
                "Original journal page numbers",
                ChecklistSourceType.JOURNAL_ARTICLE,
                "Point to the exact original journal page for each literature claim.",
            ),
            _element(
                "data_checks",
                "Data table, unit and calculation checks",
                ChecklistSourceType.DATASET,
                "Explain where each number came from and how it was checked.",
            ),
            _element(
                "case_facts",
                "Case facts and source dates",
                ChecklistSourceType.COURSE_MATERIAL,
                "Separate verified case facts from interpretation and name the source date.",
            ),
            _element(
                "literature_claims",
                "Literature claim boundaries",
                ChecklistSourceType.JOURNAL_ARTICLE,
                "State what each cited study does and does not show.",
            ),
        ],
    ),
    DisciplinePresetId.CUSTOM: DisciplinePresetDefinition(
        id=DisciplinePresetId.CUSTOM,
        display_name_zh="自定义格式",
        display_name_en="Custom format",
        description="Custom target pages, fonts, margins, fixed line spacing and deterministic page-capacity conversion.",
        default_target_pages=10,
        layout=build_custom_layout(),
        brainstorm_extra_card_kinds=[],
        checklist_elements=[],
    ),
}


def list_presets() -> list[DisciplinePresetDefinition]:
    return [preset.model_copy(deep=True) for preset in _PRESETS.values()]


def get_preset(preset_id: DisciplinePresetId | str) -> DisciplinePresetDefinition:
    return _PRESETS[DisciplinePresetId(preset_id)].model_copy(deep=True)
