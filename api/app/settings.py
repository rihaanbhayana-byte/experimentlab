"""Runtime settings, read from environment variables (see .env.example). Never logged."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

MIN_ADMIN_TOKEN_LENGTH = 32
# The Vite dev server. D-014: each origin is listed explicitly; there is no wildcard.
DEFAULT_DASHBOARD_ORIGIN = "http://localhost:5173"


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    # Bearer token for write endpoints. None disables writes (they return 503).
    admin_token: str | None = field(default=None, repr=False)
    # Browser origins allowed to call the API (CORS): the dashboard only (D-014).
    dashboard_origins: tuple[str, ...] = (DEFAULT_DASHBOARD_ORIGIN,)

    def __post_init__(self) -> None:
        if not self.database_url:
            raise ValueError("DATABASE_URL is required")
        for origin in self.dashboard_origins:
            if "*" in origin or not origin.startswith(("http://", "https://")):
                raise ValueError(f"dashboard origin must be an explicit http(s) origin: {origin!r}")
            if origin.endswith("/"):
                raise ValueError(f"dashboard origin must not end with '/': {origin!r}")
        if self.admin_token is not None and len(self.admin_token) < MIN_ADMIN_TOKEN_LENGTH:
            raise ValueError(
                f"EXPERIMENTLAB_ADMIN_TOKEN must be at least {MIN_ADMIN_TOKEN_LENGTH} characters"
            )

    @classmethod
    def from_env(cls) -> Settings:
        url = os.environ.get("DATABASE_URL", "")
        if not url:
            raise RuntimeError("DATABASE_URL is not set (copy .env.example to .env)")
        token = os.environ.get("EXPERIMENTLAB_ADMIN_TOKEN") or None
        raw = os.environ.get("EXPERIMENTLAB_DASHBOARD_ORIGIN") or DEFAULT_DASHBOARD_ORIGIN
        origins = tuple(o.strip() for o in raw.split(",") if o.strip())
        return cls(database_url=url, admin_token=token, dashboard_origins=origins)
