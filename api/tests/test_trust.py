import numpy as np
import pytest
import statsmodels.api as sm
from scipy.stats import chisquare

from stats.power import mde_from_se, power_from_se
from stats.trust import DailyEffect, novelty_check, peeking_check, power_check, srm_check

# --- SRM -------------------------------------------------------------------------------


def test_srm_balanced_passes() -> None:
    r = srm_check([5000, 5000], [0.5, 0.5])
    assert r.name == "sample_ratio_mismatch"
    assert r.status == "pass"
    assert r.details["p_value"] == pytest.approx(1.0)


def test_srm_reference_fail() -> None:
    # 10000 vs 10500 under 50/50: chi2 = 2 * 250^2 / 10250 = 12.195, p = 0.00048
    r = srm_check([10000, 10500], [0.5, 0.5])
    assert r.status == "fail"
    assert r.details["chi_square"] == pytest.approx(12.1951, abs=1e-4)
    assert r.details["p_value"] == pytest.approx(0.00048, abs=1e-5)
    assert "mismatch" in r.message.lower()


def test_srm_mild_imbalance_passes_at_strict_threshold() -> None:
    # 5000 vs 5300: p ~ 0.0031 > 0.001
    assert srm_check([5000, 5300], [1, 1]).status == "pass"


@pytest.mark.parametrize(
    ("observed", "allocation"),
    [([3300, 3350, 3410], [1, 1, 1]), ([2000, 8100], [0.2, 0.8]), ([900, 1000, 3100], [1, 2, 6])],
)
def test_srm_matches_scipy(observed: list[int], allocation: list[float]) -> None:
    r = srm_check(observed, allocation)
    w = np.asarray(allocation) / np.sum(allocation)
    ref = chisquare(observed, np.sum(observed) * w)
    assert r.details["chi_square"] == pytest.approx(ref.statistic, rel=1e-10)
    assert r.details["p_value"] == pytest.approx(ref.pvalue, rel=1e-10)
    assert r.details["df"] == len(observed) - 1
    assert r.details["planned_share"] == pytest.approx(list(w))


def test_srm_insufficient_data() -> None:
    r = srm_check([3, 4], [0.5, 0.5])
    assert r.status == "insufficient_data"


@pytest.mark.parametrize(
    ("observed", "allocation"),
    [([10], [1]), ([10, 10], [1]), ([10, -1], [1, 1]), ([10, 10], [1, 0]), ([10, 10], [1, -1])],
)
def test_srm_invalid(observed: list[int], allocation: list[float]) -> None:
    with pytest.raises(ValueError):
        srm_check(observed, allocation)


# --- Peeking ---------------------------------------------------------------------------


def test_peeking_fixed_horizon_with_interim_looks_warns() -> None:
    r = peeking_check("fixed_horizon", planned_n=10000, look_ns=[1000, 2500, 5000, 10000])
    assert r.status == "warn"
    assert r.details["n_interim_looks"] == 3
    assert r.details["earliest_look_fraction"] == pytest.approx(0.1)
    assert "always-valid" in r.message


def test_peeking_fixed_horizon_no_early_looks_passes() -> None:
    assert peeking_check("fixed_horizon", 10000, [10000, 12000]).status == "pass"
    assert peeking_check("fixed_horizon", 10000, []).status == "pass"


def test_peeking_sequential_passes() -> None:
    r = peeking_check("sequential", 10000, [100, 500, 2000])
    assert r.status == "pass"
    assert r.details["n_interim_looks"] == 3


@pytest.mark.parametrize(
    ("design", "planned", "looks"),
    [("bayesian", 100, []), ("fixed_horizon", 0, []), ("fixed_horizon", 100, [-1])],
)
def test_peeking_invalid(design: str, planned: int, looks: list[int]) -> None:
    with pytest.raises(ValueError):
        peeking_check(design, planned, looks)  # type: ignore[arg-type]


# --- Novelty ---------------------------------------------------------------------------


def _series(effects: np.ndarray, se: float) -> list[DailyEffect]:
    return [DailyEffect(day=i, effect=float(e), se=se) for i, e in enumerate(effects)]


