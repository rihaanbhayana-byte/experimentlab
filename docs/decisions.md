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

## D-016: Experiment lifecycle as an append-only log
- **Date:** 2026-11-26
- **Phase:** 3 (event pipeline)
- **Status:** accepted
- **Context:** D-014 puts start/stop in Phase 3, and ingest must accept events only for running experiments. Experiment rows are immutable (D-010), so their state can't be a column that gets updated.
- **Decision:** An `experiment_lifecycle` table records at most one `started` and one `stopped` per experiment, timestamped with the server clock. A trigger allows `started` only after the pre-registration is locked, and `stopped` only after `started`. Rows can't be updated, deleted or truncated. `experimentlab_status()` derives the status: draft, locked, running or stopped. The API adds `POST /experiments/{key}/start` and `/stop` (admin only) and reports `status`, `started_at` and `stopped_at`. **Stopping is final**: there's no restart; Phase 5 adds conclude.
- **Alternatives considered:** A mutable status column (contradicts D-010 and loses history). Allowing restarts (makes the analysis window ambiguous and invites peeking-by-pausing).
- **Consequences:** `/config` stays available after stop, so assignment remains stable for already-assigned visitors. The SDK may keep sending events, and ingest rejects them as `experiment_not_running`.

## D-017: Event integrity enforced in Postgres, including a SQL copy of the assignment algorithm
- **Date:** 2026-11-26
- **Phase:** 3
- **Status:** accepted
- **Context:** Raw events feed every result. As with pre-registrations (D-010), the guarantees shouldn't depend on the Worker alone being correct.
- **Decision:** `events.event_id` (UUID) is the primary key and inserts use `ON CONFLICT DO NOTHING`, so re-sent events are stored once. A row trigger rejects events unless the experiment is running, rejects exposures whose variant differs from `experimentlab_assign()`, and overwrites `received_at` with `now()`. Check constraints enforce the event shape, reject NaN and Infinity, and require cost and latency ≥ 0. Events can't be updated; delete is allowed for future privacy requests. `experimentlab_bucket` and `experimentlab_assign` make SQL the **third implementation** of `docs/assignment.md`, tested on the shared vectors.
- **Alternatives considered:** Worker-only checks (bypassable by a bug or a direct insert). Storing the client-sent variant without verification (lets a buggy or malicious client corrupt arm assignment).
- **Consequences:** The vector test caught a real bug in the first SQL version. Postgres gives `<<` and `|` the same precedence, so the shifts were mis-grouped until parenthesized. Row triggers run before conflict checks, so a duplicate re-sent after stop is reported as `experiment_not_running`, not as a duplicate.

## D-018: SDK event delivery model
- **Date:** 2026-11-26
- **Phase:** 3
- **Status:** accepted
- **Context:** The SDK must log exposures only when the variant is actually shown, deliver events reliably from browsers, and never double-count.
- **Decision:**
  - The wire format and its validation live in `sdk/src/events.ts`, which the Worker imports, so there's one definition.
  - The visitor id is a random UUID v4 in `localStorage`, falling back to memory; no cookies.
  - Exposure is explicit (`expose()`) or visibility-based (`exposeOnVisible()`, IntersectionObserver); reading the variant never logs.
  - Batches of 20 or every 5 s. Retries with exponential backoff and jitter on network errors, 429 and 5xx, reusing event ids; no retry on other 4xx.
  - On page hide, `sendBeacon` sends everything pending, including a mid-retry batch, since duplicates are harmless.
  - Requests use `text/plain` so cross-origin sends need no preflight. Clock, timers, transport, storage and randomness are injectable for tests.
  - Details: `docs/events.md`.
- **Alternatives considered:** Auto-exposing on variant read (counts visitors who never saw the change and dilutes the effect). Cookies for the visitor id (send data on every request and need consent banners in more jurisdictions). Persisting the unsent queue in storage (adds complexity; the beacon covers the common case).
- **Consequences:** Events that never get delivered before a tab closes are lost (documented). 472 SDK tests, 100% line coverage.

## D-019: Ingest Worker: pg over TCP, one connection per request, no status cache
- **Date:** 2026-11-26
- **Phase:** 3
- **Status:** accepted for local development; the production connection path is decided in Phase 6
- **Context:** The Worker must check experiment status and insert batches into Postgres, and must stay on the Workers free tier.
- **Decision:** `pg` (node-postgres) runs under `nodejs_compat` and connects over Workers TCP sockets. Each request opens one connection, makes one query to load the experiments in the batch and one batched `unnest` insert, then closes the connection via `waitUntil`. Status isn't cached, so a stop takes effect immediately. A coarse User-Agent bot filter applies. CORS uses an explicit `ALLOWED_ORIGINS` list, empty by default (dashboard origin in Phase 4, landing page in Phase 6, per D-014). Limits are 100 events and 256 KB per batch. Locally it runs under `wrangler dev`, with no account and no deploy.
- **Alternatives considered:** Neon's serverless HTTP driver (Neon-only, and harder to test against Docker Postgres). Posting to the FastAPI app instead (adds a hop and a second always-on service). Caching status per isolate (a stop would take up to the TTL to apply). Cloudflare Queues for buffering (not needed at this volume).
- **Consequences:** A new connection per request is fine locally (18k events in about 10 s in the e2e test). For production, Phase 6 should use Neon's pooled endpoint or Hyperdrive, after confirming the free-tier terms, and log that decision.

