"""Monte Carlo helpers for calibration tests.

Test-only code. Data generated here never leaves the test suite and is never shown as
real-user results (CLAUDE.md rule 5).
"""

from __future__ import annotations

from collections.abc import Iterator

import numpy as np
from scipy.stats import kstest

from stats.means import SampleStats
from stats.ratio import RatioStats


def report(label: str, value: float) -> None:
    """Print a calibration result; visible with `pytest -m simulation -s`."""
    print(f"\n  [calibration] {label}: {value:.4f}")


def assert_rate(rate: float, lo: float, hi: float, label: str) -> None:
    report(label, rate)
    assert lo <= rate <= hi, f"{label}: rate {rate:.4f} outside [{lo}, {hi}]"


def assert_uniform(pvalues: np.ndarray, label: str) -> None:
    ks = kstest(pvalues, "uniform")
    assert ks.pvalue > 0.01, f"{label}: p-values not uniform under H0 (KS p = {ks.pvalue:.4g})"


def sample_stats_rows(data: np.ndarray) -> Iterator[SampleStats]:
    """SampleStats for each row of a (reps, n) array, computed vectorized."""
    means = data.mean(axis=1)
    variances = data.var(axis=1, ddof=1)
    n = data.shape[1]
    for m, v in zip(means, variances, strict=True):
        yield SampleStats(n, float(m), float(v))


def ratio_stats_rows(num: np.ndarray, den: np.ndarray) -> Iterator[RatioStats]:
    """RatioStats for each row of matching (reps, n) arrays, computed vectorized."""
    n = num.shape[1]
    mn, md = num.mean(axis=1), den.mean(axis=1)
    vn, vd = num.var(axis=1, ddof=1), den.var(axis=1, ddof=1)
    cov = ((num - mn[:, None]) * (den - md[:, None])).sum(axis=1) / (n - 1)
    for row in zip(mn, md, vn, vd, cov, strict=True):
        yield RatioStats(n, *(float(x) for x in row))


def per_user_cost(
    rng: np.random.Generator, reps: int, n: int, cost_scale: float
) -> tuple[np.ndarray, np.ndarray]:
    """Per-user (total cost, successful outcomes). E[cost]/E[successes] = 2 * cost_scale."""
    successes = rng.poisson(3.0, size=(reps, n)) + 1.0
    cost = successes * rng.gamma(2.0, cost_scale, size=(reps, n))
    return cost, successes


def clustered_latency(rng: np.random.Generator, n_users: int) -> tuple[np.ndarray, np.ndarray]:
    """Per-request latency with a strong per-user offset (requests within a user correlate)."""
    sizes = rng.integers(1, 20, n_users)
    user_effect = rng.normal(0.0, 1.0, n_users)
    clusters = np.repeat(np.arange(n_users), sizes)
    values = 5.0 + np.repeat(user_effect, sizes) + rng.normal(0.0, 0.2, int(sizes.sum()))
    return values, clusters
