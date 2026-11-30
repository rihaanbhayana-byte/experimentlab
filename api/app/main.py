"""FastAPI app. Run from /api:

    uv run --env-file ../.env uvicorn app.main:create_app --factory --reload

Write endpoints require `Authorization: Bearer $EXPERIMENTLAB_ADMIN_TOKEN`. Reads are
public: the SDK needs config, and pre-registrations are meant to be transparent.
"""

from __future__ import annotations

import hmac
import logging
import math
import threading
from collections.abc import Iterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated, Any

import duckdb
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

import analytics
from analyst import AnalystUnavailableError, Provider, build_providers, run_job
from analyst.tools import ToolContext
from app import db_check, overview, results, store
from app.memo import render_memo
from app.planning import estimated_days, mde_target, plan_for
from app.schemas import (
    EXPERIMENT_KEY_PATTERN,
    ActivityItem,
    AmendmentCreate,
    AnalystJob,
    AnalystRunOut,
    AttentionItem,
    ConcludeRequest,
    ConfigOut,
    CritiqueRequest,
    DecisionRecordOut,
    ExperimentCreate,
    ExperimentOut,
    ExperimentSummary,
    GuardrailRollup,
    OfflineEvalCreate,
    OfflineEvalOut,
    OverviewCounts,
    OverviewOut,
    PlanOut,
    PlanRequest,
    PreRegistration,
    PrimaryMetricSummary,
)
from app.settings import Settings
from app.summary_cache import SummaryCache
from assignment import Variant

ExperimentKeyPath = Annotated[str, Path(pattern=EXPERIMENT_KEY_PATTERN)]


def get_conn(request: Request) -> Iterator[store.Connection]:
    pool: ConnectionPool[Any] = request.app.state.pool
    with pool.connection() as conn:
        yield conn


Conn = Annotated[store.Connection, Depends(get_conn)]


def require_admin(request: Request, authorization: Annotated[str | None, Header()] = None) -> None:
    token: str | None = request.app.state.settings.admin_token
    if token is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "write access is not configured")
    scheme, _, supplied = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(
        supplied.encode("utf-8"), token.encode("utf-8")
    ):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "missing or invalid admin token",
            headers={"WWW-Authenticate": "Bearer"},
        )


Admin = Depends(require_admin)


def get_duck(request: Request) -> Iterator[duckdb.DuckDBPyConnection]:
    """DuckDB with the Postgres tables attached read-only (D-020), one per request."""
    con = analytics.connect_postgres(request.app.state.settings.database_url)
    try:
        yield con
    finally:
        con.close()


Duck = Annotated[duckdb.DuckDBPyConnection, Depends(get_duck)]


class LazyDuck:
    """Attaches DuckDB only when first needed (D-049): list pages served from the summary
    cache skip the ~50-80 ms attach entirely."""

    def __init__(self, database_url: str) -> None:
        self._url = database_url
        self._con: duckdb.DuckDBPyConnection | None = None

    def get(self) -> duckdb.DuckDBPyConnection:
        if self._con is None:
            self._con = analytics.connect_postgres(self._url)
        return self._con

    def close(self) -> None:
        if self._con is not None:
            self._con.close()


def get_lazy_duck(request: Request) -> Iterator[LazyDuck]:
    lazy = LazyDuck(request.app.state.settings.database_url)
    try:
        yield lazy
    finally:
        lazy.close()


Lazy = Annotated[LazyDuck, Depends(get_lazy_duck)]

# Bumped when the dashboard starts needing new API routes. The dashboard compares it with
# its own REQUIRED_API_REVISION (web/src/api/compat.ts; kept equal by a test) to detect an
# API process still running old code (D-049). 2 = design v2 (/overview, /activity).
API_REVISION = 2
API_VERSION = "0.6.0"


class MemoOut(BaseModel):
    experiment_key: str
    is_simulated: bool
    filename: str
    markdown: str
    # Set once concluded: the memo is then the frozen, stored copy (D-036).
    decision: DecisionRecordOut | None = None


class CalibrationRow(BaseModel):
    experiment_key: str
    name: str
    is_simulated: bool
    variant: str
    eval_name: str
    metric_key: str
    offline_delta: float
    online_delta: float | None
    direction_agrees: bool | None


class CalibrationOut(BaseModel):
    is_simulated: bool  # true when any experiment in the comparison is simulated
    rows: list[CalibrationRow]
    calibration: dict[str, Any]


