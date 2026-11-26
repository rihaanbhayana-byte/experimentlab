"""Ratio metrics via the delta method (e.g. cost per successful outcome, clicks per session).

A ratio metric is sum(numerator) / sum(denominator) over randomization units (users).
Because numerator and denominator are correlated within a unit, the variance of the ratio
is not the naive per-event variance. The delta method gives

    Var(R) ~= (1/n) * (var_num / mu_d^2 - 2 * mu_n * cov / mu_d^3 + mu_n^2 * var_den / mu_d^4)

See docs/decisions.md D-004.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike
from scipy.stats import norm

from stats._types import Serializable
from stats._validation import (
    as_float_array,
    check_alpha,
    check_finite,
    check_int,
    check_non_negative,
)


@dataclass(frozen=True)
class RatioStats(Serializable):
    """Per-unit sufficient statistics for one arm (sample moments, ddof=1)."""

    n: int
    mean_num: float
    mean_den: float
    var_num: float
    var_den: float
    cov: float

    def __post_init__(self) -> None:
        check_int("n", self.n, minimum=2)
        check_finite("mean_num", self.mean_num)
        check_finite("mean_den", self.mean_den)
        check_non_negative("var_num", self.var_num)
        check_non_negative("var_den", self.var_den)
        check_finite("cov", self.cov)

    @property
    def ratio(self) -> float:
        return self.mean_num / self.mean_den

    @classmethod
    def from_arrays(cls, numerator: ArrayLike, denominator: ArrayLike) -> RatioStats:
        num = as_float_array("numerator", numerator, min_size=2)
        den = as_float_array("denominator", denominator, min_size=2)
        if num.size != den.size:
            raise ValueError(
                f"numerator and denominator must have the same length ({num.size} != {den.size})"
            )
        cov = np.cov(num, den, ddof=1)
        return cls(
            n=int(num.size),
            mean_num=float(num.mean()),
            mean_den=float(den.mean()),
            var_num=float(cov[0, 0]),
            var_den=float(cov[1, 1]),
            cov=float(cov[0, 1]),
        )


def ratio_variance(stats: RatioStats) -> float:
    """Delta-method variance of mean_num / mean_den."""
    if stats.mean_den == 0.0:
        raise ValueError("denominator mean is 0; the ratio is undefined")
    mu_n, mu_d = stats.mean_num, stats.mean_den
    var = (
        stats.var_num / mu_d**2
        - 2.0 * mu_n * stats.cov / mu_d**3
        + mu_n**2 * stats.var_den / mu_d**4
    ) / stats.n
    # Mathematically >= 0 (it is Var(num - R*den) / (n mu_d^2)); clip float rounding.
    return max(var, 0.0)


@dataclass(frozen=True)
class RatioTestResult(Serializable):
    ratio_control: float
    ratio_treatment: float
    diff: float  # treatment - control
    ci: tuple[float, float]
    relative_lift: float | None
    relative_ci: tuple[float, float] | None
    z: float
    p_value: float
    alpha: float


def ratio_diff_se(control: RatioStats, treatment: RatioStats) -> float:
    """Delta-method standard error of ratio_t - ratio_c."""
    return math.sqrt(ratio_variance(control) + ratio_variance(treatment))


def ratio_diff_test(
    control: RatioStats, treatment: RatioStats, alpha: float = 0.05
) -> RatioTestResult:
    """Two-sided z-test on the difference of two ratio metrics (delta-method SEs)."""
    alpha = check_alpha(alpha)
    var_c = ratio_variance(control)
    var_t = ratio_variance(treatment)
    r_c, r_t = control.ratio, treatment.ratio
    diff = r_t - r_c
    se = math.sqrt(var_c + var_t)
    z_crit = float(norm.ppf(1.0 - alpha / 2.0))

    if se == 0.0:
        z = 0.0 if diff == 0.0 else math.copysign(math.inf, diff)
        p_value = 1.0 if diff == 0.0 else 0.0
    else:
        z = diff / se
        p_value = float(2.0 * norm.sf(abs(z)))
    ci = (diff - z_crit * se, diff + z_crit * se)

    relative_lift: float | None = None
    relative_ci: tuple[float, float] | None = None
    if r_c != 0.0:
        relative_lift = r_t / r_c - 1.0
        se_rel = math.sqrt(var_t / r_c**2 + r_t**2 * var_c / r_c**4)
        relative_ci = (relative_lift - z_crit * se_rel, relative_lift + z_crit * se_rel)

    return RatioTestResult(
        ratio_control=r_c,
        ratio_treatment=r_t,
        diff=diff,
        ci=ci,
        relative_lift=relative_lift,
        relative_ci=relative_ci,
        z=z,
        p_value=p_value,
        alpha=alpha,
    )
