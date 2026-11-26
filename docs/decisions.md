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

## D-008: Assignment by SHA-256 hashing into 10,000 buckets
- **Date:** 2026-11-26
- **Phase:** 2 (assignment + SDK)
- **Status:** accepted
- **Context:** Python and the TypeScript SDK must assign every unit identically, synchronously (before first render in the browser), with no network call and no dependencies.
- **Decision:** bucket = big-endian uint32 of SHA-256(UTF-8(salt + ":" + unit_id))[0:4] mod 10000; variants take cumulative integer basis-point ranges in order. Salts are server-generated and can't contain ":". Unit ids are 1-1024 UTF-8 bytes; lone surrogates are rejected; no Unicode normalization. The TS SDK carries its own synchronous SHA-256, because Web Crypto's `subtle.digest` is async-only. Full spec: `docs/assignment.md`. Conformance: `testdata/assignment_vectors.json` (355 valid and 31 invalid cases), generated by `api/scripts/generate_assignment_vectors.py` and anchored to NIST SHA-256 values.
- **Alternatives considered:** MurmurHash3 or FNV-1a (faster, but less standard, easier to implement subtly wrong across languages, and FNV distributes sequential ids poorly). A hash library dependency in the SDK (adds supply-chain surface for ~70 lines of code). Unit-id normalization (NFC): silently changes ids the caller passed; left to the caller.
- **Consequences:** The hand-written TS SHA-256 is tested against node:crypto at every length 0-300 bytes plus large inputs, and against NIST vectors. Modulo bias is about 2e-6 relative. Changing the algorithm would reassign every unit, so it is effectively permanent.

## D-009: Test Postgres via throwaway Docker containers (testcontainers)
- **Date:** 2026-11-26
- **Phase:** 2
- **Status:** accepted (chosen by the user)
- **Context:** Immutability is enforced by Postgres triggers, so tests need real Postgres with the same major version as Neon.
- **Decision:** Tests marked `db` start one `postgres:17-alpine` container per session via testcontainers and apply the migrations. If Docker isn't running they error at setup rather than skip.
- **Alternatives considered:** PGlite (no Docker, but less battle-tested). A Neon test branch (production-like, but tests would need network access and a secret).
- **Consequences:** Docker Desktop must be running for the full suite. `-m "not db"` runs everything else without it. Docker and the postgres image are free.

## D-010: Immutability and integrity enforced in the database
- **Date:** 2026-11-26
- **Phase:** 2
- **Status:** accepted
- **Context:** A locked pre-registration is the core trust guarantee. Application checks alone can be bypassed by a bug or an ad-hoc SQL session.
- **Decision:** Postgres triggers make experiments and variants immutable, block updates and deletes of locked pre-registrations, make amendments append-only, and block TRUNCATE. On lock, the database recomputes SHA-256 over the canonical text and checks that it embeds exactly the current draft. Amendments are hash-chained (sha256_n = SHA-256(sha256_{n-1} + "\n" + canonical_n)); the chain, sequence number and unchanged experiment section (key, salt, variants) are verified on insert. Canonical form: JSON with sorted keys, no whitespace, UTF-8, no NaN. Reads re-verify the chain and report `integrity: verified | failed`.
- **Alternatives considered:** App-only enforcement (bypassable). Storing jsonb only (jsonb reorders keys and normalizes numbers, so the hashed bytes must be stored as text). A separate audit-log table (the hash chain already gives tamper evidence).
- **Consequences:** Protects against application bugs and accidental writes, not a superuser who disables triggers. That case is still detected on read (`integrity: failed`, tested). Locked experiments can never be deleted; test data accumulates in test databases only.

## D-011: Bearer admin token for write endpoints; reads are public
- **Date:** 2026-11-26
- **Phase:** 2
- **Status:** accepted
- **Context:** Phase 2 adds endpoints that create and lock experiments. Even before deployment they should not be open to anyone.
- **Decision:** Writes require `Authorization: Bearer $EXPERIMENTLAB_ADMIN_TOKEN` (at least 32 characters, compared in constant time). With no token configured, writes return 503 (fail closed). Experiment reads and `/config` are public, because the SDK needs config and pre-registrations are meant to be transparent. Validation errors return location, message and type only, never the submitted input.
- **Alternatives considered:** No auth until Phase 6 (risky if deployed early). OAuth or user accounts (not needed for a single-owner demo; revisit if the product becomes multi-user).
- **Consequences:** One shared secret, stored in `.env` and never committed. CORS for browser access to `/config` is not configured yet (see D-013).

