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


class LabBayesView(_Closed):
    kind: Literal["bayes"]
    population: int
    sensitivity: int
    specificity: int
    prevalence: int


class LabColliderView(_Closed):
    kind: Literal["collider"]
    both: int
    aOnly: int
    bOnly: int
    neither: int


class LabBraessView(_Closed):
    kind: Literal["braess"]
    commuters: int
    ratePerMin: int
    fixedMinutes: int


class LabErgodicityView(_Closed):
    kind: Literal["ergodicity"]
    gainPct: int
    lossPct: int
    betPct: int


class LabPrecisionView(_Closed):
    kind: Literal["precision"]
    bigBefore: int
    bigAfter: int
    small: int
    precisionDigits: int


class LabBirthdayView(_Closed):
    kind: Literal["birthday"]
    buckets: int
    itemsAfter: int


class LabShellView(_Closed):
    kind: Literal["shell"]
    innerNum: int
    innerDen: int
    dimAfter: int


class LabCausationView(_Closed):
    kind: Literal["causation"]
    actorA: str
    actorB: str
    outcome: str


class LabSeriesView(_Closed):
    kind: Literal["series"]
    groups: int
    posPerNeg: int


class LabSimpsonView(_Closed):
    kind: Literal["simpson"]
    patientsPerClinic: int
    mildA: int
    severeA: int
    mildB: int
    severeB: int
    severeShareA: int


class LabClozeView(_Closed):
    kind: Literal["cloze"]
    left: str
    right: str
    page_kind: Literal["page", "slide", "block"]
    page: int


class LabResponseKind(_Closed):
    kind: Literal["rational", "boolean", "self_check"]
    unit: Literal["km/h", "min"] | None = None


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


class LabScreeningCounts(_Closed):
    tp: int
    fp: int
    fn: int
    tn: int


class LabBayesDetails(_Closed):
    before: LabScreeningCounts
    after: LabScreeningCounts


class LabClinic(_Closed):
    mild: int
    severe: int
    cured_mild: int
    cured_severe: int
    rate: str


class LabClinics(_Closed):
    A: LabClinic
    B: LabClinic


class LabSimpsonDetails(_Closed):
    before: LabClinics
    after: LabClinics


class LabColliderDetails(_Closed):
    cells_before: list[int] = Field(min_length=4, max_length=4)
    cells_after: list[int] = Field(min_length=4, max_length=4)
    total: int
    admitted: int
    a_passed: int
    b_passed: int


class LabErgodicityDetails(_Closed):
    heads: str
    tails: str
    round_mean: str
    variance: str
    paths: list[str] = Field(min_length=4, max_length=4)
    kelly_fraction: str
    break_even_fraction: str
    kelly_pair: str
    half_stake_pair: str
    half_kelly_pair: str


class LabShellDetails(_Closed):
    core_by_dimension: list[str]


class LabSeriesDetails(_Closed):
    terms_before: int
    terms_after: int
    sums_before: list[str]
    sums_after: list[str]


_Pair = Annotated[list[str], Field(min_length=2, max_length=2)]


class LabBirthdayDetails(_Closed):
    pair_counts: _Pair
    linear: _Pair
    single_target: _Pair


class LabPrecisionDetails(_Closed):
    precision_digits: str
    exact_sums: _Pair
    rounded_sums: _Pair
    residuals: _Pair
    differences: _Pair


class LabTrace(_Closed):
    before: str
    after: str


class LabPrecisionTraces(_Closed):
    add_first: LabTrace
    cancel_first: LabTrace


class LabPrecisionLabels(_Closed):
    add_first: str
    cancel_first: str


class LabBirthdayLabels(_Closed):
    linear: str
    single_target: str
    any_pair: str


class LabOriginalRoutes(_Closed):
    SAT: str
    SBT: str


class LabExtendedRoutes(LabOriginalRoutes):
    SABT: str


class LabBraessDetails(_Closed):
    flows_before: LabOriginalRoutes
    flows_after: LabExtendedRoutes
    minutes_after: LabExtendedRoutes
    delay_minutes: str


class LabCausationDetails(_Closed):
    without_a_before: bool
    without_a_after: bool
    minimal_sets_before: list[list[Literal["A", "B"]]]
    minimal_sets_after: list[list[Literal["A", "B"]]]


class LabPackComparison(_Closed):
    before: list[str | bool] = Field(min_length=2, max_length=2)
    after: list[str | bool] = Field(min_length=2, max_length=2)
    first_diff: str | None
    derived: (
        LabTripDetails
        | LabGridDetails
        | LabLogicDetails
        | LabBayesDetails
        | LabSimpsonDetails
        | LabColliderDetails
        | LabErgodicityDetails
        | LabShellDetails
        | LabSeriesDetails
        | LabBirthdayDetails
        | LabPrecisionDetails
        | LabBraessDetails
        | LabCausationDetails
    )
    oracle: str
    labels: _Pair | None = None
    explanation: str | None = Field(
        default=None,
        pattern=r"\S",
        description=(
            "Localized reveal text required for bayes, simpson, collider, ergodicity, "
            "birthday, precision and causation. Shell, series and braess append it to the prompt."
        ),
    )
    rule_labels: LabBirthdayLabels | LabPrecisionLabels | None = None
    traces: LabPrecisionTraces | None = None

    @model_validator(mode="after")
    def check_explanation(self):
        if self.explanation is None and isinstance(
            self.derived,
            (
                LabBayesDetails,
                LabSimpsonDetails,
                LabColliderDetails,
                LabErgodicityDetails,
                LabBirthdayDetails,
                LabPrecisionDetails,
                LabCausationDetails,
            ),
        ):
            raise ValueError("This comparison requires a localized explanation")
        return self


class LabSourceComparison(_Closed):
    original: str
    source_verified: Literal[True]


class _LabReceipt(_Envelope):
    schema_version: Literal["lab-artifact.v1"] = Field(alias="schema")
    mode: Literal["teaching"]


class _LabArtifact(_LabReceipt):
    binding_ref: _Digest
    rule_ref: LabRule | None
    profile: (
        Literal[
            "trip.home.v1",
            "cond_prob.grid.v1",
            "logic.necessity.v1",
            "bayes.base_rate.v1",
            "causal.collider.v1",
            "game.braess_paradox.v1",
            "decision.ergodicity.v1",
            "cs.precision_cancel.v1",
            "cs.birthday_collision.v1",
            "geometry.shell_volume.v1",
            "logic.but_for_causation.v1",
            "calculus.series_rearrangement.v1",
            "simpson.reversals.v1",
        ]
        | None
    )
    view: (
        LabTripView
        | LabGridView
        | LabLogicView
        | LabBayesView
        | LabColliderView
        | LabBraessView
        | LabErgodicityView
        | LabPrecisionView
        | LabBirthdayView
        | LabShellView
        | LabCausationView
        | LabSeriesView
        | LabSimpsonView
        | LabClozeView
    ) = Field(discriminator="kind")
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
