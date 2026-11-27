"""Experiment results: DuckDB aggregates -> stats engine -> one response (D-024, D-026).

This module only routes data. Every number in the output comes from a function in
`stats` (or is a count from `analytics`); nothing here does inference or arithmetic on
estimates beyond picking fields. Simulated experiments carry `is_simulated` through to
every response (CLAUDE.md rule 5).
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

import duckdb
from pydantic import BaseModel

import analytics
from analytics import ExperimentRef
from app.schemas import (
    Dimension,
    ExperimentOut,
    ExperimentStatus,
    Guardrail,
    Metric,
    MetricSource,
    MetricType,
    resolve_source,
)
from stats.bayes import prob_improvement_beta, prob_improvement_normal
from stats.decision import (
    GuardrailStatus,
    PrimaryOutcome,
    Verdict,
    decide,
    guardrail_check,
    normal_ci,
    overall_verdict,
    se_from_ci,
)
from stats.means import welch_se, welch_ttest
from stats.multiple import benjamini_hochberg, holm
from stats.offline_online import compare_offline_online
from stats.proportions import proportion_diff_se, two_proportion_ztest
from stats.quantiles import bootstrap_quantile_diff
from stats.ratio import ratio_diff_se, ratio_diff_test
from stats.sequential import msprt
from stats.trust import (
    cohort_effects_means,
    cohort_effects_proportions,
    concentration_check,
    novelty_check,
    peeking_check,
    power_check,
    srm_check,
)

BOOTSTRAP_RESAMPLES = 1000

# --- Response models -------------------------------------------------------------------

Role = Literal["primary", "secondary", "guardrail"]
MetricStatus = Literal["ok", "no_source", "insufficient_data"]


def _num(x: float | None) -> float | None:
    """JSON has no NaN/Infinity: report non-finite values as null."""
    return None if x is None or not math.isfinite(x) else float(x)


def _pair(ci: tuple[float, float] | None) -> tuple[float | None, float | None] | None:
    return None if ci is None else (_num(ci[0]), _num(ci[1]))


class SourceOut(BaseModel):
    event: str
    field: str
    denominator_event: str | None = None
    denominator_field: str | None = None


class AlwaysValidOut(BaseModel):
    method: Literal["msprt"] = "msprt"
    p_value: float | None
    ci: tuple[float | None, float | None]
    tau: float


class GuardrailOut(BaseModel):
    status: GuardrailStatus
    harm: float | None
    harm_ci: tuple[float | None, float | None]
    max_degradation: float
    worse_direction: str
    message: str


class MetricResultOut(BaseModel):
    key: str
    role: Role
    type: MetricType
    dimension: Dimension
    direction: str | None  # expected direction (primary/secondary)
    quantile: float | None
    source: SourceOut | None
    status: MetricStatus
    message: str | None = None
    method: str | None = None
    n_control: int | None = None
    n_treatment: int | None = None
    control_value: float | None = None
    treatment_value: float | None = None
    diff: float | None = None
    ci: tuple[float | None, float | None] | None = None
    se: float | None = None
    relative_lift: float | None = None
    relative_ci: tuple[float | None, float | None] | None = None
    p_value: float | None = None
    adjusted_p_value: float | None = None  # secondaries, after the pre-registered correction
    significant: bool | None = None
    always_valid: AlwaysValidOut | None = None  # primary, sequential designs
    guardrail: GuardrailOut | None = None


class CheckOut(BaseModel):
    name: str
    status: str
    message: str
    details: dict[str, Any]


class DailyEffectOut(BaseModel):
    day: float
    effect: float
    se: float
    ci: tuple[float, float]


class ProbabilityOut(BaseModel):
    probability: float
    method: str
    prior: tuple[int, int] | None


class DecisionOut(BaseModel):
    verdict: Verdict
    reasons: list[str]


class OfflineOnlineOut(BaseModel):
    eval_name: str
    metric_key: str
    is_primary: bool
    same_scale: bool
    offline_delta: float
    offline_se: float
    online_delta: float | None
    online_se: float | None
    direction_agrees: bool | None
    gap: float | None
    gap_se: float | None
    p_value: float | None
    gap_significant: bool | None
    message: str | None


class SegmentResultOut(BaseModel):
    """One segment's primary-metric comparison. Always exploratory (D-038)."""

    segment: str
    n_control: int
    n_treatment: int
    control_value: float | None = None
    treatment_value: float | None = None
    diff: float | None = None
    ci: tuple[float | None, float | None] | None = None
    p_value: float | None = None
    adjusted_p_value: float | None = None  # Benjamini-Hochberg across this comparison's segments
    significant_adjusted: bool | None = None
    message: str | None = None


