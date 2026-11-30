"""Request/response models. Unknown fields are rejected so locked documents hash stably."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StringConstraints,
    model_validator,
)

from assignment import AssignmentError, validate_variants

EXPERIMENT_KEY_PATTERN = r"^[a-z0-9][a-z0-9-]{0,62}$"
METRIC_KEY_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"

MetricType = Literal["proportion", "mean", "ratio", "quantile"]
Direction = Literal["increase", "decrease"]


def _storable_text(value: str) -> str:
    # Postgres text/jsonb cannot hold NUL. (Lone surrogates, which can't be encoded as
    # UTF-8, are already rejected by pydantic's string validation: error "string_unicode".)
    if "\x00" in value:
        raise ValueError("text must not contain NUL characters")
    return value


def _text(max_length: int) -> Any:
    return Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length),
        AfterValidator(_storable_text),
    ]


ExperimentKey = Annotated[str, StringConstraints(pattern=EXPERIMENT_KEY_PATTERN)]
MetricKey = Annotated[str, StringConstraints(pattern=METRIC_KEY_PATTERN)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)


# Event fields a metric can read (see analytics.FIELDS). "count" counts events.
EventFieldName = Literal["count", "value", "latency_ms", "cost_usd", "quality_score"]
Dimension = Literal["behavior", "quality", "latency", "cost"]

_FIELD_DIMENSION: dict[str, Dimension] = {
    "latency_ms": "latency",
    "cost_usd": "cost",
    "quality_score": "quality",
}


class EventField(StrictModel):
    event: MetricKey  # event name, e.g. "ai_response"
    field: EventFieldName = "count"


class MetricSource(StrictModel):
    """Which events feed a metric (D-024). Per-unit totals of `field` over events named
    `event`; ratio metrics divide by the per-unit total of `denominator`."""

    event: MetricKey
    field: EventFieldName = "count"
    denominator: EventField | None = Field(default=None, exclude_if=lambda v: v is None)

    @property
    def dimension(self) -> Dimension:
        return _FIELD_DIMENSION.get(self.field, "behavior")


def _check_source(metric_type: str, source: MetricSource | None) -> None:
    if source is None:
        return
    if metric_type == "ratio":
        if source.denominator is None:
            raise ValueError("a ratio metric source needs a denominator")
        return
    if source.denominator is not None:
        raise ValueError("only ratio metric sources take a denominator")
    if metric_type == "proportion" and source.field != "count":
        raise ValueError("a proportion metric source counts events; omit field or use 'count'")
    if metric_type == "quantile" and source.field in ("count", "value"):
        raise ValueError("a quantile metric source needs a per-request field such as latency_ms")


def resolve_source(key: str, metric_type: str, source: MetricSource | None) -> MetricSource | None:
    """The declared source, or the default: proportion -> any `key` event, mean -> sum of
    `value` on `key` events. Ratio and quantile metrics have no default."""
    if source is not None:
        return source
    if metric_type == "proportion":
        return MetricSource(event=key)
    if metric_type == "mean":
        return MetricSource(event=key, field="value")
    return None


# Only written to the canonical form when set, so documents without sources hash exactly
# as they did before D-024.
def _source_field() -> Any:
    return Field(default=None, exclude_if=lambda v: v is None)


def _check_quantile(metric_type: str, quantile: float | None) -> None:
    if metric_type == "quantile":
        if quantile is None or not 0.0 < quantile < 1.0:
            raise ValueError("quantile metrics need a quantile in (0, 1)")
    elif quantile is not None:
        raise ValueError("quantile is only allowed for quantile metrics")


class Metric(StrictModel):
    key: MetricKey
    type: MetricType
    direction: Direction  # the direction the hypothesis expects / wants
    baseline: float | None = None  # proportion metrics: baseline rate, for sample size
    sigma: float | None = None  # mean metrics: standard deviation, for sample size
    quantile: float | None = None  # quantile metrics, e.g. 0.95 for p95
    source: MetricSource | None = _source_field()

    @model_validator(mode="after")
    def _check(self) -> Metric:
        _check_quantile(self.type, self.quantile)
        _check_source(self.type, self.source)
        if self.baseline is not None:
            if self.type != "proportion":
                raise ValueError("baseline is only allowed for proportion metrics")
            if not 0.0 < self.baseline < 1.0:
                raise ValueError("baseline must be in (0, 1)")
        if self.sigma is not None:
            if self.type != "mean":
                raise ValueError("sigma is only allowed for mean metrics")
            if self.sigma <= 0.0:
                raise ValueError("sigma must be > 0")
        return self


class Guardrail(StrictModel):
    metric_key: MetricKey
    type: MetricType
    worse_direction: Direction  # which direction counts as harm
    max_degradation: float = Field(gt=0)  # absolute change in the worse direction
    quantile: float | None = None
    source: MetricSource | None = _source_field()

    @model_validator(mode="after")
    def _check(self) -> Guardrail:
        _check_quantile(self.type, self.quantile)
        _check_source(self.type, self.source)
        return self


class PreRegistration(StrictModel):
    hypothesis: _text(5000)  # type: ignore[valid-type]
    primary_metric: Metric
    secondary_metrics: list[Metric] = Field(default_factory=list, max_length=20)
    guardrails: list[Guardrail] = Field(default_factory=list, max_length=20)
    mde: float  # absolute minimum detectable effect on the primary metric
    alpha: float = Field(default=0.05, gt=0, lt=0.5)
    power: float = Field(default=0.8, gt=0.5, lt=1)
    analysis_method: Literal["fixed_horizon", "sequential"]
    multiple_comparison: Literal["holm", "benjamini_hochberg"] = "holm"
    decision_rule: _text(5000)  # type: ignore[valid-type]
    # Required for ratio/quantile primary metrics (no closed-form sample size); computed
    # by the stats engine for proportion/mean metrics, so not allowed there.
    planned_total_units: StrictInt | None = Field(default=None, ge=2, le=1_000_000_000)

    @model_validator(mode="after")
    def _check(self) -> PreRegistration:
        keys = [self.primary_metric.key] + [m.key for m in self.secondary_metrics]
        if len(set(keys)) != len(keys):
            raise ValueError("metric keys must be unique")
        _check_primary(self.primary_metric, self.mde, self.planned_total_units)
        return self


def _check_primary(m: Metric, mde: float, planned_total_units: int | None) -> None:
    if mde == 0.0:
        raise ValueError("mde must be non-zero")
    if (mde > 0) != (m.direction == "increase"):
        raise ValueError("mde sign must match the primary metric's expected direction")
    if m.type == "proportion":
        if m.baseline is None:
            raise ValueError("a proportion primary metric needs a baseline")
        if not 0.0 < m.baseline + mde < 1.0:
            raise ValueError("baseline + mde must be in (0, 1)")
    if m.type == "mean" and m.sigma is None:
        raise ValueError("a mean primary metric needs sigma")
    if m.type in ("ratio", "quantile"):
        if planned_total_units is None:
            raise ValueError("ratio and quantile primary metrics need planned_total_units")
    elif planned_total_units is not None:
        raise ValueError("planned_total_units is computed for proportion and mean metrics; omit it")


class VariantIn(StrictModel):
    key: str
    weight: StrictInt


class ExperimentCreate(StrictModel):
    key: ExperimentKey
    name: _text(200)  # type: ignore[valid-type]
    variants: list[VariantIn]
    preregistration: PreRegistration
    is_simulated: bool = False

    @model_validator(mode="after")
    def _check_variants(self) -> ExperimentCreate:
        try:
            validate_variants([v.model_dump() for v in self.variants])
        except AssignmentError as e:
            raise ValueError(str(e)) from None
        return self


class PlanRequest(StrictModel):
    """Designer input: just what the sample-size calculation needs, plus expected traffic."""

    variants: list[VariantIn]
    primary_metric: Metric
    mde: float
    alpha: float = Field(default=0.05, gt=0, lt=0.5)
    power: float = Field(default=0.8, gt=0.5, lt=1)
    planned_total_units: StrictInt | None = Field(default=None, ge=2, le=1_000_000_000)
    daily_units: StrictInt | None = Field(default=None, ge=1, le=1_000_000_000)

    @model_validator(mode="after")
    def _check(self) -> PlanRequest:
        try:
            validate_variants([v.model_dump() for v in self.variants])
        except AssignmentError as e:
            raise ValueError(str(e)) from None
        _check_primary(self.primary_metric, self.mde, self.planned_total_units)
        return self


class OfflineEvalCreate(StrictModel):
    variant: str
    metric_key: MetricKey
    eval_name: _text(200)  # type: ignore[valid-type]
    offline_delta: float
    offline_se: float = Field(ge=0)
    same_scale: bool


class AmendmentCreate(StrictModel):
    reason: _text(2000)  # type: ignore[valid-type]
    preregistration: PreRegistration


# --- Responses -------------------------------------------------------------------------


class VariantOut(BaseModel):
    key: str
    weight: int


class AmendmentOut(BaseModel):
    seq: int
    reason: str
    sha256: str
    previous_sha256: str
    created_at: datetime


class PreRegistrationOut(BaseModel):
    status: Literal["draft", "locked"]
    # The pre-registration in force: the draft, the locked original, or the latest amendment.
    document: PreRegistration
    planned_sample_size: dict[str, Any] | None
    locked_at: datetime | None
    sha256: str | None  # hash of the original locked document
    current_sha256: str | None  # latest hash in the amendment chain
    integrity: Literal["draft", "verified", "failed"]
    amendments: list[AmendmentOut]


ExperimentStatus = Literal["draft", "locked", "running", "stopped", "concluded"]


class ExperimentOut(BaseModel):
    key: str
    name: str
    is_simulated: bool
    # In a personal sandbox (migration 006): always simulated, private to its browser.
    is_sandbox: bool = False
    created_at: datetime
    status: ExperimentStatus
    started_at: datetime | None
    stopped_at: datetime | None
    concluded_at: datetime | None = None
    variants: list[VariantOut]
    preregistration: PreRegistrationOut


class PlanOut(BaseModel):
    method: Literal["computed", "provided"]
    total_units: int
    per_variant: dict[str, int]
    control_variant: str
    daily_units: int | None
    estimated_days: int | None
    # Proportion primaries: the baseline rate and the rate the MDE corresponds to.
    baseline: float | None = None
    target: float | None = None


class OfflineEvalOut(BaseModel):
    variant: str
    metric_key: str
    eval_name: str
    offline_delta: float
    offline_se: float
    same_scale: bool
    created_at: datetime


class PrimaryMetricSummary(BaseModel):
    key: str
    type: MetricType
    direction: Direction


class ExperimentSummary(BaseModel):
    key: str
    name: str
    is_simulated: bool
    is_sandbox: bool = False
    created_at: datetime
    status: ExperimentStatus
    primary_metric: PrimaryMetricSummary
    amended: bool
    n_units: int | None
    planned_units: int | None
    progress: float | None
    days_running: float | None
    verdict: str
    verdict_variant: str | None
    headline: str
    hypothesis: str = ""
    # Worst trust-check status for started experiments, else None (D-045).
    trust: Literal["pass", "warn", "fail", "insufficient_data"] | None = None
    # Design v2 (D-048), all additive.
    locked_at: datetime | None = None
    started_at: datetime | None = None
    stopped_at: datetime | None = None
    concluded_at: datetime | None = None
    # Statistical readiness, separate from lifecycle status and the verdict.
    readiness: Literal["ready", "collecting", "investigate"] | None = None
    # Guardrail checks across treatment variants: held / breached / inconclusive counts.
    guardrails: GuardrailRollup | None = None


class GuardrailRollup(BaseModel):
    held: int
    breached: int
    inconclusive: int


class OverviewCounts(BaseModel):
    total: int
    running: int
    ready: int
    investigate: int
    recommended_launch: int


class AttentionItem(BaseModel):
    key: str
    name: str
    is_simulated: bool
    status: ExperimentStatus
    reason: Literal[
        "error", "invalid", "trust_fail", "trust_warn", "reached_plan", "stopped_undecided",
        "locked_not_started",
    ]  # fmt: skip
    readiness: Literal["ready", "collecting", "investigate"] | None
    verdict: str
    headline: str


class OverviewOut(BaseModel):
    counts: OverviewCounts
    attention: list[AttentionItem]
    # CLAUDE.md rule 5: the Overview says so when any experiment shown is simulated.
    has_simulated: bool


class ActivityItem(BaseModel):
    at: datetime
    kind: Literal["locked", "started", "stopped", "concluded", "amended"]
    experiment_key: str
    name: str
    is_simulated: bool
    # Amendment reason, or the human decision for a conclusion.
    detail: str | None = None


class ConfigOut(BaseModel):
    """What the SDK needs to assign units. Served only for locked experiments."""

    experiment_key: str
    salt: str
    variants: list[VariantOut]
    preregistration_sha256: str


# --- AI analyst (Phase 5, D-031 to D-037) ------------------------------------------------

AnalystJob = Literal["critique", "analysis"]
HumanDecision = Literal["Launch", "Iterate", "Kill"]


class ToolCallOut(BaseModel):
    call_id: str
    tool: str
    args: dict[str, Any]


class AnalystRunOut(BaseModel):
    id: int
    experiment_key: str
    job: AnalystJob
    is_simulated: bool
    verdict: str | None
    stats_verdict: str | None
    output: dict[str, Any] | None  # cited evidence resolved to the values it points at
    provider: str
    model: str
    attempts: int
    flagged: bool
    failures: list[str]
    fallbacks: list[str]  # providers that failed before this one answered
    trace: dict[str, Any]
    tool_calls: list[ToolCallOut]
    created_at: datetime


class CritiqueRequest(StrictModel):
    daily_units: StrictInt | None = Field(default=None, ge=1, le=1_000_000_000)


class ConcludeRequest(StrictModel):
    decision: HumanDecision
    rationale: _text(5000)  # type: ignore[valid-type]
    decided_by: _text(200)  # type: ignore[valid-type]
    analysis_run_id: StrictInt | None = None


class DecisionRecordOut(BaseModel):
    human_decision: HumanDecision
    analyst_verdict: str | None
    analyst_run_id: int
    rationale: str
    decided_by: str
    sha256: str
    created_at: datetime


class SandboxOut(BaseModel):
    """A new personal sandbox. The token is shown once; the API stores only its hash."""

    token: str
    expires_at: datetime
    max_experiments: int
