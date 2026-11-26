"""The "Can I trust this?" diagnostics: SRM, peeking, novelty effect, power, and (for mean
metrics) concentration of the lift in a few heavy users.

Each check returns a CheckResult with status pass / warn / fail / insufficient_data, a
plain-language message, and the underlying numbers in `details`.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy.stats import chisquare
from scipy.stats import t as t_dist

from stats._types import CheckResult
from stats._validation import (
    as_float_array,
    check_alpha,
    check_finite,
    check_int,
    check_open_unit,
    check_positive,
)
from stats.means import SampleStats, welch_se, welch_ttest
from stats.power import mde_from_se, power_from_se
from stats.proportions import proportion_diff_se

# --- Sample ratio mismatch --------------------------------------------------------------


def srm_check(
    observed_counts: Sequence[int],
    planned_allocation: Sequence[float],
    threshold: float = 0.001,
) -> CheckResult:
    """Chi-square goodness-of-fit test of observed arm sizes against the planned split.

    A strict threshold (default 0.001) is used because SRM is checked on every
    experiment and a true SRM is usually extreme. See docs/decisions.md D-006.
    """
    threshold = check_alpha(threshold)
    if len(observed_counts) < 2:
        raise ValueError("SRM check needs at least 2 arms")
    if len(observed_counts) != len(planned_allocation):
        raise ValueError("observed_counts and planned_allocation must have the same length")
    observed = np.array([check_int("observed count", c) for c in observed_counts], dtype=float)
    weights = np.array([check_positive("allocation weight", w) for w in planned_allocation])
    weights = weights / weights.sum()
    total = observed.sum()
    expected = total * weights

    details: dict[str, object] = {
        "observed": [int(x) for x in observed],
        "expected": [float(x) for x in expected],
        "observed_share": [float(x / total) if total else 0.0 for x in observed],
        "planned_share": [float(w) for w in weights],
        "threshold": threshold,
        "df": len(observed) - 1,
    }
    if expected.min() < 5.0:
        return CheckResult(
            "sample_ratio_mismatch",
            "insufficient_data",
            "Too few units to test the traffic split (need at least 5 expected per arm).",
            details,
        )
    res = chisquare(observed, expected)
    chi2, p = float(res.statistic), float(res.pvalue)
    details.update(chi_square=chi2, p_value=p)
    if p < threshold:
        return CheckResult(
            "sample_ratio_mismatch",
            "fail",
            f"Sample ratio mismatch: arm sizes differ from the planned split (p = {p:.2g} < "
            f"{threshold:g}). Assignment or logging is likely broken; do not trust the results "
            "until the cause is found.",
            details,
        )
    return CheckResult(
        "sample_ratio_mismatch",
        "pass",
        f"Arm sizes are consistent with the planned split (p = {p:.2g}).",
        details,
    )


# --- Peeking ----------------------------------------------------------------------------

Design = Literal["fixed_horizon", "sequential"]


def peeking_check(design: Design, planned_n: int, look_ns: Sequence[int]) -> CheckResult:
    """Flag results viewed before the planned sample size under a fixed-horizon design.

    `look_ns` is the total sample size at each time results were viewed.
    """
    if design not in ("fixed_horizon", "sequential"):
        raise ValueError(f"design must be 'fixed_horizon' or 'sequential', got {design!r}")
    planned_n = check_int("planned_n", planned_n, minimum=1)
    looks = [check_int("look n", n) for n in look_ns]
    interim = [n for n in looks if n < planned_n]
    details: dict[str, object] = {
        "design": design,
        "planned_n": planned_n,
        "n_looks": len(looks),
        "n_interim_looks": len(interim),
        "earliest_look_fraction": (min(interim) / planned_n) if interim else None,
    }
    if design == "sequential":
        return CheckResult(
            "peeking",
            "pass",
            "Sequential design: always-valid results may be checked at any time.",
            details,
        )
    if not interim:
        return CheckResult(
            "peeking", "pass", "No results were viewed before the planned sample size.", details
        )
    return CheckResult(
        "peeking",
        "warn",
        f"Results were viewed {len(interim)} time(s) before the planned sample size under a "
        "fixed-horizon design. Repeated looks inflate the false-positive rate. Wait for the "
        "planned sample size, or use the always-valid (mSPRT) results instead.",
        details,
    )


# --- Novelty effect ---------------------------------------------------------------------


@dataclass(frozen=True)
class DailyEffect:
    """Treatment effect estimated within one period (e.g. day since first exposure)."""

    day: float
    effect: float
    se: float


def cohort_effects_proportions(
    cohorts: Sequence[tuple[float, int, int, int, int]],
) -> list[DailyEffect]:
    """Per-cohort effects for the novelty check: (day, x_c, n_c, x_t, n_t) -> DailyEffect.

    A cohort is the units first exposed on a given day. Cohorts with an empty arm, or with
    zero variance in both arms (SE 0, no information), are dropped.
    """
    out: list[DailyEffect] = []
    for day, x_c, n_c, x_t, n_t in cohorts:
        if n_c < 1 or n_t < 1:
            continue
        se = proportion_diff_se(x_c, n_c, x_t, n_t)
        if se > 0.0:
            out.append(DailyEffect(day, x_t / n_t - x_c / n_c, se))
    return out


def cohort_effects_means(
    cohorts: Sequence[tuple[float, SampleStats, SampleStats]],
) -> list[DailyEffect]:
    """Per-cohort effects for mean metrics; cohorts with n < 2 in an arm or SE 0 are dropped."""
    out: list[DailyEffect] = []
    for day, c, t in cohorts:
        if c.n < 2 or t.n < 2:
            continue
        se = welch_se(c, t)
        if se > 0.0:
            out.append(DailyEffect(day, t.mean - c.mean, se))
    return out


def novelty_check(
    daily: Sequence[DailyEffect | tuple[float, float, float]],
    alpha: float = 0.05,
    min_days: int = 3,
) -> CheckResult:
    """Test for a trend in the treatment effect over time (weighted least squares).

    The effect is regressed on day with weights 1/se^2. The slope SE is scaled by
    max(1, residual dispersion), so day-to-day noise beyond the stated SEs does not
    produce false alarms; inference uses a t distribution with k - 2 df.

    warn: significant trend toward zero (effect fading: consistent with novelty).
    pass: no significant trend, or a significant trend away from zero (growing effect).
    """
    alpha = check_alpha(alpha)
    min_days = check_int("min_days", min_days, minimum=3)
    points = [d if isinstance(d, DailyEffect) else DailyEffect(*d) for d in daily]
    x = np.array([check_finite("day", p.day) for p in points])
    y = np.array([check_finite("effect", p.effect) for p in points])
    se = np.array([check_positive("se", p.se) for p in points])
    k = len(points)

    details: dict[str, object] = {"n_days": k}
    if k < min_days:
        return CheckResult(
            "novelty_effect",
            "insufficient_data",
            f"Need at least {min_days} periods to assess a trend in the effect (have {k}).",
            details,
        )
    w = 1.0 / se**2
    x_bar = float(np.sum(w * x) / np.sum(w))
    y_bar = float(np.sum(w * y) / np.sum(w))
    sxx = float(np.sum(w * (x - x_bar) ** 2))
    if sxx == 0.0:
        return CheckResult(
            "novelty_effect",
            "insufficient_data",
            "All estimates are from the same period; no trend can be estimated.",
            details,
        )
    slope = float(np.sum(w * (x - x_bar) * (y - y_bar)) / sxx)
    intercept = y_bar - slope * x_bar
    dispersion = float(np.sum(w * (y - intercept - slope * x) ** 2) / (k - 2))
    slope_se = math.sqrt(max(1.0, dispersion) / sxx)
    t_stat = slope / slope_se
    p = float(2.0 * t_dist.sf(abs(t_stat), k - 2))

    significant = p < alpha
    toward_zero = y_bar != 0.0 and math.copysign(1.0, slope) != math.copysign(1.0, y_bar)
    trend = "none" if not significant else ("decaying" if toward_zero else "growing")
    details.update(
        overall_effect=y_bar,
        slope=slope,
        slope_se=slope_se,
        intercept=intercept,
        dispersion=dispersion,
        p_value=p,
        alpha=alpha,
        trend=trend,
    )
    if trend == "decaying":
        return CheckResult(
            "novelty_effect",
            "warn",
            f"The effect is shrinking over time (slope {slope:.3g} per period, p = {p:.2g}). "
            "This is consistent with a novelty effect; the long-run effect is likely smaller "
            "than the average so far.",
            details,
        )
    if trend == "growing":
        return CheckResult(
            "novelty_effect",
            "pass",
            f"No novelty pattern. The effect is growing over time (p = {p:.2g}), which can "
            "indicate a learning effect; the long-run effect may be larger than the average.",
            details,
        )
    return CheckResult(
        "novelty_effect",
        "pass",
        f"No significant trend in the effect over time (p = {p:.2g}).",
        details,
    )


# --- Power ------------------------------------------------------------------------------


def power_check(
    mde: float,
    current_se: float,
    n_current: int,
    n_planned: int,
    alpha: float = 0.05,
    target_power: float = 0.80,
) -> CheckResult:
    """Power to detect the *pre-registered* MDE at the current standard error.

    Uses the pre-registered MDE, never the observed effect (post-hoc "observed power"
    is a restatement of the p-value). `current_se` comes from the primary metric's test.
    """
    mde = check_finite("mde", mde)
    if mde == 0.0:
        raise ValueError("mde must be non-zero")
    target_power = check_open_unit("target_power", target_power)
    n_current = check_int("n_current", n_current, minimum=0)
    n_planned = check_int("n_planned", n_planned, minimum=1)
    achieved = power_from_se(mde, current_se, alpha)
    mde_now = mde_from_se(current_se, alpha, target_power)
    progress = n_current / n_planned
    details: dict[str, object] = {
        "mde": mde,
        "current_se": float(current_se),
        "achieved_power": achieved,
        "target_power": target_power,
        "mde_at_current_n": mde_now,
        "n_current": n_current,
        "n_planned": n_planned,
        "progress": progress,
    }
    if achieved >= target_power:
        return CheckResult(
            "power",
            "pass",
            f"Power to detect the pre-registered effect ({mde:g}) is {achieved:.0%}, at or "
            f"above the {target_power:.0%} target.",
            details,
        )
    return CheckResult(
        "power",
        "warn",
        f"Under-powered: {achieved:.0%} power to detect the pre-registered effect ({mde:g}); "
        f"target is {target_power:.0%}. At the current sample ({progress:.0%} of planned) the "
        f"smallest reliably detectable effect is {mde_now:.3g}. A non-significant result "
        "here does not show there is no effect.",
        details,
    )


# --- Concentration (heavy users), mean metrics -------------------------------------------

MIN_UNITS_FOR_CONCENTRATION = 100  # so the top 1% is at least one unit per arm


def _top_share(x: np.ndarray, k: int) -> float | None:
    total = float(x.sum())
    return None if total == 0.0 else float(np.sort(x)[-k:].sum() / total)


def concentration_check(
    control: Sequence[float] | np.ndarray,
    treatment: Sequence[float] | np.ndarray,
    top_fraction: float = 0.01,
    alpha: float = 0.05,
) -> CheckResult:
    """Is a per-unit mean difference driven by a few heavy users? (D-039)

    Compares the arms with Welch's t-test on all units, and again with each arm's top
    `top_fraction` of units (by value, ceil(top_fraction * n) units) removed. Warns when
    the full comparison is significant but the trimmed one is not, or changes sign: the
    "average" lift then describes a handful of users, not the typical one. Also reports
    the share of each arm's total that comes from its top units.

    Trimming the top tail of both arms is a robustness diagnostic, not a replacement for
    the pre-registered test.
    """
    alpha = check_alpha(alpha)
    top_fraction = check_open_unit("top_fraction", top_fraction)
    if top_fraction >= 0.5:
        raise ValueError("top_fraction must be below 0.5")
    c = as_float_array("control", control)
    t = as_float_array("treatment", treatment)
    details: dict[str, object] = {"top_fraction": top_fraction, "n_control": int(c.size),
                                  "n_treatment": int(t.size)}  # fmt: skip
    if min(c.size, t.size) < MIN_UNITS_FOR_CONCENTRATION:
        return CheckResult(
            "concentration",
            "insufficient_data",
            f"Needs at least {MIN_UNITS_FOR_CONCENTRATION} units per arm.",
            details,
        )
    k_c = math.ceil(top_fraction * c.size)
    k_t = math.ceil(top_fraction * t.size)
    full = welch_ttest(SampleStats.from_array(c), SampleStats.from_array(t), alpha)
    trimmed_c, trimmed_t = np.sort(c)[: c.size - k_c], np.sort(t)[: t.size - k_t]
    trimmed = welch_ttest(SampleStats.from_array(trimmed_c), SampleStats.from_array(trimmed_t),
                          alpha)  # fmt: skip
    details.update(
        n_removed_per_arm=[k_c, k_t],
        diff_all=full.diff,
        p_value_all=full.p_value,
        diff_trimmed=trimmed.diff,
        ci_trimmed=list(trimmed.ci),
        p_value_trimmed=trimmed.p_value,
        top_share_control=_top_share(c, k_c),
        top_share_treatment=_top_share(t, k_t),
    )
    pct = f"{top_fraction:.0%}"
    significant = full.p_value < alpha
    survives = trimmed.p_value < alpha and (trimmed.diff > 0) == (full.diff > 0)
    if significant and not survives:
        return CheckResult(
            "concentration",
            "warn",
            f"The difference is driven by a few heavy users: without each arm's top {pct} of "
            f"users it is {trimmed.diff:+.3g} (p = {trimmed.p_value:.2g}), versus "
            f"{full.diff:+.3g} (p = {full.p_value:.2g}) with them. The typical user may not "
            "benefit.",
            details,
        )
    if significant:
        message = (f"The difference holds without each arm's top {pct} of users "
                   f"({trimmed.diff:+.3g}, p = {trimmed.p_value:.2g}).")  # fmt: skip
    else:
        message = "No significant difference to explain."
    return CheckResult("concentration", "pass", message, details)
