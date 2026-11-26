import math

import pytest
from scipy import stats as sps

from stats.offline_online import compare_offline_online, offline_online_calibration


def test_same_scale_gap_test() -> None:
    r = compare_offline_online(
        offline_delta=0.05, offline_se=0.01, online_delta=0.02, online_se=0.01, same_scale=True
    )
    assert r.direction_agrees
    assert r.gap == pytest.approx(-0.03)
    assert r.gap_se == pytest.approx(math.sqrt(2) * 0.01)
    assert r.z == pytest.approx(-0.03 / (math.sqrt(2) * 0.01))
    assert r.p_value == pytest.approx(2 * sps.norm.sf(abs(r.z)))
    assert r.gap_significant is True


def test_different_scale_direction_only() -> None:
    r = compare_offline_online(0.8, 0.1, -0.01, 0.005, same_scale=False)
    assert not r.direction_agrees
    assert r.gap is None
    assert r.gap_se is None
    assert r.z is None
    assert r.p_value is None
    assert r.gap_significant is None


def test_zero_delta_does_not_agree() -> None:
    assert not compare_offline_online(0.0, 0.1, 0.02, 0.01, same_scale=False).direction_agrees


def test_compare_invalid() -> None:
    with pytest.raises(ValueError):
        compare_offline_online(0.1, -0.1, 0.1, 0.1, same_scale=True)
    with pytest.raises(ValueError):
        compare_offline_online(0.1, 0.0, 0.1, 0.0, same_scale=True)


PAIRS = [(0.05, 0.02), (0.10, 0.03), (-0.02, -0.01), (0.03, -0.005), (0.08, 0.04), (0.01, 0.0)]


def test_calibration_matches_scipy() -> None:
    r = offline_online_calibration(PAIRS)
    x = [p[0] for p in PAIRS]
    y = [p[1] for p in PAIRS]
    assert r.status == "ok"
    assert r.n == 6
    pr = sps.pearsonr(x, y)
    sr = sps.spearmanr(x, y)
    lr = sps.linregress(x, y)
    assert r.pearson_r == pytest.approx(pr.statistic, rel=1e-10)
    assert r.pearson_p == pytest.approx(pr.pvalue, rel=1e-10)
    assert r.spearman_rho == pytest.approx(sr.statistic, rel=1e-10)
    assert r.spearman_p == pytest.approx(sr.pvalue, rel=1e-10)
    assert r.slope == pytest.approx(lr.slope, rel=1e-10)
    assert r.intercept == pytest.approx(lr.intercept, rel=1e-10)
    # signs agree for pairs 1, 2, 3, 5 -> 4/6 (pair 4 opposite, pair 6 online zero)
    assert r.sign_agreement_rate == pytest.approx(4 / 6)


def test_calibration_perfect_linear() -> None:
    r = offline_online_calibration([(x, 0.4 * x + 0.001) for x in (0.01, 0.02, 0.05, 0.1)])
    assert r.pearson_r == pytest.approx(1.0)
    assert r.slope == pytest.approx(0.4)
    assert r.intercept == pytest.approx(0.001)


def test_calibration_insufficient() -> None:
    r = offline_online_calibration([(0.1, 0.02), (0.05, 0.01)])
    assert r.status == "insufficient_data"
    assert r.pearson_r is None
    assert r.sign_agreement_rate == pytest.approx(1.0)


def test_calibration_constant_offline() -> None:
    r = offline_online_calibration([(0.1, 0.02), (0.1, 0.01), (0.1, 0.03)])
    assert r.status == "insufficient_data"
    assert r.slope is None


def test_calibration_invalid() -> None:
    with pytest.raises(ValueError):
        offline_online_calibration([(0.1, float("nan")), (0.1, 0.2), (0.3, 0.1)])
