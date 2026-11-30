"""Every public function returns identical output for identical input, and the stats
package does not touch the network, filesystem, clock or unseeded randomness."""

from __future__ import annotations

import ast
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import assignment
import stats
from stats import (
    DailyEffect,
    PrimaryOutcome,
    RatioStats,
    SampleStats,
    benjamini_hochberg,
    bootstrap_quantile_diff,
    cohort_effects_means,
    cohort_effects_proportions,
    compare_offline_online,
    decide,
    guardrail_check,
    holm,
    latency_summary,
    mde_from_se,
    mde_means,
    mde_proportions,
    msprt,
    msprt_sequence,
    naive_peeking_false_positive_rate,
    normal_ci,
    novelty_check,
    offline_online_calibration,
    overall_verdict,
    peeking_check,
    power_check,
    power_from_se,
    power_means,
    power_proportions,
    prob_improvement_beta,
    prob_improvement_normal,
    proportion_diff_se,
    ratio_diff_se,
    ratio_diff_test,
    ratio_variance,
    sample_size_means,
    sample_size_proportions,
    se_from_ci,
    srm_check,
    two_proportion_ztest,
    welch_se,
    welch_ttest,
)

_rng = np.random.default_rng(0)
_C = _rng.lognormal(5, 0.5, 300)
_T = _rng.lognormal(5.05, 0.5, 300)
_RC = RatioStats(500, 2.0, 4.0, 1.0, 2.0, 0.5)
_RT = RatioStats(500, 2.2, 4.0, 1.1, 2.0, 0.6)

CALLS: dict[str, Callable[[], Any]] = {
    "two_proportion_ztest": lambda: two_proportion_ztest(100, 1000, 120, 1000),
    "welch_ttest": lambda: welch_ttest(SampleStats.from_array(_C), SampleStats.from_array(_T)),
    "ratio_variance": lambda: ratio_variance(_RC),
    "ratio_diff_test": lambda: ratio_diff_test(_RC, _RT),
    "bootstrap_quantile_diff": lambda: bootstrap_quantile_diff(
        _C, _T, 0.95, seed=3, n_resamples=200
    ),
    "latency_summary": lambda: latency_summary(_C, _T, seed=3, n_resamples=200),
    "sample_size_proportions": lambda: sample_size_proportions(0.1, 0.02),
    "sample_size_means": lambda: sample_size_means(1.0, 0.2),
    "power_from_se": lambda: power_from_se(0.02, 0.01),
    "power_means": lambda: power_means(100, 100, 1.0, 0.3),
    "power_proportions": lambda: power_proportions(1000, 1000, 0.1, 0.12),
    "mde_from_se": lambda: mde_from_se(0.01),
    "mde_means": lambda: mde_means(100, 100, 1.0),
    "mde_proportions": lambda: mde_proportions(1000, 1000, 0.1),
    "holm": lambda: holm([0.01, 0.04, 0.03, 0.2]),
    "benjamini_hochberg": lambda: benjamini_hochberg([0.01, 0.04, 0.03, 0.2]),
    "msprt": lambda: msprt(0.1, 0.001, 0.1),
    "msprt_sequence": lambda: msprt_sequence([(0.1, 0.01), (0.12, 0.005)], 0.1),
    "naive_peeking_false_positive_rate": lambda: naive_peeking_false_positive_rate([100, 250, 400]),
    "srm_check": lambda: srm_check([5000, 5100], [1, 1]),
    "peeking_check": lambda: peeking_check("fixed_horizon", 1000, [100, 500]),
    "novelty_check": lambda: novelty_check(
        [DailyEffect(d, 0.05 - 0.003 * d, 0.005) for d in range(10)]
    ),
    "power_check": lambda: power_check(0.02, 0.008, 4000, 7682),
    "compare_offline_online": lambda: compare_offline_online(0.05, 0.01, 0.02, 0.01, True),
    "offline_online_calibration": lambda: offline_online_calibration(
        [(0.05, 0.02), (0.1, 0.03), (-0.02, -0.01), (0.03, 0.0)]
    ),
    "prob_improvement_beta": lambda: prob_improvement_beta(120, 1000, 145, 1000, "increase"),
    "prob_improvement_normal": lambda: prob_improvement_normal(0.02, 0.01, "increase"),
    "proportion_diff_se": lambda: proportion_diff_se(100, 1000, 120, 1000),
    "welch_se": lambda: welch_se(SampleStats.from_array(_C), SampleStats.from_array(_T)),
    "ratio_diff_se": lambda: ratio_diff_se(_RC, _RT),
    "se_from_ci": lambda: se_from_ci((-0.01, 0.03), 0.05),
    "normal_ci": lambda: normal_ci(0.01, 0.004, 0.05),
    "guardrail_check": lambda: guardrail_check(0.02, (0.01, 0.03), "increase", 0.01),
    "decide": lambda: decide(
        PrimaryOutcome(True, True), {"g": "pass"}, "pass", "pass", "pass", False
    ),
    "overall_verdict": lambda: overall_verdict([("b", "ship"), ("c", "tradeoff")]),
    "cohort_effects_proportions": lambda: cohort_effects_proportions(
        [(0, 10, 100, 15, 100), (1, 12, 100, 14, 100)]
    ),
    "cohort_effects_means": lambda: cohort_effects_means(
        [(0, SampleStats(20, 1.0, 1.0), SampleStats(20, 1.3, 1.2))]
    ),
}


def test_every_public_function_is_covered() -> None:
    functions = {
        name for name in stats.__all__ if callable(getattr(stats, name)) and name[0].islower()
    }
    assert functions == set(CALLS)


@pytest.mark.parametrize("name", sorted(CALLS))
def test_identical_output_on_repeat(name: str) -> None:
    first, second = CALLS[name](), CALLS[name]()
    assert first == second
    if hasattr(first, "to_dict"):
        assert first.to_dict() == second.to_dict()


FORBIDDEN_MODULES = {
    "random", "time", "datetime", "os", "pathlib", "socket", "urllib", "http",
    "requests", "httpx", "subprocess", "sqlite3", "psycopg", "duckdb", "secrets", "uuid",
}  # fmt: skip


@pytest.mark.parametrize("package", [stats, assignment], ids=lambda m: m.__name__)
def test_pure_packages_have_no_io_clock_or_unseeded_randomness(package: Any) -> None:
    package_dir = Path(package.__file__).parent
    offenders = []
    for path in sorted(package_dir.glob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            offenders += [
                f"{path.name}: {n}" for n in names if n.split(".")[0] in FORBIDDEN_MODULES
            ]
            # numpy's legacy global RNG (np.random.seed / np.random.rand ...) is not allowed;
            # only np.random.default_rng(seed) is.
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Attribute)
                and node.value.attr == "random"
                and node.attr != "default_rng"
                and node.attr != "Generator"
            ):
                offenders.append(f"{path.name}: np.random.{node.attr}")
    assert offenders == []
