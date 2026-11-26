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

    @model_validator(mode="after")
    def _check(self) -> Metric:
        _check_quantile(self.type, self.quantile)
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

    @model_validator(mode="after")
    def _check(self) -> Guardrail:
        _check_quantile(self.type, self.quantile)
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
        m = self.primary_metric
        if self.mde == 0.0:
            raise ValueError("mde must be non-zero")
        if (self.mde > 0) != (m.direction == "increase"):
            raise ValueError("mde sign must match the primary metric's expected direction")
        if m.type == "proportion":
            if m.baseline is None:
                raise ValueError("a proportion primary metric needs a baseline")
            if not 0.0 < m.baseline + self.mde < 1.0:
                raise ValueError("baseline + mde must be in (0, 1)")
        if m.type == "mean" and m.sigma is None:
            raise ValueError("a mean primary metric needs sigma")
        if m.type in ("ratio", "quantile"):
            if self.planned_total_units is None:
                raise ValueError("ratio and quantile primary metrics need planned_total_units")
        elif self.planned_total_units is not None:
            raise ValueError(
                "planned_total_units is computed for proportion and mean metrics; omit it"
            )
        return self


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


ExperimentStatus = Literal["draft", "locked", "running", "stopped"]


class ExperimentOut(BaseModel):
    key: str
    name: str
    is_simulated: bool
    created_at: datetime
    status: ExperimentStatus
    started_at: datetime | None
    stopped_at: datetime | None
    variants: list[VariantOut]
    preregistration: PreRegistrationOut


class ConfigOut(BaseModel):
    """What the SDK needs to assign units. Served only for locked experiments."""

    experiment_key: str
    salt: str
    variants: list[VariantOut]
    preregistration_sha256: str
