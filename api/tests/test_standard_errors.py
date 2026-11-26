"""Standard errors of the treatment-control difference, and per-cohort effects for the
novelty check. References are recomputed by hand from the textbook formulas."""

from __future__ import annotations

import math

import numpy as np
import pytest

from stats.means import SampleStats, welch_se, welch_ttest
from stats.proportions import proportion_diff_se, two_proportion_ztest
from stats.ratio import RatioStats, ratio_diff_se, ratio_diff_test, ratio_variance
from stats.trust import DailyEffect, cohort_effects_means, cohort_effects_proportions


def test_proportion_diff_se_matches_unpooled_formula_and_ci() -> None:
    se = proportion_diff_se(10, 100, 15, 100)
    assert se == pytest.approx(math.sqrt(0.1 * 0.9 / 100 + 0.15 * 0.85 / 100))
    ci = two_proportion_ztest(10, 100, 15, 100).ci
    assert (ci[1] - ci[0]) / 2 == pytest.approx(1.959963984540054 * se)
    assert proportion_diff_se(0, 50, 0, 50) == 0.0
    with pytest.raises(ValueError):
        proportion_diff_se(11, 10, 1, 10)


def test_welch_se() -> None:
    c, t = SampleStats(40, 3.0, 4.0), SampleStats(50, 3.5, 9.0)
    assert welch_se(c, t) == pytest.approx(math.sqrt(4 / 40 + 9 / 50))
    res = welch_ttest(c, t)
    assert res.diff / welch_se(c, t) == pytest.approx(res.t)


def test_ratio_diff_se() -> None:
    rng = np.random.default_rng(3)
    c = RatioStats.from_arrays(rng.gamma(2, 1, 300), rng.poisson(3, 300) + 1)
    t = RatioStats.from_arrays(rng.gamma(2, 1.1, 300), rng.poisson(3, 300) + 1)
    se = ratio_diff_se(c, t)
    assert se == pytest.approx(math.sqrt(ratio_variance(c) + ratio_variance(t)))
    assert ratio_diff_test(c, t).z == pytest.approx((t.ratio - c.ratio) / se)


def test_cohort_effects_proportions() -> None:
    cohorts = [(0, 10, 100, 20, 100), (1, 12, 100, 18, 100), (2, 0, 30, 0, 30), (3, 5, 50, 6, 50)]
    out = cohort_effects_proportions(cohorts)
    # Cohort 2 has zero variance in both arms (no information) and is dropped.
    assert [d.day for d in out] == [0, 1, 3]
    assert out[0] == DailyEffect(
        0, pytest.approx(0.10), pytest.approx(proportion_diff_se(10, 100, 20, 100))
    )  # type: ignore[arg-type]
    assert out[2].effect == pytest.approx(0.02)


def test_cohort_effects_proportions_drops_empty_arms() -> None:
    assert cohort_effects_proportions([(0, 0, 0, 1, 10), (1, 1, 10, 0, 0)]) == []


def test_cohort_effects_means() -> None:
    cohorts = [
        (0, SampleStats(20, 1.0, 1.0), SampleStats(20, 1.5, 1.0)),
        (1, SampleStats(1, 1.0, 0.0), SampleStats(20, 1.5, 1.0)),  # n < 2: dropped
        (2, SampleStats(20, 2.0, 0.0), SampleStats(20, 2.0, 0.0)),  # zero variance: dropped
        (3, SampleStats(30, 1.0, 4.0), SampleStats(30, 1.2, 4.0)),
    ]
    out = cohort_effects_means(cohorts)
    assert [d.day for d in out] == [0, 3]
    assert out[0].effect == pytest.approx(0.5)
    assert out[1].se == pytest.approx(math.sqrt(4 / 30 + 4 / 30))
