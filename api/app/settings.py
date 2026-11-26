"""Runtime settings, read from environment variables (see .env.example). Never logged."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

MIN_ADMIN_TOKEN_LENGTH = 32


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    # Bearer token for write endpoints. None disables writes (they return 503).
    admin_token: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not self.database_url:
            raise ValueError("DATABASE_URL is required")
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
        return cls(database_url=url, admin_token=token)
