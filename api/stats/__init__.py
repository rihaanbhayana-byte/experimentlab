"""ExperimentLab deterministic stats engine.

Pure functions only: no network, database, filesystem or clock access. Any randomness
(bootstrap) takes an explicit seed. Every function is covered by tests in api/tests.
"""

from stats._types import CheckResult, Status
from stats.means import SampleStats, WelchTestResult, welch_ttest
from stats.multiple import MultipleTestResult, benjamini_hochberg, holm
from stats.offline_online import (
    CalibrationResult,
    OfflineOnlineComparison,
    compare_offline_online,
    offline_online_calibration,
)
from stats.power import (
    SampleSizeResult,
    mde_from_se,
    mde_means,
    mde_proportions,
    power_from_se,
    power_means,
    power_proportions,
    sample_size_means,
    sample_size_proportions,
)
from stats.proportions import ProportionTestResult, two_proportion_ztest
from stats.quantiles import QuantileDiffResult, bootstrap_quantile_diff, latency_summary
from stats.ratio import RatioStats, RatioTestResult, ratio_diff_test, ratio_variance
from stats.sequential import MSPRTResult, MSPRTSequenceResult, msprt, msprt_sequence
from stats.trust import DailyEffect, novelty_check, peeking_check, power_check, srm_check

__all__ = [
    "CalibrationResult",
    "CheckResult",
    "DailyEffect",
    "MSPRTResult",
    "MSPRTSequenceResult",
    "MultipleTestResult",
    "OfflineOnlineComparison",
    "ProportionTestResult",
    "QuantileDiffResult",
    "RatioStats",
    "RatioTestResult",
    "SampleSizeResult",
    "SampleStats",
    "Status",
    "WelchTestResult",
    "benjamini_hochberg",
    "bootstrap_quantile_diff",
    "compare_offline_online",
    "holm",
    "latency_summary",
    "mde_from_se",
    "mde_means",
    "mde_proportions",
    "msprt",
    "msprt_sequence",
    "novelty_check",
    "offline_online_calibration",
    "peeking_check",
    "power_check",
    "power_from_se",
    "power_means",
    "power_proportions",
    "ratio_diff_test",
    "ratio_variance",
    "sample_size_means",
    "sample_size_proportions",
    "srm_check",
    "two_proportion_ztest",
    "welch_ttest",
]
