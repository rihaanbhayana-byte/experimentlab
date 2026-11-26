"""Planned sample size for a pre-registration, computed by the stats engine (D-012).

The first variant is the control. For proportion and mean primary metrics, each
treatment-vs-control comparison is sized with its own allocation ratio, and the
experiment needs the largest total across comparisons. Alpha is per comparison: the
plan does not correct for multiple treatment arms. Ratio and quantile metrics have no
closed-form sample size, so the pre-registration must state `planned_total_units`.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal

from app.schemas import Metric, PreRegistration
from assignment import BUCKETS, Variant
from stats.power import sample_size_means, sample_size_proportions


@dataclass(frozen=True)
class PlannedSampleSize:
    method: Literal["computed", "provided"]
    total_units: int
    per_variant: dict[str, int]
    control_variant: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def plan_sample_size(prereg: PreRegistration, variants: Sequence[Variant]) -> PlannedSampleSize:
    return plan_for(
        prereg.primary_metric,
        prereg.mde,
        prereg.alpha,
        prereg.power,
        prereg.planned_total_units,
        variants,
    )


def mde_target(metric: Metric, mde: float) -> dict[str, float | None]:
    """For proportion metrics: the baseline rate and the rate an MDE-sized lift reaches."""
    if metric.type != "proportion" or metric.baseline is None:
        return {"baseline": None, "target": None}
    return {"baseline": metric.baseline, "target": metric.baseline + mde}


def estimated_days(total_units: int, daily_units: int | None) -> int | None:
    """Whole days of traffic needed to reach `total_units` at `daily_units` per day."""
    return None if daily_units is None else math.ceil(total_units / daily_units)


def plan_for(
    metric: Metric,
    mde: float,
    alpha: float,
    power: float,
    planned_total_units: int | None,
    variants: Sequence[Variant],
) -> PlannedSampleSize:
    control, treatments = variants[0], variants[1:]

    if metric.type in ("ratio", "quantile"):
        assert planned_total_units is not None  # guaranteed by schema validation
        total = planned_total_units
        method: Literal["computed", "provided"] = "provided"
    else:
        totals = []
        for t in treatments:
            ratio = t.weight / control.weight
            if metric.type == "proportion":
                assert metric.baseline is not None
                r = sample_size_proportions(metric.baseline, mde, alpha, power, ratio)
            else:
                assert metric.sigma is not None
                r = sample_size_means(metric.sigma, mde, alpha, power, ratio)
            totals.append(
                max(
                    math.ceil(r.n_control * BUCKETS / control.weight),
                    math.ceil(r.n_treatment * BUCKETS / t.weight),
                )
            )
        total = max(totals)
        method = "computed"

    per_variant = {v.key: math.ceil(total * v.weight / BUCKETS) for v in variants}
    return PlannedSampleSize(method, total, per_variant, control.key)
