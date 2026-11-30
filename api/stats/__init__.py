"""ExperimentLab deterministic stats engine.

Pure functions only: no network, database, filesystem or clock access. Any randomness
(bootstrap) takes an explicit seed. Every function is covered by tests in api/tests.
"""

from stats._types import CheckResult, Status
from stats.bayes import ProbabilityOfImprovement, prob_improvement_beta, prob_improvement_normal
from stats.decision import (
    Decision,
    GuardrailCheck,
    PrimaryOutcome,
    decide,
    guardrail_check,
    normal_ci,
    overall_verdict,
    se_from_ci,
)
from stats.means import SampleStats, WelchTestResult, welch_se, welch_ttest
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
from stats.proportions import ProportionTestResult, proportion_diff_se, two_proportion_ztest
from stats.quantiles import QuantileDiffResult, bootstrap_quantile_diff, latency_summary
from stats.ratio import RatioStats, RatioTestResult, ratio_diff_se, ratio_diff_test, ratio_variance
from stats.sequential import (
    MSPRTResult,
    MSPRTSequenceResult,
    msprt,
    msprt_sequence,
    naive_peeking_false_positive_rate,
)
from stats.trust import (
    DailyEffect,
    cohort_effects_means,
    cohort_effects_proportions,
    novelty_check,
    peeking_check,
    power_check,
    srm_check,
)

__all__ = [
    "CalibrationResult",
    "CheckResult",
    "DailyEffect",
    "Decision",
    "GuardrailCheck",
    "MSPRTResult",
    "MSPRTSequenceResult",
    "MultipleTestResult",
    "OfflineOnlineComparison",
    "PrimaryOutcome",
    "ProbabilityOfImprovement",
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
    "cohort_effects_means",
    "cohort_effects_proportions",
    "compare_offline_online",
    "decide",
    "guardrail_check",
    "holm",
    "latency_summary",
    "mde_from_se",
    "mde_means",
    "mde_proportions",
    "msprt",
    "msprt_sequence",
    "naive_peeking_false_positive_rate",
    "normal_ci",
    "novelty_check",
    "offline_online_calibration",
    "overall_verdict",
    "peeking_check",
    "power_check",
    "power_from_se",
    "power_means",
    "power_proportions",
    "prob_improvement_beta",
    "prob_improvement_normal",
    "proportion_diff_se",
    "ratio_diff_se",
    "ratio_diff_test",
    "ratio_variance",
    "sample_size_means",
    "sample_size_proportions",
    "se_from_ci",
    "srm_check",
    "two_proportion_ztest",
    "welch_se",
    "welch_ttest",
]
