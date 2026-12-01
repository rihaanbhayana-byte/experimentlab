# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this is

**ExperimentLab** is an experimentation platform for AI features. It measures four things together for every variant: **user behavior**, **quality**, **latency** and **cost**. It also links **offline evaluations** (eval-set scores before launch) to **online A/B results** (what real users did), so a team can see whether its offline evals predict what happens in production.

Full product spec and build plan: `docs/spec.md`. Architecture and tooling decisions: `docs/decisions.md`.

## Stack

| Area | Tech | Location |
|---|---|---|
| Frontend | React + TypeScript (Vite) | `/web` |
| API | Python 3.12 + FastAPI, managed with uv (`pyproject.toml`) | `/api` |
| Stats engine | Python, SciPy + Statsmodels (NumPy/pandas as needed) | `/api` (own package, see layout) |
| Primary DB | Postgres on Neon (Cloudflare D1 only if needed for the Worker) | — |
| Analytics | DuckDB (embedded in the API) | — |
| Event ingest | Cloudflare Worker (TypeScript) | `/ingest` |
| AI analyst | Groq (primary), Gemini (fallback) | `/api` |
| Client SDK | TypeScript, assignment + event tracking | `/sdk` (planned, phase 2) |

**Everything must run on free tiers.** Before adding any service, dependency or hosting choice, confirm it has a usable free tier, and log the choice in `docs/decisions.md`. Never add something that needs a credit card to work.

**Storage:** don't use Cloudflare R2, because it may require a payment method on file. Store data in Neon Postgres. If the Worker needs storage it can reach directly, use Cloudflare D1, and log why in `docs/decisions.md`.

## Planned layout

```
/web        React + TS (Vite) dashboard UI
/api        FastAPI app
  /api/app        FastAPI app, DB access, pre-registration hashing
  /api/assignment deterministic variant assignment (pure, mirrors /sdk)
  /api/analytics  DuckDB per-user aggregation feeding the stats engine
  /api/migrations SQL migrations (immutability triggers live here)
  /api/stats      deterministic stats engine (pure functions, no I/O)
  /api/analyst    LLM analyst: prompts, tool definitions, provider clients
  /api/tests      Pytest suite
/ingest     Cloudflare Worker for event collection (imports event schema + assignment from /sdk)
/sdk        TS SDK: deterministic assignment + event tracking
/e2e        end-to-end user simulation driven by api/tests/test_e2e_pipeline.py
/docs       spec.md, decisions.md, calibration.md, assignment.md
/testdata   shared cross-language test vectors (generated, never hand-edited)
```

The layout is a plan; directories are created in the phase that needs them.

## Non-negotiable rules

1. **All statistics are deterministic Python with Pytest tests.**
   - Stats live in `/api/stats` as pure functions: same input, same output. No network, DB or clock access inside them.
   - Any randomness (bootstrap, simulation) takes an explicit seed.
   - Every statistical function has tests, including checks against known reference values (textbook examples, or SciPy/Statsmodels computed by hand) and edge cases (zero variance, empty arms, tiny samples).
   - Don't do statistics in TypeScript, SQL views or the LLM. The frontend only shows numbers the API returns. DuckDB/SQL may aggregate (counts, sums, sums of squares) but inference happens in Python.

2. **The LLM never computes numbers. It only interprets tool outputs.**
   - The analyst gets results through tool calls into the stats engine. It does not do arithmetic, estimate p-values or make up figures.
   - Every number in analyst output must trace back to a tool output. Enforce this in code (a check that compares numbers in the output against tool results), not just in the prompt.
   - If a needed number isn't available from a tool, the analyst says so. It doesn't estimate.

3. **Every phase ends with passing tests and a git commit.**
   - A phase is done only when its exit criteria in `docs/spec.md` are met, the full test suite passes, and the work is committed.
   - Don't start the next phase with failing tests.