def _results(
    conn: store.Connection, duck: duckdb.DuckDBPyConnection, exp: ExperimentOut, *, record: bool
) -> results.ResultsOut:
    """Compute results. With `record`, a view of a running experiment is logged first, so
    it counts as a look for the peeking check (D-025)."""
    if exp.status in ("draft", "locked"):
        raise store.ConflictError(f"experiment has not started yet (status: {exp.status})")
    if record and exp.status == "running":
        ref = analytics.load_experiment(duck, exp.key)
        store.record_view(conn, exp.key, sum(analytics.exposure_counts(duck, ref).values()))
    evals = [
        results.OfflineEval(e.variant, e.metric_key, e.eval_name, e.offline_delta,
                            e.offline_se, e.same_scale)
        for e in store.list_offline_evals(conn, exp.key)
    ]  # fmt: skip
    return results.analyze(duck, exp, store.view_ns(conn, exp.key), evals, datetime.now(UTC))


def _tool_context(
    conn: store.Connection,
    duck: duckdb.DuckDBPyConnection,
    exp: ExperimentOut,
    daily_units: int | None = None,
) -> ToolContext:
    started = exp.status not in ("draft", "locked")
    return ToolContext(
        exp=exp,
        # The analyst's read counts as a look for the peeking check, like any other view.
        results_fn=(lambda: _results(conn, duck, exp, record=True)) if started else None,
        offline_evals=store.list_offline_evals(conn, exp.key),
        daily_units=daily_units,
    )


def _summary(exp: ExperimentOut, r: results.ResultsOut | None) -> ExperimentSummary:
    m = exp.preregistration.document.primary_metric
    planned = exp.preregistration.planned_sample_size
    status_headline = {"draft": "Draft: pre-registration not locked",
                       "locked": "Locked: not started"}  # fmt: skip
    trust = results.trust_rollup(r) if r else None
    verdict = r.verdict if r else "not_started"
    return ExperimentSummary(
        key=exp.key, name=exp.name, is_simulated=exp.is_simulated, created_at=exp.created_at,
        status=exp.status,
        primary_metric=PrimaryMetricSummary(key=m.key, type=m.type, direction=m.direction),
        amended=bool(exp.preregistration.amendments),
        n_units=r.n_units if r else None,
        planned_units=planned["total_units"] if planned else None,
        progress=r.progress if r else None,
        days_running=r.days_running if r else None,
        verdict=verdict,
        verdict_variant=r.verdict_variant if r else None,
        headline=r.headline if r else status_headline.get(exp.status, "Not started"),
        hypothesis=exp.preregistration.document.hypothesis,
        trust=trust,
        locked_at=exp.preregistration.locked_at, started_at=exp.started_at,
        stopped_at=exp.stopped_at, concluded_at=exp.concluded_at,
        readiness=overview.readiness(exp.status, verdict, r.progress if r else None, trust),
        guardrails=GuardrailRollup(**overview.guardrail_rollup(
            [g.guardrail.status for c in r.comparisons for g in c.guardrails if g.guardrail]
        )) if r and any(c.guardrails for c in r.comparisons) else None,
    )  # fmt: skip


