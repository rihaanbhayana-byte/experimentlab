import math

import pytest
from statsmodels.stats.proportion import confint_proportions_2indep, proportions_ztest

from stats.proportions import two_proportion_ztest


def test_hand_computed_reference() -> None:
    # 100/1000 vs 120/1000. Pooled p = 0.11, pooled SE = sqrt(0.11*0.89*(2/1000)) = 0.0139929
    r = two_proportion_ztest(100, 1000, 120, 1000)
    assert r.rate_control == pytest.approx(0.10)
    assert r.rate_treatment == pytest.approx(0.12)
    assert r.diff == pytest.approx(0.02)
    assert r.z == pytest.approx(0.02 / math.sqrt(0.11 * 0.89 * 0.002), rel=1e-12)
    assert r.z == pytest.approx(1.4293, abs=1e-4)
    assert r.p_value == pytest.approx(0.1529, abs=1e-4)
    assert r.relative_lift == pytest.approx(0.2)


@pytest.mark.parametrize(
    ("x_c", "n_c", "x_t", "n_t"),
    [(100, 1000, 120, 1000), (37, 412, 61, 455), (5000, 50000, 5210, 49800), (3, 20, 9, 25)],
)
def test_matches_statsmodels(x_c: int, n_c: int, x_t: int, n_t: int) -> None:
    r = two_proportion_ztest(x_c, n_c, x_t, n_t, alpha=0.05)
    z_ref, p_ref = proportions_ztest([x_t, x_c], [n_t, n_c])
    assert r.z == pytest.approx(z_ref, rel=1e-10)
    assert r.p_value == pytest.approx(p_ref, rel=1e-10)
    lo, hi = confint_proportions_2indep(x_t, n_t, x_c, n_c, method="wald", compare="diff")
    assert r.ci == pytest.approx((lo, hi), rel=1e-10)


def test_relative_lift_ci_delta_method() -> None:
    r = two_proportion_ztest(100, 1000, 120, 1000)
    var_t = 0.12 * 0.88 / 1000
    var_c = 0.10 * 0.90 / 1000
    se = math.sqrt(var_t / 0.10**2 + 0.12**2 * var_c / 0.10**4)
    assert r.relative_ci is not None
    assert r.relative_ci[0] == pytest.approx(0.2 - 1.959963984540054 * se, rel=1e-9)
    assert r.relative_ci[1] == pytest.approx(0.2 + 1.959963984540054 * se, rel=1e-9)


def test_swapping_arms_flips_sign() -> None:
    a = two_proportion_ztest(100, 1000, 120, 1000)
    b = two_proportion_ztest(120, 1000, 100, 1000)
    assert a.diff == pytest.approx(-b.diff)
    assert a.z == pytest.approx(-b.z)
    assert a.p_value == pytest.approx(b.p_value)
    assert a.ci == pytest.approx((-b.ci[1], -b.ci[0]))


def test_both_rates_zero() -> None:
    r = two_proportion_ztest(0, 500, 0, 500)
    assert r.diff == 0.0
    assert r.z == 0.0
    assert r.p_value == 1.0
    assert r.ci == (0.0, 0.0)
    assert r.relative_lift is None
    assert r.relative_ci is None


def test_both_rates_one() -> None:
    r = two_proportion_ztest(500, 500, 300, 300)
    assert r.p_value == 1.0
    assert r.ci == (0.0, 0.0)
    assert r.relative_lift == 0.0


def test_alpha_changes_ci_width_only() -> None:
    a = two_proportion_ztest(100, 1000, 120, 1000, alpha=0.05)
    b = two_proportion_ztest(100, 1000, 120, 1000, alpha=0.01)
    assert a.p_value == b.p_value
    assert (b.ci[1] - b.ci[0]) > (a.ci[1] - a.ci[0])


def test_to_dict() -> None:
    d = two_proportion_ztest(100, 1000, 120, 1000).to_dict()
    assert d["diff"] == pytest.approx(0.02)
    assert set(d) >= {"z", "p_value", "ci", "alpha"}


@pytest.mark.parametrize(
    "args",
    [
        (11, 10, 5, 10),  # x_control > n_control
        (5, 10, 11, 10),  # x_treatment > n_treatment
        (1, 0, 1, 10),  # n = 0
        (-1, 10, 1, 10),  # negative count
        (1.5, 10, 1, 10),  # non-integer count
    ],
)
def test_invalid_counts(args: tuple[float, float, float, float]) -> None:
    with pytest.raises(ValueError):
        two_proportion_ztest(*args)  # type: ignore[arg-type]


@pytest.mark.parametrize("alpha", [0.0, 1.0, -0.1, float("nan")])
def test_invalid_alpha(alpha: float) -> None:
    with pytest.raises(ValueError):
        two_proportion_ztest(1, 10, 2, 10, alpha=alpha)