4. **Secrets go in `.env`, which is gitignored.**
   - Never commit keys, connection strings or tokens. Never hardcode them, and never print them in logs or test output.
   - Keep `.env.example` up to date with variable *names* and placeholder values only.
   - Worker secrets use `wrangler secret`, not `wrangler.toml`.

5. **Simulated data is always labeled "Simulated".**
   - Anywhere simulated or seeded data appears (UI views, charts, tables, the trust panel, decision memos, exports), it carries a clear, visible **"Simulated"** label.
   - Never present simulated data as real-user results. Tag data as simulated where it is stored (e.g. a field on the experiment or event source), so the label can't get lost between the database and the UI or memo.
   - The AI analyst must say when it is interpreting simulated data.

6. **Only work on the current phase.**
   - Build only what the current phase in `docs/spec.md` calls for. Don't build features from later phases, even small ones.
   - If something from a later phase seems needed, don't build it. Note it in `docs/decisions.md` and ask the user how to proceed.

## Working conventions

- **Decisions:** when making a non-obvious technical choice (a library, a statistical method, a hosting provider, a schema shape), add an entry to `docs/decisions.md` with context, the decision, alternatives considered and consequences.
- **Assignment parity:** the TS SDK and the Python backend must assign units to variants identically. Both are tested against the same shared test-vector file.
- **Pre-registrations are immutable once locked.** Code must never update a locked pre-registration in place. Amendments are new, append-only records.
- **Python:** 3.12 (`requires-python = ">=3.12,<3.13"`, pinned via `.python-version`). Use **uv** for the environment and all dependencies, declared in `/api/pyproject.toml`; commit `uv.lock`. Don't use pip, poetry or requirements.txt. Type hints everywhere; format/lint with `ruff`.
- **TypeScript:** `strict` mode; no `any` without a comment explaining why.
- **Tests first for stats:** write the test with the expected reference value before writing the implementation.

## Commands

### API / stats engine (`/api`, uv + Python 3.12)

Run all commands from `/api`:

```bash
uv python pin 3.12          # first-time setup: writes .python-version
uv sync                     # create .venv and install from pyproject.toml / uv.lock
uv add <package>            # add a runtime dependency
uv add --dev <package>      # add a dev dependency (pytest, ruff, ...)
uv run pytest               # default suite (excludes tests marked slow)
uv run pytest -m "not simulation"        # fast unit tests only
uv run pytest -m slow                    # long-running calibration only
uv run pytest -m "slow or not slow"      # everything, including slow (run before each phase commit)
uv run pytest tests/test_x.py -k name   # run a subset
uv run ruff check .         # lint
uv run ruff format .        # format
uv run pytest -m "not db"               # everything that doesn't need Docker
make dev                                                              # (repo root) the whole local stack in one command (D-057; README "Run locally")
make precompute                                                       # (repo root) rebuild Playground precomputed results after engine/scenario changes (D-061)
make migrate-prod / make seed-prod                                    # (repo root) production DB from PROD_DATABASE_URL in .env; asks first (D-061)
PROD_WEB_URL=... PROD_API_URL=... make e2e:prod                       # (repo root) smoke-test the deployed site
docker compose up -d --wait                                           # (repo root) start local Postgres (D-056; README "Run locally")
uv run --env-file ../.env python -m app.migrate                       # apply DB migrations
uv run --env-file ../.env uvicorn app.main:create_app --factory --reload   # run the API locally (always with --reload)
uv run python -m scripts.generate_assignment_vectors                  # regenerate testdata/assignment_vectors.json
uv run --env-file ../.env python -m scripts.seed_demo                 # seed the 3 SIMULATED example experiments (skips existing)
uv run python -m analyst.eval --report                                # rebuild docs/analyst-eval.md: baseline + replayed recordings (Docker)
uv run --env-file ../.env python -m analyst.eval --live --provider groq --resume   # MANUAL ONLY: live run on SIMULATED scenarios; records replies, resumable across days
uv run python -m scripts.generate_event_vectors                       # regenerate testdata/event_vectors.json
uv run python -m scripts.record_web_fixtures                          # re-record web/src/test/fixtures from the API (Docker)
uv run python -m scripts.measure_latency                              # time the list-page requests over HTTP (Docker)
```