SEGMENT_NOTE = (
    "Exploratory: segments were not pre-registered. With several segments, some will look "
    "significant by chance; adjusted p-values use Benjamini-Hochberg across segments. "
    "Treat a segment-only effect as a hypothesis for a new pre-registered experiment."
)


class ComparisonOut(BaseModel):
    variant: str
    primary: MetricResultOut
    secondaries: list[MetricResultOut]
    guardrails: list[MetricResultOut]
    probability_of_improvement: ProbabilityOut | None
    power: CheckOut | None
    novelty: CheckOut | None
    daily_effects: list[DailyEffectOut]
    decision: DecisionOut
    offline_online: list[OfflineOnlineOut]
    # Exploratory, never part of the verdict (D-038, D-039).
    segments: list[SegmentResultOut] = []
    segment_note: str | None = None
    concentration: CheckOut | None = None


class ArmOut(BaseModel):
    variant: str
    weight: int
    n_units: int


class ResultsOut(BaseModel):
    experiment_key: str
    name: str
    is_simulated: bool
    status: ExperimentStatus
    analysis_method: str
    alpha: float
    multiple_comparison: str
    control_variant: str
    n_units: int
    planned_units: int | None
    progress: float | None
    collecting: bool
    days_running: float | None
    data_window: tuple[datetime, datetime] | None
    arms: list[ArmOut]
    srm: CheckOut
    peeking: CheckOut
    comparisons: list[ComparisonOut]
    verdict: Verdict | Literal["not_started"]
    verdict_variant: str | None
    headline: str
    preregistration_sha256: str | None
    amended: bool


# --- Inputs ----------------------------------------------------------------------------


@dataclass(frozen=True)
class OfflineEval:
    variant: str
    metric_key: str
    eval_name: str
    offline_delta: float
    offline_se: float
    same_scale: bool


@dataclass(frozen=True)
class _Spec:
    key: str
    role: Role
    type: MetricType
    direction: str | None
    quantile: float | None
    source: MetricSource | None
    guardrail: Guardrail | None = None


def _spec(m: Metric | Guardrail, role: Role) -> _Spec:
    if isinstance(m, Guardrail):
        return _Spec(m.metric_key, role, m.type, None, m.quantile,
                     resolve_source(m.metric_key, m.type, m.source), m)  # fmt: skip
    return _Spec(
        m.key, role, m.type, m.direction, m.quantile, resolve_source(m.key, m.type, m.source)
    )


def _seed(*parts: str) -> int:
    """Deterministic bootstrap seed per experiment and metric."""
    return int.from_bytes(hashlib.sha256(":".join(parts).encode()).digest()[:4], "big")


# --- Analysis --------------------------------------------------------------------------


@dataclass
class _Ctx:
    con: duckdb.DuckDBPyConnection
    ref: ExperimentRef
    alpha: float
    control: str
    cache: dict[tuple[Any, ...], Any] = field(default_factory=dict)

    def memo(self, key: tuple[Any, ...], fn: Callable[[], Any]) -> Any:
        if key not in self.cache:
            self.cache[key] = fn()
        return self.cache[key]


def _base(spec: _Spec) -> dict[str, Any]:
    src = spec.source
    return {
        "key": spec.key,
        "role": spec.role,
        "type": spec.type,
        "dimension": src.dimension if src else "behavior",
        "direction": spec.direction,
        "quantile": spec.quantile,
        "source": None
        if src is None
        else SourceOut(
            event=src.event,
            field=src.field,
            denominator_event=src.denominator.event if src.denominator else None,
            denominator_field=src.denominator.field if src.denominator else None,
        ),
    }


def _insufficient(spec: _Spec, message: str) -> MetricResultOut:
    return MetricResultOut(**_base(spec), status="insufficient_data", message=message)


