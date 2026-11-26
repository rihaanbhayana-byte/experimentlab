"""Power, sample size and minimum detectable effect (MDE), two-sided, normal approximation.

Power is always computed for a *pre-specified* effect (the pre-registered MDE), never for
the observed effect: "observed power" is a function of the p-value and adds no information.
See docs/decisions.md D-007.

`ratio` everywhere means n_treatment / n_control.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from scipy.optimize import brentq
from scipy.stats import norm

from stats._types import Serializable
from stats._validation import check_alpha, check_finite, check_int, check_open_unit, check_positive


@dataclass(frozen=True)
class SampleSizeResult(Serializable):
    n_control: int
    n_treatment: int
    n_total: int
    alpha: float
    power: float


def _z(alpha: float, power: float) -> tuple[float, float]:
    alpha = check_alpha(alpha)
    power = check_open_unit("power", power)
    return float(norm.ppf(1.0 - alpha / 2.0)), float(norm.ppf(power))


def _result(raw_n_control: float, ratio: float, alpha: float, power: float) -> SampleSizeResult:
    n_c = math.ceil(raw_n_control - 1e-9)
    n_t = math.ceil(raw_n_control * ratio - 1e-9)
    return SampleSizeResult(n_c, n_t, n_c + n_t, alpha, power)


def sample_size_proportions(
    baseline: float,
    mde_abs: float,
    alpha: float = 0.05,
    power: float = 0.80,
    ratio: float = 1.0,
) -> SampleSizeResult:
    """Units needed per arm to detect an absolute change `mde_abs` from `baseline`.

    Matches the pooled-SE two-proportion z-test in stats.proportions:
    n_c = (z_a * sqrt(pbar*qbar*(1 + 1/k)) + z_b * sqrt(p1*q1 + p2*q2/k))^2 / mde^2.
    """
    z_a, z_b = _z(alpha, power)
    p1 = check_open_unit("baseline", baseline)
    mde_abs = check_finite("mde_abs", mde_abs)
    if mde_abs == 0.0:
        raise ValueError("mde_abs must be non-zero")
    p2 = check_open_unit("baseline + mde_abs", p1 + mde_abs)
    k = check_positive("ratio", ratio)
    pbar = (p1 + k * p2) / (1.0 + k)
    raw = (
        z_a * math.sqrt(pbar * (1.0 - pbar) * (1.0 + 1.0 / k))
        + z_b * math.sqrt(p1 * (1.0 - p1) + p2 * (1.0 - p2) / k)
    ) ** 2 / mde_abs**2
    return _result(raw, k, alpha, power)


def sample_size_means(
    sigma: float,
    mde: float,
    alpha: float = 0.05,
    power: float = 0.80,
    ratio: float = 1.0,
) -> SampleSizeResult:
    """Units needed per arm to detect a mean difference `mde` given SD `sigma`."""
    z_a, z_b = _z(alpha, power)
    sigma = check_positive("sigma", sigma)
    mde = check_finite("mde", mde)
    if mde == 0.0:
        raise ValueError("mde must be non-zero")
    k = check_positive("ratio", ratio)
    raw = (z_a + z_b) ** 2 * sigma**2 * (1.0 + 1.0 / k) / mde**2
    return _result(raw, k, alpha, power)


def power_from_se(effect: float, se: float, alpha: float = 0.05) -> float:
    """Power of a two-sided z-test to detect `effect` when the estimator has SE `se`.

    Includes both rejection tails, so power at effect 0 equals alpha.
    """
    alpha = check_alpha(alpha)
    effect = check_finite("effect", effect)
    se = check_positive("se", se)
    z_a = float(norm.ppf(1.0 - alpha / 2.0))
    d = abs(effect) / se
    return float(norm.cdf(d - z_a) + norm.cdf(-d - z_a))


def power_means(
    n_control: int, n_treatment: int, sigma: float, effect: float, alpha: float = 0.05
) -> float:
    n_c = check_int("n_control", n_control, minimum=1)
    n_t = check_int("n_treatment", n_treatment, minimum=1)
    sigma = check_positive("sigma", sigma)
    return power_from_se(effect, sigma * math.sqrt(1.0 / n_c + 1.0 / n_t), alpha)


def power_proportions(
    n_control: int, n_treatment: int, p_control: float, p_treatment: float, alpha: float = 0.05
) -> float:
    """Power of the pooled-SE two-proportion z-test (both tails)."""
    alpha = check_alpha(alpha)
    n_c = check_int("n_control", n_control, minimum=1)
    n_t = check_int("n_treatment", n_treatment, minimum=1)
    p_c = check_open_unit("p_control", p_control)
    p_t = check_open_unit("p_treatment", p_treatment)
    z_a = float(norm.ppf(1.0 - alpha / 2.0))
    pbar = (n_c * p_c + n_t * p_t) / (n_c + n_t)
    se0 = math.sqrt(pbar * (1.0 - pbar) * (1.0 / n_c + 1.0 / n_t))
    se1 = math.sqrt(p_c * (1.0 - p_c) / n_c + p_t * (1.0 - p_t) / n_t)
    d = abs(p_t - p_c)
    return float(norm.cdf((d - z_a * se0) / se1) + norm.cdf((-d - z_a * se0) / se1))


def mde_from_se(se: float, alpha: float = 0.05, power: float = 0.80) -> float:
    """Smallest effect detectable with the given power when the estimator has SE `se`."""
    z_a, z_b = _z(alpha, power)
    return (z_a + z_b) * check_positive("se", se)


def units_to_detect(
    effect: float, se: float, n_units: int, alpha: float = 0.05, power: float = 0.80
) -> int:
    """Total units at which `effect` would be detected with the given power.

    Extrapolates the current standard error `se` (at `n_units` total units) as
    SE ∝ 1/sqrt(n): n = n_units * (mde_from_se(se) / |effect|)^2, rounded up. This answers
    "how much more data would this observed effect need", not post-hoc power (D-033).
    """
    effect = check_finite("effect", effect)
    if effect == 0.0:
        raise ValueError("effect must be non-zero")
    n_units = check_int("n_units", n_units, minimum=1)
    ratio = mde_from_se(se, alpha, power) / abs(effect)
    return math.ceil(n_units * ratio * ratio - 1e-9)


def mde_means(
    n_control: int, n_treatment: int, sigma: float, alpha: float = 0.05, power: float = 0.80
) -> float:
    n_c = check_int("n_control", n_control, minimum=1)
    n_t = check_int("n_treatment", n_treatment, minimum=1)
    sigma = check_positive("sigma", sigma)
    return mde_from_se(sigma * math.sqrt(1.0 / n_c + 1.0 / n_t), alpha, power)


def mde_proportions(
    n_control: int,
    n_treatment: int,
    baseline: float,
    alpha: float = 0.05,
    power: float = 0.80,
    direction: int = 1,
) -> float:
    """Smallest absolute change from `baseline` detectable with the given power.

    `direction` is +1 (increase) or -1 (decrease). Returns a positive magnitude.
    Solved numerically against `power_proportions`.
    """
    check_alpha(alpha)
    power = check_open_unit("power", power)
    baseline = check_open_unit("baseline", baseline)
    if direction not in (1, -1):
        raise ValueError(f"direction must be +1 or -1, got {direction}")
    upper = (1.0 - baseline) if direction == 1 else baseline
    eps = 1e-12

    def gap(d: float) -> float:
        return (
            power_proportions(n_control, n_treatment, baseline, baseline + direction * d, alpha)
            - power
        )

    hi = upper - eps
    if gap(hi) < 0.0:
        raise ValueError(
            f"no effect within the valid range is detectable with power {power} at this sample size"
        )
    return float(brentq(gap, eps, hi, xtol=1e-14, rtol=1e-12))
