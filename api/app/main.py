"""FastAPI app. Run from /api:

    uv run --env-file ../.env uvicorn app.main:create_app --factory --reload

Write endpoints require `Authorization: Bearer $EXPERIMENTLAB_ADMIN_TOKEN`. Reads are
public: the SDK needs config, and pre-registrations are meant to be transparent.
"""

from __future__ import annotations

import hmac
import math
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated, Any

import duckdb
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

import analytics
from app import results, store
from app.memo import render_memo
from app.planning import estimated_days, mde_target, plan_for
from app.schemas import (
    EXPERIMENT_KEY_PATTERN,
    AmendmentCreate,
    ConfigOut,
    ExperimentCreate,
    ExperimentOut,
    ExperimentSummary,
    OfflineEvalCreate,
    OfflineEvalOut,
    PlanOut,
    PlanRequest,
    PreRegistration,
    PrimaryMetricSummary,
)
from app.settings import Settings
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


class MemoOut(BaseModel):
    experiment_key: str
    is_simulated: bool
    filename: str
    markdown: str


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


def _summary(exp: ExperimentOut, r: results.ResultsOut | None) -> ExperimentSummary:
    m = exp.preregistration.document.primary_metric
    planned = exp.preregistration.planned_sample_size
    status_headline = {"draft": "Draft: pre-registration not locked",
                       "locked": "Locked: not started"}  # fmt: skip
    return ExperimentSummary(
        key=exp.key, name=exp.name, is_simulated=exp.is_simulated, created_at=exp.created_at,
        status=exp.status,
        primary_metric=PrimaryMetricSummary(key=m.key, type=m.type, direction=m.direction),
        amended=bool(exp.preregistration.amendments),
        n_units=r.n_units if r else None,
        planned_units=planned["total_units"] if planned else None,
        progress=r.progress if r else None,
        days_running=r.days_running if r else None,
        verdict=r.verdict if r else "not_started",
        verdict_variant=r.verdict_variant if r else None,
        headline=r.headline if r else status_headline.get(exp.status, "Not started"),
    )  # fmt: skip


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> Any:
        pool: ConnectionPool[Any] = ConnectionPool(
            settings.database_url, min_size=1, max_size=5, kwargs={"autocommit": True}, open=False
        )
        pool.open(wait=True)
        app.state.pool = pool
        try:
            yield
        finally:
            pool.close()

    app = FastAPI(title="ExperimentLab API", version="0.4.0", lifespan=lifespan)
    app.state.settings = settings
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

    @app.exception_handler(store.ConflictError)
    async def _conflict(_: Request, exc: store.ConflictError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.get("/health")
    def health(conn: Conn) -> dict[str, str]:
        conn.execute("select 1")
        return {"status": "ok"}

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
    def list_experiments(conn: Conn, duck: Duck) -> list[ExperimentSummary]:
        """Every experiment with its quick verdict. Listing doesn't log a result view: for a
        fixed-horizon experiment still collecting, the verdict is "keep running" and no
        effect is shown, so there is nothing to peek at."""
        out = []
        for key in store.list_experiment_keys(conn):
            exp = store.get_experiment(conn, key)
            if exp.status in ("draft", "locked"):
                out.append(_summary(exp, None))
                continue
            try:
                out.append(_summary(exp, _results(conn, duck, exp, record=False)))
            except analytics.AggregationError as e:
                # One broken experiment must not hide the others.
                out.append(_summary(exp, None).model_copy(
                    update={"verdict": "error", "headline": f"Results can't be computed: {e}"}
                ))  # fmt: skip
        return out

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
        exp = store.get_experiment(conn, key)
        r = _results(conn, duck, exp, record=True)
        return MemoOut(
            experiment_key=key, is_simulated=exp.is_simulated,
            filename=f"decision-memo-{key}{'-SIMULATED' if exp.is_simulated else ''}.md",
            markdown=render_memo(exp, r),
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
