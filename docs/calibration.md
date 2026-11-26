# Stats engine calibration report

> **Simulated data.** Every number in this report comes from Monte Carlo simulations in the test suite (`api/tests/test_calibration.py`), not from real users. The simulations create experiments where the true answer is known, then check that the stats engine reaches the right conclusions at the promised rates.

**Generated:** 2026-11-26, Phase 1 · **Status:** all checks pass

## How to read this

A statistical test makes promises. A 5% significance level promises that when there is **no real difference**, it reports a false "significant" result only 5% of the time. A 95% confidence interval promises to contain the true effect 95% of the time. A test planned for 80% power promises to detect the planned effect 80% of the time. These checks test those promises directly: simulate thousands of experiments with a known truth and count how often the engine is right.

- **Observed** values come from a finite number of simulations, so they differ a little from the target by chance. The **pass bound** allows for that: roughly the target ± 3 Monte Carlo standard errors, where SE = √(p(1−p)/simulations).
- **Every seed is fixed**, so the results are deterministic. Two consecutive runs produced byte-identical output.
- "A/A" means both arms are drawn from the same distribution, so any "significant" result is a false positive.

## Reproduce

```bash
cd api
uv run pytest -m "simulation and not slow" -s   # default calibration set (~20 s)
uv run pytest -m slow -s                        # 2,000-simulation clustered latency run (~40 s)
uv run pytest -m "slow or not slow"             # entire suite (~65 s)
```

The `-s` flag prints each `[calibration]` result.

---

## 1. False-positive rate when there is no real difference (A/A)

Target: 5% at α = 0.05.