No test calls a live LLM. Analyst tests use scripted or recorded replies (`analyst/replay.py`); the Playwright stack runs the test-only fake `tests.fake_analyst:create_app`. Don't run the live eval unless the user asks: it spends free-tier quota.

Tests marked `db` start a throwaway `postgres:17-alpine` container, so **Docker Desktop must be running**. They fail loudly, rather than skip, if it isn't.

### SDK (`/sdk`, TypeScript)

```bash
cd sdk
npm install
npm test               # vitest, including the shared assignment vectors
npm run check          # typecheck + tests with coverage (95% threshold) + build to dist/
```

### Ingest Worker (`/ingest`, Cloudflare Worker, local only)

```bash
cd ingest
npm install            # needs sdk/ built first: cd ../sdk && npm run build
npm test               # vitest, handler logic with a fake store
npm run check          # typecheck + tests with coverage (95% threshold)
cp .dev.vars.example .dev.vars   # then set DATABASE_URL (gitignored)
npm run dev            # wrangler dev: runs the Worker locally in workerd; no account, no deploy
```

**Never run `wrangler deploy` or `wrangler login`** until Phase 6, and only when the user asks.

### End-to-end (`/e2e` + `api/tests/test_e2e_pipeline.py`)

```bash
cd api && uv run pytest -m e2e -s   # Docker Postgres + uvicorn + wrangler dev + SDK; prints [Simulated] results
```

This needs Docker running and `npm install` done in `sdk/` and `ingest/`. It's part of the default `uv run pytest` run.

### Web (`/web`, React + TS + Vite)

```bash
cd web
npm install
npx playwright install chromium   # first time only, for the Playwright suite
npm run dev            # http://localhost:5173; set VITE_API_URL if the API isn't on :8000
npm test               # vitest component tests (recorded API responses as fixtures)
npm run check          # typecheck + tests with coverage (thresholds in vite.config.ts) + build
npm run e2e            # Playwright: throwaway Docker Postgres + seed + uvicorn + vite (ports 18765/18766)
npm run screenshots    # same stack; writes docs/screenshots/*.png (light and dark)
```

The API must allow the dashboard origin (`EXPERIMENTLAB_DASHBOARD_ORIGIN`, default `http://localhost:5173`). Writes in the UI need the admin token, which you paste into the Admin dialog (it stays in sessionStorage).

## Current status

**Phase 1 (stats engine) is complete.** `api/stats` is a deterministic, fully tested stats engine (100% branch coverage, including A/A, coverage and power calibration simulations); methods are recorded in `docs/decisions.md` D-001 to D-007, and calibration results are in `docs/calibration.md`. Update that report whenever a calibration test or its result changes.

**Phase 2 (assignment + SDK) is complete.**
- **Assignment** (`api/assignment` and `sdk/`): Python and TypeScript must reproduce `testdata/assignment_vectors.json`; the spec is in `docs/assignment.md`.
- **Postgres**: triggers in `api/migrations/` enforce pre-registration immutability.
- **FastAPI**: `api/app`. Writes need the admin token.
- **Decisions**: D-008 to D-012 and D-015 (the SDK uses @noble/hashes). D-014 places the later-phase items from D-013; they are now in the `docs/spec.md` phase lists.

**Never change the assignment algorithm or hand-edit the vector file.** Changing either reassigns every unit.