## D-012: Planned sample size computed at lock time by the stats engine
- **Date:** 2026-11-26
- **Phase:** 2
- **Status:** accepted
- **Context:** The pre-registration must commit to a sample size, and that number must come from the tested stats engine.
- **Decision:** For proportion and mean primary metrics, each treatment-vs-control comparison is sized with its allocation ratio (`stats.power`), and the plan takes the largest total. The result is stored inside the locked, hashed document; amendments recompute it. Ratio and quantile metrics have no closed-form sample size, so the pre-registration must state `planned_total_units`. Alpha is per comparison, with no correction for multiple treatment arms.
- **Alternatives considered:** Letting users type any sample size (unverifiable). Bonferroni-correcting alpha for k arms (more conservative; can be added as an option later).
- **Consequences:** The two-arm reference (10% to 12%) gives 7682 total; tests confirm every comparison reaches the target power under skewed and 3-arm allocations.

## D-013: Later-phase needs noticed during Phase 2 (not built)
- **Date:** 2026-11-26
- **Phase:** 2
- **Status:** open, to raise with the user
- **Context:** Per CLAUDE.md rule 6, later-phase work is noted, not built.
- **Items:**
  - **CORS on `GET /experiments/{key}/config`** (Phase 6): browsers on the landing page will need it. It is unconfigured, so cross-origin browser calls are blocked by default.
  - **Anonymous unit ids** (Phase 6): the SDK takes a `unitId` from the caller. Generating and persisting an anonymous id (cookie or localStorage) belongs to the landing-page work.
  - **Exposure and event tracking in the SDK** (Phase 3): depends on the ingest Worker.
  - **Experiment lifecycle beyond lock** (start, stop, conclude): needed once results exist (Phases 3-4).

## D-014: Phase placement of the D-013 items
- **Date:** 2026-11-26
- **Phase:** 2
- **Status:** accepted (decided by the user); resolves D-013
- **Context:** D-013 listed later-phase needs noticed during Phase 2 and asked where each belongs.
- **Decision:**
  - **CORS:** the dashboard origin in **Phase 4** (UI), and the landing-page origin in **Phase 6** (live demo). There is no wildcard: each origin is added explicitly in its own phase.
  - **Anonymous visitor ids** in the SDK: **Phase 3**. This moves them earlier than D-013 suggested, because exposure and event tracking need a stable unit id.
  - **Exposure and event tracking** in the SDK: **Phase 3**, alongside the ingest Worker.
  - **Experiment start and stop:** **Phase 3**. Ingest only accepts events for experiments that are running.
  - **Conclude:** **Phase 5**, together with the decision memo.
- **Consequences:** `docs/spec.md` phase bullets are updated to match, so the "current phase only" rule (CLAUDE.md rule 6) covers these items. Accepting events only for running experiments means the lifecycle state must be readable by the Worker.

## D-015: SDK uses @noble/hashes for SHA-256 (supersedes the hand-written SHA-256 in D-008)
- **Date:** 2026-11-26
- **Phase:** 2
- **Status:** accepted (requested by the user); supersedes the "SDK carries its own SHA-256" part of D-008, with the rest of D-008 unchanged
- **Context:** D-008 shipped a hand-written synchronous SHA-256 to avoid a dependency. A widely used, audited implementation is lower risk than custom crypto code, even when that code is well tested.
- **Decision:** `sdk/src/sha256.ts` wraps `sha256` from `@noble/hashes/sha2.js` (and `bytesToHex`). The package is pinned to an exact version (2.4.0). It has zero dependencies of its own and is synchronous, so assignment stays synchronous before first render.
- **Alternatives considered:** Keeping the hand-written implementation (no dependency, but unaudited custom crypto to maintain). Web Crypto `subtle.digest` (async only, so assignment couldn't be synchronous). Node's `crypto` (not available in browsers).
- **Consequences:** No change to any bucket or assignment. Every test is kept and now checks noble through the wrapper: the NIST vectors, `node:crypto` at every length from 0 to 300 bytes plus large inputs, and all shared assignment vectors (414 SDK tests pass). Dependency upgrades must be deliberate because of the exact pin, and the parity tests guard any upgrade.
