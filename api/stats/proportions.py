"""Two-sample test for binary metrics (e.g. conversion)."""

from __future__ import annotations

import math
from dataclasses import dataclass

from scipy.stats import norm

from stats._types import Serializable
from stats._validation import check_alpha, check_int


@dataclass(frozen=True)
class ProportionTestResult(Serializable):
    rate_control: float
    rate_treatment: float
    diff: float  # treatment - control
    ci: tuple[float, float]
    relative_lift: float | None  # treatment / control - 1; None when control rate is 0
    relative_ci: tuple[float, float] | None
    z: float
    p_value: float
    alpha: float


def proportion_diff_se(x_control: int, n_control: int, x_treatment: int, n_treatment: int) -> float:
    """Unpooled (Wald) standard error of p_t - p_c: the SE behind the CI in D-002."""
    n_c = check_int("n_control", n_control, minimum=1)
    n_t = check_int("n_treatment", n_treatment, minimum=1)
    x_c = check_int("x_control", x_control)
    x_t = check_int("x_treatment", x_treatment)
    if x_c > n_c or x_t > n_t:
        raise ValueError("successes cannot exceed the number of units")
    p_c, p_t = x_c / n_c, x_t / n_t
    return math.sqrt(p_c * (1.0 - p_c) / n_c + p_t * (1.0 - p_t) / n_t)


def two_proportion_ztest(
    x_control: int, n_control: int, x_treatment: int, n_treatment: int, alpha: float = 0.05
) -> ProportionTestResult:
    """Two-sided two-proportion z-test.

    The test statistic uses the pooled standard error (correct under H0: equal rates).
    The confidence interval for the difference uses the unpooled (Wald) standard error.
    The relative-lift CI uses the delta method. See docs/decisions.md D-002.

    When both arms have rate 0 or both have rate 1 the pooled SE is 0; the test is then
    undefined and reported as z = 0, p = 1.
    """
    alpha = check_alpha(alpha)
    n_c = check_int("n_control", n_control, minimum=1)
    n_t = check_int("n_treatment", n_treatment, minimum=1)
    x_c = check_int("x_control", x_control)
    x_t = check_int("x_treatment", x_treatment)
    if x_c > n_c:
        raise ValueError(f"x_control ({x_c}) cannot exceed n_control ({n_c})")
    if x_t > n_t:
        raise ValueError(f"x_treatment ({x_t}) cannot exceed n_treatment ({n_t})")

    p_c = x_c / n_c
    p_t = x_t / n_t
    diff = p_t - p_c

    pooled = (x_c + x_t) / (n_c + n_t)
    se_pooled = math.sqrt(pooled * (1.0 - pooled) * (1.0 / n_c + 1.0 / n_t))
    if se_pooled == 0.0:
        z, p_value = 0.0, 1.0
    else:
        z = diff / se_pooled
        p_value = float(2.0 * norm.sf(abs(z)))

    var_c = p_c * (1.0 - p_c) / n_c
    var_t = p_t * (1.0 - p_t) / n_t
    z_crit = float(norm.ppf(1.0 - alpha / 2.0))
    half = z_crit * math.sqrt(var_c + var_t)
    ci = (diff - half, diff + half)

    relative_lift: float | None = None
    relative_ci: tuple[float, float] | None = None
    if p_c > 0.0:
        relative_lift = p_t / p_c - 1.0
        se_rel = math.sqrt(var_t / p_c**2 + p_t**2 * var_c / p_c**4)
        relative_ci = (relative_lift - z_crit * se_rel, relative_lift + z_crit * se_rel)

    return ProportionTestResult(
        rate_control=p_c,
        rate_treatment=p_t,
        diff=diff,
        ci=ci,
        relative_lift=relative_lift,
        relative_ci=relative_ci,
        z=z,
        p_value=p_value,
        alpha=alpha,
    )