| Metric type | Scenario | Simulations | Target | Observed | Pass bound | What it proves |
|---|---|---|---|---|---|---|
| Conversion (two-proportion z-test) | 2,000 users/arm, 10% rate | 4,000 | 0.050 | **0.0542** | 0.040–0.060 | The conversion test raises false alarms at the stated rate. |
| Mean, skewed data (Welch's t-test) | 500 users/arm, lognormal (like cost or latency) | 4,000 | 0.050 | **0.0542** | 0.040–0.060 | Welch's test stays calibrated on heavily skewed metrics at experiment-scale n. P-values also pass a uniformity (KS) check. |
| Mean, unequal arms (Welch's t-test) | 200 vs 800 users, SD 1 vs 3 | 4,000 | 0.050 | **0.0527** | 0.040–0.060 | Welch handles unequal sample sizes and variances, the case where Student's t-test fails. P-values pass the uniformity check. |
| Ratio (delta method) | Cost per successful outcome, 1,000 users/arm | 4,000 | 0.050 | **0.0515** | 0.040–0.060 | The delta-method variance correctly accounts for numerator/denominator correlation within users. P-values pass the uniformity check. |
| Latency median (bootstrap) | 200 requests/arm, lognormal, 500 resamples | 400 | 0.050 | **0.0400** | 0.020–0.090 | The percentile bootstrap gives a valid test for quantiles. The bound is wider because there are fewer simulations. |

Two observed rates (conversion and skewed means, both 0.0542) sit about 1.2 standard errors above 0.05. That is ordinary Monte Carlo noise, and well inside the bound.

### 1a. Conversion test validity at several significance levels

Conversion p-values come in discrete steps, because they are computed from whole-number counts. A uniformity (KS) test would therefore fail for reasons unrelated to calibration. What makes a test valid is that it never rejects more often than promised: **P(p ≤ α) ≤ α** under no real difference.

| α | Simulations | Observed P(p ≤ α) | Pass bound (α + 3 SE) | What it proves |
|---|---|---|---|---|
| 0.01 | 4,000 | **0.0097** | ≤ 0.0147 | Valid at strict thresholds. |
| 0.05 | 4,000 | **0.0483** | ≤ 0.0603 | Valid at the default threshold. |
| 0.10 | 4,000 | **0.1000** | ≤ 0.1142 | Valid at lenient thresholds. |

This uses a separate seed from the main conversion A/A test, so it is independent evidence. (The main test reported 0.0542 using strict `p < α`; here, on different simulated data, P(p ≤ 0.05) = 0.0483.)

## 2. Latency when one user sends many requests

Latency is logged per request, but users are randomized. Requests from one user are correlated: a user on a slow connection is slow on every request. The simulation gives each of 60 users per arm between 1 and 19 requests, with a strong per-user latency offset.

| Method | Simulations | Target | Observed | Pass bound | What it proves |
|---|---|---|---|---|---|
| Bootstrap resampling **requests** (wrong) | 200 | 0.050 | **0.5850** | must be > 0.08 | Treating correlated requests as independent produces false positives in more than half of A/A tests. |
| Bootstrap resampling **users** (correct) | 200 | 0.050 | **0.0350** | 0.010–0.110 | Resampling users restores a valid false-positive rate. |
| Bootstrap resampling **requests** (wrong) | 2,000 (slow) | 0.050 | **0.5265** | must be > 0.10 | Confirms the failure with tighter precision. |
| Bootstrap resampling **users** (correct) | 2,000 (slow) | 0.050 | **0.0425** | 0.020–0.065 | With 10× the simulations, the user-level bootstrap is shown to be valid within ±0.015. It is slightly conservative (about 1.5 SE below 0.05), which is acceptable. |

The 200-simulation version runs on every test run. The 2,000-simulation version is marked `slow` and gives the tighter bound. In the slow run, the lower bound of 0.02 is only there to catch a broken test that never rejects. This is why `latency_summary` should always receive user ids (decision D-005).

## 3. Sample ratio mismatch (SRM) false alarms

| Scenario | Simulations | Target | Observed | Pass bound | What it proves |
|---|---|---|---|---|---|
| Correct 50/50 split, 20,000 users | 20,000 | 0.0010 | **0.0013** | 0.0003–0.0020 | A healthy experiment triggers a false SRM alarm about once in 1,000 experiments, matching the 0.001 threshold. |

## 4. Peeking: checking results before the planned end

Each simulated A/A experiment is checked 20 times, after every 100 users per arm, up to 2,000.

| Method | Streams | Target | Observed | Pass bound | What it proves |
|---|---|---|---|---|---|
| Standard fixed-horizon test, stop at first p < 0.05 | 2,000 | 0.050 | **0.2695** | must be > 0.10 | Peeking 20 times turns a 5% false-positive rate into about 27%. This is why the trust panel flags peeking. |
| Always-valid test (mSPRT), stop at first p < 0.05 | 2,000 | ≤ 0.050 | **0.0115** | ≤ 0.055 | The always-valid alternative stays below 5% however often results are viewed. It is conservative, so it needs more data than a single planned look. |

## 5. Multiple metrics

| Correction | Scenario | Simulations | Target | Observed | Pass bound | What it proves |
|---|---|---|---|---|---|---|
| Holm (family-wise error) | 10 metrics, none with a real effect | 4,000 | ≤ 0.050 | **0.0512** | ≤ 0.060 | The chance of *any* false positive across 10 metrics stays near 5%. Without correction it would be about 40%. The theoretical value for independent tests is 0.0489, so 0.0512 is within noise. |
| Benjamini–Hochberg (false discovery rate) | 10 metrics, 3 with real effects | 4,000 | ≤ 0.050 | **0.0329** | ≤ 0.060 | Among metrics declared significant, the share that are false stays below 5%. The theoretical value is 0.035 (7/10 × 0.05). |

## 6. Confidence interval coverage

Each scenario has a real, known effect. Target: 95% of intervals contain the true effect.

| Metric type | Scenario | Simulations | Target | Observed | Pass bound | What it proves |
|---|---|---|---|---|---|---|
| Conversion | 10% vs 12%, 2,000 users/arm | 4,000 | 0.950 | **0.9533** | 0.935–0.965 | Conversion-difference intervals are honest. |
| Mean (Welch) | Lognormal, means differ by about 0.17 | 4,000 | 0.950 | **0.9557** | 0.935–0.965 | Mean-difference intervals are honest on skewed data. |
| Ratio (delta method) | Cost per success 0.020 vs 0.022 | 4,000 | 0.950 | **0.9480** | 0.935–0.965 | Ratio-difference intervals are honest. |

## 7. Power: do planned sample sizes deliver what they promise?

Each scenario has a real effect exactly equal to the planned minimum detectable effect (MDE).

| Check | Planned n per arm | Simulations | Target | Observed | Pass bound | What it proves |
|---|---|---|---|---|---|---|
| Conversion 10% → 12% at the planned size | 3,841 | 4,000 | 0.800 | **0.8000** | 0.780–0.820 | The sample-size calculator's promise holds for conversion metrics. |
| Mean, effect 0.2 SD, at the planned size | 393 | 4,000 | 0.800 | **0.7950** | 0.780–0.820 | The promise holds for continuous metrics. |
| Power check, given the simulated standard error | 3,841 | 4,000 | 0.800 | **0.8006** | 0.79–0.81, and within 0.03 of simulated power | The trust panel's power check reports the same power the simulation achieves. |
| Conversion at half the planned size: predicted 0.5082 | 1,920 | 4,000 | 0.508 | **0.5025** | predicted ± 0.025 | The power formula is accurate when under-powered, not just at the target. |
| Mean at half the planned size: predicted 0.5080 | 196 | 4,000 | 0.508 | **0.5005** | predicted ± 0.025 | Same for continuous metrics. |

---

## Summary

- **Every test is valid:** no observed false-positive rate exceeds its target by more than Monte Carlo noise.
- **The two failure modes the trust panel warns about are real and large:** treating correlated requests as independent (53–59% false positives) and peeking 20 times (27%).
- **The engine's fixes work:** user-level bootstrap gives 4.3%, and the always-valid test gives 1.2%.
- **Planned sample sizes deliver the promised 80% power**, and the power formulas are accurate when under-powered.

Methods behind these results are recorded in [`decisions.md`](decisions.md), D-001 to D-007.
