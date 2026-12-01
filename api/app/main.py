"""FastAPI app. Run from /api:

    uv run --env-file ../.env uvicorn app.main:create_app --factory --reload

Write endpoints require `Authorization: Bearer $EXPERIMENTLAB_ADMIN_TOKEN`. Reads are
public: the SDK needs config, and pre-registrations are meant to be transparent.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import math
import secrets
import threading
import time
import uuid
from collections import deque
from collections.abc import Iterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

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
    SandboxOut,
)
from app.settings import Settings
from app.summary_cache import Entry, SummaryCache, code_revision
from assignment import Variant

log = logging.getLogger(__name__)
ExperimentKeyPath = Annotated[str, Path(pattern=EXPERIMENT_KEY_PATTERN)]


def get_conn(request: Request) -> Iterator[store.Connection]:
    pool: ConnectionPool[Any] = request.app.state.pool
    with pool.connection() as conn:
        yield conn


Conn = Annotated[store.Connection, Depends(get_conn)]


SANDBOX_GONE = "sandbox expired or unknown"
SANDBOX_ONLY_OWNER = (
    "Not available in a sandbox: the AI reviewer and recording a decision need the admin "
    "token (Settings)."
)


def _scheme(authorization: str | None) -> tuple[str, str]:
    scheme, _, supplied = (authorization or "").partition(" ")
    return scheme.lower(), supplied.strip()


def _token_sha256(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def require_admin(request: Request, authorization: Annotated[str | None, Header()] = None) -> None:
    token: str | None = request.app.state.settings.admin_token
    if _scheme(authorization)[0] == "visitor":
        raise HTTPException(status.HTTP_403_FORBIDDEN, SANDBOX_ONLY_OWNER)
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


@dataclass(frozen=True)
class Actor:
    """Who is calling (design.md §7.2): the owner (admin token), a sandbox (visitor token)
    or anonymous. Lists and per-experiment access are filtered by it, in SQL."""

    kind: Literal["owner", "visitor", "anonymous"]
    workspace: uuid.UUID | None = None

    @property
    def workspaces(self) -> list[uuid.UUID]:
        """Workspaces whose experiments this actor sees in lists: the owner workspace
        (including the seeded examples), plus a visitor's own sandbox."""
        if self.kind == "visitor" and self.workspace is not None:
            return [store.OWNER_WORKSPACE, self.workspace]
        return [store.OWNER_WORKSPACE]


def get_actor(
    request: Request, conn: Conn, authorization: Annotated[str | None, Header()] = None
) -> Actor:
    """A valid admin token is the owner; anything else on Bearer reads as anonymous (writes
    then fail in require_admin, as before). An unknown or expired sandbox token is a 401
    with SANDBOX_GONE, so the dashboard can start a new sandbox."""
    scheme, supplied = _scheme(authorization)
    if scheme == "bearer":
        token: str | None = request.app.state.settings.admin_token
        if token is not None and hmac.compare_digest(supplied.encode(), token.encode()):
            return Actor("owner")
        return Actor("anonymous")
    if scheme == "visitor":
        found = store.find_sandbox(conn, _token_sha256(supplied)) if supplied else None
        if found is None or found[1] <= datetime.now(UTC):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, SANDBOX_GONE)
        return Actor("visitor", found[0])
    return Actor("anonymous")


ActorDep = Annotated[Actor, Depends(get_actor)]


def readable_key(key: ExperimentKeyPath, conn: Conn, actor: ActorDep) -> str:
    """The experiment, if this actor may see it. Another sandbox's experiment is a 404, as
    if it didn't exist. The owner can open any experiment by key."""
    ws = store.experiment_workspace(conn, key)
    if actor.kind != "owner" and ws not in actor.workspaces:
        raise store.NotFoundError(f"experiment {key!r} not found")
    return key


def writable_key(
    request: Request,
    key: ExperimentKeyPath,
    conn: Conn,
    actor: ActorDep,
    authorization: Annotated[str | None, Header()] = None,
) -> str:
    """The experiment, if this actor may change it: the owner changes owner-workspace
    experiments, a sandbox only its own. Anonymous callers get the admin-token error."""
    if actor.kind == "anonymous":
        require_admin(request, authorization)  # raises 401 or 503
    ws = store.experiment_workspace(conn, readable_key(key, conn, actor))
    if actor.kind == "owner" and ws != store.OWNER_WORKSPACE:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "This experiment is in a personal sandbox; only that "
            "browser can change it.",
        )  # fmt: skip
    if actor.kind == "visitor" and ws != actor.workspace:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "This is a shared example, so it can't be changed. "
            "Create your own experiment: it saves to your sandbox.",
        )  # fmt: skip
    return key


