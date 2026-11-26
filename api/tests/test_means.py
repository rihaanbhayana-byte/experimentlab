import math

import numpy as np
import pytest
from scipy import stats as sps

from stats.means import SampleStats, welch_ttest

CONTROL = np.array([12.1, 9.8, 11.4, 10.2, 13.5, 8.9, 10.7, 12.8, 11.1, 9.5])
TREATMENT = np.array([13.2, 14.1, 11.9, 15.3, 12.6, 13.8, 16.0, 12.2, 14.7, 13.1, 15.5, 12.9])


def test_sample_stats_from_array_matches_numpy() -> None:
    s = SampleStats.from_array(CONTROL)
    assert s.n == 10
    assert s.mean == pytest.approx(float(np.mean(CONTROL)))
    assert s.variance == pytest.approx(float(np.var(CONTROL, ddof=1)))


def test_matches_scipy_on_arrays() -> None:
    r = welch_ttest(SampleStats.from_array(CONTROL), SampleStats.from_array(TREATMENT))
    ref = sps.ttest_ind(TREATMENT, CONTROL, equal_var=False)
    assert r.t == pytest.approx(ref.statistic, rel=1e-10)
    assert r.p_value == pytest.approx(ref.pvalue, rel=1e-10)
    assert r.df == pytest.approx(ref.df, rel=1e-10)
    lo, hi = ref.confidence_interval(0.95)
    assert r.ci == pytest.approx((lo, hi), rel=1e-10)


@pytest.mark.parametrize(
    ("c", "t"),
    [
        ((50, 10.0, 4.0), (60, 11.0, 9.0)),
        ((1000, 0.5, 0.25), (1200, 0.52, 0.3)),
        ((5, 3.0, 1.0), (40, 2.0, 16.0)),
    ],
)
def test_matches_scipy_from_stats(c: tuple[int, float, float], t: tuple[int, float, float]) -> None:
    r = welch_ttest(SampleStats(*c), SampleStats(*t))
    ref = sps.ttest_ind_from_stats(
        t[1], math.sqrt(t[2]), t[0], c[1], math.sqrt(c[2]), c[0], equal_var=False
    )
    assert r.t == pytest.approx(ref.statistic, rel=1e-10)
    assert r.p_value == pytest.approx(ref.pvalue, rel=1e-10)


def test_hand_computed_ci_and_df() -> None:
    c, t = SampleStats(50, 10.0, 4.0), SampleStats(60, 11.0, 9.0)
    a, b = 4.0 / 50, 9.0 / 60
    df = (a + b) ** 2 / (a**2 / 49 + b**2 / 59)
    crit = sps.t.ppf(0.975, df)
    r = welch_ttest(c, t)
    assert r.diff == pytest.approx(1.0)
    assert r.df == pytest.approx(df, rel=1e-12)
    assert r.ci == pytest.approx((1.0 - crit * math.sqrt(a + b), 1.0 + crit * math.sqrt(a + b)))


def test_relative_lift() -> None:
    c, t = SampleStats(50, 10.0, 4.0), SampleStats(60, 11.0, 9.0)
    r = welch_ttest(c, t)
    assert r.relative_lift == pytest.approx(0.1)
    se = math.sqrt((9.0 / 60) / 100 + 121 * (4.0 / 50) / 10**4)
    assert r.relative_ci == pytest.approx(
        (0.1 - 1.959963984540054 * se, 0.1 + 1.959963984540054 * se)
    )


def test_relative_lift_none_when_control_mean_zero() -> None:
    r = welch_ttest(SampleStats(10, 0.0, 1.0), SampleStats(10, 1.0, 1.0))
    assert r.relative_lift is None
    assert r.relative_ci is None


def test_one_arm_zero_variance_uses_other_arm_df() -> None:
    r = welch_ttest(SampleStats(20, 5.0, 0.0), SampleStats(30, 6.0, 4.0))
    assert r.df == pytest.approx(29.0)
    assert math.isfinite(r.t)


def test_both_zero_variance_equal_means() -> None:
    r = welch_ttest(SampleStats(10, 5.0, 0.0), SampleStats(10, 5.0, 0.0))
    assert r.p_value == 1.0
    assert r.t == 0.0
    assert r.ci == (0.0, 0.0)


def test_both_zero_variance_different_means() -> None:
    r = welch_ttest(SampleStats(10, 5.0, 0.0), SampleStats(10, 6.0, 0.0))
    assert r.p_value == 0.0
    assert r.t == math.inf
    assert r.ci == (1.0, 1.0)


def test_n_below_two_raises() -> None:
    with pytest.raises(ValueError):
        welch_ttest(SampleStats(1, 5.0, 0.0), SampleStats(10, 5.0, 1.0))


@pytest.mark.parametrize(
    "args", [(0, 1.0, 1.0), (10, float("nan"), 1.0), (10, 1.0, -1.0), (10, 1.0, float("inf"))]
)
def test_invalid_sample_stats(args: tuple[int, float, float]) -> None:
    with pytest.raises(ValueError):
        SampleStats(*args)


def test_from_array_needs_two_values() -> None:
    with pytest.raises(ValueError):
        SampleStats.from_array([1.0])
    with pytest.raises(ValueError):
        SampleStats.from_array([1.0, float("nan")])
    with pytest.raises(ValueError):
        SampleStats.from_array([[1.0, 2.0], [3.0, 4.0]])
