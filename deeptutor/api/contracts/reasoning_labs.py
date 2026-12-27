"""Closed browser contracts. CourseLabRequest also travels over the core turn protocol."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, model_validator

from deeptutor.core.turn_request import CourseLabRequest, LabChange, LabPackOrigin, LabRule

__all__ = ["CourseLabRequest", "ReasoningLabPreviewRequest", "ReasoningLabPreviewResponse"]

_Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
_Id = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_.:-]+$")]


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class LabPageOrigin(_Closed):
    kind: Literal["page"]
    course_id: _Id
    material_id: _Id
    version: _Digest
    page: int = Field(ge=1)
    start: int = Field(ge=0)
    end: int = Field(ge=1)
    quote_digest: _Digest


_Origin = Annotated[LabPackOrigin | LabPageOrigin, Field(discriminator="kind")]


class _Envelope(_Closed):
    request_id: _Id
    run_id: _Id
    rev: int = Field(ge=1)
    origin: _Origin
    change: LabChange | Literal["cloze"]


class ReasoningLabPreviewRequest(_Envelope):
    op: Literal["prepare", "reveal"]
    locale: Literal["en", "zh-CN"]
    rule: LabRule | None
    binding_ref: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def check_phase(self):
        if self.op == "prepare" and "binding_ref" in self.model_fields_set:
            raise ValueError("Only reveal accepts a binding_ref")
        if self.op == "reveal" and not self.binding_ref:
            raise ValueError("Reveal requires a binding_ref")
        return self


class LabTripView(_Closed):
    kind: Literal["trip"]
    outKmh: int
    backKmh: int
    outHours: int


class LabGridView(_Closed):
    kind: Literal["grid"]
    total: int
    starred: int
    both: int
    blueBefore: int
    blueAfter: int


class LabLogicView(_Closed):
    kind: Literal["logic"]
    event: str
    required: str
    entered: bool
    badge: bool


class LabClozeView(_Closed):
    kind: Literal["cloze"]
    left: str
    right: str
    page_kind: Literal["page", "slide", "block"]
    page: int


class LabResponseKind(_Closed):
    kind: Literal["rational", "boolean", "self_check"]
    unit: Literal["km/h"] | None = None


class LabTripDetails(_Closed):
    hours: list[str]
    km: list[str]
    total_km: str
    total_h: str


class LabGridDetails(_Closed):
    cells_before: list[int]
    cells_after: list[int]
    numerator: int
    denominator: int


class LabLogicRow(_Closed):
    entered: bool
    badge: bool
    necessary: bool
    converse: bool
    iff: bool


class LabLogicDetails(_Closed):
    rows: list[LabLogicRow]


class LabPackComparison(_Closed):
    before: list[str | bool] = Field(min_length=2, max_length=2)
    after: list[str | bool] = Field(min_length=2, max_length=2)
    first_diff: str | None
    derived: LabTripDetails | LabGridDetails | LabLogicDetails
    oracle: str


class LabSourceComparison(_Closed):
    original: str
    source_verified: Literal[True]


class _LabReceipt(_Envelope):
    schema_version: Literal["lab-artifact.v1"] = Field(alias="schema")
    mode: Literal["teaching"]


class _LabArtifact(_LabReceipt):
    binding_ref: _Digest
    rule_ref: LabRule | None
    profile: Literal["trip.home.v1", "cond_prob.grid.v1", "logic.necessity.v1"] | None
    view: LabTripView | LabGridView | LabLogicView | LabClozeView = Field(discriminator="kind")
    prompt: str
    response: LabResponseKind


class LabPrediction(_LabArtifact):
    state: Literal["await_prediction"]
    allowed: list[Literal["predict", "reveal", "dismiss"]]


class LabReveal(_LabArtifact):
    state: Literal["await_acceptance"]
    allowed: list[Literal["revise", "undo", "dismiss"]]
    comparison: LabPackComparison | LabSourceComparison


class LabUnavailable(_LabReceipt):
    state: Literal["needs_binding", "source_only", "no_witness"]
    reason_code: str
    allowed: list[Literal["reselect", "source", "dismiss", "revise"]]
    checked_count: int | None = Field(default=None, ge=0)


class ReasoningLabPreviewResponse(
    RootModel[Annotated[LabPrediction | LabReveal | LabUnavailable, Field(discriminator="state")]]
):
    """Question, verified comparison, or a reason to reselect the source."""