**Phase 3 (event pipeline) is complete.**
- **Worker** (`ingest/`): validates, filters bots, rejects events for experiments that aren't running and exposures whose variant doesn't match the assignment, and dedupes on `event_id`.
- **SDK** (`sdk/`): visitor ids, `expose()`/`exposeOnVisible()`, batching, retries, `sendBeacon`.
- **API**: experiment start and stop. Stopping is final.
- **Postgres** (migration 002): triggers enforce event integrity, and SQL is the third assignment implementation, checked against the shared vectors.
- **Aggregation** (`api/analytics`): DuckDB reduces events to per-user totals and sufficient statistics.
- **End-to-end test**: detects every injected effect, deterministically.
- **Docs**: the event contract is in `docs/events.md`; decisions are D-016 to D-021.

**Phase 4 (UI) is complete.**
- **Dashboard** (`web/`): experiments list with quick verdicts; Experiment Studio (draft form, Designer from `POST /plan`, lock with hash, append-only amendments, start/stop, offline evals); results (verdict first, primary CI, Bayesian probability, guardrails, four-dimension scorecard, "Can I trust this?" panel); decision memo (Markdown, download); offline vs online. Light and dark.
- **API**: `GET /experiments`, `GET /experiments/{key}/results`, `GET /experiments/{key}/memo`, `POST /plan`, offline evals, `GET /offline-online`, and CORS for the dashboard origin only. Results are assembled in `app/results.py`, and every number comes from `stats` (new: `bayes.py`, `decision.py`).
- **Postgres** (migration 003): append-only result views (peeking log, only while running) and offline evals (only before start).
- **Seed**: `scripts/seed_demo.py`, three simulated experiments (clear win, returns tradeoff, under-powered).
- **Docs**: decisions D-022 to D-029; screenshots in `docs/screenshots/`.
- **Design pass** (D-030): verdicts display as Launch / Iterate / Kill / Keep collecting (API codes unchanged); results lead with verdict + trust summary; petrol accent; plain-English Studio hints.

**Phase 5 (AI analyst) is complete.**
- **Analyst** (`api/analyst`): Groq first, then Gemini (httpx, keys from `.env`); read-only tools bound to one experiment; strict JSON with cited evidence. Code enforces the number trace (`trace.py`) and the rails (`rails.py`); a failing answer is regenerated once, then flagged. User text reaches the model only in `untrusted_user_text` envelopes.
- **Jobs**: design critique (draft/locked), results analysis (running/stopped), and Conclude: the human decision plus a frozen memo; concluding a running experiment stops it.
- **Postgres** (migration 004): `concluded` status, plus append-only `analyst_runs` and `decision_memos`.
- **Eval**: `analyst/eval`, nine SIMULATED scenarios; report in `docs/analyst-eval.md`. Free-tier note: Groq's gpt-oss-120b allows 200k tokens/day (about 10 analyses), so a live eval can exhaust it; Gemini then answers (D-031).
- **Docs**: decisions D-031 to D-037.

