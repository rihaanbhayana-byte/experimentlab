"""Welch's t-test for continuous metrics (e.g. revenue, session length, quality score)."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike
from scipy.stats import norm
from scipy.stats import t as t_dist

from stats._types import Serializable
from stats._validation import (
    as_float_array,
    check_alpha,
    check_finite,
    check_int,
    check_non_negative,
)


@dataclass(frozen=True)
class SampleStats(Serializable):
    """Sufficient statistics for one arm: n, mean, sample variance (ddof=1)."""

    n: int
    mean: float
    variance: float

    def __post_init__(self) -> None:
        check_int("n", self.n, minimum=1)
        check_finite("mean", self.mean)
        check_non_negative("variance", self.variance)

    @classmethod
    def from_array(cls, values: ArrayLike) -> SampleStats:
        arr = as_float_array("values", values, min_size=2)
        return cls(n=int(arr.size), mean=float(np.mean(arr)), variance=float(np.var(arr, ddof=1)))


@dataclass(frozen=True)
class WelchTestResult(Serializable):
    mean_control: float
    mean_treatment: float
    diff: float  # treatment - control
    ci: tuple[float, float]
    relative_lift: float | None  # None when the control mean is 0
    relative_ci: tuple[float, float] | None
    t: float
    df: float
    p_value: float
    alpha: float


def welch_se(control: SampleStats, treatment: SampleStats) -> float:
    """Standard error of mean_t - mean_c with unequal variances."""
    return math.sqrt(control.variance / control.n + treatment.variance / treatment.n)


def welch_ttest(
    control: SampleStats, treatment: SampleStats, alpha: float = 0.05
) -> WelchTestResult:
    """Two-sided Welch's t-test (unequal variances) from sufficient statistics.

    The CI for the difference uses the t distribution with Welch-Satterthwaite df.
    The relative-lift CI uses the delta method with a normal critical value.

    If both arms have zero variance the test is degenerate: p = 1 when the means are
    equal, otherwise p = 0 (t = ±inf); df is then reported as n_c + n_t - 2.
    """
    alpha = check_alpha(alpha)
    if control.n < 2 or treatment.n < 2:
        raise ValueError("each arm needs n >= 2 for a t-test")

    diff = treatment.mean - control.mean
    a = control.variance / control.n
    b = treatment.variance / treatment.n
    se = math.sqrt(a + b)

    if se == 0.0:
        df = float(control.n + treatment.n - 2)
        if diff == 0.0:
            t_stat, p_value = 0.0, 1.0
        else:
            t_stat, p_value = math.copysign(math.inf, diff), 0.0
        ci = (diff, diff)
    else:
        df = (a + b) ** 2 / (a**2 / (control.n - 1) + b**2 / (treatment.n - 1))
        t_stat = diff / se
        p_value = float(2.0 * t_dist.sf(abs(t_stat), df))
        crit = float(t_dist.ppf(1.0 - alpha / 2.0, df))
        ci = (diff - crit * se, diff + crit * se)

    relative_lift: float | None = None
    relative_ci: tuple[float, float] | None = None
    if control.mean != 0.0:
        m_c, m_t = control.mean, treatment.mean
        relative_lift = m_t / m_c - 1.0
        se_rel = math.sqrt(b / m_c**2 + m_t**2 * a / m_c**4)
        z_crit = float(norm.ppf(1.0 - alpha / 2.0))
        relative_ci = (relative_lift - z_crit * se_rel, relative_lift + z_crit * se_rel)

    return WelchTestResult(
        mean_control=control.mean,
        mean_treatment=treatment.mean,
        diff=diff,
        ci=ci,
        relative_lift=relative_lift,
        relative_ci=relative_ci,
        t=t_stat,
        df=df,
        p_value=p_value,
        alpha=alpha,
    )
