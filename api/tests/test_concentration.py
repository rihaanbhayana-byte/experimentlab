"""stats.trust.concentration_check: is a mean-metric lift driven by a few heavy users?

Reference values: scipy.stats.ttest_ind(equal_var=False) on arrays trimmed by hand, and
shares computed directly with numpy. (D-039)
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy import stats as sps

from stats.trust import concentration_check


def _trim(x: np.ndarray, frac: float) -> np.ndarray:
    k = math.ceil(frac * x.size)
    return np.sort(x)[: x.size - k]


def _arms(seed: int, n: int = 2000, heavy: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    c = rng.poisson(2.0, n).astype(float)
    t = rng.poisson(2.0, n).astype(float)
    if heavy:
        t[: int(0.01 * n)] += heavy  # 1% of treatment users add `heavy` events each
    return c, t


def test_matches_scipy_on_hand_trimmed_arrays() -> None:
    c, t = _arms(1, heavy=60.0)
    r = concentration_check(c, t, top_fraction=0.01, alpha=0.05)
    ref_full = sps.ttest_ind(t, c, equal_var=False)
    ref_trim = sps.ttest_ind(_trim(t, 0.01), _trim(c, 0.01), equal_var=False)
    d = r.details
    assert d["p_value_all"] == pytest.approx(ref_full.pvalue, rel=1e-9)
    assert d["p_value_trimmed"] == pytest.approx(ref_trim.pvalue, rel=1e-9)
    assert d["diff_all"] == pytest.approx(t.mean() - c.mean())
    assert d["diff_trimmed"] == pytest.approx(_trim(t, 0.01).mean() - _trim(c, 0.01).mean())
    assert d["n_removed_per_arm"] == [20, 20]
    top_t = np.sort(t)[-20:].sum() / t.sum()
    assert d["top_share_treatment"] == pytest.approx(top_t)
    assert d["top_share_control"] == pytest.approx(np.sort(c)[-20:].sum() / c.sum())


def test_heavy_user_lift_warns() -> None:
    c, t = _arms(2, heavy=60.0)
    r = concentration_check(c, t)
    assert r.name == "concentration" and r.status == "warn"
    assert r.details["p_value_all"] < 0.05 <= r.details["p_value_trimmed"]
    assert "top 1%" in r.message


def test_broad_lift_passes() -> None:
    rng = np.random.default_rng(3)
    c = rng.poisson(2.0, 2000).astype(float)
    t = rng.poisson(2.4, 2000).astype(float)  # everyone does a bit more
    r = concentration_check(c, t)
    assert r.status == "pass"
    assert r.details["p_value_trimmed"] < 0.05


def test_no_significant_lift_passes_with_no_claim() -> None:
    c, t = _arms(4)
    r = concentration_check(c, t)
    assert r.status == "pass" and r.details["p_value_all"] >= 0.05


def test_reversal_after_trimming_warns() -> None:
    c, t = _arms(5, heavy=200.0)
    t[20:] = np.maximum(t[20:] - 1.0, 0.0)  # everyone else does less
    r = concentration_check(c, t)
    assert r.status == "warn" and r.details["diff_trimmed"] < 0 < r.details["diff_all"]


def test_too_few_units() -> None:
    r = concentration_check(np.ones(50), np.ones(60) * 2)
    assert r.status == "insufficient_data"


def test_zero_totals_and_zero_variance() -> None:
    zeros = np.zeros(500)
    r = concentration_check(zeros, zeros)
    assert r.status == "pass"
    assert r.details["top_share_control"] is None and r.details["p_value_all"] == 1.0


@pytest.mark.parametrize("frac", [0.0, 0.5, -0.1, math.nan])
def test_rejects_bad_fraction(frac: float) -> None:
    with pytest.raises(ValueError):
        concentration_check(np.ones(200), np.ones(200), top_fraction=frac)


def test_rejects_non_finite_values() -> None:
    with pytest.raises(ValueError):
        concentration_check(np.array([1.0, np.inf] * 100), np.ones(200))


def test_deterministic() -> None:
    c, t = _arms(6, heavy=30.0)
    assert concentration_check(c, t).to_dict() == concentration_check(c, t).to_dict()