def _metric(ctx: _Ctx, spec: _Spec, variant: str) -> MetricResultOut:
    src = spec.source
    if src is None:
        return MetricResultOut(
            **_base(spec),
            status="no_source",
            message="No event source was declared for this metric, so it can't be computed.",
        )
    c, t, a = ctx.control, variant, ctx.alpha
    con, ref = ctx.con, ctx.ref

    if spec.type == "proportion":
        counts = ctx.memo(("conv", src.event),
                          lambda: analytics.conversion_counts(con, ref, src.event))  # fmt: skip
        if c not in counts or t not in counts:
            return _insufficient(spec, "No exposed units in one of the arms yet.")
        (x_c, n_c), (x_t, n_t) = counts[c], counts[t]
        r = two_proportion_ztest(x_c, n_c, x_t, n_t, a)
        return MetricResultOut(
            **_base(spec), status="ok", method="two_proportion_z",
            n_control=n_c, n_treatment=n_t,
            control_value=r.rate_control, treatment_value=r.rate_treatment,
            diff=r.diff, ci=_pair(r.ci), se=proportion_diff_se(x_c, n_c, x_t, n_t),
            relative_lift=_num(r.relative_lift), relative_ci=_pair(r.relative_ci),
            p_value=r.p_value, significant=r.p_value < a,
        )  # fmt: skip

    if spec.type == "mean":
        stats = ctx.memo(("mean", src.event, src.field),
                         lambda: analytics.mean_stats(con, ref, src.event, src.field))  # fmt: skip
        if c not in stats or t not in stats or stats[c].n < 2 or stats[t].n < 2:
            return _insufficient(spec, "Each arm needs at least 2 exposed units.")
        r = welch_ttest(stats[c], stats[t], a)
        return MetricResultOut(
            **_base(spec), status="ok", method="welch_t",
            n_control=stats[c].n, n_treatment=stats[t].n,
            control_value=r.mean_control, treatment_value=r.mean_treatment,
            diff=r.diff, ci=_pair(r.ci), se=welch_se(stats[c], stats[t]),
            relative_lift=_num(r.relative_lift), relative_ci=_pair(r.relative_ci),
            p_value=r.p_value, significant=r.p_value < a,
        )  # fmt: skip

    if spec.type == "ratio":
        den = src.denominator
        assert den is not None  # guaranteed by MetricSource validation
        stats = ctx.memo(
            ("ratio", src.event, src.field, den.event, den.field),
            lambda: analytics.ratio_stats(con, ref, (src.event, src.field), (den.event, den.field)),
        )
        if c not in stats or t not in stats:
            return _insufficient(spec, "Each arm needs at least 2 exposed units.")
        try:
            r = ratio_diff_test(stats[c], stats[t], a)
            se = ratio_diff_se(stats[c], stats[t])
        except (ValueError, ZeroDivisionError):
            return _insufficient(spec, f"No {den.event} events in one of the arms yet.")
        return MetricResultOut(
            **_base(spec), status="ok", method="delta_method",
            n_control=stats[c].n, n_treatment=stats[t].n,
            control_value=r.ratio_control, treatment_value=r.ratio_treatment,
            diff=r.diff, ci=_pair(r.ci), se=se,
            relative_lift=_num(r.relative_lift), relative_ci=_pair(r.relative_ci),
            p_value=r.p_value, significant=r.p_value < a,
        )  # fmt: skip

    # quantile
    assert spec.quantile is not None
    values = ctx.memo(("req", src.event, src.field),
                      lambda: analytics.request_values(con, ref, src.event, src.field))  # fmt: skip
    if c not in values or t not in values or values[c][0].size < 2 or values[t][0].size < 2:
        return _insufficient(spec, f"Each arm needs at least 2 {src.event} events.")
    (v_c, u_c), (v_t, u_t) = values[c], values[t]
    q = bootstrap_quantile_diff(
        v_c, v_t, spec.quantile, seed=_seed(ref.key, spec.key, variant),
        n_resamples=BOOTSTRAP_RESAMPLES, alpha=a, control_clusters=u_c, treatment_clusters=u_t,
    )  # fmt: skip
    return MetricResultOut(
        **_base(spec), status="ok", method="cluster_bootstrap",
        n_control=len(set(u_c.tolist())), n_treatment=len(set(u_t.tolist())),
        control_value=q.quantile_control, treatment_value=q.quantile_treatment,
        diff=q.diff, ci=_pair(q.ci), se=se_from_ci(q.ci, a),
        relative_lift=_num(q.relative_diff), p_value=q.p_value, significant=q.p_value < a,
    )  # fmt: skip