def require_writer(
    request: Request, actor: ActorDep, authorization: Annotated[str | None, Header()] = None
) -> Actor:
    """The owner or a sandbox. Anonymous callers get the admin-token error (401 or 503)
    before the request body is validated, as before sandboxes."""
    if actor.kind == "anonymous":
        require_admin(request, authorization)
    return actor


Writer = Annotated[Actor, Depends(require_writer)]
ReadableKey = Annotated[str, Depends(readable_key)]
WritableKey = Annotated[str, Depends(writable_key)]


class SandboxRateLimit:
    """At most `per_hour` new sandboxes per client address and `total_per_hour` for
    everyone, held in memory only (addresses are never stored or logged). The total cap
    matters behind a proxy, where the client address comes from a header a client could
    forge (D-061)."""

    def __init__(self, per_hour: int, total_per_hour: int = 300) -> None:
        self.per_hour = per_hour
        self.total_per_hour = total_per_hour
        self._seen: dict[str, deque[float]] = {}
        self._all: deque[float] = deque()
        self._lock = threading.Lock()

    def allow(self, client: str) -> bool:
        now = time.monotonic()
        with self._lock:
            while self._all and now - self._all[0] > 3600:
                self._all.popleft()
            for key in [k for k, q in self._seen.items() if not q or now - q[-1] > 3600]:
                del self._seen[key]  # forget idle addresses, so the map can't grow forever
            q = self._seen.setdefault(client, deque())
            while q and now - q[0] > 3600:
                q.popleft()
            if len(q) >= self.per_hour or len(self._all) >= self.total_per_hour:
                return False
            q.append(now)
            self._all.append(now)
            return True


def get_duck(request: Request) -> Iterator[duckdb.DuckDBPyConnection]:
    """DuckDB with the Postgres tables attached read-only (D-020), one per request."""
    con = request.app.state.duck.cursor()
    try:
        yield con
    finally:
        con.close()


Duck = Annotated[duckdb.DuckDBPyConnection, Depends(get_duck)]


class LazyDuck:
    """Attaches DuckDB only when first needed (D-049): list pages served from the summary
    cache skip the ~50-80 ms attach entirely."""

    def __init__(self, shared: analytics.SharedPostgres) -> None:
        self._shared = shared
        self._con: duckdb.DuckDBPyConnection | None = None

    def get(self) -> duckdb.DuckDBPyConnection:
        if self._con is None:
            self._con = self._shared.cursor()
        return self._con

    def close(self) -> None:
        if self._con is not None:
            self._con.close()


def get_lazy_duck(request: Request) -> Iterator[LazyDuck]:
    lazy = LazyDuck(request.app.state.duck)
    try:
        yield lazy
    finally:
        lazy.close()


Lazy = Annotated[LazyDuck, Depends(get_lazy_duck)]

