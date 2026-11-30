"""Fail fast on a bad DATABASE_URL (D-056): a placeholder URL, an unreachable database or
an unmigrated one stops the API at startup with one clear message, never the password."""

from __future__ import annotations

import socket
import time
import uuid
from typing import Any

import psycopg
import pytest

from app import db_check
from app.db_check import DatabaseConfigError, check_database, check_url, where
from app.main import create_app

EXAMPLE_URL = "postgresql://user:password@host/dbname?sslmode=require"  # .env.example


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_the_env_example_placeholder_is_rejected_without_connecting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_connect(*_: Any, **__: Any) -> None:
        raise AssertionError("must not try to connect to a placeholder")

    monkeypatch.setattr(db_check.psycopg, "connect", no_connect)
    with pytest.raises(DatabaseConfigError, match="still the placeholder") as e:
        check_database(EXAMPLE_URL)
    assert "'host'" in str(e.value) and "docker compose up -d --wait" in str(e.value)
    assert "password@" not in str(e.value)
    for bad in ("", "postgresql://u:p@your-host:5432/app", "postgresql://u:p@db.neon.tech/dbname",
                "postgresql://u:p@<host>/db"):  # fmt: skip
        with pytest.raises(DatabaseConfigError):
            check_url(bad)
    check_url("postgresql://u:p@localhost:5432/experimentlab")  # a real-looking URL passes


def test_an_unreachable_database_fails_fast_with_what_to_run() -> None:
    url = f"postgresql://someone:s3cret-pw@127.0.0.1:{_closed_port()}/experimentlab"
    t0 = time.monotonic()
    with pytest.raises(DatabaseConfigError) as e:
        check_database(url)
    assert time.monotonic() - t0 < db_check.CONNECT_TIMEOUT_S + 2
    msg = str(e.value)
    assert msg.startswith("Can't reach Postgres at 127.0.0.1:")
    assert "docker compose up -d --wait" in msg and "DATABASE_URL" in msg
    assert "s3cret-pw" not in msg


def test_where_never_shows_credentials() -> None:
    assert where("postgresql://me:pw@db.example:6543/app") == "db.example:6543/app"


def test_the_api_refuses_to_start_from_a_placeholder_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """`uvicorn app.main:create_app --factory` exits with the message, not a traceback."""
    monkeypatch.setenv("DATABASE_URL", EXAMPLE_URL)
    with pytest.raises(SystemExit) as e:
        create_app()
    assert str(e.value).startswith("ExperimentLab API can't start: DATABASE_URL in .env is still")

    monkeypatch.setenv("DATABASE_URL", f"postgresql://u:pw@127.0.0.1:{_closed_port()}/x")
    with pytest.raises(SystemExit, match="Can't reach Postgres"):
        create_app()


@pytest.mark.db
def test_a_reachable_database_needs_migrations(database_url: str) -> None:
    check_database(database_url)  # the test database is migrated
    name = f"empty_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(database_url, autocommit=True) as c:
        c.execute(f"create database {name}")  # type: ignore[arg-type]
    try:
        empty = database_url.rsplit("/", 1)[0] + f"/{name}"
        with pytest.raises(DatabaseConfigError, match=r"no ExperimentLab tables.*app\.migrate"):
            check_database(empty)
        check_database(empty, require_migrations=False)  # what `app.migrate` checks
    finally:
        with psycopg.connect(database_url, autocommit=True) as c:
            c.execute(f"drop database {name}")  # type: ignore[arg-type]
