# Decision Log

Record of significant technical and product decisions. Add new entries at the bottom; never edit or delete past entries. To reverse a decision, add a new entry that supersedes it.

## Template

```
## D-NNN: <Title>
- **Date:** YYYY-MM-DD
- **Phase:** <phase number/name>
- **Status:** accepted | superseded by D-NNN
- **Context:** What problem or question prompted this?
- **Decision:** What we chose.
- **Alternatives considered:** What else, and why not.
- **Consequences:** Trade-offs, follow-ups, free-tier implications.
```

---

<!-- Entries start here -->

## D-001: Stats engine shape: pure functions on sufficient statistics
- **Date:** 2026-11-26
- **Phase:** 1 (stats engine)
- **Status:** accepted
- **Context:** Every later phase (trust panel, decision memo, AI analyst tools) consumes stats output. Results must be reproducible, auditable and easy to serialize, and the LLM must only ever see numbers the engine produced.
- **Decision:** `api/stats` contains only pure functions. Inputs are sufficient statistics (n, mean, variance, counts, cross-moments) with `from_array(s)` helpers. Outputs are frozen dataclasses with `to_dict()`. Invalid input raises `ValueError`. A test (`tests/test_determinism.py`) fails if the package imports I/O, clock or unseeded-randomness modules, and checks that every public function returns identical output on repeat calls.
- **Alternatives considered:** Functions that take raw event DataFrames (simpler at first, but means every analysis pulls raw events into Python and ties the engine to one storage layout). Pydantic models (useful later at the API boundary, not needed inside the engine).
- **Consequences:** Phase 3 must aggregate events to sufficient statistics (DuckDB can do this cheaply). Quantile metrics are the exception: bootstrap needs raw per-request values.

## D-002: Proportions: pooled-SE z-test, unpooled (Wald) CI, delta-method relative lift
- **Date:** 2026-11-26
- **Phase:** 1
- **Status:** accepted
- **Context:** Conversion-type metrics need a test, a CI for the absolute difference, and a relative lift with a CI.
- **Decision:** Test statistic uses the pooled SE (correct under H0). CI for the difference uses the unpooled Wald SE. Relative lift CI uses the delta method. Both-arms-at-0-or-1 is reported as p = 1. Matches statsmodels `proportions_ztest` and `confint_proportions_2indep(method="wald")`.
- **Alternatives considered:** Newcombe/Wilson intervals (better at tiny n or rates near 0/1; experiment sample sizes here make Wald adequate). Fisher's exact (unnecessary at experiment scale).
- **Consequences:** The test and CI can very rarely disagree at the margin. A/A calibration: FPR 0.054 and 95% CI coverage 0.953.

## D-003: Welch's t-test by default for continuous metrics
- **Date:** 2026-11-26
- **Phase:** 1
- **Status:** accepted
- **Context:** AI-feature metrics (cost, latency means, session length) are skewed, and arms often have unequal variance and unequal n.
- **Decision:** Welch's t-test with Welch-Satterthwaite df; never Student's pooled-variance test. Relative-lift CI via the delta method.
- **Alternatives considered:** Student's t (wrong error rate under unequal variances and unequal n). Mann-Whitney (tests a different hypothesis than a difference in means).
- **Consequences:** Calibrated under skew (lognormal A/A FPR 0.054) and under unequal n/variance (FPR 0.053).

## D-004: Delta method for ratio metrics
- **Date:** 2026-11-26
- **Phase:** 1
- **Status:** accepted
- **Context:** Metrics like cost per successful outcome are ratios of per-user sums; numerator and denominator are correlated within a user, so a naive per-event variance is wrong.
- **Decision:** Per-user sufficient stats (means, variances and covariance of numerator and denominator); delta-method variance of the ratio; z-test on the difference.
- **Alternatives considered:** Bootstrap (correct but slower, and needs raw per-user data). Treating events as independent (anti-conservative).
- **Consequences:** Phase 3 must aggregate to per-user numerator/denominator pairs. Validated against a seeded bootstrap (within 10%); A/A FPR 0.052; CI coverage 0.948.

## D-005: Percentile bootstrap for quantile metrics, with cluster (per-user) resampling
- **Date:** 2026-11-26
- **Phase:** 1
- **Status:** accepted
- **Context:** Latency is judged on p50/p95/p99, which have no simple closed-form SE. Latency is logged per request, but users are the randomization unit.
- **Decision:** Seeded percentile bootstrap of the quantile difference (`seed` is a required argument). When user ids are supplied, users are resampled, not requests. Resamples are drawn in a fixed, chunked order so results depend only on the inputs and the seed.
- **Alternatives considered:** i.i.d. bootstrap over requests (a test with correlated requests showed an FPR of 0.585 at alpha 0.05). Asymptotic quantile SEs (need density estimates; unreliable in the tails).
- **Consequences:** The cluster bootstrap loops in Python per resample; fine at current scale but may need optimizing or subsampling for very large experiments. Callers should always pass user ids for request-level metrics.

## D-006: mSPRT as the always-valid alternative; SRM threshold 0.001
- **Date:** 2026-11-26
- **Phase:** 1
- **Status:** accepted
- **Context:** The trust panel must detect peeking and offer a valid alternative, and must flag broken assignment without frequent false alarms.
- **Decision:** Always-valid p-values and confidence sequences via the normal-mixture SPRT (Johari, Pekelis & Walsh 2017), with mixing SD `tau` (default suggestion: the pre-registered MDE). SRM uses a chi-square goodness-of-fit test with a 0.001 threshold.
- **Alternatives considered:** Group-sequential alpha spending (O'Brien-Fleming): needs the number and timing of looks planned in advance, while the dashboard allows looks at any time. SRM at 0.05 would give a false SRM alarm on 1 in 20 healthy experiments.
- **Consequences:** mSPRT is conservative (A/A FPR 0.012 over 20 looks vs 0.270 for naive repeated testing), so it needs more data than a fixed-horizon test. SRM false-alarm rate measured at 0.0013.

## D-007: Power uses the normal approximation and the pre-registered MDE only
- **Date:** 2026-11-26
- **Phase:** 1
- **Status:** accepted
- **Context:** Pre-registration needs sample sizes, and the trust panel needs a power check that does not mislead.
- **Decision:** Two-sided normal-approximation formulas for sample size, power (both rejection tails) and MDE. The power check always uses the pre-registered MDE and the current standard error, never the observed effect.
- **Alternatives considered:** "Observed power" from the observed effect (a restatement of the p-value; misleading). Exact t-based power (difference is negligible at experiment sample sizes).
- **Consequences:** Reference values: 10%→12% needs 3841 per arm; d = 0.2 needs 393 per arm. Simulated power at those sizes: 0.800 and 0.795.