def _check_out(c: Any) -> CheckOut:
    return CheckOut(name=c.name, status=c.status, message=c.message, details=dict(c.details))


def _with_guardrail(m: MetricResultOut, g: Guardrail) -> MetricResultOut:
    if m.status != "ok" or m.diff is None or m.ci is None or None in m.ci:
        out = GuardrailOut(
            status="insufficient_data", harm=None, harm_ci=(None, None),
            max_degradation=g.max_degradation, worse_direction=g.worse_direction,
            message=m.message or "Not enough data to check this guardrail.",
        )  # fmt: skip
    else:
        lo, hi = m.ci
        assert lo is not None and hi is not None
        r = guardrail_check(m.diff, (lo, hi), g.worse_direction, g.max_degradation)
        out = GuardrailOut(
            status=r.status, harm=r.harm, harm_ci=r.harm_ci, max_degradation=r.max_degradation,
            worse_direction=r.worse_direction, message=r.message,
        )  # fmt: skip
    return m.model_copy(update={"guardrail": out})


def _adjust(secondaries: list[MetricResultOut], method: str, alpha: float) -> list[MetricResultOut]:
    tested = [i for i, m in enumerate(secondaries) if m.p_value is not None]
    if not tested:
        return secondaries
    pvals = [secondaries[i].p_value for i in tested]
    correct = holm if method == "holm" else benjamini_hochberg
    res = correct(pvals, alpha)  # type: ignore[arg-type]
    out = list(secondaries)
    for j, i in enumerate(tested):
        out[i] = out[i].model_copy(
            update={"adjusted_p_value": res.adjusted[j], "significant": res.reject[j]}
        )
    return out


def _novelty(ctx: _Ctx, spec: _Spec, variant: str) -> tuple[CheckOut | None, list[DailyEffectOut]]:
    src = spec.source
    if src is None or spec.type not in ("proportion", "mean"):
        return (
            CheckOut(
                name="novelty_effect", status="insufficient_data",
                message="The novelty check supports proportion and mean primary metrics.",
                details={},
            ),
            [],
        )  # fmt: skip
    c, t = ctx.control, variant
    if spec.type == "proportion":
        cohorts = ctx.memo(
            ("cohort_conv", src.event),
            lambda: analytics.cohort_conversion_counts(ctx.con, ctx.ref, src.event),
        )
        daily = cohort_effects_proportions(
            [
                (d, *arms[c], *arms[t])
                for d, arms in sorted(cohorts.items())
                if c in arms and t in arms
            ]
        )
    else:
        cohorts = ctx.memo(
            ("cohort_mean", src.event, src.field),
            lambda: analytics.cohort_mean_stats(ctx.con, ctx.ref, src.event, src.field),
        )
        daily = cohort_effects_means(
            [
                (d, arms[c], arms[t])
                for d, arms in sorted(cohorts.items())
                if c in arms and t in arms
            ]
        )
    check = novelty_check(daily, alpha=ctx.alpha)
    points = [
        DailyEffectOut(day=d.day, effect=d.effect, se=d.se, ci=normal_ci(d.effect, d.se, ctx.alpha))
        for d in daily
    ]
    return _check_out(check), points


MIN_SEGMENT_UNITS = 2


