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

from app.schemas import PreRegistration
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
    control, treatments = variants[0], variants[1:]
    metric = prereg.primary_metric

    if metric.type in ("ratio", "quantile"):
        assert prereg.planned_total_units is not None  # guaranteed by PreRegistration
        total = prereg.planned_total_units
        method: Literal["computed", "provided"] = "provided"
    else:
        totals = []
        for t in treatments:
            ratio = t.weight / control.weight
            if metric.type == "proportion":
                assert metric.baseline is not None
                r = sample_size_proportions(
                    metric.baseline, prereg.mde, prereg.alpha, prereg.power, ratio
                )
            else:
                assert metric.sigma is not None
                r = sample_size_means(metric.sigma, prereg.mde, prereg.alpha, prereg.power, ratio)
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
