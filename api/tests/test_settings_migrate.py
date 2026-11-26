from __future__ import annotations

import pytest

from app import migrate
from app.settings import Settings


def test_settings_validation() -> None:
    with pytest.raises(ValueError):
        Settings(database_url="")
    with pytest.raises(ValueError):
        Settings(database_url="postgresql://x", admin_token="too-short")
    s = Settings(database_url="postgresql://user:secret@host/db", admin_token="t" * 32)
    assert "secret" not in repr(s)
    assert "t" * 32 not in repr(s)


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        Settings.from_env()
    monkeypatch.setenv("DATABASE_URL", "postgresql://h/db")
    monkeypatch.setenv("EXPERIMENTLAB_ADMIN_TOKEN", "")
    assert Settings.from_env().admin_token is None
    monkeypatch.setenv("EXPERIMENTLAB_ADMIN_TOKEN", "k" * 40)
    assert Settings.from_env().admin_token == "k" * 40


@pytest.mark.db
def test_migrations_are_idempotent(
    database_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert migrate.apply_migrations(database_url) == []
    monkeypatch.setenv("DATABASE_URL", database_url)
    migrate.main()
    assert "applied 0 migration(s): none" in capsys.readouterr().out
