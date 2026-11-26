"""Bayesian probability that the treatment is better than control (D-022).

Proportions: independent Beta(a, b) priors (default Beta(1, 1), uniform) give Beta
posteriors, and P(p_t > p_c) has an exact closed form for integer posterior parameters
(Evan Miller, "Formulas for Bayesian A/B Testing"):

    P(p_t > p_c) = sum_{i=0}^{alpha_t - 1}
        B(alpha_c + i, beta_c + beta_t) / ((beta_t + i) B(1 + i, beta_t) B(alpha_c, beta_c))

All terms are positive, so the sum is taken in log space (log-sum-exp). The sum runs over
whichever arm has fewer successes, using P(p_t > p_c) = 1 - P(p_c > p_t) (ties have
probability zero for continuous posteriors).

Other metrics: normal approximation with a flat prior, P(improvement) = Phi(diff / se).

"Improvement" means a change in the pre-registered direction.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy.special import betaln, logsumexp
from scipy.stats import norm

from stats._types import Serializable
from stats._validation import check_finite, check_int, check_non_negative

Direction = Literal["increase", "decrease"]


@dataclass(frozen=True)
class ProbabilityOfImprovement(Serializable):
    probability: float  # P(treatment better than control, in the pre-registered direction)
    direction: Direction
    method: Literal["beta_binomial", "normal_flat_prior"]
    prior: tuple[int, int] | None  # Beta prior (a, b) for the beta-binomial method


def _check_direction(direction: str) -> Direction:
    if direction not in ("increase", "decrease"):
        raise ValueError(f"direction must be 'increase' or 'decrease', got {direction!r}")
    return direction  # type: ignore[return-value]


def _p_b_beats_a(a_a: int, b_a: int, a_b: int, b_b: int) -> float:
    """Exact P(p_B > p_A) for p_A ~ Beta(a_a, b_a), p_B ~ Beta(a_b, b_b), integer params."""
    i = np.arange(a_b, dtype=np.float64)
    log_terms = (
        betaln(a_a + i, b_a + b_b) - np.log(b_b + i) - betaln(1.0 + i, b_b) - betaln(a_a, b_a)
    )
    return float(np.exp(logsumexp(log_terms)))


def prob_improvement_beta(
    x_control: int,
    n_control: int,
    x_treatment: int,
    n_treatment: int,
    direction: Direction,
    prior_alpha: int = 1,
    prior_beta: int = 1,
) -> ProbabilityOfImprovement:
    """P(treatment rate is better than control) under independent Beta priors."""
    direction = _check_direction(direction)
    n_c = check_int("n_control", n_control)
    n_t = check_int("n_treatment", n_treatment)
    x_c = check_int("x_control", x_control)
    x_t = check_int("x_treatment", x_treatment)
    a0 = check_int("prior_alpha", prior_alpha, minimum=1)
    b0 = check_int("prior_beta", prior_beta, minimum=1)
    if x_c > n_c:
        raise ValueError(f"x_control ({x_c}) cannot exceed n_control ({n_c})")
    if x_t > n_t:
        raise ValueError(f"x_treatment ({x_t}) cannot exceed n_treatment ({n_t})")

    a_c, b_c = a0 + x_c, b0 + n_c - x_c
    a_t, b_t = a0 + x_t, b0 + n_t - x_t
    if a_t <= a_c:
        p_t_higher = _p_b_beats_a(a_c, b_c, a_t, b_t)
    else:
        p_t_higher = 1.0 - _p_b_beats_a(a_t, b_t, a_c, b_c)
    p_t_higher = min(1.0, max(0.0, p_t_higher))
    probability = p_t_higher if direction == "increase" else 1.0 - p_t_higher
    return ProbabilityOfImprovement(probability, direction, "beta_binomial", (a0, b0))


def prob_improvement_normal(
    diff: float, se: float, direction: Direction
) -> ProbabilityOfImprovement:
    """P(true effect is in the pre-registered direction) under a flat prior: Phi(diff / se).

    With se = 0 the posterior is a point mass at `diff` (0.5 when diff is exactly 0).
    """
    direction = _check_direction(direction)
    diff = check_finite("diff", diff)
    se = check_non_negative("se", se)
    signed = diff if direction == "increase" else -diff
    if se == 0.0:
        probability = 1.0 if signed > 0 else (0.0 if signed < 0 else 0.5)
    else:
        probability = float(norm.cdf(signed / se))
    return ProbabilityOfImprovement(probability, direction, "normal_flat_prior", None)
