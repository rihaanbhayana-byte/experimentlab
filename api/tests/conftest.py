"""Database fixtures: one throwaway postgres:17 container per test session (D-009).

Docker must be running for tests marked `db`. If it isn't, those tests error loudly at
fixture setup instead of being skipped. Fixtures are lazy, so `-m "not db"` never starts
a container.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.migrate import apply_migrations
from app.settings import Settings
from tests.factories import ADMIN_TOKEN

POSTGRES_IMAGE = "postgres:17-alpine"


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer(POSTGRES_IMAGE, driver=None) as pg:
        url = pg.get_connection_url()
        applied = apply_migrations(url)
        assert applied, "expected migrations to be applied to a fresh database"
        yield url


@pytest.fixture
def conn(database_url: str) -> Iterator[psycopg.Connection[Any]]:
    with psycopg.connect(database_url, autocommit=True) as c:
        yield c


@pytest.fixture(scope="session")
def client(database_url: str) -> Iterator[TestClient]:
    app = create_app(Settings(database_url=database_url, admin_token=ADMIN_TOKEN))
    with TestClient(app) as c:
        yield c
