# ExperimentLab: Spec

## Thesis

AI features fail in ways classic A/B tools don't measure. A new model or prompt can lift engagement while quietly getting worse in quality, doubling latency, or tripling cost per request. Offline evals promise improvements that never show up with real users. Teams end up shipping on a single dashboard number and a hunch.

ExperimentLab's thesis: **an AI feature decision is only trustworthy when behavior, quality, latency and cost are measured together, with a pre-committed plan, honest statistics, and a clear record of why the decision was made.**

Concretely, ExperimentLab:

1. **Measures four dimensions per variant at once:** user behavior (conversion, engagement, retention), quality (eval scores, user ratings, flagged outputs), latency (p50/p95/p99) and cost (tokens and $ per request and per successful outcome).
2. **Links offline to online.** Each experiment can carry offline eval results for its variants. The platform compares predicted (offline) deltas with observed (online) deltas, and over many experiments shows how far a team's offline evals can be trusted.
3. **Makes rigor the default, not an option.** Plans are locked before data arrives, results come with trust diagnostics, and an AI analyst whose job is to argue against shipping.

## Design principles

- **Deterministic numbers, interpretive AI.** All statistics come from tested Python. The LLM reads tool outputs and explains them. It never produces a number of its own.
- **Commit before you look.** The analysis plan is fixed before results exist.
- **Show the doubt.** Every result shows why it might be wrong.
- **Free to run.** The whole system runs on free tiers.

---

## Signature features

### 1. Locked pre-registration

Before an experiment starts collecting data, the owner fills in a pre-registration:

- Hypothesis (plain language)
- Primary metric (exactly one) and direction of expected effect
- Secondary metrics and **guardrail metrics** (e.g. p95 latency, cost per request, quality score must not get worse by more than X)
- Minimum detectable effect (MDE), alpha, target power
- Planned sample size / duration (calculated by the stats engine from the above)
- Analysis method (e.g. fixed-horizon test or sequential), multiple-comparison correction for secondaries
- Decision rule: what result means ship / don't ship / iterate

**Locking:** on lock, the pre-registration is serialized in a canonical form, hashed (SHA-256), and stored with a timestamp. After that it is read-only. Changes are **append-only amendments** with a reason, and amended experiments are clearly marked in the UI and the decision memo. Results views show which analyses were pre-registered and which were exploratory.

### 2. Skeptic AI analyst

An LLM analyst (Groq primary, Gemini fallback) whose default stance is **skeptical**: its job is to find reasons the result might be wrong before anyone ships.

- Works only through **tool calls** into the stats engine: fetch results, run trust checks, get segment breakdowns, compare offline vs online.
- Never computes numbers. A post-processing check confirms that every number in its response appears in a tool output. Responses that fail the check are rejected or regenerated.
- Typical output: "The primary metric lifted, but: (a) SRM check failed, (b) the effect is shrinking day over day, consistent with novelty, (c) cost per successful outcome rose, breaching the guardrail."
- Clearly separates *pre-registered conclusions* from *exploratory observations*.

### 3. "Can I trust this?" panel

Shown next to every result. Each check gives pass / warn / fail with a plain-language explanation and the underlying numbers.

| Check | What it detects | Method (initial) |
|---|---|---|
| **Sample ratio mismatch (SRM)** | Broken assignment or logging; arm sizes don't match the planned split | Chi-square goodness-of-fit against planned allocation; flag at p < 0.001 |
| **Peeking** | Results viewed/acted on before the planned sample size under a fixed-horizon design | Log result views against planned horizon; warn when interim looks happen without a sequential method; offer an alpha-spending or always-valid alternative |
| **Novelty effect** | Effect driven by newness and fading over time | Treatment effect by days-since-first-exposure / by calendar day; test for trend in the effect |
| **Power** | Too little data to detect the pre-registered MDE; "no effect" that is really "not enough data" | Achieved power at the observed sample size; MDE at current n; progress toward planned n |

The exact methods will be confirmed in Phase 1 and recorded in `docs/decisions.md`.

### 4. Decision memo output

A one-click, shareable **decision memo** (Markdown, exportable) for each experiment:

- Experiment summary and pre-registration hash, with amendments listed
- Primary-metric result with effect size, confidence interval and p-value (from the stats engine)
- Four-dimension scorecard: behavior, quality, latency, cost, with guardrail status
- Trust panel results
- Offline-vs-online comparison
- Skeptic analyst's case against shipping
- Recommendation under the pre-registered decision rule, plus space for the human decision and its rationale

Numbers in the memo come from the stats engine. The analyst writes only the narrative sections.

### 5. Live experiment on landing-page visitors

ExperimentLab runs a real experiment on its own landing page. This proves the full pipeline works end to end and gives a public demo.

- Visitors get an anonymous ID and are assigned through the SDK (deterministic hashing).
- Variants differ in something AI-related (e.g. an AI-generated vs hand-written hero explanation, or two prompt/model variants behind an "ask about ExperimentLab" box), so all four dimensions (behavior, quality, latency, cost) have real data.
- Events flow through the Cloudflare Worker into the pipeline.
- A public read-only results page shows live results, the trust panel and the pre-registration.
- No PII is collected. No cookies beyond the anonymous ID. Bot traffic is filtered.

---

## Architecture (initial)

```
 Browser / app ──SDK──► assign(unit_id, experiment) — deterministic hash, no network needed
       │
       └── events ──► Cloudflare Worker (/ingest) ── validate, enrich, batch ──► Postgres (Neon)
                                                                                │
 Web UI (/web) ◄──── FastAPI (/api) ◄── DuckDB analytics (reads/aggregates) ◄──┘
                         │
                         ├── stats engine (pure Python, tested)
                         └── AI analyst (Groq/Gemini) ── tool calls ──► stats engine
```

