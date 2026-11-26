import math

import pytest
from statsmodels.stats.power import NormalIndPower

from stats.power import (
    mde_from_se,
    mde_means,
    mde_proportions,
    power_from_se,
    power_means,
    power_proportions,
    sample_size_means,
    sample_size_proportions,
)


def test_sample_size_proportions_reference() -> None:
    # 10% -> 12%, alpha 0.05 two-sided, power 0.8: hand-computed 3840.86 -> 3841 per arm
    r = sample_size_proportions(0.10, 0.02, alpha=0.05, power=0.80)
    assert r.n_control == 3841
    assert r.n_treatment == 3841
    assert r.n_total == 7682


def test_sample_size_means_reference() -> None:
    # sigma 1, delta 0.2: statsmodels NormalIndPower gives 392.44 -> 393 per arm
    r = sample_size_means(sigma=1.0, mde=0.2, alpha=0.05, power=0.80)
    ref = NormalIndPower().solve_power(effect_size=0.2, power=0.8, alpha=0.05, ratio=1.0)
    assert ref == pytest.approx(392.44, abs=0.01)
    assert r.n_control == 393
    assert r.n_treatment == 393


def test_sample_size_means_scales_with_sigma() -> None:
    a = sample_size_means(sigma=2.0, mde=0.4)
    b = sample_size_means(sigma=1.0, mde=0.2)
    assert a.n_control == b.n_control


@pytest.mark.parametrize(("n", "effect"), [(100, 0.3), (393, 0.2), (2000, 0.05)])
def test_power_means_matches_statsmodels(n: int, effect: float) -> None:
    ours = power_means(n, n, sigma=1.0, effect=effect)
    ref = NormalIndPower().power(effect_size=effect, nobs1=n, alpha=0.05, ratio=1.0)
    assert ours == pytest.approx(ref, rel=1e-10)


def test_power_means_unequal_ratio_matches_statsmodels() -> None:
    ours = power_means(300, 600, sigma=2.0, effect=0.5)
    ref = NormalIndPower().power(effect_size=0.25, nobs1=300, alpha=0.05, ratio=2.0)
    assert ours == pytest.approx(ref, rel=1e-10)


def test_power_at_sample_size_meets_target() -> None:
    r = sample_size_proportions(0.10, 0.02)
    p = power_proportions(r.n_control, r.n_treatment, 0.10, 0.12)
    assert 0.80 <= p < 0.805
    m = sample_size_means(1.0, 0.2)
    pm = power_means(m.n_control, m.n_treatment, 1.0, 0.2)
    assert 0.80 <= pm < 0.805


def test_unequal_ratio_sample_size() -> None:
    r = sample_size_proportions(0.10, 0.02, ratio=2.0)
    assert r.n_treatment == pytest.approx(2 * r.n_control, abs=2)
    p = power_proportions(r.n_control, r.n_treatment, 0.10, 0.12)
    assert 0.80 <= p < 0.805
    m = sample_size_means(1.0, 0.2, ratio=0.5)
    assert m.n_treatment == pytest.approx(0.5 * m.n_control, abs=2)


def test_negative_mde_proportions() -> None:
    up = sample_size_proportions(0.10, 0.02)
    down = sample_size_proportions(0.10, -0.02)
    assert down.n_control < up.n_control  # variance smaller near 0.08 than 0.12


def test_power_under_null_equals_alpha() -> None:
    assert power_proportions(1000, 1000, 0.1, 0.1) == pytest.approx(0.05, rel=1e-10)
    assert power_from_se(0.0, 1.0, alpha=0.05) == pytest.approx(0.05, rel=1e-10)


def test_power_from_se_far_tail_included() -> None:
    zc = 1.959963984540054
    p = power_from_se(1.0, 0.5)
    from scipy.stats import norm

    assert p == pytest.approx(norm.cdf(2 - zc) + norm.cdf(-2 - zc), rel=1e-12)


def test_monotonicity() -> None:
    powers = [power_means(n, n, 1.0, 0.2) for n in (50, 100, 200, 400, 800)]
    assert powers == sorted(powers)
    mdes = [mde_means(n, n, 1.0) for n in (50, 100, 200, 400, 800)]
    assert mdes == sorted(mdes, reverse=True)


def test_mde_means_round_trip() -> None:
    r = sample_size_means(1.0, 0.2)
    assert mde_means(r.n_control, r.n_treatment, 1.0) == pytest.approx(0.2, rel=0.005)
    assert mde_means(393, 393, 1.0) == pytest.approx(2.8015852 * math.sqrt(2 / 393), rel=1e-6)


def test_mde_proportions_round_trip() -> None:
    r = sample_size_proportions(0.10, 0.02)
    mde = mde_proportions(r.n_control, r.n_treatment, 0.10)
    assert mde == pytest.approx(0.02, rel=0.005)
    assert power_proportions(r.n_control, r.n_treatment, 0.10, 0.10 + mde) == pytest.approx(
        0.80, abs=1e-8
    )
    down = mde_proportions(r.n_control, r.n_treatment, 0.10, direction=-1)
    assert power_proportions(r.n_control, r.n_treatment, 0.10, 0.10 - down) == pytest.approx(
        0.80, abs=1e-8
    )


def test_mde_proportions_undetectable_raises() -> None:
    with pytest.raises(ValueError):
        mde_proportions(2, 2, 0.5, power=0.99)


def test_mde_from_se() -> None:
    assert mde_from_se(0.01) == pytest.approx(2.8015852 * 0.01, rel=1e-6)
    assert power_from_se(mde_from_se(0.01), 0.01) == pytest.approx(0.80, abs=1e-4)


@pytest.mark.parametrize(
    ("baseline", "mde"), [(0.0, 0.01), (1.0, -0.01), (0.95, 0.06), (0.05, -0.06), (0.1, 0.0)]
)
def test_invalid_proportion_inputs(baseline: float, mde: float) -> None:
    with pytest.raises(ValueError):
        sample_size_proportions(baseline, mde)


@pytest.mark.parametrize(
    "call",
    [
        lambda: sample_size_means(0.0, 0.2),
        lambda: sample_size_means(1.0, 0.0),
        lambda: sample_size_means(1.0, 0.2, power=1.0),
        lambda: sample_size_means(1.0, 0.2, ratio=0.0),
        lambda: power_from_se(0.1, 0.0),
        lambda: power_means(0, 10, 1.0, 0.1),
        lambda: mde_proportions(10, 10, 0.1, direction=0),
    ],
)
def test_invalid_inputs(call: object) -> None:
    with pytest.raises(ValueError):
        call()  # type: ignore[operator]