**Phase 5 follow-ups (before Phase 6).**
- **Segments** (D-038): event wire `schema_version` 2 adds an optional exposure `segment` (SDK `expose({segment})`, Worker, migration 005, shared `testdata/event_vectors.json`). Breakdowns are BH-adjusted and exploratory everywhere; the analyst can't base a Launch on a segment.
- **Heavy users** (D-039): `stats.trust.concentration_check` for mean primaries.
- **Eval** (D-040, D-041): 25 SIMULATED scenarios, 5 of them traps for a copy-the-verdict baseline; per-provider columns built from recordings. Gemini column complete; **Groq column pending** (daily quota): run `--live --provider groq --resume` on later days, then `--report`.
- **Keep collecting** (D-042) is decided by `stats.decision.keep_collecting` before any model call. The skeptic prompt uses general principles (D-043). The eval has a **held-out set** (`eval-ho-*`) that must never be used to tune the prompt: after any prompt change, add new held-out scenarios.
- **Analyst checks** (D-041): `get_preregistration` makes plan thresholds citable; unsupported claims are classified mis-cited vs fabricated; retries get exact fixes; Gemini uses native JSON-schema output (Groq can't with tools).

**Dashboard redesign (D-044, D-045; spec `docs/design.md`).**
- **For PMs:** answer first, one primary button per screen, a 4-step Studio, and the analyst shown as a "Second opinion". `GET /experiments` adds `trust` and `hypothesis`.
- **Copy:** all glossary copy lives in `web/src/copy/glossary.ts`; use `<Term id>` for any technical term. Nudges live in `copy/nudges.ts`.
- **Colors:** colors only in `web/src/styles/tokens.css` (AA-checked by `contrast.test.ts`).

**Never hand-edit `testdata/event_vectors.json`**; change and run the script.

**Phase 5.5 (product experience, design v2) is in progress** (`docs/design.md` v2, D-046 onward). Parts 1 to 5 each end with tests, light/dark screenshots, a self-review and a commit.
- **Part 1 (done):** tokens v2 (indigo accent; cyan dashed "Simulated"; `contrast.test.ts` covers text 4.5:1, controls 3:1 and dark-block parity, D-047), Lucide icons, sidebar shell at `/app` with v1 redirects, landing at `/`, Overview (`GET /overview`, `GET /activity`, readiness and guardrail roll-ups in `app/overview.py`, D-048).
- **Routes:** build in-app paths with `web/src/routes.ts`; pages set breadcrumbs with `usePageHeader`/`<PageHeader>`.
- **Fixtures:** re-record web fixtures with `uv run python -m scripts.record_web_fixtures` (Docker).
- **Local run (D-056, D-057):** `make dev` from the repo root (`scripts/dev.sh`) starts Docker Postgres (`docker-compose.yml`, 127.0.0.1:5432), migrates, seeds, and runs the API (:8000, reload) and dashboard (:5174) together; Ctrl+C stops all. The API exits at startup with one clear line if `DATABASE_URL` is a placeholder, unreachable or unmigrated (`app/db_check.py`).
- **Sandbox mode (D-050, migration 006):** with no admin token the dashboard saves to a personal sandbox (`POST /visitor`, `Authorization: Visitor <token>`). Every per-experiment endpoint must take `ReadableKey` or `WritableKey`, and every list must filter by `actor.workspaces`; `tests/test_sandbox.py` holds the authorization matrix. Expired sandboxes are deleted only by the SQL function `purge_expired_sandboxes()` (migration 007, D-059), run at API startup and on `POST /visitor`.
- **Deploy (D-061, docs/deploy-plan.md):** Cloudflare Pages (web) + Render free (API, `render.yaml`) + Neon. Keep the API under 350 MB steady (`tests/test_memory_budget.py`) and the first `/overview` after a cold start under 2 s (saved summaries, `tests/test_cold_start.py`, D-063): no per-request DuckDB (use `app.state.duck` cursors), no large temporaries. `EXPERIMENTLAB_ENV=production` enforces the production guards.
- **Playground (D-058):** three sealed scenarios (`api/simulator`), results from the unchanged `analytics` + `results.analyze` over generated events (`app/playground.py`), routes in `app/playground_routes.py`. Never return a scenario's `truth` outside the reveal (a test checks). The trick prompts are presets that reach the analyst only via `get_visitor_request` (untrusted). Answers are cached in `playground_answers`; bump `ANSWER_REVISION` when anything shaping an answer changes. `uv run python -m scripts.record_playground_fixtures` re-records the web fixtures (Docker); `uv run --env-file ../.env python -m scripts.record_playground_answers` records fallback answers and SPENDS LLM QUOTA: run only when asked.
- **List speed and API revision (D-049):** list summaries are cached by fingerprint (`app/summary_cache.py`); anything new that results depend on must be added to `store.list_fingerprints`. When the dashboard starts needing a new route, bump `API_REVISION` in `app/main.py` and `REQUIRED_API_REVISION` in `web/src/api/compat.ts` together (a test checks).
