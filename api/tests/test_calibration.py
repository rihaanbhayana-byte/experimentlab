"""A/A, coverage and power calibration tests.

Each test simulates many experiments with a known truth and checks the engine's error
rates against the nominal ones. All seeds are fixed, so results are deterministic; the
bounds are roughly +/-3 binomial standard errors so they remain valid if a seed changes.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from stats.means import SampleStats, welch_ttest
from stats.multiple import benjamini_hochberg, holm
from stats.power import (
    power_means,
    power_proportions,
    sample_size_means,
    sample_size_proportions,
)
from stats.proportions import two_proportion_ztest
from stats.quantiles import bootstrap_quantile_diff
from stats.ratio import ratio_diff_test
from stats.sequential import msprt_sequence
from stats.trust import power_check, srm_check
from tests.simulation import (
    assert_rate,
    assert_uniform,
    clustered_latency,
    per_user_cost,
    ratio_stats_rows,
    report,
    sample_stats_rows,
)

pytestmark = pytest.mark.simulation

ALPHA = 0.05
REPS = 4000
FPR_BOUNDS = (0.040, 0.060)
COVERAGE_BOUNDS = (0.935, 0.965)


# --- A/A: false positive rate under no true effect ------------------------------------


def test_aa_proportions() -> None:
    rng = np.random.default_rng(1001)
    x_c = rng.binomial(2000, 0.10, REPS)
    x_t = rng.binomial(2000, 0.10, REPS)
    p = np.array(
        [two_proportion_ztest(c, 2000, t, 2000).p_value for c, t in zip(x_c, x_t, strict=True)]
    )
    assert_rate(float(np.mean(p < ALPHA)), *FPR_BOUNDS, "A/A proportions FPR")


def test_aa_proportions_validity_at_several_alphas() -> None:
    """Validity check in place of a KS uniformity test.

    z-test p-values from binomial counts are discrete, so a KS test against Uniform(0, 1)
    rejects because of the discreteness, not miscalibration. What matters for a valid
    test is P(p <= alpha) <= alpha under H0; this checks it at three levels with a
    3-standard-error Monte Carlo tolerance.
    """
    rng = np.random.default_rng(1011)
    x_c = rng.binomial(2000, 0.10, REPS)
    x_t = rng.binomial(2000, 0.10, REPS)
    p = np.array(
        [two_proportion_ztest(c, 2000, t, 2000).p_value for c, t in zip(x_c, x_t, strict=True)]
    )
    for alpha in (0.01, 0.05, 0.10):
        tolerance = 3.0 * math.sqrt(alpha * (1.0 - alpha) / REPS)
        assert_rate(
            float(np.mean(p <= alpha)),
            0.0,
            alpha + tolerance,
            f"A/A proportions P(p <= {alpha:.2f})",
        )


def test_aa_welch_skewed() -> None:
    rng = np.random.default_rng(1002)
    c = rng.lognormal(0.0, 1.0, size=(REPS, 500))
    t = rng.lognormal(0.0, 1.0, size=(REPS, 500))
    p = np.array(
        [
            welch_ttest(a, b).p_value
            for a, b in zip(sample_stats_rows(c), sample_stats_rows(t), strict=True)
        ]
    )
    assert_rate(float(np.mean(p < ALPHA)), *FPR_BOUNDS, "A/A Welch lognormal FPR")
    assert_uniform(p, "A/A Welch lognormal")


def test_aa_welch_unequal_n_and_variance() -> None:
    rng = np.random.default_rng(1003)
    c = rng.normal(10.0, 1.0, size=(REPS, 200))
    t = rng.normal(10.0, 3.0, size=(REPS, 800))
    p = np.array(
        [
            welch_ttest(a, b).p_value
            for a, b in zip(sample_stats_rows(c), sample_stats_rows(t), strict=True)
        ]
    )
    assert_rate(float(np.mean(p < ALPHA)), *FPR_BOUNDS, "A/A Welch unequal n/variance FPR")
    assert_uniform(p, "A/A Welch unequal n/variance")


def test_aa_ratio_delta_method() -> None:
    rng = np.random.default_rng(1004)
    p_values: list[float] = []
    for _ in range(REPS // 500):
        num_c, den_c = per_user_cost(rng, 500, 1000, 0.01)
        num_t, den_t = per_user_cost(rng, 500, 1000, 0.01)
        for c, t in zip(
            ratio_stats_rows(num_c, den_c), ratio_stats_rows(num_t, den_t), strict=True
        ):
            p_values.append(ratio_diff_test(c, t).p_value)
    p = np.array(p_values)
    assert_rate(float(np.mean(p < ALPHA)), *FPR_BOUNDS, "A/A ratio (delta method) FPR")
    assert_uniform(p, "A/A ratio (delta method)")


def test_aa_bootstrap_median() -> None:
    rng = np.random.default_rng(1005)
    reps = 400
    p = np.array(
        [
            bootstrap_quantile_diff(
                rng.lognormal(5.0, 0.5, 200),
                rng.lognormal(5.0, 0.5, 200),
                0.5,
                seed=i,
                n_resamples=500,
            ).p_value
            for i in range(reps)
        ]
    )
    assert_rate(float(np.mean(p < ALPHA)), 0.02, 0.09, "A/A bootstrap median FPR")


def _cluster_vs_iid_fpr(seed: int, reps: int) -> tuple[float, float]:
    """A/A latency medians with correlated requests: (i.i.d. FPR, user-clustered FPR)."""
    rng = np.random.default_rng(seed)
    iid_p, clu_p = [], []
    for i in range(reps):
        vc, cc = clustered_latency(rng, 60)
        vt, ct = clustered_latency(rng, 60)
        iid_p.append(bootstrap_quantile_diff(vc, vt, 0.5, seed=i, n_resamples=200).p_value)
        clu_p.append(
            bootstrap_quantile_diff(
                vc, vt, 0.5, seed=i, n_resamples=200, control_clusters=cc, treatment_clusters=ct
            ).p_value
        )
    return float(np.mean(np.array(iid_p) < ALPHA)), float(np.mean(np.array(clu_p) < ALPHA))


def test_aa_cluster_bootstrap_vs_iid_with_correlated_requests() -> None:
    """Default run: 200 simulations, so the bounds are wide (+/-3 SE ~ 0.046)."""
    iid_fpr, clu_fpr = _cluster_vs_iid_fpr(seed=1006, reps=200)
    report("A/A i.i.d. bootstrap FPR on clustered data (200 sims)", iid_fpr)
    assert iid_fpr > 0.08, f"i.i.d. bootstrap should be anti-conservative here, got {iid_fpr:.3f}"
    assert_rate(clu_fpr, 0.01, 0.11, "A/A cluster bootstrap FPR (200 sims)")


@pytest.mark.slow
def test_aa_cluster_bootstrap_vs_iid_2000_simulations() -> None:
    """Slow run: 2,000 simulations tighten the upper bound to alpha + 3 SE = 0.065.

    The lower bound (0.02) only guards against a broken test that never rejects; being
    somewhat conservative is acceptable, being anti-conservative is not.
    """
    iid_fpr, clu_fpr = _cluster_vs_iid_fpr(seed=1016, reps=2000)
    report("A/A i.i.d. bootstrap FPR on clustered data (2000 sims)", iid_fpr)
    assert iid_fpr > 0.10, f"i.i.d. bootstrap should be anti-conservative here, got {iid_fpr:.3f}"
    assert_rate(clu_fpr, 0.02, 0.065, "A/A cluster bootstrap FPR (2000 sims)")


def test_aa_srm_false_alarm_rate() -> None:
    rng = np.random.default_rng(1007)
    reps = 20_000
    a = rng.binomial(20_000, 0.5, reps)
    fails = sum(srm_check([int(x), 20_000 - int(x)], [0.5, 0.5]).status == "fail" for x in a)
    assert_rate(fails / reps, 0.0003, 0.002, "A/A SRM false alarm rate at threshold 0.001")


def test_aa_peeking_inflates_naive_fpr_but_not_msprt() -> None:
    rng = np.random.default_rng(1008)
    streams, looks, per_look = 2000, 20, 100
    n_total = looks * per_look
    c = rng.normal(0.0, 1.0, size=(streams, n_total))
    t = rng.normal(0.0, 1.0, size=(streams, n_total))
    ns = per_look * np.arange(1, looks + 1)

    def cumulative(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        s = np.cumsum(x, axis=1)[:, ns - 1]
        ss = np.cumsum(x * x, axis=1)[:, ns - 1]
        mean = s / ns
        var = (ss - ns * mean**2) / (ns - 1)
        return mean, var

    m_c, v_c = cumulative(c)
    m_t, v_t = cumulative(t)
    naive_hits = 0
    msprt_hits = 0
    for i in range(streams):
        naive = any(
            welch_ttest(
                SampleStats(int(n), float(m_c[i, k]), float(v_c[i, k])),
                SampleStats(int(n), float(m_t[i, k]), float(v_t[i, k])),
            ).p_value
            < ALPHA
            for k, n in enumerate(ns)
        )
        naive_hits += naive
        seq = msprt_sequence(
            [
                (float(m_t[i, k] - m_c[i, k]), float(v_c[i, k] / n + v_t[i, k] / n))
                for k, n in enumerate(ns)
            ],
            tau=0.1,
            alpha=ALPHA,
        )
        msprt_hits += seq.final_p_value < ALPHA
    naive_fpr = naive_hits / streams
    msprt_fpr = msprt_hits / streams
    report("A/A naive fixed-horizon FPR with 20 looks", naive_fpr)
    report("A/A mSPRT FPR with 20 looks", msprt_fpr)
    assert naive_fpr > 0.10, f"20 naive looks should inflate FPR well above alpha, got {naive_fpr}"
    assert msprt_fpr <= 0.055, f"mSPRT must stay at or below alpha under peeking, got {msprt_fpr}"


def test_holm_controls_fwer_under_global_null() -> None:
    rng = np.random.default_rng(1009)
    any_reject = [any(holm(rng.uniform(size=10)).reject) for _ in range(REPS)]
    assert_rate(float(np.mean(any_reject)), 0.0, 0.06, "Holm FWER")


def test_bh_controls_fdr() -> None:
    from scipy.stats import norm

    rng = np.random.default_rng(1010)
    is_null = np.array([False] * 3 + [True] * 7)
    shift = np.where(is_null, 0.0, 3.0)
    fdp = []
    for _ in range(REPS):
        z = rng.normal(shift, 1.0)
        reject = np.array(benjamini_hochberg(2 * norm.sf(np.abs(z))).reject)
        fdp.append((reject & is_null).sum() / max(1, reject.sum()))
    assert_rate(float(np.mean(fdp)), 0.0, 0.06, "BH FDR")


# --- Coverage: 95% CIs contain the true effect ----------------------------------------


def test_coverage_proportions() -> None:
    rng = np.random.default_rng(2001)
    x_c = rng.binomial(2000, 0.10, REPS)
    x_t = rng.binomial(2000, 0.12, REPS)
    hits = 0
    for c, t in zip(x_c, x_t, strict=True):
        lo, hi = two_proportion_ztest(c, 2000, t, 2000).ci
        hits += lo <= 0.02 <= hi
    assert_rate(hits / REPS, *COVERAGE_BOUNDS, "proportions CI coverage")


def test_coverage_welch() -> None:
    rng = np.random.default_rng(2002)
    true_diff = math.exp(0.1 + 0.5) - math.exp(0.0 + 0.5)  # lognormal means, sigma = 1
    c = rng.lognormal(0.0, 1.0, size=(REPS, 500))
    t = rng.lognormal(0.1, 1.0, size=(REPS, 500))
    hits = 0
    for a, b in zip(sample_stats_rows(c), sample_stats_rows(t), strict=True):
        lo, hi = welch_ttest(a, b).ci
        hits += lo <= true_diff <= hi
    assert_rate(hits / REPS, *COVERAGE_BOUNDS, "Welch CI coverage")


def test_coverage_ratio() -> None:
    rng = np.random.default_rng(2003)
    true_diff = 2 * 0.011 - 2 * 0.010
    hits = 0
    for _ in range(REPS // 500):
        num_c, den_c = per_user_cost(rng, 500, 1000, 0.010)
        num_t, den_t = per_user_cost(rng, 500, 1000, 0.011)
        for c, t in zip(
            ratio_stats_rows(num_c, den_c), ratio_stats_rows(num_t, den_t), strict=True
        ):
            lo, hi = ratio_diff_test(c, t).ci
            hits += lo <= true_diff <= hi
    assert_rate(hits / REPS, *COVERAGE_BOUNDS, "ratio CI coverage")


# --- Power calibration: planned sample sizes deliver the promised power ----------------


def test_power_calibration_proportions() -> None:
    plan = sample_size_proportions(0.10, 0.02, alpha=ALPHA, power=0.80)
    assert plan.n_control == 3841
    rng = np.random.default_rng(3001)
    n = plan.n_control
    x_c = rng.binomial(n, 0.10, REPS)
    x_t = rng.binomial(n, 0.12, REPS)
    results = [two_proportion_ztest(c, n, t, n) for c, t in zip(x_c, x_t, strict=True)]
    power = float(np.mean([r.p_value < ALPHA for r in results]))
    assert_rate(power, 0.78, 0.82, "empirical power at planned n (proportions)")

    # power_check fed the simulated standard error agrees with the plan and the simulation
    z = 1.959963984540054
    mean_se = float(np.mean([(r.ci[1] - r.ci[0]) / (2 * z) for r in results]))
    check = power_check(mde=0.02, current_se=mean_se, n_current=2 * n, n_planned=plan.n_total)
    report("power_check achieved power from simulated SE", check.details["achieved_power"])
    assert check.details["achieved_power"] == pytest.approx(0.80, abs=0.01)
    assert check.details["achieved_power"] == pytest.approx(power, abs=0.03)


def test_power_calibration_means() -> None:
    plan = sample_size_means(sigma=1.0, mde=0.2, alpha=ALPHA, power=0.80)
    assert plan.n_control == 393
    rng = np.random.default_rng(3002)
    n = plan.n_control
    c = rng.normal(0.0, 1.0, size=(REPS, n))
    t = rng.normal(0.2, 1.0, size=(REPS, n))
    power = float(
        np.mean(
            [
                welch_ttest(a, b).p_value < ALPHA
                for a, b in zip(sample_stats_rows(c), sample_stats_rows(t), strict=True)
            ]
        )
    )
    assert_rate(power, 0.78, 0.82, "empirical power at planned n (means)")


def test_power_calibration_underpowered_proportions() -> None:
    n = 3841 // 2
    predicted = power_proportions(n, n, 0.10, 0.12)
    rng = np.random.default_rng(3003)
    x_c = rng.binomial(n, 0.10, REPS)
    x_t = rng.binomial(n, 0.12, REPS)
    power = float(
        np.mean(
            [
                two_proportion_ztest(c, n, t, n).p_value < ALPHA
                for c, t in zip(x_c, x_t, strict=True)
            ]
        )
    )
    report("predicted power at n/2 (proportions)", predicted)
    report("empirical power at n/2 (proportions)", power)
    assert power == pytest.approx(predicted, abs=0.025)


def test_power_calibration_underpowered_means() -> None:
    n = 393 // 2
    predicted = power_means(n, n, 1.0, 0.2)
    rng = np.random.default_rng(3004)
    c = rng.normal(0.0, 1.0, size=(REPS, n))
    t = rng.normal(0.2, 1.0, size=(REPS, n))
    power = float(
        np.mean(
            [
                welch_ttest(a, b).p_value < ALPHA
                for a, b in zip(sample_stats_rows(c), sample_stats_rows(t), strict=True)
            ]
        )
    )
    report("predicted power at n/2 (means)", predicted)
    report("empirical power at n/2 (means)", power)
    assert power == pytest.approx(predicted, abs=0.025)
