"""Apply SQL migrations in api/migrations in filename order, once each.

Run from /api:  uv run --env-file ../.env python -m app.migrate
"""

from __future__ import annotations

from pathlib import Path

import psycopg

from app.db_check import DatabaseConfigError, check_database
from app.settings import Settings

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
_ADVISORY_LOCK_ID = 7_274_801  # serializes concurrent migration runs


def apply_migrations(database_url: str, migrations_dir: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply pending migrations; returns the versions applied by this call."""
    applied_now: list[str] = []
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("select pg_advisory_lock(%s)", (_ADVISORY_LOCK_ID,))
        try:
            conn.execute(
                "create table if not exists schema_migrations ("
                " version text primary key,"
                " applied_at timestamptz not null default now())"
            )
            done = {row[0] for row in conn.execute("select version from schema_migrations")}
            for path in sorted(migrations_dir.glob("*.sql")):
                if path.stem in done:
                    continue
                with conn.transaction():
                    conn.execute(path.read_text(encoding="utf-8"))  # type: ignore[arg-type]
                    conn.execute(
                        "insert into schema_migrations (version) values (%s)", (path.stem,)
                    )
                applied_now.append(path.stem)
        finally:
            conn.execute("select pg_advisory_unlock(%s)", (_ADVISORY_LOCK_ID,))
    return applied_now


def main() -> None:
    url = Settings.from_env().database_url
    try:
        check_database(url, require_migrations=False)
    except DatabaseConfigError as e:
        raise SystemExit(f"Can't migrate: {e}") from None
    applied = apply_migrations(url)
    print(f"applied {len(applied)} migration(s): {', '.join(applied) or 'none'}")


if __name__ == "__main__":  # pragma: no cover
    main()
