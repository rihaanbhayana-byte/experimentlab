"""FastAPI app. Run from /api:

    uv run --env-file ../.env uvicorn app.main:create_app --factory --reload

Write endpoints require `Authorization: Bearer $EXPERIMENTLAB_ADMIN_TOKEN`. Reads are
public: the SDK needs config, and pre-registrations are meant to be transparent.
"""

from __future__ import annotations

import hmac
from collections.abc import Iterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg_pool import ConnectionPool

from app import store
from app.schemas import (
    EXPERIMENT_KEY_PATTERN,
    AmendmentCreate,
    ConfigOut,
    ExperimentCreate,
    ExperimentOut,
    PreRegistration,
)
from app.settings import Settings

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

    app = FastAPI(title="ExperimentLab API", version="0.2.0", lifespan=lifespan)
    app.state.settings = settings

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

    return app
