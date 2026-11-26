"""Deterministic facts about a pre-registration, for the design critique (D-033).

The critique LLM judges whether a metric is weak or gameable, but every number it can cite
comes from here: planned sample size from the stats engine (`app.planning`), the MDE
relative to the baseline, the expected duration, and which scorecard dimensions the
guardrails cover. `flags` are fixed rules with their thresholds stated, so the model can
explain them without inventing a cut-off. Pure function, no I/O.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from app.memo import _fmt
from app.planning import estimated_days, plan_sample_size
from app.schemas import PreRegistration, resolve_source
from assignment import Variant

AI_DIMENSIONS = ("quality", "latency", "cost")
RELATIVE_MDE_LIMIT = 0.20  # an MDE above 20% of the baseline is an optimistic effect size
MAX_DAYS = 28  # longer than four weeks: seasonality and dilution start to matter
MIN_POWER = 0.8
MAX_ALPHA = 0.1
MAX_SECONDARIES = 5


def _flag(code: str, message: str, threshold: float | None = None) -> dict[str, Any]:
    return {"code": code, "message": message, "threshold": threshold}


def design_review(
    doc: PreRegistration,
    variants: Sequence[Variant],
    daily_units: int | None,
    n_offline_evals: int,
) -> dict[str, Any]:
    primary = doc.primary_metric
    src = resolve_source(primary.key, primary.type, primary.source)
    flags: list[dict[str, Any]] = []

    plan: dict[str, Any] | None
    try:
        plan = plan_sample_size(doc, variants).to_dict()
    except ValueError as e:
        plan = None
        flags.append(_flag("sample_size_unavailable", f"The sample size can't be computed: {e}"))
    days = estimated_days(plan["total_units"], daily_units) if plan else None

    relative_mde = None
    if primary.type == "proportion" and primary.baseline:
        relative_mde = abs(doc.mde) / primary.baseline
        if relative_mde > RELATIVE_MDE_LIMIT:
            flags.append(_flag(
                "relative_mde_large",
                f"The MDE is {_fmt(relative_mde, 'progress')} of the baseline rate, above the "
                f"{_fmt(RELATIVE_MDE_LIMIT, 'progress')} rule of thumb: real effects that large "
                "are rare, so the test is sized for an optimistic effect and is likely "
                "under-powered for a realistic one.",
                RELATIVE_MDE_LIMIT,
            ))  # fmt: skip
    standardized_mde = (
        abs(doc.mde) / primary.sigma if primary.type == "mean" and primary.sigma else None
    )

    if days is not None and days > MAX_DAYS:
        flags.append(_flag(
            "long_duration",
            f"At the expected traffic the plan needs {days} days, more than {MAX_DAYS}.",
            MAX_DAYS,
        ))  # fmt: skip
    if doc.power < MIN_POWER:
        flags.append(_flag("power_low", f"Target power is below {_fmt(MIN_POWER, 'progress')}.",
                           MIN_POWER))  # fmt: skip
    if doc.alpha > MAX_ALPHA:
        flags.append(_flag("alpha_high", f"Alpha is above {MAX_ALPHA:g}.", MAX_ALPHA))

    guardrail_dims = sorted({
        s.dimension
        for g in doc.guardrails
        if (s := resolve_source(g.metric_key, g.type, g.source)) is not None
    })  # fmt: skip
    if not doc.guardrails:
        flags.append(_flag("no_guardrails", "There are no guardrail metrics."))
    missing_dims = [d for d in AI_DIMENSIONS if d not in guardrail_dims]
    for d in missing_dims:
        flags.append(_flag(f"no_{d}_guardrail", f"No guardrail covers {d}."))

    no_source = [m.key for m in [primary, *doc.secondary_metrics]
                 if resolve_source(m.key, m.type, m.source) is None]  # fmt: skip
    no_source += [g.metric_key for g in doc.guardrails
                  if resolve_source(g.metric_key, g.type, g.source) is None]  # fmt: skip
    if no_source:
        flags.append(_flag("metric_without_source",
                           "Some metrics declare no event source, so they can't be computed: "
                           + ", ".join(no_source) + "."))  # fmt: skip
    if primary.type == "mean" and src is not None and src.field == "count":
        flags.append(_flag(
            "primary_is_activity_count",
            "The primary metric is a raw count of events per user, which a variant can inflate "
            "without helping users (more clicks, more retries).",
        ))  # fmt: skip
    if len(doc.secondary_metrics) > MAX_SECONDARIES:
        flags.append(_flag("many_secondaries",
                           f"More than {MAX_SECONDARIES} secondary metrics.",
                           MAX_SECONDARIES))  # fmt: skip
    if n_offline_evals == 0:
        flags.append(_flag("no_offline_evals", "No offline eval results are recorded."))

    return {
        "primary_metric": {
            "key": primary.key, "type": primary.type, "direction": primary.direction,
            "baseline": primary.baseline, "sigma": primary.sigma,
            "source_event": src.event if src else None, "source_field": src.field if src else None,
            "dimension": src.dimension if src else None,
        },
        "mde": doc.mde,
        "relative_mde": relative_mde,
        "relative_mde_display": _fmt(relative_mde, "rel") if relative_mde is not None else None,
        "standardized_mde": standardized_mde,
        "alpha": doc.alpha,
        "power": doc.power,
        "analysis_method": doc.analysis_method,
        "planned_sample_size": plan,
        "daily_units": daily_units,
        "estimated_days": days,
        "guardrail_count": len(doc.guardrails),
        "guardrail_dimensions": guardrail_dims,
        "missing_ai_dimensions": missing_dims,
        "secondary_count": len(doc.secondary_metrics),
        "multiple_comparison": doc.multiple_comparison,
        "offline_eval_count": n_offline_evals,
        "flags": flags,
    }  # fmt: skip