def _segments(ctx: _Ctx, spec: _Spec, variant: str) -> list[SegmentResultOut]:
    """Primary-metric effect per segment, BH-adjusted across segments (exploratory)."""
    src = spec.source
    if src is None or spec.type not in ("proportion", "mean"):
        return []
    c, t, a = ctx.control, variant, ctx.alpha
    out: list[SegmentResultOut] = []
    if spec.type == "proportion":
        by_seg = ctx.memo(
            ("seg_conv", src.event),
            lambda: analytics.segment_conversion_counts(ctx.con, ctx.ref, src.event),
        )
        for seg, arms in sorted(by_seg.items()):
            n_c = arms.get(c, (0, 0))[1]
            n_t = arms.get(t, (0, 0))[1]
            if min(n_c, n_t) < MIN_SEGMENT_UNITS:
                out.append(SegmentResultOut(segment=seg, n_control=n_c, n_treatment=n_t,
                                            message="Too few units in one arm."))  # fmt: skip
                continue
            r = two_proportion_ztest(*arms[c], *arms[t], a)
            out.append(SegmentResultOut(
                segment=seg, n_control=n_c, n_treatment=n_t, control_value=r.rate_control,
                treatment_value=r.rate_treatment, diff=r.diff, ci=_pair(r.ci), p_value=r.p_value,
            ))  # fmt: skip
    else:
        by_seg_m = ctx.memo(
            ("seg_mean", src.event, src.field),
            lambda: analytics.segment_mean_stats(ctx.con, ctx.ref, src.event, src.field),
        )
        for seg, arms_m in sorted(by_seg_m.items()):
            sc, st = arms_m.get(c), arms_m.get(t)
            n_c, n_t = (sc.n if sc else 0), (st.n if st else 0)
            if sc is None or st is None or min(n_c, n_t) < MIN_SEGMENT_UNITS:
                out.append(SegmentResultOut(segment=seg, n_control=n_c, n_treatment=n_t,
                                            message="Too few units in one arm."))  # fmt: skip
                continue
            w = welch_ttest(sc, st, a)
            out.append(SegmentResultOut(
                segment=seg, n_control=n_c, n_treatment=n_t, control_value=w.mean_control,
                treatment_value=w.mean_treatment, diff=w.diff, ci=_pair(w.ci),
                p_value=w.p_value,
            ))  # fmt: skip
    tested = [i for i, sgm in enumerate(out) if sgm.p_value is not None]
    if tested:
        res = benjamini_hochberg([out[i].p_value for i in tested], a)  # type: ignore[misc]
        for j, i in enumerate(tested):
            out[i] = out[i].model_copy(update={"adjusted_p_value": res.adjusted[j],
                                               "significant_adjusted": res.reject[j]})  # fmt: skip
    return out


def _concentration(ctx: _Ctx, spec: _Spec, variant: str) -> CheckOut | None:
    """Heavy-user check for mean primaries (D-039)."""
    src = spec.source
    if src is None or spec.type != "mean":
        return None
    totals = ctx.memo(
        ("unit_totals", src.event, src.field),
        lambda: analytics.unit_totals(ctx.con, ctx.ref, src.event, src.field),
    )
    if ctx.control not in totals or variant not in totals:
        return None
    return _check_out(concentration_check(totals[ctx.control], totals[variant], alpha=ctx.alpha))


def _offline_online(
    evals: Sequence[OfflineEval], metrics: Sequence[MetricResultOut], alpha: float, primary: str
) -> list[OfflineOnlineOut]:
    by_key = {m.key: m for m in metrics}
    out = []
    for e in evals:
        m = by_key.get(e.metric_key)
        base: dict[str, Any] = {
            "eval_name": e.eval_name, "metric_key": e.metric_key,
            "is_primary": e.metric_key == primary, "same_scale": e.same_scale,
            "offline_delta": e.offline_delta, "offline_se": e.offline_se,
        }  # fmt: skip
        if m is None or m.status != "ok" or m.diff is None or m.se is None:
            msg = "No online result for this metric yet." if m else "Metric is not in the plan."
            out.append(OfflineOnlineOut(
                **base, online_delta=None, online_se=None, direction_agrees=None, gap=None,
                gap_se=None, p_value=None, gap_significant=None, message=msg,
            ))  # fmt: skip
            continue
        try:
            r = compare_offline_online(
                e.offline_delta, e.offline_se, m.diff, m.se, e.same_scale, alpha
            )
        except ValueError as exc:
            out.append(OfflineOnlineOut(
                **base, online_delta=m.diff, online_se=m.se, direction_agrees=None, gap=None,
                gap_se=None, p_value=None, gap_significant=None, message=str(exc),
            ))  # fmt: skip
            continue
        out.append(OfflineOnlineOut(
            **base, online_delta=r.online_delta, online_se=m.se,
            direction_agrees=r.direction_agrees, gap=_num(r.gap), gap_se=_num(r.gap_se),
            p_value=_num(r.p_value), gap_significant=r.gap_significant, message=None,
        ))  # fmt: skip
    return out