def test_novelty_decaying_positive_effect_warns() -> None:
    days = np.arange(14)
    rng = np.random.default_rng(0)
    effects = 0.05 * np.exp(-days / 4) + 0.01 + rng.normal(0, 0.003, 14)
    r = novelty_check(_series(effects, 0.003))
    assert r.status == "warn"
    assert r.details["slope"] < 0
    assert r.details["overall_effect"] > 0
    assert "novelty" in r.message.lower()


def test_novelty_decaying_negative_effect_warns() -> None:
    days = np.arange(14)
    effects = -0.05 * np.exp(-days / 4) - 0.01
    r = novelty_check(_series(effects, 0.003))
    assert r.status == "warn"
    assert r.details["slope"] > 0


def test_novelty_flat_series_passes() -> None:
    rng = np.random.default_rng(1)
    effects = 0.03 + rng.normal(0, 0.01, 14)
    r = novelty_check(_series(effects, 0.01))
    assert r.status == "pass"
    assert r.details["trend"] == "none"


def test_novelty_growing_effect_passes_with_note() -> None:
    effects = 0.01 + 0.003 * np.arange(10)
    r = novelty_check(_series(effects, 0.002))
    assert r.status == "pass"
    assert r.details["trend"] == "growing"


def test_novelty_slope_matches_statsmodels_wls() -> None:
    rng = np.random.default_rng(5)
    days = np.arange(12, dtype=float)
    se = rng.uniform(0.005, 0.015, 12)
    effects = 0.04 - 0.002 * days + rng.normal(0, 0.02, 12)  # overdispersed vs se
    r = novelty_check([DailyEffect(d, e, s) for d, e, s in zip(days, effects, se, strict=True)])
    fit = sm.WLS(effects, sm.add_constant(days), weights=1 / se**2).fit()
    assert fit.scale > 1  # residual dispersion > 1, so scales match
    assert r.details["slope"] == pytest.approx(fit.params[1], rel=1e-10)
    assert r.details["slope_se"] == pytest.approx(fit.bse[1], rel=1e-10)
    assert r.details["p_value"] == pytest.approx(fit.pvalues[1], rel=1e-8)


def test_novelty_accepts_tuples_and_insufficient_days() -> None:
    r = novelty_check([(0, 0.1, 0.01), (1, 0.09, 0.01)])
    assert r.status == "insufficient_data"
    r2 = novelty_check([(0, 0.1, 0.01), (0, 0.09, 0.01), (0, 0.08, 0.01)])
    assert r2.status == "insufficient_data"  # all on the same day: no trend estimable


def test_novelty_invalid() -> None:
    with pytest.raises(ValueError):
        novelty_check([(0, 0.1, 0.0), (1, 0.1, 0.01), (2, 0.1, 0.01)])
    with pytest.raises(ValueError):
        novelty_check([(0, 0.1, 0.01)] * 3, min_days=2)


# --- Power -----------------------------------------------------------------------------


def test_power_check_reference_values() -> None:
    se = 0.02 / 2.8015852  # SE at which MDE 0.02 has exactly 80% power
    r = power_check(mde=0.02, current_se=se, n_current=7682, n_planned=7682)
    assert r.details["achieved_power"] == pytest.approx(power_from_se(0.02, se))
    assert r.details["achieved_power"] == pytest.approx(0.80, abs=1e-4)
    assert r.details["mde_at_current_n"] == pytest.approx(mde_from_se(se))
    assert r.details["progress"] == pytest.approx(1.0)


def test_power_check_underpowered_warns() -> None:
    r = power_check(mde=0.02, current_se=0.01, n_current=2000, n_planned=7682)
    assert r.status == "warn"
    assert r.details["achieved_power"] < 0.8
    assert r.details["progress"] == pytest.approx(2000 / 7682)
    assert "26%" in r.message


def test_power_check_well_powered_passes() -> None:
    r = power_check(mde=0.02, current_se=0.005, n_current=9000, n_planned=7682)
    assert r.status == "pass"
    assert r.details["achieved_power"] > 0.97


def test_power_check_invalid() -> None:
    with pytest.raises(ValueError):
        power_check(mde=0.0, current_se=0.01, n_current=10, n_planned=10)
    with pytest.raises(ValueError):
        power_check(mde=0.02, current_se=0.01, n_current=10, n_planned=0)


def test_check_result_to_dict() -> None:
    d = srm_check([5000, 5000], [1, 1]).to_dict()
    assert d["status"] == "pass"
    assert "p_value" in d["details"]