- **Postgres (Neon):** experiments, pre-registrations (append-only), variants, offline eval results, raw events, decision memos.
- **DuckDB:** fast analytical aggregation over event data (sufficient statistics per arm/segment/day) that is passed to the stats engine.
- **Assignment:** `hash(experiment_salt + unit_id) → bucket in [0, 10000)` → variant by allocation. Identical in the TS SDK and Python, tested against shared vectors.

Open questions (resolve and log in `docs/decisions.md` when reached): API hosting provider on a free tier; how DuckDB reads from Neon (Postgres extension vs periodic Parquet export); Worker → Neon write path and batching under free-tier limits.

---

## Phased build plan

Every phase ends with **all tests passing and a git commit**. Exit criteria must be met before the next phase starts.

### Phase 1: Stats engine
Pure, deterministic Python in `/api/stats` with Pytest.
- Two-proportion test and Welch's t-test with effect sizes and CIs; delta method for ratio metrics (e.g. cost per successful outcome)
- Percentile metrics (latency p50/p95/p99) with seeded bootstrap CIs
- Power / sample-size / MDE calculations
- Multiple-comparison correction (Holm, Benjamini–Hochberg)
- Trust checks: SRM, peeking assessment, novelty trend, achieved power
- Offline-vs-online delta comparison
- **Exit:** every function tested against reference values and edge cases; same inputs always give identical outputs.

### Phase 2: Assignment + SDK
- Deterministic hashing assignment in Python and a TS SDK (`/sdk`)
- Shared test-vector file both implementations must match
- Experiment / variant / pre-registration data model in Postgres, with lock + SHA-256 hash + append-only amendments
- FastAPI endpoints to create experiments, lock pre-registration and fetch config
- **Exit:** cross-language parity tests pass; locked pre-registrations can't be modified (tested); allocation distribution test passes SRM on simulated units.

### Phase 3: Event pipeline
- Cloudflare Worker in `/ingest`: schema validation, bot filtering, batching, write to Neon
- Event schema covering behavior, quality, latency and cost fields
- DuckDB aggregation layer producing sufficient statistics for the stats engine
- SDK: anonymous visitor ids, plus exposure and event tracking (D-014)
- Experiment start/stop; ingest accepts events only for running experiments (D-014)
- **Exit:** end-to-end test: simulated events → Worker → DB → aggregates → stats result matches expected; Worker unit tests pass; stays within free-tier limits under expected load.

### Phase 4: UI
- React + TS (Vite) app in `/web`
- Experiment list, pre-registration form + lock flow, results view with four-dimension scorecard
- "Can I trust this?" panel
- Offline-vs-online comparison view
- Decision memo generation and export (template-filled from stats outputs; narrative sections empty until Phase 5)
- CORS on the API for the dashboard origin only (D-014)
- **Exit:** component/integration tests pass; UI shows only API-provided numbers; full flow works against seeded data.

### Phase 5: AI analyst
- Provider clients for Groq (primary) and Gemini (fallback), behind one interface
- Tool definitions wrapping stats-engine endpoints
- Skeptic system prompt; pre-registered vs exploratory separation
- Number-provenance validator (every number in output must appear in a tool output)
- Analyst fills the narrative sections of the decision memo
- Conclude an experiment, recording the decision with its memo (D-014)
- **Exit:** tests with mocked LLM responses cover tool routing, fallback, and the provenance validator (including rejecting made-up numbers); no test depends on a live LLM call.

### Phase 5.5: Product experience (design v2, D-046)
Approved 2026-11-29. Spec: `docs/design.md` (v2). A product-experience redesign: statistics, decision rules, analyst checks and existing endpoints are unchanged; additions are additive. Built in five parts, each ending with the full suite passing, light and dark screenshots, a self-review and a commit:
- **Part 1:** design system v2 (indigo accent, distinct cyan "Simulated", Lucide), sidebar shell and header, landing page (without the live experiment), Overview (`GET /overview`, `GET /activity`, summary readiness and guardrail roll-ups)
- **Part 2:** Experiments workspace (search, filters, table/grid) and Experiment detail (scorecard, guardrails, segments, second opinion, decision); optional metric display label, kept out of the hash when unset
- **Part 3:** 6-step creation wizard; visitor sandboxes (private, 24h, max 5 experiments; deletes only for expired visitor rows through one SQL function); Playground (seeded on-demand events through the same aggregation and stats engine, sealed hidden truth, playback, reveal, challenges)
- **Part 4:** Offline vs online workspace, AI Copilot (new `question` analyst job, cache, quotas), Feature flags, Metrics library, Event explorer (raw events of real experiments are owner-only), Decision log, guided tour, admin console (server-side protected)
- **Part 5:** responsive and accessibility pass, full regression, final screenshots
- **Exit:** every part's criteria in `docs/design.md` §13 met; `uv run pytest -m "slow or not slow"`, SDK, Worker, web checks and Playwright pass.

### Phase 6: Live demo + deploy
- Deploy web, API and Worker on free tiers
- The live experiment on the landing page (pre-registered and locked before launch); the landing page itself ships in Phase 5.5
- Public read-only results page with trust panel
- CORS on the API for the landing-page origin (D-014)
- Privacy review: no PII, anonymous IDs only
- **Exit:** smoke tests against the deployed stack pass; live experiment receiving real events; everything confirmed to be on free tiers; README with setup instructions.