# Display names for verdicts (D-030). The verdict codes themselves are unchanged.
VERDICT_LABELS: dict[str, str] = {
    "ship": "Launch",
    "tradeoff": "Iterate",
    "inconclusive": "Iterate",
    "dont_ship": "Kill",
    "keep_running": "Keep collecting",
    "invalid": "Invalid",
    "not_started": "Not started",
}


_STATUS_RANK = {"fail": 3, "warn": 2, "insufficient_data": 1, "pass": 0}


def worst_status(statuses: list[str]) -> str | None:
    """The most serious trust-check status (fail > warn > insufficient_data > pass), for
    the dashboard list's one trust light (D-045). Ranking statuses, not statistics."""
    known = [s for s in statuses if s in _STATUS_RANK]
    return max(known, key=_STATUS_RANK.__getitem__) if known else None


def trust_rollup(r: ResultsOut) -> str | None:
    """Worst of SRM, peeking, and each comparison's power and novelty checks."""
    statuses = [r.srm.status, r.peeking.status]
    for c in r.comparisons:
        statuses += [chk.status for chk in (c.power, c.novelty) if chk is not None]
    return worst_status(statuses)


def headline(
    verdict: str, variant: str | None, progress: float | None, primary_significant: bool | None
) -> str:
    """One plain sentence explaining the verdict, for the banner and the list."""
    text = _headline(verdict, variant, progress, primary_significant)
    return text[:1].upper() + text[1:]


def _headline(
    verdict: str, variant: str | None, progress: float | None, primary_significant: bool | None
) -> str:
    v = variant or "the treatment"
    if verdict == "ship":
        return f"Launch {v}: it won on the primary metric and every guardrail held"
    if verdict == "tradeoff":
        return f"{v} wins on the primary metric but breaches a guardrail"
    if verdict == "inconclusive":
        if primary_significant:
            return f"{v} improved the primary metric, but a guardrail can't be cleared yet"
        return "No significant effect, and too little data to rule one out"
    if verdict == "dont_ship":
        if primary_significant:
            return f"{v} made the primary metric worse"
        return f"{v} had no worthwhile effect, with enough data to tell"
    if verdict == "keep_running":
        if progress is None:
            return "No data yet"
        return f"Results aren't final: {progress:.0%} of the planned sample so far"
    if verdict == "invalid":
        return "Traffic split is broken: fix assignment or logging before reading results"
    return "Not started"


