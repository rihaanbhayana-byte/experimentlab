"""Linking offline evaluation results to online A/B results.

Per experiment: did the offline eval predict the online direction, and (when both are on
the same scale, e.g. a quality score measured offline and online) how large is the gap?

Across experiments: how well do offline deltas predict online deltas (correlation, sign
agreement, calibration slope)? This tells a team how much to trust its offline evals.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy import stats as sps

from stats._types import Serializable
from stats._validation import check_alpha, check_finite, check_non_negative


def _same_sign(a: float, b: float) -> bool:
    return a * b > 0.0


@dataclass(frozen=True)
class OfflineOnlineComparison(Serializable):
    offline_delta: float
    online_delta: float
    direction_agrees: bool  # both non-zero and same sign
    gap: float | None  # online - offline; only when same_scale
    gap_se: float | None
    z: float | None
    p_value: float | None
    gap_significant: bool | None
    alpha: float


def compare_offline_online(
    offline_delta: float,
    offline_se: float,
    online_delta: float,
    online_se: float,
    same_scale: bool,
    alpha: float = 0.05,
) -> OfflineOnlineComparison:
    """Compare one experiment's offline-predicted effect with its online effect."""
    alpha = check_alpha(alpha)
    off = check_finite("offline_delta", offline_delta)
    on = check_finite("online_delta", online_delta)
    off_se = check_non_negative("offline_se", offline_se)
    on_se = check_non_negative("online_se", online_se)

    gap = gap_se = z = p = None
    significant = None
    if same_scale:
        gap_se = math.sqrt(off_se**2 + on_se**2)
        if gap_se == 0.0:
            raise ValueError("at least one of offline_se and online_se must be > 0")
        gap = on - off
        z = gap / gap_se
        p = float(2.0 * sps.norm.sf(abs(z)))
        significant = p < alpha
    return OfflineOnlineComparison(
        offline_delta=off,
        online_delta=on,
        direction_agrees=_same_sign(off, on),
        gap=gap,
        gap_se=gap_se,
        z=z,
        p_value=p,
        gap_significant=significant,
        alpha=alpha,
    )


@dataclass(frozen=True)
class CalibrationResult(Serializable):
    status: Literal["ok", "insufficient_data"]
    n: int
    sign_agreement_rate: float | None
    pearson_r: float | None
    pearson_p: float | None
    spearman_rho: float | None
    spearman_p: float | None
    slope: float | None  # OLS slope of online delta on offline delta
    intercept: float | None


def offline_online_calibration(pairs: Sequence[tuple[float, float]]) -> CalibrationResult:
    """How well offline deltas predict online deltas across experiments.

    `pairs` is a list of (offline_delta, online_delta), one per experiment. Correlations
    and the slope need at least 3 experiments and non-constant deltas.
    """
    x = np.array([check_finite("offline_delta", a) for a, _ in pairs])
    y = np.array([check_finite("online_delta", b) for _, b in pairs])
    n = int(x.size)
    sign_rate = float(np.mean(x * y > 0.0)) if n else None

    if n < 3 or np.ptp(x) == 0.0 or np.ptp(y) == 0.0:
        return CalibrationResult(
            "insufficient_data", n, sign_rate, None, None, None, None, None, None
        )

    pr = sps.pearsonr(x, y)
    sr = sps.spearmanr(x, y)
    lr = sps.linregress(x, y)
    return CalibrationResult(
        status="ok",
        n=n,
        sign_agreement_rate=sign_rate,
        pearson_r=float(pr.statistic),
        pearson_p=float(pr.pvalue),
        spearman_rho=float(sr.statistic),
        spearman_p=float(sr.pvalue),
        slope=float(lr.slope),
        intercept=float(lr.intercept),
    )
