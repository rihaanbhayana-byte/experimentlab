"""Migrate or seed the PRODUCTION database (Neon), from your machine. D-061.

    make migrate-prod      # = uv run --env-file ../.env python -m scripts.prod migrate
    make seed-prod         # = uv run --env-file ../.env python -m scripts.prod seed

Reads PROD_DATABASE_URL (a line in your local, gitignored .env), never DATABASE_URL, so
the local Docker database and production can't be mixed up. Refuses local or non-TLS
URLs, shows only host/database (never the user or password) and asks before writing.
Seeding adds the three SIMULATED example experiments and skips any that exist.
"""

from __future__ import annotations

import os
import sys
from urllib.parse import urlsplit

import psycopg

from app.db_check import DatabaseConfigError, check_database, where
from app.migrate import apply_migrations

USAGE = "usage: python -m scripts.prod migrate|seed [--yes]"


def production_url() -> str:
    url = os.environ.get("PROD_DATABASE_URL", "").strip()
    if not url:
        sys.exit("PROD_DATABASE_URL is not set. Add it to .env (one line, from Neon's "
                 "dashboard: Connect -> connection string), then run this again.")  # fmt: skip
    parts = urlsplit(url)
    if (parts.hostname or "") in ("localhost", "127.0.0.1", "::1"):
        sys.exit("PROD_DATABASE_URL points at a local database; use the Neon connection string.")
    if "sslmode=require" not in parts.query and "sslmode=verify-full" not in parts.query:
        sys.exit("PROD_DATABASE_URL must end with ?sslmode=require (Neon's string includes it).")
    return url


def main(argv: list[str]) -> None:
    if not argv or argv[0] not in ("migrate", "seed"):
        sys.exit(USAGE)
    url = production_url()
    try:
        check_database(url, require_migrations=argv[0] == "seed")
    except DatabaseConfigError as e:
        sys.exit(f"Can't use the production database: {e}")
    target = where(url)
    if "--yes" not in argv:
        answer = input(f"{argv[0].capitalize()} the PRODUCTION database at {target}? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            sys.exit("Cancelled; nothing changed.")
    if argv[0] == "migrate":
        applied = apply_migrations(url)
        print(f"{target}: applied {len(applied)} migration(s): {', '.join(applied) or 'none'}")
    else:
        from scripts import seed_demo

        with psycopg.connect(url, autocommit=True) as conn:
            created = seed_demo.seed(conn)
        print(f"[Simulated] {target}: seeded {len(created)} example experiment(s)")


if __name__ == "__main__":  # pragma: no cover
    main(sys.argv[1:])