def analyze(
    con: duckdb.DuckDBPyConnection,
    exp: ExperimentOut,
    look_ns: Sequence[int],
    offline_evals: Sequence[OfflineEval],
    now: datetime,
) -> ResultsOut:
    """Full results for a started experiment. `now` is passed in (no clock reads here)."""
    pre = exp.preregistration
    doc = pre.document
    planned: int | None = (
        pre.planned_sample_size["total_units"] if pre.planned_sample_size else None
    )
    ref = analytics.load_experiment(con, exp.key)
    control = exp.variants[0].key
    ctx = _Ctx(con, ref, doc.alpha, control)

    counts = analytics.exposure_counts(con, ref)
    n_units = sum(counts.values())
    srm = _check_out(
        srm_check([counts[v.key] for v in exp.variants], [v.weight for v in exp.variants])
    )
    peeking = _check_out(peeking_check(doc.analysis_method, planned or 1, look_ns))
    progress = n_units / planned if planned else None
    collecting = (
        exp.status == "running"
        and doc.analysis_method == "fixed_horizon"
        and planned is not None
        and n_units < planned
    )

    primary_spec = _spec(doc.primary_metric, "primary")
    secondary_specs = [_spec(m, "secondary") for m in doc.secondary_metrics]
    guardrail_specs = [_spec(g, "guardrail") for g in doc.guardrails]

    comparisons: list[ComparisonOut] = []
    for v in exp.variants[1:]:
        primary = _metric(ctx, primary_spec, v.key)
        prob: ProbabilityOut | None = None
        power: CheckOut | None = None
        outcome: PrimaryOutcome | None = None
        if primary.status == "ok":
            assert primary.diff is not None and primary.se is not None
            direction = doc.primary_metric.direction
            if doc.analysis_method == "sequential":
                av = (
                    msprt(primary.diff, primary.se**2, abs(doc.mde), doc.alpha)
                    if primary.se > 0
                    else None
                )
                if av is not None:
                    primary = primary.model_copy(update={
                        "always_valid": AlwaysValidOut(
                            p_value=av.p_value, ci=_pair(av.ci), tau=av.tau  # type: ignore[arg-type]
                        ),
                        "significant": av.p_value < doc.alpha,
                    })  # fmt: skip
            sig = bool(primary.significant)
            outcome = PrimaryOutcome(
                significant=sig,
                direction_ok=((primary.diff > 0) == (direction == "increase")) if sig else None,
            )
            if primary.type == "proportion":
                assert primary_spec.source is not None
                conv = ctx.cache[("conv", primary_spec.source.event)]
                p = prob_improvement_beta(*conv[control], *conv[v.key], direction)
            else:
                p = prob_improvement_normal(primary.diff, primary.se, direction)
            prob = ProbabilityOut(probability=p.probability, method=p.method, prior=p.prior)
            if primary.se > 0 and planned:
                power = _check_out(power_check(
                    doc.mde, primary.se, n_units, planned, doc.alpha, doc.power,
                ))  # fmt: skip
        if power is None:
            power = CheckOut(
                name="power", status="insufficient_data",
                message="Not enough primary-metric data to assess power yet.", details={},
            )  # fmt: skip

        secondaries = _adjust(
            [_metric(ctx, s, v.key) for s in secondary_specs], doc.multiple_comparison, doc.alpha
        )
        guardrails = [
            _with_guardrail(_metric(ctx, s, v.key), s.guardrail)  # type: ignore[arg-type]
            for s in guardrail_specs
        ]
        novelty, daily = _novelty(ctx, primary_spec, v.key)
        segments = _segments(ctx, primary_spec, v.key)
        decision = decide(
            outcome,
            {g.key: g.guardrail.status for g in guardrails if g.guardrail},
            srm.status,  # type: ignore[arg-type]
            power.status,  # type: ignore[arg-type]
            novelty.status if novelty else None,  # type: ignore[arg-type]
            collecting,
        )
        comparisons.append(ComparisonOut(
            variant=v.key, primary=primary, secondaries=secondaries, guardrails=guardrails,
            probability_of_improvement=prob, power=power, novelty=novelty, daily_effects=daily,
            decision=DecisionOut(verdict=decision.verdict, reasons=list(decision.reasons)),
            offline_online=_offline_online(
                [e for e in offline_evals if e.variant == v.key],
                [primary, *secondaries, *guardrails], doc.alpha, primary.key,
            ),
            segments=segments, segment_note=SEGMENT_NOTE if segments else None,
            concentration=_concentration(ctx, primary_spec, v.key),
        ))  # fmt: skip

    verdict, verdict_variant = overall_verdict(
        [(c.variant, c.decision.verdict) for c in comparisons]
    )
    window = analytics.data_window(con, ref)
    end = exp.stopped_at or now
    start = window[0] if window else exp.started_at
    days = max(0.0, (end - start).total_seconds() / 86400) if start else None
    return ResultsOut(
        experiment_key=exp.key, name=exp.name, is_simulated=exp.is_simulated, status=exp.status,
        analysis_method=doc.analysis_method, alpha=doc.alpha,
        multiple_comparison=doc.multiple_comparison, control_variant=control,
        n_units=n_units, planned_units=planned, progress=progress, collecting=collecting,
        days_running=days, data_window=window,
        arms=[ArmOut(variant=v.key, weight=v.weight, n_units=counts[v.key]) for v in exp.variants],
        srm=srm, peeking=peeking, comparisons=comparisons,
        verdict=verdict, verdict_variant=verdict_variant,
        headline=headline(
            verdict,
            verdict_variant,
            progress,
            next(
                (c.primary.significant for c in comparisons if c.variant == verdict_variant),
                None,
            ),
        ),
        preregistration_sha256=pre.current_sha256, amended=bool(pre.amendments),
    )  # fmt: skip
