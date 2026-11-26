import math

import numpy as np
import pytest
from scipy.stats import norm

from stats.ratio import RatioStats, ratio_diff_test, ratio_variance


def test_from_arrays_and_hand_computed_variance() -> None:
    # num mean 2.5, den mean 3, var_num 5/3, var_den 4/3, cov 4/3
    # Var(R) = (1/4)(5/27 - 20/81 + 25/243) = 10/972
    s = RatioStats.from_arrays([1, 2, 3, 4], [2, 2, 4, 4])
    assert s.n == 4
    assert s.mean_num == pytest.approx(2.5)
    assert s.mean_den == pytest.approx(3.0)
    assert s.var_num == pytest.approx(5 / 3)
    assert s.var_den == pytest.approx(4 / 3)
    assert s.cov == pytest.approx(4 / 3)
    assert s.ratio == pytest.approx(2.5 / 3)
    assert ratio_variance(s) == pytest.approx(10 / 972, rel=1e-12)


def test_constant_denominator_reduces_to_z_test_on_means() -> None:
    rng = np.random.default_rng(1)
    num_c, num_t = rng.normal(5, 2, 300), rng.normal(5.3, 2.5, 280)
    c = RatioStats.from_arrays(num_c, np.ones_like(num_c))
    t = RatioStats.from_arrays(num_t, np.ones_like(num_t))
    r = ratio_diff_test(c, t)
    se = math.sqrt(np.var(num_c, ddof=1) / 300 + np.var(num_t, ddof=1) / 280)
    diff = num_t.mean() - num_c.mean()
    assert r.diff == pytest.approx(diff)
    assert r.z == pytest.approx(diff / se, rel=1e-10)
    assert r.p_value == pytest.approx(2 * norm.sf(abs(diff / se)), rel=1e-10)


def test_delta_variance_agrees_with_bootstrap() -> None:
    rng = np.random.default_rng(20261126)
    n = 5000
    den = rng.poisson(3.0, n) + 1.0  # requests per user
    num = den * rng.gamma(2.0, 0.01, n) + rng.normal(0, 0.005, n)  # cost per user
    s = RatioStats.from_arrays(num, den)
    boot = np.empty(2000)
    for i in range(boot.size):
        idx = rng.integers(0, n, n)
        boot[i] = num[idx].sum() / den[idx].sum()
    assert ratio_variance(s) == pytest.approx(np.var(boot, ddof=1), rel=0.10)


def test_ratio_diff_and_relative_lift() -> None:
    c = RatioStats(n=1000, mean_num=2.0, mean_den=4.0, var_num=1.0, var_den=2.0, cov=0.5)
    t = RatioStats(n=1000, mean_num=2.4, mean_den=4.0, var_num=1.2, var_den=2.0, cov=0.6)
    r = ratio_diff_test(c, t)
    assert r.ratio_control == pytest.approx(0.5)
    assert r.ratio_treatment == pytest.approx(0.6)
    assert r.diff == pytest.approx(0.1)
    vc, vt = ratio_variance(c), ratio_variance(t)
    se = math.sqrt(vc + vt)
    assert r.ci == pytest.approx((0.1 - 1.959963984540054 * se, 0.1 + 1.959963984540054 * se))
    assert r.relative_lift == pytest.approx(0.2)
    se_rel = math.sqrt(vt / 0.25 + 0.36 * vc / 0.0625)
    assert r.relative_ci is not None
    assert r.relative_ci[1] - r.relative_ci[0] == pytest.approx(2 * 1.959963984540054 * se_rel)


def test_zero_variance_both_arms() -> None:
    c = RatioStats(n=10, mean_num=1.0, mean_den=2.0, var_num=0.0, var_den=0.0, cov=0.0)
    r = ratio_diff_test(c, c)
    assert r.p_value == 1.0
    assert r.z == 0.0
    t = RatioStats(n=10, mean_num=2.0, mean_den=2.0, var_num=0.0, var_den=0.0, cov=0.0)
    r2 = ratio_diff_test(c, t)
    assert r2.p_value == 0.0


def test_relative_lift_none_when_control_ratio_zero() -> None:
    c = RatioStats(n=10, mean_num=0.0, mean_den=2.0, var_num=1.0, var_den=1.0, cov=0.0)
    t = RatioStats(n=10, mean_num=1.0, mean_den=2.0, var_num=1.0, var_den=1.0, cov=0.0)
    r = ratio_diff_test(c, t)
    assert r.relative_lift is None
    assert r.relative_ci is None


def test_zero_denominator_mean_raises() -> None:
    s = RatioStats(n=10, mean_num=1.0, mean_den=0.0, var_num=1.0, var_den=1.0, cov=0.0)
    with pytest.raises(ValueError):
        ratio_variance(s)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"n": 1},
        {"var_num": -1.0},
        {"var_den": -1.0},
        {"mean_num": float("nan")},
        {"cov": float("inf")},
    ],
)
def test_invalid_ratio_stats(kwargs: dict[str, float]) -> None:
    base = {"n": 10, "mean_num": 1.0, "mean_den": 2.0, "var_num": 1.0, "var_den": 1.0, "cov": 0.0}
    base.update(kwargs)
    with pytest.raises(ValueError):
        RatioStats(**base)  # type: ignore[arg-type]


def test_from_arrays_length_mismatch() -> None:
    with pytest.raises(ValueError):
        RatioStats.from_arrays([1, 2, 3], [1, 2])
