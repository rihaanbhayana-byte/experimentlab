"""Fail fast on a bad DATABASE_URL (D-056).

Without this, a placeholder URL or a stopped database surfaces as a 30 s pool timeout, or
as every dashboard request failing. `check_database` runs once when the API starts from
the environment (and before migrations or seeding) and stops with one clear message
saying what is wrong and what to run. Messages name the host, port and database, and
never contain the password.
"""

from __future__ import annotations

import psycopg
from psycopg.conninfo import conninfo_to_dict

# Hosts and names from .env.example and common templates: never a real database.
PLACEHOLDER_HOSTS = frozenset({"host", "hostname", "your-host", "your_host", "db-host"})
PLACEHOLDER_DBNAMES = frozenset({"dbname", "database", "your-db", "your_db"})
CONNECT_TIMEOUT_S = 3

START_DB = "Start the local database from the repository root: docker compose up -d --wait"
MIGRATE = "Apply migrations from api/: uv run --env-file ../.env python -m app.migrate"


class DatabaseConfigError(RuntimeError):
    """DATABASE_URL can't be used. The message is safe to show: no credentials."""


def _parts(url: str) -> dict[str, str]:
    try:
        return {k: str(v) for k, v in conninfo_to_dict(url).items()}
    except psycopg.ProgrammingError as e:
        raise DatabaseConfigError(f"DATABASE_URL is not a valid Postgres URL ({e}).") from None


def where(url: str) -> str:
    """host:port/dbname, for messages. Never includes the user or password."""
    p = _parts(url)
    return f"{p.get('host', 'localhost')}:{p.get('port', '5432')}/{p.get('dbname', '')}"


def check_url(url: str) -> None:
    """Rejects a missing or placeholder URL before any connection attempt."""
    if not url:
        raise DatabaseConfigError("DATABASE_URL is not set. Copy .env.example to .env.")
    p = _parts(url)
    host, dbname = p.get("host", "").lower(), p.get("dbname", "").lower()
    if host in PLACEHOLDER_HOSTS or dbname in PLACEHOLDER_DBNAMES or "<" in url:
        raise DatabaseConfigError(
            f"DATABASE_URL in .env is still the placeholder (host {p.get('host', '?')!r}, "
            f"database {p.get('dbname', '?')!r}). For local development use "
            "postgresql://experimentlab:experimentlab@localhost:5432/experimentlab "
            f"and {START_DB[0].lower()}{START_DB[1:]}"
        )


def check_database(url: str, *, require_migrations: bool = True) -> None:
    """Rejects a placeholder URL, an unreachable database and (optionally) one that has
    no migrations applied. Raises DatabaseConfigError with what to do next."""
    check_url(url)
    try:
        with psycopg.connect(url, connect_timeout=CONNECT_TIMEOUT_S, autocommit=True) as c:
            if require_migrations:
                row = c.execute("select to_regclass('public.schema_migrations')").fetchone()
                if row is None or row[0] is None:
                    raise DatabaseConfigError(
                        f"The database at {where(url)} has no ExperimentLab tables. {MIGRATE}"
                    )
    except psycopg.OperationalError as e:
        # libpq lists every address it tried; the last cause is the useful part.
        last = (str(e).strip().splitlines() or ["no reason given"])[-1]
        reason = last.rsplit("failed: ", 1)[-1].strip() or last
        raise DatabaseConfigError(
            f"Can't reach Postgres at {where(url)}: {reason}. {START_DB}, "
            "or fix DATABASE_URL in .env."
        ) from None
