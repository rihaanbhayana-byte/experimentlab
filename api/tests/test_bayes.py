"""Bayesian probability of improvement (D-022).

Reference values are computed independently of the implementation: by numerical
integration of the two Beta posteriors with scipy.integrate.quad, and for the normal
case directly from the standard normal CDF.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy import integrate
from scipy.stats import beta as beta_dist
from scipy.stats import norm

from stats.bayes import prob_improvement_beta, prob_improvement_normal


def _quad_reference(x_c: int, n_c: int, x_t: int, n_t: int, a: int = 1, b: int = 1) -> float:
    """P(p_t > p_c) = integral of f_t(x) * F_c(x) dx over [0, 1]."""
    c = beta_dist(a + x_c, b + n_c - x_c)
    t = beta_dist(a + x_t, b + n_t - x_t)
    lo = min(c.ppf(1e-12), t.ppf(1e-12))
    hi = max(c.isf(1e-12), t.isf(1e-12))
    val, _ = integrate.quad(lambda x: t.pdf(x) * c.cdf(x), lo, hi, limit=500, epsabs=1e-13)
    return float(val)


@pytest.mark.parametrize(
    ("x_c", "n_c", "x_t", "n_t"),
    [
        (10, 100, 15, 100),
        (3, 20, 1, 20),
        (0, 10, 2, 10),
        (120, 1000, 150, 1000),
        (50, 200, 50, 200),
        (7, 30, 12, 45),
        (2000, 10000, 2100, 10000),
    ],
)
def test_beta_matches_numerical_integration(x_c: int, n_c: int, x_t: int, n_t: int) -> None:
    res = prob_improvement_beta(x_c, n_c, x_t, n_t, "increase")
    assert res.probability == pytest.approx(_quad_reference(x_c, n_c, x_t, n_t), abs=1e-8)
    assert res.method == "beta_binomial"


def test_beta_known_value_and_monte_carlo() -> None:
    # Independent Monte Carlo check (seeded): 10/100 vs 15/100, Beta(1, 1) prior.
    rng = np.random.default_rng(1)
    c = rng.beta(11, 91, 2_000_000)
    t = rng.beta(16, 86, 2_000_000)
    mc = float(np.mean(t > c))
    res = prob_improvement_beta(10, 100, 15, 100, "increase")
    assert res.probability == pytest.approx(mc, abs=2e-3)
    assert 0.85 < res.probability < 0.87


def test_beta_identical_arms_is_one_half_and_symmetric() -> None:
    assert prob_improvement_beta(0, 0, 0, 0, "increase").probability == pytest.approx(0.5)
    assert prob_improvement_beta(30, 100, 30, 100, "increase").probability == pytest.approx(
        0.5, abs=1e-12
    )
    up = prob_improvement_beta(12, 80, 20, 90, "increase").probability
    down = prob_improvement_beta(12, 80, 20, 90, "decrease").probability
    assert up + down == pytest.approx(1.0, abs=1e-12)
    swapped = prob_improvement_beta(20, 90, 12, 80, "increase").probability
    assert swapped == pytest.approx(down, abs=1e-12)


def test_beta_custom_prior() -> None:
    res = prob_improvement_beta(4, 40, 9, 40, "increase", prior_alpha=2, prior_beta=5)
    assert res.probability == pytest.approx(_quad_reference(4, 40, 9, 40, 2, 5), abs=1e-8)
    assert res.prior == (2, 5)


def test_beta_large_counts_are_stable() -> None:
    res = prob_improvement_beta(200_000, 1_000_000, 201_500, 1_000_000, "increase")
    # Normal approximation is excellent at this size.
    se = math.sqrt(0.2 * 0.8 / 1e6 + 0.2015 * 0.7985 / 1e6)
    assert res.probability == pytest.approx(float(norm.cdf(0.0015 / se)), abs=1e-3)
    assert 0.0 <= res.probability <= 1.0


def test_beta_is_deterministic() -> None:
    a = prob_improvement_beta(123, 1000, 140, 1000, "increase")
    b = prob_improvement_beta(123, 1000, 140, 1000, "increase")
    assert a == b


@pytest.mark.parametrize(
    ("args", "match"),
    [
        ((5, 4, 1, 10), "cannot exceed"),
        ((1, 10, 11, 10), "cannot exceed"),
        ((-1, 10, 1, 10), "x_control"),
        ((1.5, 10, 1, 10), "x_control"),
    ],
)
def test_beta_rejects_bad_counts(args: tuple[int, int, int, int], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        prob_improvement_beta(*args, "increase")


def test_beta_rejects_bad_prior_and_direction() -> None:
    with pytest.raises(ValueError, match="prior_alpha"):
        prob_improvement_beta(1, 10, 1, 10, "increase", prior_alpha=0)
    with pytest.raises(ValueError, match="direction"):
        prob_improvement_beta(1, 10, 1, 10, "up")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("diff", "se", "direction", "expected"),
    [
        (0.02, 0.01, "increase", float(norm.cdf(2.0))),
        (0.02, 0.01, "decrease", float(norm.cdf(-2.0))),
        (-1.5, 1.0, "decrease", float(norm.cdf(1.5))),
        (0.0, 0.3, "increase", 0.5),
    ],
)
def test_normal(diff: float, se: float, direction: str, expected: float) -> None:
    res = prob_improvement_normal(diff, se, direction)  # type: ignore[arg-type]
    assert res.probability == pytest.approx(expected, abs=1e-15)
    assert res.method == "normal_flat_prior"
    assert res.prior is None


@pytest.mark.parametrize(
    ("diff", "direction", "expected"),
    [
        (1.0, "increase", 1.0),
        (-1.0, "increase", 0.0),
        (0.0, "increase", 0.5),
        (1.0, "decrease", 0.0),
    ],
)
def test_normal_zero_se(diff: float, direction: str, expected: float) -> None:
    assert prob_improvement_normal(diff, 0.0, direction).probability == expected  # type: ignore[arg-type]


def test_normal_rejects_bad_input() -> None:
    with pytest.raises(ValueError):
        prob_improvement_normal(math.nan, 1.0, "increase")
    with pytest.raises(ValueError):
        prob_improvement_normal(1.0, -1.0, "increase")
