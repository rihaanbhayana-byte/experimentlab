"""Production safety (D-061): settings that would be unsafe in public stop the API at
startup, unexpected errors never leak details, and CORS allows the dashboard only."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import SandboxRateLimit, create_app
from app.settings import Settings

NEON = "postgresql://u:secretpw@ep-x.eu-central-1.aws.neon.tech/db?sslmode=require"
PAGES = "https://experimentlab.pages.dev"
TOKEN = "t" * 40


def prod(**kw: Any) -> Settings:
    base: dict[str, Any] = {"database_url": NEON, "admin_token": TOKEN,
                            "dashboard_origins": (PAGES,), "environment": "production"}  # fmt: skip
    return Settings(**{**base, **kw})


def test_valid_production_settings() -> None:
    assert prod().environment == "production"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"admin_token": None}, "EXPERIMENTLAB_ADMIN_TOKEN"),
        ({"dashboard_origins": ("http://experimentlab.pages.dev",)}, "https URL"),
        ({"dashboard_origins": ("https://localhost:5174",)}, "https URL"),
        ({"database_url": "postgresql://u:p@localhost:5432/db?sslmode=require"}, "local database"),
        ({"database_url": NEON.replace("?sslmode=require", "")}, "sslmode=require"),
    ],
)
def test_unsafe_production_settings_are_refused(change: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message) as e:
        prod(**change)
    assert "secretpw" not in str(e.value) and TOKEN not in str(e.value)


def test_development_settings_are_unchanged() -> None:
    assert Settings(database_url="postgresql://u:p@localhost/db").environment == "development"
    with pytest.raises(ValueError, match="EXPERIMENTLAB_ENV"):
        Settings(database_url="postgresql://u:p@localhost/db", environment="staging")


def test_create_app_exits_with_one_line_on_unsafe_production_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", NEON.replace("?sslmode=require", ""))
    monkeypatch.setenv("EXPERIMENTLAB_ENV", "production")
    monkeypatch.delenv("EXPERIMENTLAB_ADMIN_TOKEN", raising=False)
    with pytest.raises(SystemExit) as e:
        create_app()
    text = str(e.value)
    assert text.startswith("ExperimentLab API can't start: production settings:")
    assert "secretpw" not in text


def test_a_global_hourly_cap_on_new_sandboxes() -> None:
    limit = SandboxRateLimit(per_hour=2, total_per_hour=3)
    # Forged or rotating addresses can't get past the total.
    assert [limit.allow(f"10.0.0.{i}") for i in range(5)] == [True, True, True, False, False]
    assert limit.allow("10.0.0.1") is False


@pytest.fixture
def boom(database_url: str) -> Iterator[TestClient]:
    app = create_app(Settings(database_url=database_url, dashboard_origins=(PAGES,)))

    @app.get("/boom")
    def _boom() -> None:
        raise RuntimeError("secret detail: /Users/someone/app.py line 42 SELECT * FROM x")

    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.mark.db
def test_unexpected_errors_never_leak_details(boom: TestClient) -> None:
    r = boom.get("/boom")
    assert r.status_code == 500
    assert r.json() == {"detail": "Something went wrong on the server."}
    assert "secret detail" not in r.text and "Traceback" not in r.text


@pytest.mark.db
def test_cors_allows_only_the_dashboard_origin(boom: TestClient) -> None:
    ok = boom.get("/health", headers={"Origin": PAGES})
    assert ok.headers.get("access-control-allow-origin") == PAGES
    other = boom.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in other.headers
    pre = boom.options("/playground/runs", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})  # fmt: skip
    assert pre.status_code == 400
