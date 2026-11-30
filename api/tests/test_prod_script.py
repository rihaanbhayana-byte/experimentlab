"""scripts/prod.py refuses anything but a remote TLS database and asks before writing."""

from __future__ import annotations

import pytest

from scripts import prod


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("", "PROD_DATABASE_URL is not set"),
        ("postgresql://u:secretpw@localhost:5432/db?sslmode=require", "local database"),
        ("postgresql://u:secretpw@ep-x.neon.tech/db", "sslmode=require"),
    ],
)
def test_refuses_unsafe_urls(monkeypatch: pytest.MonkeyPatch, url: str, message: str) -> None:
    monkeypatch.setenv("PROD_DATABASE_URL", url)
    with pytest.raises(SystemExit) as e:
        prod.production_url()
    assert message in str(e.value) and "secretpw" not in str(e.value)


def test_never_falls_back_to_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PROD_DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@ep-x.neon.tech/db?sslmode=require")
    with pytest.raises(SystemExit, match="PROD_DATABASE_URL is not set"):
        prod.production_url()


def test_bad_command() -> None:
    with pytest.raises(SystemExit, match="usage"):
        prod.main(["drop"])


def test_cancel_changes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROD_DATABASE_URL", "postgresql://u:p@ep-x.neon.tech/db?sslmode=require")
    monkeypatch.setattr(prod, "check_database", lambda *a, **k: None)
    monkeypatch.setattr("builtins.input", lambda _: "n")
    called = []
    monkeypatch.setattr(prod, "apply_migrations", lambda url: called.append(url))
    with pytest.raises(SystemExit, match="Cancelled"):
        prod.main(["migrate"])
    assert called == []