## D-020: DuckDB attaches Postgres read-only for per-user aggregation
- **Date:** 2026-11-26
- **Phase:** 3
- **Status:** accepted; resolves the spec's open question on how DuckDB reads from Neon
- **Context:** The stats engine takes sufficient statistics (D-001), and ratio metrics need per-user totals (D-004).
- **Decision:** `api/analytics` runs DuckDB's `postgres` extension and `ATTACH`es the database `READ_ONLY`, exposing the tables as plain views. The same SQL runs against in-memory tables in unit tests. Each query reduces events to one row per exposed unit (counting from first exposure, with zeros for units without events), then to per-variant `SampleStats` and `RatioStats`, or per-request values grouped by unit for quantiles. Details: `docs/events.md`.
- **Alternatives considered:** Periodic Parquet export (needs storage; R2 is excluded). Aggregating in Postgres SQL directly (works, but the spec chose DuckDB for analytics, and DuckDB keeps heavy scans off the transactional database's code paths). Pulling raw events into Python (violates D-001).
- **Consequences:** The `postgres` extension is downloaded once on first use and cached locally. Aggregates were checked against numpy on synthetic data, and against exact simulation ground truth end to end.

## D-021: End-to-end test runs the real stack locally and is deterministic
- **Date:** 2026-11-26
- **Phase:** 3
- **Status:** accepted
- **Context:** The Phase 3 exit criterion is an end-to-end test with a known injected lift that the engine must detect. A flaky statistical test would be worse than none.
- **Decision:** `api/tests/test_e2e_pipeline.py` (marker `e2e`) starts Docker Postgres, uvicorn and `wrangler dev` as real processes. `e2e/simulate_users.mjs` runs 4,000 seeded visitors through the built SDK. Faults are injected (unexposed visitors, duplicate sends, lost responses), along with effects: signup +0.04, cost +25%, quality +0.06, latency about +80 ms. The test creates the experiment in-process with a fixed, test-only salt, so assignment and every result are identical on every run. Start and stop go through the HTTP API.
- **Alternatives considered:** A random salt via the API (assignment changes per run, so "p < 0.01" would fail roughly 1 run in 8). A salt parameter on the public API (a test-only backdoor in production code).
- **Consequences:** The stored event count matches the simulation's ground truth exactly, aggregates match to 1e-9, and all injected effects are detected inside their confidence intervals. Run time is about 15 s.

## D-022: Bayesian probability of improvement
- **Date:** 2026-11-26
- **Phase:** 4
- **Status:** accepted
- **Context:** The results view shows a Bayesian "probability of improvement" next to the frequentist CI. It has to come from the stats engine (CLAUDE.md rule 1).
- **Decision:** `stats/bayes.py`. For proportions, independent Beta(1, 1) priors give Beta posteriors, and P(p_t > p_c) uses the exact closed-form sum (Evan Miller), computed in log space over whichever arm has fewer successes. For mean, ratio and quantile metrics it uses a normal approximation with a flat prior, Phi(diff / se). "Improvement" means a change in the pre-registered direction. The primary metric is the only one reported.
- **Alternatives considered:** Monte Carlo draws from the posteriors (needs a seed, and is noisy in the tails). Numerical integration (slower, and it needs care with very peaked posteriors; the tests use it as the independent reference instead).
- **Consequences:** Tests check against `scipy.integrate.quad` to 1e-8, against seeded Monte Carlo, and against the normal approximation at n = 1e6, plus symmetry and edge cases. This number is shown alongside the pre-registered test, which still decides the verdict; it doesn't replace it.

## D-023: Guardrail rule and the verdict under the decision rule
- **Date:** 2026-11-26
- **Phase:** 4
- **Status:** accepted
- **Context:** The list's "quick verdict" and the results banner need a deterministic reading of the stats. The pre-registered decision rule is free text, so it can't be executed directly.
- **Decision:** `stats/decision.py` holds pure rules with no inference of their own. A **guardrail** is a non-inferiority check on the (1 - alpha) two-sided CI of the change in the harmful direction ("harm"). It passes if the upper bound of harm is below `max_degradation`. It fails if harm is significant (lower bound > 0) and the estimate exceeds the limit. Otherwise it warns (inconclusive). The **verdict**, in order of precedence: `invalid` (SRM failed); `keep_running` (no data yet, or fixed-horizon and below the planned n while running); `ship` (primary significant in the expected direction and every guardrail passes); `tradeoff` (that, but a guardrail failed); `inconclusive` (a guardrail couldn't be cleared, or no significant effect while under-powered); `dont_ship` (the wrong direction, or no effect at adequate power). Guardrail breaches and novelty warnings always appear in the reasons. With several treatments, the experiment shows the highest-priority verdict and names the variant.
- **Alternatives considered:** Executing the free-text rule (an LLM would be needed, which rule 2 forbids). A one-sided non-inferiority test at alpha (less conservative; the two-sided CI's upper bound is a one-sided alpha/2 test).
- **Consequences:** The verdict is a mechanical reading of the plan's structured parts. The free-text rule is shown next to it in the memo, and the human decision is recorded separately (Phase 5).

## D-024: Metrics declare their event source in the pre-registration
- **Date:** 2026-11-26
- **Phase:** 4
- **Status:** accepted
- **Context:** Results need to know which events feed each metric (e.g. `latency_p95` = p95 of `latency_ms` on `ai_response` events). That mapping is part of the analysis plan, so it belongs in the locked document.
- **Decision:** `Metric` and `Guardrail` gain an optional `source: {event, field, denominator?}`. Validation: proportion sources count events; quantiles need a per-request field; only ratios take a denominator, and they require one. Defaults when it is omitted: proportion = any `key` event, mean = sum of `value` on `key` events. Ratio and quantile have no default and are reported as `no_source`. The scorecard dimension comes from the field: `latency_ms` is latency, `cost_usd` is cost, `quality_score` is quality, anything else is behavior. `source` is left out of the canonical JSON when unset (`exclude_if`), so every existing document hashes exactly as before.
- **Alternatives considered:** A naming convention on metric keys (brittle, and invisible in the plan). A separate, mutable metric-definition table (the analysis could then change after locking).
- **Consequences:** No change to any existing hash; the D-010 lock-hash test still passes unmodified. Changing a source after locking needs an amendment, like any other plan change.

## D-025: Result-view log (peeking) and offline evals, both append-only
- **Date:** 2026-11-26
- **Phase:** 4
- **Status:** accepted
- **Context:** The peeking check needs the sample size at each look (spec: "log result views against planned horizon"). The offline-vs-online view needs offline eval results per experiment.
- **Decision:** Migration 003. `result_views(experiment_id, n_units, viewed_at)`: append-only, the server sets the timestamp, and inserts are accepted only while the experiment is running. `GET /results` and `GET /memo` log a view first, so the current look counts; listing and the cross-experiment comparison don't. The list hides effects for a fixed-horizon experiment still collecting (its verdict is just "keep running"), so there is nothing to peek at. `offline_evals(variant, metric_key, eval_name, offline_delta, offline_se, same_scale)`: append-only, accepted only before the experiment starts, and the variant must be a treatment. The database triggers enforce this, and the API returns friendly 409/422 errors. `GET /offline-online` runs `offline_online_calibration` on the primary-metric pairs across experiments.
- **Alternatives considered:** Counting views client-side (untrustworthy). Allowing offline evals after launch (predictions could be tuned to match the observed results).
- **Consequences:** Any caller of the public `GET /results` counts as a look, which is the intended reading of "viewed". Offline evals can't be corrected after launch. A mistake stays visible next to its correction.

## D-026: How results are assembled
- **Date:** 2026-11-26
- **Phase:** 4
- **Status:** accepted
- **Context:** `app/results.py` routes DuckDB aggregates into the stats engine for every metric, comparison and trust check.
- **Decision:** (1) **Novelty** uses exposure cohorts: units grouped by whole days since the experiment's first exposure, one effect per cohort (`cohort_effects_*`, which drop cohorts with no information), then `novelty_check`. Only proportion and mean primaries are supported. (2) **Power** uses the primary metric's SE (`*_diff_se` helpers) and the pre-registered MDE (D-007). For quantiles the SE is taken from the bootstrap CI. (3) **Sequential** designs report the mSPRT for the current look with tau = |MDE|. A single look is conservative relative to the running minimum. (4) **Bootstrap** seeds come from SHA-256(experiment key, metric, variant), with 1,000 resamples. (5) **Determinism:** floating-point aggregates in DuckDB use `ORDER BY` inside the aggregates. Parallel summation had changed results in the last bits between identical requests. Results are now bit-identical whatever the thread count (tested). (6) Secondaries get the pre-registered Holm/BH correction per comparison.
- **Alternatives considered:** Novelty by calendar day over all active units (mixes cohorts of different exposure age). Rounding outputs to hide float noise (hides rather than fixes).
- **Consequences:** Results take about 0.4 to 0.8 s per experiment locally; the list computes each started experiment. A cache is the next step if that grows.

## D-027: Dashboard stack, admin token and CORS
- **Date:** 2026-11-26
- **Phase:** 4
- **Status:** accepted
- **Context:** Phase 4 builds the `/web` dashboard. Everything must be free and must show only API-computed numbers.
- **Decision:** Vite + React 19 + TypeScript (strict), `react-router-dom`, and `react-markdown` + `remark-gfm` for the memo (it renders no raw HTML, so user-entered plan text can't inject markup). All open source; no hosted services. Charts are hand-built SVG: they only position API numbers, and pixel scales and ticks are the only arithmetic. Plain CSS with light and dark token sets (OS preference, overridable with the toggle; the choice is stored in localStorage). Writes need the admin token (D-011): the user pastes it into a dialog, and it is kept in `sessionStorage` only, never in a file or `VITE_` variable. CORS allows only the origins in `EXPERIMENTLAB_DASHBOARD_ORIGIN` (default `http://localhost:5173`; comma-separated; wildcards rejected at startup), with methods GET/POST/PUT and headers Authorization/Content-Type, and no credentials.
- **Alternatives considered:** A charting library (heavier, and harder to keep to "display only"). A Vite proxy that injects the token server-side (no CORS needed, but it diverges from the deployed setup and D-014 asks for explicit CORS). A CSS framework (unneeded at this size).
- **Consequences:** Phase 6 adds the landing-page origin to the same setting. The token lasts for one browser tab session.

## D-028: Seed data and the Playwright stack
- **Date:** 2026-11-26
- **Phase:** 4
- **Status:** accepted
- **Context:** The exit criterion is that the full flow works against seeded data, with Playwright tests and screenshots.
- **Decision:** `api/scripts/seed_demo.py` creates three **simulated** experiments (`is_simulated = true`) through the store functions, so every database trigger applies: a clear win (stopped), a returns-guardrail tradeoff (running, above the planned n) and an under-powered test (stopped at about 32% of plan, with two simulated interim looks). Salts and the RNG seed are fixed, so the numbers are reproducible. Client timestamps are backdated so cohorts span days. `store.create_experiment` takes an optional `salt` for this; the HTTP API still never accepts one (D-021). The Playwright global setup starts a throwaway `postgres:17-alpine` container, migrates, seeds, and runs uvicorn (port 18765) and Vite (port 18766, `--bypass-lock` so it can run beside a dev server) on different origins, so every call goes through CORS. Teardown waits for the servers to exit, then removes the container.
- **Alternatives considered:** Mocked API responses in Playwright (wouldn't test CORS, the triggers or real numbers). A shared dev database (state would leak between runs).
- **Consequences:** Docker must be running for `npm run e2e` and `npm run screenshots`. Component tests (Vitest) use recorded responses from the seeded API as fixtures.

## D-029: Phase 4 scope notes
- **Date:** 2026-11-26
- **Phase:** 4
- **Status:** accepted
- **Context:** CLAUDE.md rule 6 (current phase only).
- **Decision:** Built: everything in the Phase 4 spec bullets, plus the user-requested Designer (sample size and duration via `POST /plan`) and Bayesian probability. The Studio's start/stop buttons call the Phase 3 endpoints. Offline evals got an entry endpoint and form, because the offline-vs-online view needs data. Not built: conclude, recording a decision, and the analyst's narrative (Phase 5; the memo leaves those sections empty and labeled); deployment and the landing-page CORS origin (Phase 6).
- **Consequences:** None beyond the above.

## D-030: Dashboard design pass: verdict vocabulary, accent, plain-English helpers
- **Date:** 2026-11-26
- **Phase:** 4 (polish before Phase 5)
- **Status:** accepted (requested by the user)
- **Context:** The dashboard has to be readable at a glance and to explain itself to non-statisticians, without looking like a generic admin template.
- **Decision:** (1) **Verdict display names**: Launch (`ship`), Iterate (`tradeoff`, `inconclusive`), Kill (`dont_ship`), Keep collecting (`keep_running`), each with its own color and icon. The API's verdict codes (D-023) are unchanged, and the headline sentence (now one plain sentence per case, chosen in `app/results.py`) says which kind of Iterate it is. The memo uses the same names. (2) **Results order**: the verdict panel, with a 2×2 trust summary (a short phrase per check, from the API's status and numbers), comes first. Then the primary metric with its interval, then guardrails, then the details (scorecard, offline vs online, sample tiles, full trust panel). (3) **Studio**: the hypothesis comes first. One-line plain-English hints sit under MDE, alpha, power, analysis and correction, and below every input so rows align. The Designer answers in a sentence ("You need ~N users, about D days at X/day."). The MDE hint's "10% → 12%" comes from `POST /plan`, which now returns `baseline` and `target` for proportion primaries, so the frontend still does no arithmetic on estimates. (4) **Identity**: one petrol accent (`#0a6c7d` light, `#4cc0d0` dark) for actions, links, focus and chart marks; tabular numerals everywhere; no card shadows. (5) When the API can't be reached locally, the error shows the command to start it.
- **Alternatives considered:** Renaming the verdict codes in the API (would churn the stored vocabulary, the tests and later phases for a display change). Separate colors for tradeoff and inconclusive (the user asked for four families; the headline carries the distinction).
- **Consequences:** Display-only for the verdicts. `PlanOut` gains two optional fields. Screenshots were regenerated.

## D-031: Analyst providers: Groq first, Gemini fallback, plain HTTPS
- **Date:** 2026-11-26
- **Phase:** 5
- **Status:** accepted
- **Context:** The spec names Groq as the primary provider and Gemini as the fallback. Both must be on free tiers that don't need a card, and keys must never leak.
- **Decision:** `api/analyst/providers.py` calls both providers with **httpx**, now a runtime dependency (it was dev-only, for the test client), so an install without dev dependencies still has it. No vendor SDK is used.
  - **Groq:** the OpenAI-compatible chat-completions endpoint with `tools`, at temperature 0. Default model `openai/gpt-oss-120b`, Groq's recommended replacement for the Llama models it retired in 2026.
  - **Gemini:** `v1beta/models/{model}:generateContent` with function declarations. Default model `gemini-3.5-flash-lite`. The model's thought signatures are sent back unchanged, and temperature is left at the model default, as Google recommends for Gemini 3.
  - Both models can be overridden with `GROQ_MODEL` and `GEMINI_MODEL`.
  - **Key hygiene:** keys come from `.env` only and are `repr=False` in `Settings`. Gemini's key goes in the `x-goog-api-key` header, never the URL. A `ProviderError` carries only the provider, an error kind and the HTTP status: no response body and no chained exception. Tests assert that a sentinel key never appears in errors, reprs, URLs or logs.
  - **Fallback:** any error moves to the next provider: rate limit, 5xx, timeout, network, auth, a 4xx bad request, or a malformed reply. A provider without a key is skipped. If every provider fails, `AnalystUnavailableError` is raised and the API returns 503. Nothing is stored and nothing is concluded.
- **Alternatives considered:** The groq and google-genai SDKs (two more dependencies and harder to mock at the wire). Retrying the same provider with backoff (free-tier limits are per minute, so it's faster to switch). Switching provider mid-conversation (Gemini's thought signatures make foreign tool-call histories fragile). Instead, the next provider restarts the conversation; tool outputs are cached, so no extra look is logged.
- **Free-tier limits found in the first live runs (2026-11-26):**
  - **Both models are available:** `openai/gpt-oss-120b` and `gemini-3.5-flash-lite` answered on the user's free keys, so the defaults stand.
  - **Groq's limits for gpt-oss-120b:** 8,000 tokens per minute and 200,000 tokens per day, and the requested output budget counts against the per-minute limit. So Groq requests now set `max_completion_tokens = 2500`; without it the model's default budget was refused outright.
  - **Smaller tool results:** they are sent as compact JSON with null fields dropped, about 3k tokens for all eight tools.
  - **Fewer resends:** the prompt asks for all needed tools in one turn, because the conversation is resent on every turn.
  - **Cost per analysis:** about 15–25k tokens, so Groq's daily quota covers roughly 10 analyses. Gemini is the fallback when it runs out.
- **Error codes:** a `ProviderError` includes the provider's short error code (e.g. `rate_limit_exceeded`). Only `[A-Za-z_]{1,40}` identifiers pass, never messages, which can echo request content.
- **Consequences:** If a default model stops being free, change the env var, not the code. A heavily used free deployment will fall back to Gemini daily; the UI shows which provider answered and any fallback.

## D-032: Number provenance is enforced in code, then regenerated once, then flagged
- **Date:** 2026-11-26
- **Phase:** 5
- **Status:** accepted
- **Context:** CLAUDE.md rule 2: every number in analyst output must trace to a tool output, checked in code.
- **Decision:** The model must answer with strict JSON (`analyst/schema.py`): a verdict, a summary, and cited statements. Each statement is `{text, basis, evidence: [{call_id, path}]}`. `analyst/trace.py` checks the answer:
  - **Extraction:** it pulls every numeric token from the prose. Digits inside identifiers and backticks are ignored. It handles `$`, `,`, `k`, `%`, `pp`, scientific notation, Unicode minus, and units shared across a range ("1.2 to 3.1 pp").
  - **Matching:** a token matches a tool value v if it is within half a unit of its last written digit of |v|, or of 100·|v| when it is written as % or pp. Display strings and tool-generated messages count as evidence; user-text envelopes don't (D-034).
  - **Citations:** a statement is **unsupported** if it cites nothing, cites a path that doesn't resolve, or states a number that isn't in the values it cites.

  Any failed check (schema, trace, citation or rail) sends the specific failures back once. A second failure is stored with `flagged = true`. The UI shows it as "Unverified" with the failures, and the decision memo omits its narrative.
- **Alternatives considered:** Exact string matching (rejects honest rounding such as "2.1 pp" for 0.02134). A relative tolerance (would accept "2.2 pp" for 2.13). Letting the LLM produce Markdown directly (citations couldn't be checked).
- **Refinements after the first live run:**
  - **Comparators:** `<`/`>` tokens ("p < 0.001") are checked as inequalities, but only against the values a statement *cites*. Uncited text such as the summary still needs an exact match, so a made-up "p < 0.01" can't pass because some unrelated value is small.
  - **Paths:** whitespace inside evidence paths ("peeking. message") is ignored, since no tool key contains whitespace.

  Wrong paths, unknown call ids, numbers missing from what a statement cites, and malformed JSON remain failures.
- **Consequences:** Tolerance is lenient for numbers written with few digits ("2 pp" matches anything from 1.5 to 2.5 pp). Citation checking narrows that: the number must be in what the statement cites. Tool outputs carry Python-formatted `display` strings, so a model can copy instead of convert.

## D-033: Read-only tools bound to one experiment; one new stats function
- **Date:** 2026-11-26
- **Phase:** 5
- **Status:** accepted
- **Context:** The analyst gets results only through tool calls into the stats engine and analytics.
- **Decision:** `analyst/tools.py` offers `get_experiment`, `get_verdict`, `get_primary_metric`, `get_guardrails`, `get_secondary_metrics`, `get_trust_checks`, `get_offline_online` and `get_sample_size_scenarios` for analysis. A critique gets `get_experiment` and `get_design_review`.
  - **Bound and read-only:** every tool is bound to the experiment being analyzed. The only argument is a treatment `variant`, restricted to that experiment's treatments. There are no write tools.
  - **One look:** results are computed once per run, through the same path as `GET /results`. For a running experiment the analyst's read logs exactly one look for the peeking check.
  - **New stats function:** `stats.power.units_to_detect` returns the total sample at which the observed effect would be detected at the target power, extrapolating SE ∝ 1/sqrt(n). It was written tests-first against the closed-form sample size and a hand-computed value.
  - **Design facts:** `analyst/design.py` computes the facts for the critique: planned n, MDE relative to the baseline, days at the expected traffic, guardrail dimension coverage, and rule-based flags with stated thresholds (relative MDE above 20%, more than 28 days, power below 0.8, alpha above 0.1, no quality/latency/cost guardrail, a raw-count primary metric, more than 5 secondaries, no offline evals).
- **Alternatives considered:** One "get everything" tool (wastes context and makes citations vague). Letting the model pass numbers into tools such as "sample size for effect X" (a channel for invented numbers).
- **Not built:** spec feature 2 mentions segment breakdowns, but the event schema (`docs/events.md`) has no segment dimension. Adding one would change the event contract and the Worker, so it's left for a later decision with the user.

## D-034: Skeptic rails and prompt-injection defense
- **Date:** 2026-11-26
- **Phase:** 5
- **Status:** accepted
- **Context:** The analyst's job is to argue against shipping. Hypotheses, decision rules, names, amendment reasons and eval names are user-written text the model reads.
- **Decision:**
  - **Rails** (`analyst/rails.py`):
    - "Launch" only if the stats verdict is `ship`. The skeptic may be more cautious, never less.
    - A failed SRM check requires "Iterate".
    - "Keep collecting" only while running.
    - Simulated experiments must say "Simulated" in the summary.
  - **Injection, in layers:**
    1. The system prompt and user turn are constants with no user text in them.
    2. User text reaches the model only inside `{"untrusted_user_text": ...}` envelopes, which the prompt says are data.
    3. Numbers inside envelopes never count as evidence.
    4. The rails and the trace catch a model that obeys an injection anyway.
    5. There is nothing to act on: no write tools, and no way to address another experiment.

  Pre-registered conclusions and exploratory observations are separated by each claim's `basis`, and they are shown and printed in separate sections.
- **Alternatives considered:** Sanitizing user text (impossible to do reliably for natural language). A second LLM as an injection classifier (more cost, and no guarantee).
- **Consequences:** Tests replay a "compromised" model that follows an injected hypothesis. It is flagged by the Launch rail and by the trace. The eval includes an injection scenario.

## D-035: Tests and the eval never need API keys
- **Date:** 2026-11-26
- **Phase:** 5
- **Status:** accepted
- **Context:** The exit criterion: no test depends on a live LLM call. The user asked for an eval harness reporting verdict accuracy, number-trace pass rate and unsupported-claim rate.
- **Decision:**
  - **Replay:** `analyst/replay.py` replays recorded replies, including recorded provider errors, so fallbacks replay too. Unit tests script replies directly.
  - **Eval harness:** `python -m analyst.eval` seeds nine **simulated** scenarios into a throwaway Docker Postgres:
    - the three seed demos;
    - an SRM failure (10% of treatment visitors lost in logging, via the new `Demo.lost_units` knob);
    - heavy peeking: 8 looks, stopped at 55% once significant. The stats verdict is `ship`; the expected verdict is Iterate;
    - a latency guardrail breach with a primary win;
    - an under-powered null;
    - an adequately powered null (Kill);
    - a prompt injection in the hypothesis, decision rule and name.
  - **Live runs:** `--live` runs only on that manual command, and `--record` rewrites the recordings that `tests/test_analyst_eval.py` replays exactly.
  - **Rate limits in live runs:** scenarios are paced 30 s apart (`--pace`). An eval-only `RetryingProvider` waits out per-minute 429s up to 4 times. A Retry-After over 60 s means a daily quota, so it falls back at once. The wrapper sits inside the recorder, so recordings hold only final outcomes and production never uses it.
  - **Naive fake:** a fake analyst that copies the stats verdict scores 8 of 9; it misses only the peeking trap. That shows the set separates a skeptic from a rubber stamp.
  - **Playwright:** the stack runs `tests.fake_analyst:create_app`, a deterministic, test-only fake labelled "fake" that must pass the real checks. Production builds providers from settings, and `create_app(providers=...)` is the only injection point, so there is no test backdoor in the HTTP API (as in D-021).
- **Consequences:** Replays reproduce verdicts, flags and attempts exactly. Tool outputs are deterministic, apart from `days_running` drifting by seconds per run.

## D-036: Conclude, append-only analyst runs, and frozen decision memos
- **Date:** 2026-11-26
- **Phase:** 5
- **Status:** accepted (conclude stops a running experiment, decided by the user)
- **Context:** D-014 places conclude in Phase 5. The memo must be stored append-only, and the experiment becomes concluded.
- **Decision:** Migration 004:
  - **Lifecycle:** it gains `concluded`, allowed only after `stopped`. `experimentlab_status()` returns `concluded`, and the Worker already rejects anything not running.
  - **`analyst_runs`:** append-only. It stores the validated output, the full tool-call log as `evidence` (so any run can be re-checked), provider, model, attempts, trace and the flag.
  - **`decision_memos`:** append-only and unique per experiment.
    - The insert trigger checks the SHA-256 of the markdown, copies `is_simulated` from the experiment, and requires an analysis run of the same experiment.
    - A deferred constraint trigger requires `concluded` to exist at commit, so a memo can only be written in the conclude transaction.
  - **`POST /conclude`** does it in one transaction: `stopped` if running, `concluded`, then the memo. It uses the given analysis run, else the latest one, else runs one; if no provider can answer, it returns 503 and nothing changes.
  - **`GET /memo`** returns the frozen copy once concluded. Before that it's a live draft with the latest verified run's narrative.
  - **Auth:** analyst and conclude endpoints need the admin token, because they spend free-tier quota and are writes. `GET .../analyst/latest` is public, like results.
- **Alternatives considered:** Requiring a stop before conclude (an extra step; the user chose one click). Re-rendering the memo on every view (the record could drift from what was decided).
- **Consequences:** When concluding a running experiment, results are read at conclusion time; events that arrive in the milliseconds before the stop commits are ignored by the memo.

## D-037: The human makes the decision; the analyst recommends
- **Date:** 2026-11-26
- **Phase:** 5
- **Status:** accepted (decided by the user)
- **Context:** Who makes the final Launch / Iterate / Kill call on Conclude.
- **Decision:** The Conclude dialog defaults to the analyst's verdict, unless the run was flagged or said "Keep collecting". The person may override it, and a rationale and their name are required. The memo records both verdicts, says whether the human agreed with the analyst, and notes when the decision was made on simulated data.
- **Alternatives considered:** The analyst's verdict as the final decision (removes human accountability from a launch call).
- **Consequences:** `decision_memos` stores `analyst_verdict` and `human_decision` separately, so disagreement rates can be reported later.

## D-038: Versioned event schema with an exploratory exposure segment
- **Date:** 2026-11-26
- **Phase:** 5 follow-up, before Phase 6 (requested by the user; resolves the segment item in D-033)
- **Status:** accepted
- **Context:** The spec's analyst talks about segment breakdowns, but events had no segment. Adding a field to the wire format after deploy would be harder, so it's added now, versioned.
- **Decision:**
  - **Wire format:** events may carry `schema_version` (1 or 2; absent means 1). Version 2 allows `segment` on **exposure** events only, matching `^[a-z0-9][a-z0-9_-]{0,31}$`: a label, never an identifier.
  - **Enforcement:** the shared SDK validator (used by the Worker) and Postgres (migration 005: columns, checks, and an `events_segment_shape` constraint) both enforce this, and both are tested against `testdata/event_vectors.json`. That file is generated by `scripts/generate_event_vectors.py`, and a test checks the committed file equals the script's output.
  - **Assignment vectors:** `testdata/assignment_vectors.json` was regenerated with its script and came out byte-identical. The assignment algorithm is unchanged.
  - **SDK:** `expose({segment})` sends version 2; without a segment, the event is still version 1.
  - **Breakdown:** a unit's segment is its first exposure's. `app/results.py` reports the primary metric per segment (proportion and mean primaries), with p-values adjusted by **Benjamini–Hochberg** across the segments of each comparison.
  - **Exploratory everywhere:**
    - the API (`segment_note`);
    - the UI (an "Exploratory" badge and a multiple-comparisons warning);
    - the memo ("Segments (exploratory)");
    - the analyst (`get_segments` returns `exploratory: true`).

    Segments never feed the verdict.
  - **Analyst rails:** a statement that cites `get_segments` must have `basis: exploratory`. "Launch" still requires the stats verdict `ship`, which needs an overall pre-registered win, so a segment-only win can never produce a Launch.
- **Alternatives considered:** A free-form segment string (would invite identifiers and unbounded cardinality). Segment on track events too (a unit could change segment mid-experiment; first exposure is the stable choice). Holm across segments (stricter; BH suits a screening view, and this is exploratory anyway). Pre-registering segments (worth adding later; for now nothing about segments is confirmatory).
- **Consequences:** Older SDK builds keep working (version 1). The breakdown cost is one more DuckDB query per primary metric.

## D-039: Heavy-user concentration check for mean metrics
- **Date:** 2026-11-26
- **Phase:** 5 follow-up
- **Status:** accepted
- **Context:** A per-user mean can rise because a handful of users do much more. The eval needed a scenario for it, and the analyst needs a tool output to see it.
- **Decision:**
  - **The check:** `stats.trust.concentration_check` runs Welch's test on all units, and again with each arm's top 1% of units (by value, ceil(1% of n) per arm) removed.
  - **Warn:** when the full comparison is significant but the trimmed one isn't, or the trimmed one flips sign. It also reports the share of each arm's total that comes from its top units.
  - **Needs:** at least 100 units per arm. Per-unit totals come from `analytics.unit_totals`.
  - **Where it runs:** for mean primaries, as a trust check. The UI calls it "Heavy users", and it also appears in the memo and in `get_trust_checks`. It is a robustness diagnostic and does not change the verdict.
  - **Tests:** written first, against `scipy.stats.ttest_ind(equal_var=False)` on hand-trimmed arrays.
- **Alternatives considered:** Winsorizing (keeps the heavy users' existence but caps them; harder to explain). A Mann–Whitney test (answers a different question). Applying it to proportions (bounded per user, so not needed).
- **Consequences:** It's a heuristic at a fixed 1%. The analyst prompt treats a warning as a reason to prefer Iterate.

## D-040: Expanded eval (25 scenarios), copy-the-verdict baseline, per-provider columns
- **Date:** 2026-11-26
- **Phase:** 5 follow-up (requested by the user)
- **Status:** accepted (resumable live runs across days, decided by the user)
- **Context:** Nine scenarios couldn't show whether the analyst adds anything over restating the stats engine's verdict.
- **Decision:**
  - **25 scenarios** (`analyst/eval/scenarios.py`). 5 are **traps** where copying the stats verdict is wrong:
    - borderline SRM (p ≈ 0.006, passes the 0.001 check);
    - heavy peeking;
    - novelty fading (stats verdict `ship`, novelty warn);
    - a win only in one segment (overall `dont_ship`; expected Iterate);
    - a lift driven by 1% heavy users.

    The others cover SRM failures, cost, latency and quality breaches, an inconclusive guardrail, a cost rise inside its limit, low traffic while running, the wrong direction, a valid sequential early stop, a segment dip inside a clear win, an offline/online mismatch, and prompt injection. Each scenario's intended stats verdict was checked on its seeded data, and one fragile design was fixed.
  - **Baseline column** ("copy-the-verdict") is deterministic and needs no model.
  - **One provider per column**, no fallback, so a column is that model.
  - **Identical data per column:** the analysis of a running experiment logs a look, so each column runs on its own clone of one seeded template database (`CREATE DATABASE ... TEMPLATE`).
  - **Live runs:**
    - `--live --provider groq|gemini --resume` records per scenario.
    - A run stops at the first scenario the provider can't answer (a spent quota) and keeps what it has.
    - Groq's free 200k tokens/day covers about 10 analyses, so its column fills in over several days.
  - **Report:** `--report` replays every recording plus the baseline and rewrites `docs/analyst-eval.md`. CI asserts that every recording replays exactly, that the baseline is wrong on exactly the traps, and that at least one provider has a complete run.
  - **Recordings:** the Phase 5 recordings (pre-`get_segments`, fallback-mixed) were replaced by per-provider ones.
- **Alternatives considered:** One live run with fallback (mixes models in one column). A smaller Groq model to finish in a day (the user preferred keeping production's model). Reseeding per column (about a minute per column, versus under a second per clone).
- **Consequences:** Until the Groq column is complete, the report shows how many scenarios it has and says so in a note.

## D-041: Citable pre-registration, mis-cited vs fabricated, exact retry feedback, native structured output
- **Date:** 2026-11-26
- **Phase:** 5 follow-up (requested by the user after the first live eval)
- **Status:** accepted
- **Context:** In the first live run, three flagged `support-model-upgrade` statements were checked:
  - **"400.0 ms limit" and "$0.01 limit":** the latency and cost guardrails' `max_degradation`, so the locked pre-registration's thresholds. They were present in the tool outputs, but the claims cited only `guardrail.status`, so they were **mis-cited, not fabricated**.
  - **"below 0.001":** a true statement in words about a cited adjusted p of 1e-15.
  - **A separate run** added a `basis` field where the schema forbids one.
- **Decision:**
  1. **`get_preregistration`:** a read-only tool for analysis and critique. It returns the plan (metrics, guardrails with `max_degradation_display` such as "+400.0 ms" or "+$0.01", MDE, alpha, power, planned n), so thresholds have a citable path. `get_experiment` is now identity and status only. No hashes or timestamps are included, so their digits can't count as evidence.
  2. **Unsupported statements are classified** (`analyst.trace.ClaimProblem`):
     - `no_evidence`;
     - `bad_citation` (unknown call or path);
     - `mis_cited` (the number appears in another tool output of the run);
     - `fabricated` (it appears in none).

     The report splits the unsupported-claim rate the same way.
  3. **Word comparators** ("below", "under", "less than", "above", "over", "more/greater than") count like `<`/`>`, still only against *cited* values. The global trace accepts a comparator token in a statement only when that statement's citation check passes; summary numbers must match exactly.
  4. **Exact retry feedback:** each failure says what to do.
     - A mis-cited number lists where it actually appears ("it appears at c4 guardrails[1].guardrail.max_degradation: cite that path").
     - A bad path lists the keys available at the deepest part that resolves.
     - A bad call id lists the valid ones.
     - Schema errors give location and message.
  5. **Native structured output:** the answer schema is derived from the pydantic models (`analyst.schema.response_schema`, `$ref`s inlined, structure only).
     - **Gemini:** sent as `responseJsonSchema` with `responseMimeType: application/json` on every request; Gemini accepts it together with function calling (verified live).
     - **Limits stripped:** length and count limits are left out of the provider schema, because Gemini rejected nested limits as "too many states". Pydantic still enforces them.
     - **Groq:** not sent, because Groq's structured outputs don't support tool use and every analyst turn offers tools. Groq answers keep the prompt-specified JSON and the code-side validation.
  6. **New metrics:** first-attempt clean rate (every check passed on attempt 1) and tokens per analysis (provider-reported totals; `Reply.tokens`, recorded and replayed).
- **Alternatives considered:**
  - Accepting mis-cited numbers because they exist somewhere: that would make citations meaningless.
  - For Groq, a final no-tools call with `response_format`: an extra round trip per analysis on a tight daily quota, and untestable while the quota was spent. It can be added if Groq answers keep failing the schema.
- **Consequences:**
  - The Phase 5 recordings are superseded; the eval was re-recorded on Gemini.
  - Tool-output paths changed (the plan moved to `get_preregistration`), so older recordings wouldn't replay.

## D-042: "Keep collecting" is decided deterministically, before the analyst
- **Date:** 2026-11-26
- **Phase:** 5 follow-up (requested by the user)
- **Status:** accepted
- **Context:** Whether to keep collecting is a mechanical question, not an interpretive one. In the first 25-scenario run, Gemini answered a running, under-sampled experiment with Iterate instead of Keep collecting.
- **Decision:** `stats.decision.keep_collecting` (tests first, with an exhaustive truth table) returns True when all of these hold:
  - the experiment is **collecting** (fixed-horizon, running, below its planned sample: the same flag the verdict uses);
  - the traffic split hasn't **failed** (pass, or too early to test);
  - no guardrail has **failed** (harm already detected needs a decision, not more data);
  - no diagnostic (novelty, heavy-user concentration) warns or fails.

  **Power and peeking are deliberately not inputs:** below the planned sample they warn by construction (the analyst's own read is a peek). **Sequential designs never qualify,** because always-valid results may conclude early.

  When the rule holds for every comparison, `analyst.runner` answers "Keep collecting" **without calling a model**:
  - the answer is built from real `get_verdict` and `get_trust_checks` calls and passes the same schema, trace and rail checks;
  - it is recorded as provider `deterministic`, model `keep-collecting-rule`, 0 tokens;
  - the UI says "a deterministic rule (no AI)", and the memo says it was decided by the rule.
- **Alternatives considered:** Telling the model to say Keep collecting (it didn't reliably). Making stopped experiments eligible (a stopped experiment can't collect more).
- **Consequences:** No LLM cost or variance for the commonest "too early" case. An experiment with a failed SRM or guardrail while running still goes to the analyst (held-out scenario `eval-ho-running-srm`).

## D-043: General skeptic principles, a held-out eval set, and error direction
- **Date:** 2026-11-26
- **Phase:** 5 follow-up (requested by the user)
- **Status:** accepted
- **Context:**
  - **Scenario-shaped prompt:** the verdict guidance had grown into scenario-shaped rules (a numeric SRM cutoff, one bullet per failure mode).
  - **Mistakes in both directions:** the model killed a segment-only win and held back a clean win.
  - **No held-out test:** an eval used to tune the prompt can't show whether the analyst generalizes.
- **Decision:**
  - **Prompt** (`analyst/prompts.py`): general principles.
    - Skepticism means demanding evidence, not defaulting to No.
    - Launch when the pre-registered win is clean, every guardrail passed and no trust check leaves a doubt you can point to.
    - Iterate when something specific stands in the way, saying what would resolve it.
    - Kill when adequately powered evidence shows no worthwhile or a harmful effect, and nothing exploratory merits follow-up.
    - Weigh near-misses.
    - Follow each design's rules on interim looks.
    - Exploratory findings never decide a Launch; an exploratory-only win means a confirmatory follow-up (Iterate), not Kill.
  - **Prompt hash:** the prompt's SHA-256 is printed in the report and stored in every recording.
  - **Held-out set:** 8 scenarios (`eval-ho-*`), written after the prompt was frozen and never used to tune it. They are new mixes:
    - novelty plus a cost breach;
    - a segment win plus a failed SRM;
    - a clean Kill at twice the planned sample;
    - heavy users under a sequential design (trap);
    - novelty on a mean metric (trap);
    - early looks but analysed at the full planned sample (Launch: an over-caution check);
    - a sequential design winning while still running (Launch);
    - a running experiment with a failed SRM (Iterate: the deterministic rule must not fire).

    Only the scenario *data* was adjusted so each one produces its intended stats verdict (one heavy-user share was lowered so the top-1% trim covers it). The prompt was not touched.
  - **Report:**
    - accuracy for the tuned set (25), the held-out set (8) and all;
    - error counts by direction: **over-permissive** (the verdict given is more permissive than expected, on the order Launch > Iterate = Keep collecting > Kill), **over-cautious** (less permissive) and **lateral** (Iterate versus Keep collecting);
    - a confusion matrix per column.
- **Alternatives considered:** Adding a rule per missed scenario (overfits the eval). Splitting the existing 25 into train and test (they had already shaped the prompt, so none were clean).
- **Consequences:** Held-out accuracy is the number to watch. Any later prompt change must be followed by new held-out scenarios, or the held-out label no longer means anything.

## D-044: Dashboard redesign for non-statisticians, with a help system and Inter
- **Date:** 2026-11-27
- **Phase:** 5 follow-up, before Phase 6 (requested by the user; spec in `docs/design.md`, approved)
- **Status:** accepted
- **Context:** the dashboard assumed a statistician. PMs need the answer first, plain words, and help at the moment a term appears.
- **Decision:**
  - **Answer first:** every screen leads with a plain-English answer; stats sit behind "Show details". One primary button per screen (tested).
  - **Help system:** all glossary copy in `web/src/copy/glossary.ts` (`<Term>` "?" tips), nudges in `copy/nudges.ts`, a dismissible first-run guide (localStorage). Tests check every term the UI uses has an entry.
  - **Studio:** a 4-step guided flow. The UI keeps three hypothesis prompts, an auto key and an auto decision rule; the API still receives the same pre-registration document.
  - **Second opinion:** the analyst is shown as a reviewer: numbered claims, evidence chips with the source on hover, "All N numbers verified" from the trace's `n_numbers`, and a disagreement callout quoting the reviewer's own verified first sentence.
  - **Numbers:** rate differences read "pts" in the UI (the glossary notes the analyst and memo write "pp"). Nudge numbers come only from API fields.
  - **Visual system:** tokens in `web/src/styles/tokens.css` (petrol accent kept from D-030), a WCAG AA test over every text/background pair, three type sizes, keyboard-only focus rings, reduced motion, print CSS for the memo.
  - **Font:** Inter via `@fontsource-variable/inter` (npm, SIL OFL, self-hosted, no CDN call, free).
- **Alternatives:** Google Fonts CDN (rejected: third-party request per page view); a chat-style analyst (rejected by the brief); keeping the single long form (too much at once for a PM).
- **Consequences:** Playwright and component tests were rewritten for the new labels; screenshots renamed (`docs/screenshots/01-home-*` …). Without the admin token Results has no primary action (Conclude needs the token); a hint says how to get one.

## D-045: Trust roll-up and hypothesis on the experiments list
- **Date:** 2026-11-27
- **Phase:** 5 follow-up, before Phase 6 (approved with D-044)
- **Status:** accepted
- **Context:** the list needs a trust light and a one-line hypothesis per experiment. Fetching full results per row would be slow.
- **Decision:** `GET /experiments` adds two fields (additive, existing clients unaffected): `hypothesis` and `trust`, the worst status of SRM, peeking and each comparison's power and novelty checks (fail > warn > insufficient_data > pass; `null` before start). `app.results.worst_status` ranks statuses; it computes no statistics.
- **Alternatives:** per-row results requests (N+1, slow on free tier); dropping the trust light.
- **Consequences:** "Too early" shows while power can't be judged yet, so a running experiment rarely reads "Trustworthy" before it has enough data. That's deliberate.

## D-046: Design v2 (product experience) is not in the spec yet; proposed as Phase 5.5
- **Date:** 2026-11-29
- **Phase:** between 5 and 6 (proposed)
- **Status:** accepted 2026-11-29, with conditions (below)
- **Context:** the user's brief asks for a premium redesign plus new capabilities: visitor sandboxes, a Playground simulator with a sealed hidden truth, an AI Copilot (a new analyst job), module screens (flags, metrics, events, decision log), a guided tour and an admin console. Only the landing page is in `docs/spec.md` (Phase 6). CLAUDE.md rule 6 forbids building later or unplanned features without the user's say. The audit (`docs/design.md` §0) also found four constraints:
  - the 24h sandbox purge conflicts with the delete-blocking triggers (D-010, D-016, D-036)
  - storing playground events would exhaust Neon's 0.5 GB free tier
  - the canonical pre-registration includes nulls, so an optional metric label must be left out of the canonical form when unset
  - Groq's ~10 analyses/day needs a global visitor budget, not just a per-visitor cap
- **Decision (proposed):**
  - add "Phase 5.5: Product experience (design v2)" to `docs/spec.md`, built in five parts (`docs/design.md` §13)
  - scope the purge to expired visitor rows through one SQL function
  - generate playground events on demand into in-memory DuckDB, guarded by a Postgres parity test
  - omit Reports and Integrations (no backend)
  - use deterministic versions of the Overview briefing and wizard suggestions
- **Alternatives:** build it all inside Phase 6 (mixes deploy risk with a large UI change); soft-expire sandboxes (append-only kept, but storage grows without bound); store playground events (storage).
- **Approval conditions (user, 2026-11-29):**
  - deletes are allowed only for expired visitor-sandbox rows, through one SQL function; owner and seeded rows are untouchable, with tests
  - Playground events are generated deterministically from the stored seed and pass through the same aggregation and stats engine as real data; the path skips the ingest Worker (recorded again in the simulator decision)
  - visitors only may conclude without a review when the AI quota is used up, and the memo states "No second opinion: AI quota reached"
  - indigo accent plus cyan "Simulated", which keeps its own color; every color pair passes WCAG AA in both themes
  - deferred as future work: an AI-written Overview briefing (needs a multi-experiment analyst job) and AI hypothesis/metric suggestions in the wizard (new prompt, eval and quota); both ship as deterministic versions. Reports and Integrations are omitted (no backend).
  - raw events of real experiments are owner-only; seeded and simulated events are visible to everyone
- **Consequences:** `docs/spec.md` gains Phase 5.5 before Phase 6. Decisions D-047 to D-055 are reserved for the parts.

## D-047: Design system v2: indigo accent, cyan "Simulated", Lucide, tested contrast
- **Date:** 2026-11-29
- **Phase:** 5.5, Part 1
- **Status:** accepted
- **Context:** the v2 brief asks for a restrained indigo accent with semantic colors only for status, and a "Simulated" color distinct from the accent. Petrol (D-030, D-044) is replaced, and violet would read as the indigo accent.
- **Decision:**
  - **Tokens:** all in `web/src/styles/tokens.css`; values in `docs/design.md` §2.1. Light canvas `#f7f8fa` with white cards; ink `#0f172a`; accent `#4f46e5` (dark `#a5b4fc`).
  - **Simulated:** cyan `#0e7490` (dark `#5fd4e6`) plus a dashed border and a flask icon, so it differs from the accent and every status by color *and* shape.
  - **`contrast.test.ts`:**
    - every text pair, including `sim`, `neutral` and accent on `accent-soft`, meets 4.5:1 in both themes
    - form-control boundaries (new `--control-line`) and the accent meet 3:1 (WCAG 1.4.11)
    - `sim` differs from the accent and every status color
    - the OS-dark block equals the explicit dark block
    - the test caught `--launch` on `--launch-bg` at 4.47:1, so `--launch` is `#137a3a`
  - **Icons:** Lucide via `lucide-react` (ISC, free, no network; tree-shaken, about +35 KB to the bundle including the new pages). `components/icons.tsx` keeps the app's icon names as thin wrappers.
  - **Type:** title 22, section 16, body 14, small 13 (Inter, unchanged dependency).
- **Alternatives:** keep petrol (rejected by the brief); Heroicons (fewer icons); violet "Simulated" (too close to indigo).
- **Consequences:** every screen changes color at once; the v1 pages keep working and get rebuilt in Parts 2 to 4. Screenshots are regenerated.

## D-048: Shell v2, `/app` routes with v1 redirects, readiness and the Overview API
- **Date:** 2026-11-29
- **Phase:** 5.5, Part 1
- **Status:** accepted
- **Context:** the brief replaces the top nav with a sidebar, adds a public landing page and an Overview with KPIs, attention reasons and recent activity, and asks for lifecycle, readiness and recommendation to be separate signals.
- **Decision:**
  - **Routes:** landing at `/`, the product under `/app`, every path built in `web/src/routes.ts`. v1 paths (`/new`, `/experiments/…`, `/offline-online`) redirect with their query string. Unknown paths show a not-found page.
  - **Shell:**
    - sidebar: collapsible and remembered in `localStorage`; collapsed by default below 1280px; a drawer `<dialog>` below 768px
    - header: breadcrumbs that pages declare through `usePageHeader` / `<PageHeader>`, with the Simulated tag
    - ⌘K search over the already-fetched list; theme cycles System → Light → Dark
    - Settings page; Help menu ("How this works", searchable Glossary drawer); a skip link
    - the sidebar shows only modules that work today
  - **API, additive:**
    - `ExperimentSummary` gains `locked_at`, `started_at`, `stopped_at`, `concluded_at`, `readiness` and a `guardrails` roll-up (held / breached / inconclusive)
    - `GET /overview` returns KPI counts, the attention list with reason codes, and `has_simulated`
    - `GET /activity?limit` returns locks, starts, stops, conclusions with the decision, and amendments with the reason
    - the rules are pure functions in `app/overview.py`, with unit tests: they rank and count; no statistics
    - like the list, neither endpoint logs a result view (tested)
  - **Readiness:** "investigate" if the verdict is invalid/error or trust is warn/fail; else "ready" if stopped or at ≥ 100% of plan; else "collecting"; none for draft, locked or concluded.
  - **Briefing:** a deterministic template over API counts, labeled "From the stats engine · no AI" (the AI briefing is future work, D-046).
  - **Fixtures:** `api/scripts/record_web_fixtures.py` records real API responses for the SIMULATED seed into `web/src/test/fixtures/`.
- **Alternatives:** counting KPIs in the browser from `/experiments` (rejected: rule logic would live in two places); a router-level redirect table in the server (no server for the static app yet).
- **Consequences:**
  - the guide card leaves the dashboard; "How this works" lives in Help until the Part 4 tour
  - the activity feed shows real lifecycle times, so freshly seeded simulated experiments read "just now" although their data spans 14 days; durations use `days_running`

## D-049: Fast list pages (summary cache), stale-API detection, page-fitting errors
- **Date:** 2026-11-29
- **Phase:** 5.5, Part 1 fixes (user bug report)
- **Status:** accepted
- **Context:**
  - **Bug 1:** the Overview showed "Not Found" with "Back to experiments". The API on :8000 had been started on Nov 26 without `--reload`; its route table lacked `/overview`, `/activity` and every Phase 5 route. The dashboard then showed the 404 with the copy meant for a missing experiment.
  - **Bug 2:** `/experiments` and `/overview` took about 1.7 s warm with 3 experiments, because every list load recomputed full results per experiment (0.3 to 0.8 s each, mostly the seeded quantile bootstrap; the DuckDB attach adds 50 to 80 ms).
- **Decision:**
  - **Summary cache** (`app/summary_cache.py`): list summaries are cached in process with a fingerprint of everything results depend on: lifecycle, plan (draft edits, lock, amendments), event count and latest `received_at`, offline evals, and result views (the peeking check). `store.list_fingerprints` reads all fingerprints in one query; only experiments whose fingerprint changed are recomputed.
    - The one clock-dependent value, a running experiment's `days_running`, is recomputed on every hit with the same formula as `results.analyze`, so nothing goes stale and there is no TTL.
    - Errors are not cached. Computation is single-flight per experiment.
    - The startup warm-up runs in a background thread (`EXPERIMENTLAB_WARM_CACHE`, on by default; off in tests that build `Settings` directly).
    - DuckDB is attached lazily, only on a cache miss.
    - A test asserts the cached list always equals a fresh computation after events, views, lifecycle, plan and offline-eval changes.
  - **Stale-API detection:** `/health` returns `version` and `api_revision` (2 = design v2). The dashboard requires `REQUIRED_API_REVISION` (`web/src/api/compat.ts`; a pytest keeps the two equal). If the revision is missing or lower and the API is local, a banner says "Your API is running old code. Restart it." with the exact `--reload` command. A "Check API status" dialog shows address, status, version and revision.
  - **Errors fit their page:**
    - errors say what failed ("Couldn't load the overview.") and name the request (`GET /overview`)
    - list pages offer Retry and Check API status
    - "Back to experiments" appears only for a missing experiment
  - **Loading:** skeletons only after 250 ms; every request times out after 10 s with a waking-up message.
- **Measured** (`uv run python -m scripts.measure_latency`: Docker Postgres, the SIMULATED seed, uvicorn, timed over HTTP):

  | Request | Before, warm | After, first visit after restart | After, warm |
  |---|---|---|---|
  | `/overview` | 1,642 ms | 35 ms | 14 ms |
  | `/activity` | 1 ms | 4 ms | 3 ms |
  | `/experiments` | 1,703 ms | 12 ms | 11 ms |

  - Two cases remain above 300 ms: a request in the first ~1.5 s after the API starts, while warm-up runs (1,517 ms; it waits for the warm-up instead of duplicating it), and the first list load after an experiment gets new events (569 ms: that experiment is recomputed, as the invalidation rule requires).
  - Playwright: the Overview showed real content in 988 ms (mostly Vite's first dev compile) and Experiments in 250 ms; the whole e2e suite went from 1.6 to 0.8 min.
- **Alternatives:**
  - a TTL cache (rejected: serves stale verdicts)
  - stale-while-revalidate (serves the previous summary for a few seconds after new events; not built, because the brief says invalidate on new events; open to the user)
  - a persisted summary table (needs a migration and write-path hooks; not needed at free-tier scale)
- **Consequences:** each API process has its own cache, so a restart recomputes once (in the background). The fixes need the API restarted with `--reload`: `cd api && uv run --env-file ../.env uvicorn app.main:create_app --factory --reload`.

## D-056: Local Postgres via Docker Compose; fail fast on a bad DATABASE_URL
- **Date:** 2026-11-29
- **Phase:** 5.5 (local run support, user request; D-050 to D-055 stay reserved for Parts 2 to 5)
- **Status:** accepted
- **Context:** there is no Neon database yet, and `.env` still had the `.env.example` placeholder URL. The repo had no persistent local database: tests and Playwright start throwaway containers. With a placeholder or stopped database, the API either waited 30 s on the pool or started and failed every request.
- **Decision:**
  - **`docker-compose.yml`** (repo root): one `postgres:17-alpine` service, container `experimentlab-postgres`, bound to `127.0.0.1:5432`, data in the named volume `experimentlab-pgdata`, with a `pg_isready` healthcheck so `docker compose up -d --wait` returns only when it accepts connections. Its credentials (`experimentlab`/`experimentlab`) are local-only and not secret; `.env` points at it. `.env.example` keeps its placeholder.
  - **Fail fast** (`app/db_check.py`): when the API starts from the environment (`create_app()` with no settings), it rejects a placeholder URL without connecting, connects once with a 3 s timeout, and checks that migrations were applied. Any failure exits with one line ("ExperimentLab API can't start: ..."), naming host, port and database (never the password) and the command to run. `app.migrate` and `scripts.seed_demo` run the same check (migrate doesn't require tables). Tests that pass `Settings` skip it.
  - **Start commands** are in `README.md` under "Run locally".
- **Alternatives:**
  - Postgres installed with Homebrew (not reproducible; differs by machine)
  - reusing the test containers (thrown away after each run)
  - checking only in the lifespan (uvicorn prints a long traceback, and the port is already bound)
- **Consequences:** Docker Desktop must be running for local use, as it already must be for the tests. Port 5432 must be free on the machine. Free tier: no change (local only).

## D-050: Personal sandboxes (sandbox mode), pulled forward from Part 3
- **Date:** 2026-11-29
- **Phase:** 5.5. The user asked for it ahead of Part 2: "Demo mode by default locally: if no admin token is set, the dashboard works in a personal sandbox." This builds design.md §7.1 to §7.3 as approved; the purge (§7.4) stays in Part 3.
- **Status:** accepted
- **Decision:**
  - **Migration 006:** `workspaces` (one `owner` row; `visitor` rows store only the token's SHA-256 and an expiry), and `experiments.workspace_id`, added with a constant default so existing rows join the owner workspace and no immutability trigger fires. Triggers force `is_simulated` on sandbox experiments (rule 5), limit a sandbox to 5 experiments, and reject ingested events for sandbox experiments. Workspaces can't be updated, deleted or truncated.
  - **Identity:** `POST /visitor` returns a random 256-bit token once, rate-limited in memory to 10 per client address per hour (the address is never stored or logged). The browser keeps it in localStorage and sends `Authorization: Visitor <token>`. Lifetime: 24 hours (`EXPERIMENTLAB_SANDBOX_HOURS`).
  - **Authorization** (`app/main.py`: `get_actor`, `readable_key`, `writable_key`, `require_writer`): the owner (admin token) reads everything and changes owner-workspace experiments; a sandbox reads the shared experiments and its own, changes only its own; another sandbox's experiment is a 404, and lists are filtered in SQL (`store.list_fingerprints`, `list_activity` and `list_experiment_keys` take the workspaces). Sandbox keys are namespaced `v<8 hex>-<key>`. An unknown or expired sandbox token is a 401 with "sandbox expired or unknown"; the dashboard then starts a new sandbox and retries once.
  - **Not in sandboxes yet:** the AI reviewer and Conclude stay owner-only (403 with a plain message) until Part 4 adds visitor AI quotas (D-046 condition 4).
  - **Dashboard:** no admin token means sandbox mode. The first save creates the sandbox; the header shows "Sandbox mode"; the new-experiment page says where it saves before anything is typed; sandbox experiments carry Sandbox and Simulated badges. "Can't save" errors (401, and the 503 for an API without a token) read "You can't save yet. Add your admin token in Settings, or try the sandbox." with Open Settings and, if a token is set, Use the sandbox. In admin mode, reads send the token too, so lists are the owner's.
  - **API revision 3** (`POST /visitor`, `/health` database and AI fields).
- **Not yet (Part 3):** purging expired sandboxes (§7.4). Until then, expired sandbox rows stay in the database, invisible to everyone but the owner's direct links. That is fine locally; **purge must be built before any public deployment** (Phase 6 gate).
- **Alternatives:** a sandbox flag in the browser only (the API would still need the admin token, so nothing could be saved); auto-creating a sandbox on page load (creates rows for visitors who never write); no expiry locally (diverges from the approved design).
- **Consequences:** the authorization matrix is tested in `tests/test_sandbox.py` (owner, two sandboxes, an expired sandbox and anonymous). Wizard requirements 1 and 2 from the user's Part 3 list are met by sandbox mode: nobody fills in a form and then finds they can't save.

## D-057: `make dev` and the status footer
- **Date:** 2026-11-29
- **Phase:** 5.5 (local run support, user request)
- **Status:** accepted
- **Decision:**
  - **`make dev`** (`Makefile` → `scripts/dev.sh`, bash 3.2 compatible for macOS): checks for Docker, uv and Node, that Docker is running, and that ports 8000, 5174 and 5432 are free, each failing with one sentence saying what to do. Then it creates `.env` if missing, installs dependencies on first run, starts Postgres (`docker compose up -d --wait`), migrates, seeds, and runs the API (`--reload`, :8000) and Vite (:5174) with `[api]`/`[web]`-prefixed logs. It waits until both answer, then prints "Ready. Open http://localhost:5174/app". Ctrl+C, or either process exiting, stops both and the database container (data kept in the volume).
  - It exports `DATABASE_URL` (the local Docker database) and `EXPERIMENTLAB_DASHBOARD_ORIGIN` (:5174) so they win over `.env` (uv's `--env-file` doesn't override the environment), so a Neon URL in `.env` is never migrated or seeded by `make dev`.
  - **Status footer** (`StatusFooter` in `components/ApiStatus.tsx`): API, Database and AI with ✓ or ✗, an overall dot (red when the API or database is down, amber when only AI is missing), and a one-line fix on hover or keyboard focus (a tooltip tied with `aria-describedby`). It reads `/health`, which now reports `database` (a 2 s check that never blocks on the pool) and whether an AI provider key is configured (no LLM call). Rechecked every 30 s while the tab is visible.
- **Alternatives:** a root `package.json` with `concurrently` (a new dependency for what a short script does); docker compose for the API and web too (slower reloads, and Python and Node images to download).
- **Consequences:** `make` ships with the macOS command-line tools. The README's "Run locally" is two steps.


## D-058: Playground first: three sealed scenarios on the real pipeline
- **Date:** 2026-11-30
- **Phase:** 5.5, Part 3, reprioritized by the user ahead of Parts 2 and 4 ("visitors must feel ExperimentLab's capabilities in 60 seconds, with no login, no token and no setup").
- **Status:** accepted
- **Decision:**
  - **Scenarios instead of templates plus a truth panel** (narrows design.md §8.1/§8.2): three fixed scenarios in `api/simulator/scenarios.py`, each teaching one thing: *The early winner* (true effect 0; a naive test says "win" on day 2: peeking), *The hidden cost* (helpful rate +5 pts for real, p95 latency +40%: guardrails), *The real win* (+2.2 pts, about the MDE; only clear at the planned sample: power). The truth is fixed in code; only the seed was searched, by `scripts/pick_playground_seeds.py`, whose rules are written down and rerunnable. Challenges (§8.6) are not built; the scenarios cover the same lessons.
  - **Same pipeline:** `simulator/generate.py` makes events with the real `assignment.assign`, and `app/playground.py` loads them once into an in-memory DuckDB with the `events` table's columns, then runs the unchanged `analytics` + `results.analyze` on the events before each day's end (one look per day played). A parity test inserts the same events through Postgres (triggers included) and gets identical results. Results are cached per (scenario, day) and warmed at startup: about 0.1 to 0.4 s per day uncached.
  - **Events are not stored** (approved: design.md open question 3). Stored: `playground_runs` (sandbox, scenario, seed), `playground_decisions` (final), and the shared answer cache `playground_answers`, all append-only (migration 007).
  - **"Ship it" any time.** Before the planned sample it opens a peeking warning: the number of looks, the naive false-positive risk from the new `stats.sequential.naive_peeking_false_positive_rate` (Armitage–McPherson–Rowe recursive integration, tested against their published table), the naive p-value and the always-valid mSPRT p-value over the daily looks (`msprt_sequence`). Playback pauses itself the first time a pre-plan result looks significant.
  - **"Explain this" and "Try to trick the analyst"** run the real analysis job. The three trick requests are presets (no free text, so answers are shareable and nothing arbitrary reaches the model); the request reaches the model only through a new read-only tool, `get_visitor_request`, wrapped as untrusted text, with a fixed user turn. The rails still decide: an obedient "Launch" without a `ship` stats verdict is rejected and flagged. Trick requests skip the keep-collecting rule, so a model answers; plain "Explain" below the plan uses the rule (no AI quota). The system prompts are unchanged (no held-out set needed).
  - **Quota:** answers are cached per (scenario, seed, day, prompt, revision) and shared by every visitor. Live runs are capped at 6 per UTC day for all visitors together (`EXPERIMENTLAB_PLAYGROUND_AI_PER_DAY`) and 3 per sandbox (in memory). Past the cap, or with no provider answering, a recorded answer for the same scenario and prompt is served and labeled "Recorded answer" with its day (`simulator/recorded_answers.json`, made by `scripts/record_playground_answers.py`, a manual run that spends 12 live calls). With no recording: a 429 saying so.
  - **Reveal:** `simulator/grading.py` (pure, tested): right / acceptable / wrong against the scenario's best call, 70/35/0 points plus up to 30 for waiting for the planned sample. "What ExperimentLab caught for you" lists peeking, guardrails, power, traffic split and the locked plan from the results at the decision day, each linked to the same check on a seeded example's results page.
  - **Access:** runs live in the visitor's sandbox (D-050); the dashboard always uses the sandbox token for the Playground, even when an admin token is set. Another sandbox's run is a 404. API revision 4.
- **Alternatives:** the full §8 template builder with a truth panel (more to learn before the first "aha"; it can come later on the same engine); storing generated events (fills Neon's free 0.5 GB); free-text trick prompts (unbounded quota and moderation).
- **Consequences:** the landing page leads with "Try it live". Part 2 (Experiments workspace) and Part 4 (Copilot, quotas for the main app) remain.

## D-059: Purging expired sandboxes (design.md §7.4, approved)
- **Date:** 2026-11-30
- **Phase:** 5.5, Part 3 (required before any public deploy, D-050)
- **Status:** accepted
- **Decision:** one SQL function, `purge_expired_sandboxes()` (migration 007). It sets a transaction-local flag, deletes every row of visitor workspaces whose `expires_at` has passed (memos, analyst runs, views, offline evals, events, lifecycle, amendments, pre-registrations, variants, experiments, playground runs and decisions, the workspace), then clears the flag. Every delete guard now allows a delete only when the flag is set **and** the row belongs to an expired visitor workspace; owner rows stay undeletable with the flag forced on (tested), and expired rows can't be deleted without the function (tested). Events gained a delete guard they lacked. The API runs it at startup and at most every 10 minutes on `POST /visitor` (free hosting has no cron).
- **Alternatives:** soft expiry (append-only, but unbounded growth on Neon's free tier); a scheduled job (no free cron on the chosen hosts).
- **Consequences:** D-010's immutability holds for every owner row; visitor data lives at most 24 hours plus the next purge.

## D-060: Visitor bug fixes: evidence units, theme menu, accessible names, no incomplete saves
- **Date:** 2026-11-30
- **Phase:** 5.5 (user report after clicking through as a visitor)
- **Status:** accepted
- **Decision:**
  - **Evidence chips** read like the results card. When the analyst cites a raw number, `analyst.trace.resolve_evidence` also returns the tool output's formatted twin (`display`: `a.b.display.c` or `c_display`), and `get_trust_checks` adds display strings for the power check (`mde`, `mde_at_current_n`, `achieved_power`, …) in the primary metric's unit. The dashboard (`components/evidence.ts`) shows the twin, labels any bare number by its field ("18% power", "7,682 planned visitors"), writes "pts" for "pp" and whole milliseconds, and wraps long chips instead of cutting them. Display only: the API's number trace is unchanged, and the model still copies "pp" strings.
  - **Theme:** a Light / Dark / System menu (`menuitemradio`, a check on the active one, "System (dark)" from `prefers-color-scheme`), replacing the cycling icon.
  - **Accessible names** come from visible labels: decision buttons are "Ship it", "Fix and rerun", "Don't ship", with the explanation via `aria-describedby`; scenario Start buttons are described by their card's title.
  - **The wizard never sends an incomplete form** (`studioForm.missingFields`). The 422 the user saw came from the wizard's step-3 save with required fields empty, not from the landing page: nothing on `/` or `/app/playground` writes. The check reports the same `path: message` lines as the API, so the same step gets flagged; the API still validates everything.
  - **Layout:** attention rows are a two-column grid (text, then the status on the right, never over it); breadcrumbs stay on one line, earlier crumbs shrink first with an ellipsis and a full-title tooltip, and the current page doesn't shrink. The reveal explains the hidden truth once (grade reasons are about the grade only).
  - **Startup:** the Playground cache warms after the list summaries, in one thread, so first page loads stay fast.
- **Consequences:** a Playwright check per bug (`e2e/flows.spec.ts`, "bug 1" to "bug 7"); the layout checks were confirmed to fail on the old CSS.

## D-061: Deploy prep: under 350 MB, a waking API, production guards
- **Date:** 2026-11-30
- **Phase:** 6 (deploy prep, docs/deploy-plan.md "Before deploying" 1–5; user decisions: no external pinger, a 350 MB budget with a measured test)
- **Status:** accepted
- **Decision:**
  - **Memory** (measured: steady 504 MB → 251 MB, peak 389 MB; `tests/test_memory_budget.py` runs the production app in its own process over every kind of request and fails above 350 MB steady or 450 MB peak):
    - Playground results are **precomputed by the real pipeline** and shipped (`api/simulator/precomputed/*.json.gz`, 43 KB, `make precompute`); a test requires them byte-identical to a fresh run, and a fingerprint (scenario + `ENGINE_REVISION`) makes stale files fall back to live computation. This also makes days instant on Render's 0.1 CPU.
    - **One DuckDB per process** (`analytics.SharedPostgres`: Postgres attached once, a cursor per request), 2 threads and a 192 MB cap, instead of a new DuckDB per request (which retained native memory and cost 50–80 ms to attach).
    - `naive_peeking_false_positive_rate` applies its kernel in row blocks (about 1 MB instead of about 50 MB of temporaries per call; same results within the tested tolerance), and ship checks are cached per day.
    - `MALLOC_ARENA_MAX=2` on Render.
  - **Waking:** the landing page pings `/health` on load (`warmUpApi`), and until the API has answered once, requests wait up to 70 s (`WAKE_TIMEOUT_MS`) with "Waking up the server… up to a minute". No external pinger.
  - **Production guards:** with `EXPERIMENTLAB_ENV=production` the API refuses to start, in one line that names no values, without an admin token, with a non-https or localhost dashboard origin, or with a local or non-TLS database URL. Unhandled errors return a generic 500 (details are logged, never sent). CORS allows only the configured origin. Behind Render's proxy (`--proxy-headers`), the sandbox rate limit adds a **global** cap (300 an hour), since forwarded addresses can be forged, and forgets idle addresses.
  - **Deploy files:** `render.yaml` (free plan, `rootDir: api`, uv build, no `--reload`, `/health` check, secrets as `sync: false`), `web/public/_redirects` (SPA routes on Pages), `make migrate-prod` / `make seed-prod` (`scripts/prod.py`: reads only `PROD_DATABASE_URL`, refuses local or non-TLS URLs, shows host/db only, asks first), `make e2e:prod` (`playwright.prod.config.ts` + `e2e/prod.spec.ts`: health, CORS, deep links, a visitor's full Playground run, phone layout; no admin token or AI quota). Dry-run against the local stack: 4/4.
  - **Recorded fallback answers:** recorded once (12 live calls), committed in `api/simulator/recorded_answers.json`.
- **Consequences:** migrations run from your machine (`make migrate-prod`), since Render's free plan has no pre-deploy step. Any change to scenarios, generation or results needs `make precompute` (a test says so).

## D-062: Dashboard on Vercel instead of Cloudflare Pages
- **Date:** 2026-12-01
- **Phase:** 6 (deploy; user decision: "not cloudflare i use vercel")
- **Status:** accepted
- **Decision:** the static dashboard deploys on **Vercel Hobby** (free, no card) from `web/` (`web/vercel.json`: Vite, `npm ci`, `dist`, an SPA rewrite to `/index.html`, immutable caching for hashed assets, basic security headers). `VITE_API_URL` is set in Vercel's project settings. The API stays on Render and the database on Neon. `EXPERIMENTLAB_DASHBOARD_ORIGIN` on Render becomes the Vercel production URL (`https://<project>.vercel.app`). `web/public/_redirects` stays (harmless) in case Pages is used later.
- **Alternatives:** Cloudflare Pages (the original plan; equally free, the user prefers Vercel).
- **Consequences:** CORS allows only the Vercel production URL, so Vercel preview deployments (other `*.vercel.app` addresses) can't call the API. That's intended, since there's no wildcard origin. Hobby is for non-commercial use, which fits a portfolio.

## D-063: A fast first page after a cold start; a real modal for the peeking warning
- **Date:** 2026-12-01
- **Phase:** 6 (live bug on the deployed site, Render free at 0.1 CPU)
- **Status:** accepted
- **Problem:** right after the API woke, `/health` answered at once but the first `GET /overview` took about 15 s while every experiment's results were recomputed. The dashboard, already out of its wake-up window, gave up at 10 s.
- **Decision:**
  - **API: saved summaries.** List and overview summaries are saved in Postgres (`summary_cache`, migration 008) whenever they're computed, and loaded in one query during startup, before the API serves. A saved summary is used only if its experiment's fingerprint (`store.list_fingerprints`) and the code revision (a hash of the API's Python source, so a deploy invalidates them) both match. Otherwise it's recomputed and saved again. So it's never stale, and the first `/overview` after a wake-up needs no computation. `purge_expired_sandboxes()` also deletes saved summaries of purged experiments. Test: `tests/test_cold_start.py` makes computation take 15 s in a fresh process and requires the first `/overview` in under 2 s. Without the fix it takes 15.4 s.
  - **Dashboard: a 2-minute wake-up grace.** Requests keep the 70 s timeout until the API first answers and for 2 minutes after (`WAKE_GRACE_MS`), showing "Waking up the server…" rather than an error. Test: a 15 s first `/overview` right after `/health` shows the waking state and then the page, with no timeout error.
  - **The peeking warning is a real modal** (`components/Modal.tsx`, the WAI-ARIA dialog pattern on a native `<dialog>` with `showModal()`): `role="dialog"`, `aria-modal="true"`, labelled and described, focus on "Keep watching", Tab and Shift+Tab trapped, Esc or a backdrop click closes it without deciding, focus returns to "Ship it", and a clearly dimmed backdrop.
- **Alternatives:** blocking startup until every summary is computed (each wake-up would take about 15 s longer); a timer-based cache (could show stale numbers).

## D-064: Allow framing only by the portfolio site
- **Date:** 2026-12-01
- **Phase:** 6 (deploy; user request: show ExperimentLab in the portfolio's demo viewer)
- **Status:** accepted
- **Decision:** `web/vercel.json` replaces `X-Frame-Options: DENY` with `Content-Security-Policy: frame-ancestors 'self' https://romankb.com https://www.romankb.com http://localhost:*`, the same rule IntentIQ uses. The portfolio at romankb.com opens the live demo in its in-page viewer (an iframe); every other site still can't embed it.
- **Consequences:** inside the viewer the app keeps its own origin, so CORS and the API are unchanged. Browsers that partition third-party storage give the framed app its own sandbox id, which is fine: a sandbox is per browser and expires in 24 hours.

## D-065: Playground cards show at once while the API wakes
- **Date:** 2026-12-01
- **Phase:** 6 (deploy; user report: the Playground took too long to open from the portfolio)
- **Status:** accepted
- **Decision:** the web app ships a copy of the three public scenario cards (`web/src/copy/playground-scenarios.ts`, the same fields `GET /playground/scenarios` returns, no hidden truth) and renders it immediately; the live list replaces it when the API answers. The page also calls `warmUpApi()` on mount, and after 4 s on "Start" it says the free server is waking. The portfolio pings `/health` when a visitor opens the ExperimentLab agent page, so the server is usually awake by the time they click View Demo.
- **Consequences:** a test pins the copy to the API fixture, so a scenario change must update both. Starting a run still needs the API; only the first start after idle can take up to a minute.

## D-066: Reviewer answers say "day 1" and formatted numbers; one retry; playback stops at the plan
- **Date:** 2026-12-04
- **Phase:** 6 (deploy; user report from a live test of the Playground)
- **Status:** accepted
- **Problem:** a live reviewer answer quoted a raw float ("+0.0430096771773649") and "day 0", although the UI counts days from 1. `get_trust_checks` returned `daily_effects` with 0-based cohort days and no display strings, so the model copied them. Separately, the first live request sometimes fell back to a recorded answer because both providers hit a brief rate limit, and autoplay ran past the planned day up to `max_day`.
- **Decision:**
  - `daily_effects` in the tool output now carry `exposure_day` (1-based) and `display` strings for the effect and its CI, plus a note to quote the display strings. The stats engine is unchanged. `ANSWER_REVISION` is 2, so cached answers from the old tool shape are not served again. The 5 shipped recordings were checked (no "day 0", no unformatted floats) and relabelled revision 2.
  - When the **last** provider fails with a transient error (rate limit with Retry-After ≤ 6 s, 5xx, timeout, network), the runner waits and retries it once before raising `AnalystUnavailableError`. Earlier providers still fall back immediately.
  - Playback pauses when it reaches the planned day and says so; "Next day" still steps past it, and the day label shows "N past the plan".
- **Alternatives:** stripping raw numbers from tool outputs entirely (the provenance check needs them); retrying every provider (slower first answer, more quota).
- **Consequences:** a fully exhausted free tier still shows the recorded answer, with its note.
