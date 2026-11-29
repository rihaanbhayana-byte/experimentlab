"""Record real API responses as dashboard test fixtures (web/src/test/fixtures/).

    uv run python -m scripts.record_web_fixtures            # needs Docker running

Starts a throwaway Postgres, applies migrations, seeds the three SIMULATED example
experiments (scripts/seed_demo.py) and saves the JSON the API returns for each path below.
The web tests then render exactly what the API sends (CLAUDE.md rule 1: the UI shows only
API numbers). Everything recorded is simulated data and labeled so by the API itself.
"""

from __future__ import annotations

import json
from pathlib import Path

import psycopg
from fastapi.testclient import TestClient
from testcontainers.community.postgres import PostgresContainer

from app.main import create_app
from app.migrate import apply_migrations
from app.settings import Settings
from scripts import seed_demo

OUT = Path(__file__).resolve().parents[2] / "web" / "src" / "test" / "fixtures"

# fixture file -> API path. Listing paths never log a result view (no peeking side effects).
FIXTURES = {
    "list.json": "/experiments",
    "overview.json": "/overview",
    "activity.json": "/activity?limit=8",
}


def main() -> None:
    with PostgresContainer("postgres:17-alpine", driver=None) as pg:
        url = pg.get_connection_url()
        apply_migrations(url)
        with psycopg.connect(url, autocommit=True) as conn:
            # Seeded relative to now, like `seed_demo`, so durations match a fresh demo.
            seed_demo.seed(conn, log=lambda _: None)
        app = create_app(Settings(database_url=url, admin_token=None))
        with TestClient(app) as client:
            for name, path in FIXTURES.items():
                res = client.get(path)
                res.raise_for_status()
                (OUT / name).write_text(json.dumps(res.json(), indent=2) + "\n")
                print(f"wrote {name} from {path}")


if __name__ == "__main__":
    main()
