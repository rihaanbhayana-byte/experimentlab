"""Always-valid inference via the mixture sequential probability ratio test (mSPRT).

Fixed-horizon p-values are only valid at the pre-planned sample size; checking them
repeatedly ("peeking") inflates the false-positive rate. The mSPRT with a normal mixing
distribution N(0, tau^2) over the effect (Johari, Pekelis & Walsh, "Always Valid
Inference", 2017) gives p-values and confidence sequences that stay valid no matter how
often or when results are looked at.

For an estimate `diff` with variance V (e.g. V = s_c^2/n_c + s_t^2/n_t):

    Lambda = sqrt(V / (V + tau^2)) * exp(tau^2 * diff^2 / (2 V (V + tau^2)))
    p      = min(1, 1 / Lambda)
    CI     = diff +/- sqrt(V (V + tau^2) / tau^2 * (2 ln(1/alpha) + ln((V + tau^2) / V)))

Across looks, the always-valid p-value is the running minimum and the confidence
sequence is the running intersection. `tau` should be on the scale of plausible effects;
the pre-registered MDE is a sensible default. See docs/decisions.md D-006.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from stats._types import Serializable
from stats._validation import check_alpha, check_finite, check_positive


@dataclass(frozen=True)
class MSPRTResult(Serializable):
    diff: float
    variance: float
    tau: float
    log_likelihood_ratio: float
    p_value: float  # always-valid p-value for this look alone
    ci: tuple[float, float]  # always-valid confidence interval for this look alone
    alpha: float


def msprt(diff: float, variance: float, tau: float, alpha: float = 0.05) -> MSPRTResult:
    """mSPRT statistic for a single look."""
    alpha = check_alpha(alpha)
    diff = check_finite("diff", diff)
    v = check_positive("variance", variance)
    tau = check_positive("tau", tau)
    t2 = tau * tau
    log_lr = 0.5 * math.log(v / (v + t2)) + t2 * diff * diff / (2.0 * v * (v + t2))
    p_value = math.exp(min(0.0, -log_lr))
    half = math.sqrt(v * (v + t2) / t2 * (2.0 * math.log(1.0 / alpha) + math.log((v + t2) / v)))
    return MSPRTResult(diff, v, tau, log_lr, p_value, (diff - half, diff + half), alpha)


@dataclass(frozen=True)
class MSPRTSequenceResult(Serializable):
    p_values: tuple[float, ...]  # running minimum, one per look
    cis: tuple[tuple[float, float], ...]  # running intersection, one per look
    tau: float
    alpha: float

    @property
    def final_p_value(self) -> float:
        return self.p_values[-1]

    @property
    def final_ci(self) -> tuple[float, float]:
        return self.cis[-1]


def msprt_sequence(
    looks: Sequence[tuple[float, float]], tau: float, alpha: float = 0.05
) -> MSPRTSequenceResult:
    """Always-valid p-values and confidence sequence over looks of (diff, variance).

    The running intersection can become empty (lower > upper); under the model that
    happens with probability at most alpha, and it is reported as-is.
    """
    if len(looks) == 0:
        raise ValueError("looks must contain at least one (diff, variance) pair")
    p_values: list[float] = []
    cis: list[tuple[float, float]] = []
    p_min, lo, hi = 1.0, -math.inf, math.inf
    for diff, variance in looks:
        r = msprt(diff, variance, tau, alpha)
        p_min = min(p_min, r.p_value)
        lo, hi = max(lo, r.ci[0]), min(hi, r.ci[1])
        p_values.append(p_min)
        cis.append((lo, hi))
    return MSPRTSequenceResult(tuple(p_values), tuple(cis), float(tau), float(alpha))