# Bumped when the dashboard starts needing new API routes. The dashboard compares it with
# its own REQUIRED_API_REVISION (web/src/api/compat.ts; kept equal by a test) to detect an
# API process still running old code (D-049). 2 = design v2 (/overview, /activity);
# 3 = sandboxes (POST /visitor) and /health database and AI status; 4 = the Playground.
API_REVISION = 4
API_VERSION = "0.6.0"
PURGE_EVERY_S = 600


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
        key=exp.key, name=exp.name, is_simulated=exp.is_simulated, is_sandbox=exp.is_sandbox,
        created_at=exp.created_at,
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
        try:
            settings = Settings.from_env()
        except ValueError as e:  # e.g. production settings that would be unsafe in public
            raise SystemExit(f"ExperimentLab API can't start: {e}") from None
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
        _purge()
        _load_saved_summaries()
        if settings.warm_summary_cache:
            # One thread, lists first: the Playground warms only after the list pages are
            # fast, so the two never compete for the (free-tier) CPU at startup.
            def _warm() -> None:
                _warm_summaries()
                _warm_playground()

            threading.Thread(target=_warm, name="warm-caches", daemon=True).start()
        try:
            yield
        finally:
            app.state.duck.close()
            pool.close()

    app = FastAPI(title="ExperimentLab API", version=API_VERSION, lifespan=lifespan, debug=False)
    app.state.settings = settings
    revision = code_revision()

    def _save_summary(key: str, entry: Entry) -> None:
        with app.state.pool.connection(timeout=5) as c:
            store.save_summary(c, key, entry.fingerprint, revision,
                               entry.summary.model_dump(mode="json"), entry.data_start)  # fmt: skip

    def _load_saved_summaries() -> None:
        """Before serving (D-063): yesterday's summaries make the first list page after a
        cold start instant. One query; unchanged experiments are then cache hits."""
        try:
            with app.state.pool.connection(timeout=10) as c:
                rows = store.saved_summaries(c, revision)
            n = app.state.summary_cache.load(
                (key, Entry(fp, ExperimentSummary.model_validate(s), start))
                for key, fp, s, start in rows
            )
            log.info("loaded %d saved summaries", n)
        except Exception:  # an empty cache only means the first load computes
            log.warning("loading saved summaries failed", exc_info=True)

    app.state.summary_cache = SummaryCache(persist=_save_summary)
    app.state.duck = analytics.SharedPostgres(settings.database_url)
    app.state.sandbox_rate = SandboxRateLimit(
        settings.sandboxes_per_hour, settings.sandboxes_per_hour_total
    )
    app.state.last_purge = 0.0

    def _purge() -> None:
        """Delete expired sandboxes (design.md §7.4). Free hosting has no cron, so this runs
        at startup and, at most every PURGE_EVERY_S, when a new sandbox is made."""
        app.state.last_purge = time.monotonic()
        try:
            with app.state.pool.connection() as c:
                n = store.purge_expired_sandboxes(c)
            if n:
                log.info("purged %d expired sandbox(es)", n)
        except Exception:  # never block startup or a visitor on housekeeping
            log.exception("purging expired sandboxes failed")

    def _warm_playground() -> None:
        from app import playground

        for sid in playground.SCENARIOS:
            try:
                playground.engine(sid).warm()
            except Exception:
                log.exception("warming the playground failed for %s", sid)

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

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        """Anything unhandled: logged in full on the server, never shown to the client (no
        stack traces, paths or SQL in responses, D-061)."""
        log.error("unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
        return JSONResponse({"detail": "Something went wrong on the server."}, status_code=500)

    @app.exception_handler(store.ConflictError)
    async def _conflict(_: Request, exc: store.ConflictError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.get("/health")
    def health() -> dict[str, Any]:
        """Liveness, the API's version and revision (so the dashboard can tell a stale API
        process from a missing route, D-049), and whether the database answers and an AI
        provider is configured, for the dashboard's status footer. Never calls an LLM."""
        try:
            with app.state.pool.connection(timeout=2) as c:
                c.execute("select 1")
            database = "ok"
        except Exception:
            database = "unreachable"
        names = [str(getattr(p, "name", type(p).__name__)) for p in analyst_providers]
        return {
            "status": "ok", "version": API_VERSION, "api_revision": API_REVISION,
            "database": database, "ai": {"configured": bool(names), "providers": names},
        }  # fmt: skip

    @app.post("/visitor", status_code=201)
    def create_visitor(request: Request, conn: Conn) -> SandboxOut:
        """A new personal sandbox (design.md §7). The token is returned once; only its
        SHA-256 is stored. No login, cookie, email or address is stored."""
        client = request.client.host if request.client else "unknown"
        if not app.state.sandbox_rate.allow(client):
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS, "Too many new sandboxes from this address; "
                "try again in an hour.",
            )  # fmt: skip
        if time.monotonic() - app.state.last_purge > PURGE_EVERY_S:
            _purge()
        token = secrets.token_urlsafe(32)
        expires = datetime.now(UTC) + timedelta(hours=settings.sandbox_hours)
        store.create_sandbox(conn, _token_sha256(token), expires)
        return SandboxOut(token=token, expires_at=expires, max_experiments=store.SANDBOX_LIMIT)

    @app.post("/experiments", status_code=201, dependencies=[Depends(require_writer)])
    def create_experiment(body: ExperimentCreate, conn: Conn, actor: ActorDep) -> ExperimentOut:
        """The owner creates real experiments; a sandbox creates simulated ones in itself,
        with the key namespaced (`v<8 hex>-<key>`) so it never collides with others."""
        if actor.kind == "visitor":
            assert actor.workspace is not None
            prefix = f"v{actor.workspace.hex[:8]}-"
            room = 63 - len(prefix)
            if len(body.key) > room:
                raise store.UnprocessableError(f"key: in a sandbox, keys can be at most {room} "
                                               "characters")  # fmt: skip
            data = body.model_copy(update={"key": prefix + body.key, "is_simulated": True})
            return store.create_experiment(conn, data, workspace_id=actor.workspace)
        return store.create_experiment(conn, body)  # the owner (require_writer)

    @app.get("/experiments/{key}")
    def get_experiment(key: ReadableKey, conn: Conn) -> ExperimentOut:
        return store.get_experiment(conn, key)

    @app.put("/experiments/{key}/preregistration")
    def update_draft(key: WritableKey, body: PreRegistration, conn: Conn) -> ExperimentOut:
        return store.update_draft(conn, key, body)

    @app.post("/experiments/{key}/preregistration/lock")
    def lock(key: WritableKey, conn: Conn) -> ExperimentOut:
        return store.lock(conn, key)

    @app.post("/experiments/{key}/preregistration/amendments", status_code=201)
    def add_amendment(key: WritableKey, body: AmendmentCreate, conn: Conn) -> ExperimentOut:
        return store.add_amendment(conn, key, body)

    @app.post("/experiments/{key}/start")
    def start(key: WritableKey, conn: Conn) -> ExperimentOut:
        return store.start(conn, key)

    @app.post("/experiments/{key}/stop")
    def stop(key: WritableKey, conn: Conn) -> ExperimentOut:
        return store.stop(conn, key)

    @app.get("/experiments/{key}/config")
    def get_config(key: ReadableKey, conn: Conn) -> ConfigOut:
        return store.get_config(conn, key)

    @app.get("/experiments")
    def list_experiments(conn: Conn, duck: Lazy, actor: ActorDep) -> list[ExperimentSummary]:
        """Every experiment with its quick verdict. Listing doesn't log a result view: for a
        fixed-horizon experiment still collecting, the verdict is "keep running" and no
        effect is shown, so there is nothing to peek at."""
        return _summaries(conn, duck, actor)

    @app.get("/overview")
    def get_overview(conn: Conn, duck: Lazy, actor: ActorDep) -> OverviewOut:
        """KPI counts and the "needs your attention" list for the dashboard (D-048).
        Counting and ranking only; no statistics. Like the list, it logs no result view."""
        summaries = _summaries(conn, duck, actor)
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
        conn: Conn, actor: ActorDep, limit: Annotated[int, Query(ge=1, le=100)] = 20
    ) -> list[ActivityItem]:
        """Recent locks, starts, stops, conclusions and amendments, newest first."""
        return store.list_activity(conn, limit, actor.workspaces)

    def _summaries(
        conn: store.Connection, duck: LazyDuck, actor: Actor | None = None
    ) -> list[ExperimentSummary]:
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
            store.list_fingerprints(conn, actor.workspaces if actor else None),
            compute, datetime.now(UTC),
            cacheable=lambda s: s.verdict != "error",
        )  # fmt: skip

    def _warm_summaries() -> None:
        """Startup warm-up: one pass over every experiment fills the summary cache."""
        try:
            with app.state.pool.connection() as conn:
                duck = LazyDuck(app.state.duck)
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
    def get_results(key: ReadableKey, conn: Conn, duck: Duck) -> results.ResultsOut:
        """Results with trust checks and verdict. Viewing a running experiment's results is
        logged as a look (D-025)."""
        return _results(conn, duck, store.get_experiment(conn, key), record=True)

    @app.get("/experiments/{key}/memo")
    def get_memo(key: ReadableKey, conn: Conn, duck: Duck) -> MemoOut:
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
        key: ReadableKey, conn: Conn, duck: Duck, body: CritiqueRequest | None = None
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
    def analyst_analysis(key: ReadableKey, conn: Conn, duck: Duck) -> AnalystRunOut:
        """Results analysis arguing the case against launching (running or stopped)."""
        exp = store.get_experiment(conn, key)
        if exp.status not in ("running", "stopped"):
            raise store.ConflictError(
                f"results analysis needs a running or stopped experiment (status: {exp.status})"
            )
        return _store_run(conn, "analysis", _tool_context(conn, duck, exp))

    @app.get("/experiments/{key}/analyst/latest")
    def analyst_latest(key: ReadableKey, job: AnalystJob, conn: Conn) -> AnalystRunOut | None:
        """The latest stored run, so viewing a page doesn't spend LLM quota."""
        return store.latest_analyst_run(conn, key, job)

    @app.post("/experiments/{key}/conclude", dependencies=[Admin])
    def conclude(key: WritableKey, body: ConcludeRequest, conn: Conn, duck: Duck) -> ExperimentOut:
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
    def list_offline_evals(key: ReadableKey, conn: Conn) -> list[OfflineEvalOut]:
        return store.list_offline_evals(conn, key)

    @app.post("/experiments/{key}/offline-evals", status_code=201)
    def add_offline_eval(key: WritableKey, body: OfflineEvalCreate, conn: Conn) -> OfflineEvalOut:
        return store.add_offline_eval(conn, key, body)

    @app.get("/offline-online")
    def offline_online(conn: Conn, duck: Duck, actor: ActorDep) -> CalibrationOut:
        """How well offline evals predicted online results on the primary metric, across
        every started experiment with offline evals (stats.offline_online_calibration)."""
        from stats.offline_online import offline_online_calibration

        rows: list[CalibrationRow] = []
        for key in store.list_experiment_keys(conn, actor.workspaces):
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

    from app.playground_routes import add_playground_routes

    add_playground_routes(app, analyst_providers)
    return app