def create_app(
    settings: Settings | None = None, providers: Sequence[Provider] | None = None
) -> FastAPI:
    """`providers` overrides the LLM providers built from settings (tests inject recorded
    replies; D-035). Production passes nothing."""
    if settings is None:
        # A real run (uvicorn --factory): stop at once, with one clear message, if the
        # database can't be used, instead of a 30 s pool timeout or failing pages (D-056).
        settings = Settings.from_env()
        try:
            db_check.check_database(settings.database_url)
        except db_check.DatabaseConfigError as e:
            raise SystemExit(f"ExperimentLab API can't start: {e}") from None
    analyst_providers = list(providers) if providers is not None else build_providers(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> Any:
        pool: ConnectionPool[Any] = ConnectionPool(
            settings.database_url, min_size=1, max_size=5, kwargs={"autocommit": True}, open=False
        )
        pool.open(wait=True)
        app.state.pool = pool
        if settings.warm_summary_cache:
            threading.Thread(target=_warm_summaries, name="warm-summaries", daemon=True).start()
        try:
            yield
        finally:
            pool.close()

    app = FastAPI(title="ExperimentLab API", version=API_VERSION, lifespan=lifespan)
    app.state.settings = settings
    app.state.summary_cache = SummaryCache()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.dashboard_origins),
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Authorization", "Content-Type"],
        allow_credentials=False,
        max_age=600,
    )

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Return location, message and type only. FastAPI's default handler echoes the
        # submitted input, which fails to serialize for NaN/Infinity (a 500 instead of a
        # 422) and reflects request data back to the caller.
        errors = [
            {"loc": list(e.get("loc", ())), "msg": str(e.get("msg", "")), "type": e.get("type")}
            for e in exc.errors()
        ]
        return JSONResponse({"detail": errors}, status_code=422)

    @app.exception_handler(store.NotFoundError)
    async def _not_found(_: Request, exc: store.NotFoundError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(store.UnprocessableError)
    async def _unprocessable(_: Request, exc: store.UnprocessableError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(analytics.AggregationError)
    async def _aggregation(_: Request, exc: analytics.AggregationError) -> JSONResponse:
        return JSONResponse({"detail": f"results can't be computed: {exc}"}, status_code=409)

    @app.exception_handler(AnalystUnavailableError)
    async def _unavailable(_: Request, exc: AnalystUnavailableError) -> JSONResponse:
        detail = (
            str(exc)
            if exc.failures
            else "The AI analyst isn't configured: set GROQ_API_KEY and/or GEMINI_API_KEY."
        )
        return JSONResponse({"detail": detail}, status_code=503)

    @app.exception_handler(store.ConflictError)
    async def _conflict(_: Request, exc: store.ConflictError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.get("/health")
    def health(conn: Conn) -> dict[str, str | int]:
        """Liveness plus the API's version and revision, so the dashboard can tell a
        stale API process from a missing route (D-049)."""
        conn.execute("select 1")
        return {"status": "ok", "version": API_VERSION, "api_revision": API_REVISION}

    @app.post("/experiments", status_code=201, dependencies=[Admin])
    def create_experiment(body: ExperimentCreate, conn: Conn) -> ExperimentOut:
        return store.create_experiment(conn, body)

    @app.get("/experiments/{key}")
    def get_experiment(key: ExperimentKeyPath, conn: Conn) -> ExperimentOut:
        return store.get_experiment(conn, key)

    @app.put("/experiments/{key}/preregistration", dependencies=[Admin])
    def update_draft(key: ExperimentKeyPath, body: PreRegistration, conn: Conn) -> ExperimentOut:
        return store.update_draft(conn, key, body)

    @app.post("/experiments/{key}/preregistration/lock", dependencies=[Admin])
    def lock(key: ExperimentKeyPath, conn: Conn) -> ExperimentOut:
        return store.lock(conn, key)

    @app.post(
        "/experiments/{key}/preregistration/amendments", status_code=201, dependencies=[Admin]
    )
    def add_amendment(key: ExperimentKeyPath, body: AmendmentCreate, conn: Conn) -> ExperimentOut:
        return store.add_amendment(conn, key, body)

    @app.post("/experiments/{key}/start", dependencies=[Admin])
    def start(key: ExperimentKeyPath, conn: Conn) -> ExperimentOut:
        return store.start(conn, key)

    @app.post("/experiments/{key}/stop", dependencies=[Admin])
    def stop(key: ExperimentKeyPath, conn: Conn) -> ExperimentOut:
        return store.stop(conn, key)

    @app.get("/experiments/{key}/config")
    def get_config(key: ExperimentKeyPath, conn: Conn) -> ConfigOut:
        return store.get_config(conn, key)

    @app.get("/experiments")
    def list_experiments(conn: Conn, duck: Lazy) -> list[ExperimentSummary]:
        """Every experiment with its quick verdict. Listing doesn't log a result view: for a
        fixed-horizon experiment still collecting, the verdict is "keep running" and no
        effect is shown, so there is nothing to peek at."""
        return _summaries(conn, duck)

    @app.get("/overview")
    def get_overview(conn: Conn, duck: Lazy) -> OverviewOut:
        """KPI counts and the "needs your attention" list for the dashboard (D-048).
        Counting and ranking only; no statistics. Like the list, it logs no result view."""
        summaries = _summaries(conn, duck)
        return OverviewOut(
            counts=OverviewCounts(**overview.counts(summaries)),
            attention=[
                AttentionItem(
                    key=s.key,
                    name=s.name,
                    is_simulated=s.is_simulated,
                    status=s.status,
                    reason=reason,
                    readiness=s.readiness,
                    verdict=s.verdict,
                    headline=s.headline,
                )
                for reason, s in overview.attention(summaries, datetime.now(UTC))
            ],
            has_simulated=any(s.is_simulated for s in summaries),
        )

    @app.get("/activity")
    def get_activity(
        conn: Conn, limit: Annotated[int, Query(ge=1, le=100)] = 20
    ) -> list[ActivityItem]:
        """Recent locks, starts, stops, conclusions and amendments, newest first."""
        return store.list_activity(conn, limit)

    def _summaries(conn: store.Connection, duck: LazyDuck) -> list[ExperimentSummary]:
        """Every experiment's summary, newest first. One fingerprint query for all; results
        are recomputed only for experiments whose fingerprint changed (D-049)."""

        def compute(key: str) -> tuple[ExperimentSummary, datetime | None]:
            exp = store.get_experiment(conn, key)
            if exp.status in ("draft", "locked"):
                return _summary(exp, None), None
            try:
                r = _results(conn, duck.get(), exp, record=False)
            except analytics.AggregationError as e:
                # One broken experiment must not hide the others.
                return _summary(exp, None).model_copy(
                    update={"verdict": "error", "headline": f"Results can't be computed: {e}",
                            "readiness": overview.readiness(exp.status, "error", None, None)}
                ), None  # fmt: skip
            start = r.data_window[0] if r.data_window else exp.started_at
            return _summary(exp, r), start

        cache: SummaryCache = app.state.summary_cache
        return cache.summaries(
            store.list_fingerprints(conn), compute, datetime.now(UTC),
            cacheable=lambda s: s.verdict != "error",
        )  # fmt: skip

    def _warm_summaries() -> None:
        """Startup warm-up: one pass over every experiment fills the summary cache."""
        try:
            with app.state.pool.connection() as conn:
                duck = LazyDuck(settings.database_url)
                try:
                    _summaries(conn, duck)
                finally:
                    duck.close()
        except Exception:  # best effort: the first request computes instead
            logging.getLogger(__name__).warning("summary cache warm-up failed", exc_info=True)

    @app.post("/plan")
    def plan(body: PlanRequest) -> PlanOut:
        """The Designer: planned sample size from the stats engine, and estimated duration."""
        p = plan_for(
            body.primary_metric, body.mde, body.alpha, body.power, body.planned_total_units,
            [Variant(v.key, v.weight) for v in body.variants],
        )  # fmt: skip
        return PlanOut(
            **p.to_dict(),
            daily_units=body.daily_units,
            estimated_days=estimated_days(p.total_units, body.daily_units),
            **mde_target(body.primary_metric, body.mde),
        )

    @app.get("/experiments/{key}/results")
    def get_results(key: ExperimentKeyPath, conn: Conn, duck: Duck) -> results.ResultsOut:
        """Results with trust checks and verdict. Viewing a running experiment's results is
        logged as a look (D-025)."""
        return _results(conn, duck, store.get_experiment(conn, key), record=True)

    @app.get("/experiments/{key}/memo")
    def get_memo(key: ExperimentKeyPath, conn: Conn, duck: Duck) -> MemoOut:
        """The decision memo. Once concluded, the frozen copy stored at conclusion;
        before that, a live draft with the latest analysis run's narrative."""
        exp = store.get_experiment(conn, key)
        filename = f"decision-memo-{key}{'-SIMULATED' if exp.is_simulated else ''}.md"
        stored = store.get_decision_memo(conn, key)
        if stored is not None:
            record, markdown = stored
            return MemoOut(experiment_key=key, is_simulated=exp.is_simulated,
                           filename=filename, markdown=markdown, decision=record)  # fmt: skip
        r = _results(conn, duck, exp, record=True)
        return MemoOut(
            experiment_key=key, is_simulated=exp.is_simulated, filename=filename,
            markdown=render_memo(exp, r, store.latest_analyst_run(conn, key, "analysis")),
        )  # fmt: skip

    # --- AI analyst (Phase 5) -----------------------------------------------------------
    # Running the analyst spends free-tier LLM quota, so it needs the admin token; stored
    # runs are public reads like results.

    def _store_run(conn: store.Connection, job: AnalystJob, ctx: ToolContext) -> AnalystRunOut:
        if not analyst_providers:
            raise AnalystUnavailableError([])
        return store.insert_analyst_run(conn, ctx.exp.key, run_job(job, ctx, analyst_providers))

    @app.post("/experiments/{key}/analyst/critique", dependencies=[Admin])
    def analyst_critique(
        key: ExperimentKeyPath, conn: Conn, duck: Duck, body: CritiqueRequest | None = None
    ) -> AnalystRunOut:
        """Pre-launch design critique (draft or locked experiments)."""
        exp = store.get_experiment(conn, key)
        if exp.status not in ("draft", "locked"):
            raise store.ConflictError(
                f"the design critique is for experiments that haven't started (status: "
                f"{exp.status}); run the results analysis instead"
            )
        ctx = _tool_context(conn, duck, exp, body.daily_units if body else None)
        return _store_run(conn, "critique", ctx)

    @app.post("/experiments/{key}/analyst/analysis", dependencies=[Admin])
    def analyst_analysis(key: ExperimentKeyPath, conn: Conn, duck: Duck) -> AnalystRunOut:
        """Results analysis arguing the case against launching (running or stopped)."""
        exp = store.get_experiment(conn, key)
        if exp.status not in ("running", "stopped"):
            raise store.ConflictError(
                f"results analysis needs a running or stopped experiment (status: {exp.status})"
            )
        return _store_run(conn, "analysis", _tool_context(conn, duck, exp))

    @app.get("/experiments/{key}/analyst/latest")
    def analyst_latest(key: ExperimentKeyPath, job: AnalystJob, conn: Conn) -> AnalystRunOut | None:
        """The latest stored run, so viewing a page doesn't spend LLM quota."""
        return store.latest_analyst_run(conn, key, job)

    @app.post("/experiments/{key}/conclude", dependencies=[Admin])
    def conclude(
        key: ExperimentKeyPath, body: ConcludeRequest, conn: Conn, duck: Duck
    ) -> ExperimentOut:
        """Record the human decision with a frozen decision memo; stops a running
        experiment in the same transaction. Final."""
        exp = store.get_experiment(conn, key)
        if exp.status not in ("running", "stopped"):
            raise store.ConflictError(
                f"only a running or stopped experiment can be concluded (status: {exp.status})"
            )
        if body.analysis_run_id is not None:
            run = store.get_analyst_run(conn, key, body.analysis_run_id)
            if run.job != "analysis":
                raise store.UnprocessableError("analysis_run_id must name an analysis run")
        else:
            run = store.latest_analyst_run(conn, key, "analysis") or _store_run(
                conn, "analysis", _tool_context(conn, duck, exp)
            )
        now = datetime.now(UTC)
        final = exp.model_copy(update={"status": "concluded", "stopped_at": exp.stopped_at or now,
                                       "concluded_at": now})  # fmt: skip
        markdown = render_memo(
            final, _results(conn, duck, final, record=False), run,
            {"human_decision": body.decision, "rationale": body.rationale,
             "decided_by": body.decided_by, "decided_at": now},
        )  # fmt: skip
        return store.conclude(
            conn, key, run=run, decision=body.decision, rationale=body.rationale,
            decided_by=body.decided_by, markdown=markdown,
        )  # fmt: skip

    @app.get("/experiments/{key}/offline-evals")
    def list_offline_evals(key: ExperimentKeyPath, conn: Conn) -> list[OfflineEvalOut]:
        return store.list_offline_evals(conn, key)

    @app.post("/experiments/{key}/offline-evals", status_code=201, dependencies=[Admin])
    def add_offline_eval(
        key: ExperimentKeyPath, body: OfflineEvalCreate, conn: Conn
    ) -> OfflineEvalOut:
        return store.add_offline_eval(conn, key, body)

    @app.get("/offline-online")
    def offline_online(conn: Conn, duck: Duck) -> CalibrationOut:
        """How well offline evals predicted online results on the primary metric, across
        every started experiment with offline evals (stats.offline_online_calibration)."""
        from stats.offline_online import offline_online_calibration

        rows: list[CalibrationRow] = []
        for key in store.list_experiment_keys(conn):
            exp = store.get_experiment(conn, key)
            if exp.status in ("draft", "locked"):
                continue
            try:
                r = _results(conn, duck, exp, record=False)
            except analytics.AggregationError:
                continue
            for c in r.comparisons:
                for o in c.offline_online:
                    if o.is_primary:
                        rows.append(CalibrationRow(
                            experiment_key=key, name=exp.name, is_simulated=exp.is_simulated,
                            variant=c.variant, eval_name=o.eval_name, metric_key=o.metric_key,
                            offline_delta=o.offline_delta, online_delta=o.online_delta,
                            direction_agrees=o.direction_agrees,
                        ))  # fmt: skip
        pairs = [
            (row.offline_delta, row.online_delta) for row in rows if row.online_delta is not None
        ]
        cal = offline_online_calibration(pairs).to_dict()
        return CalibrationOut(
            is_simulated=any(row.is_simulated for row in rows), rows=rows,
            calibration={
                k: (None if isinstance(v, float) and not math.isfinite(v) else v)
                for k, v in cal.items()
            },
        )  # fmt: skip

    return app
