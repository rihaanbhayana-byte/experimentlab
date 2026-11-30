"""Runtime settings, read from environment variables (see .env.example). Never logged."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit

MIN_ADMIN_TOKEN_LENGTH = 32
# The Vite dev server. D-014: each origin is listed explicitly; there is no wildcard.
DEFAULT_DASHBOARD_ORIGIN = "http://localhost:5173"
# Free-tier models (D-031). Override with GROQ_MODEL / GEMINI_MODEL.
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    # Bearer token for write endpoints. None disables writes (they return 503).
    admin_token: str | None = field(default=None, repr=False)
    # Browser origins allowed to call the API (CORS): the dashboard only (D-014).
    dashboard_origins: tuple[str, ...] = (DEFAULT_DASHBOARD_ORIGIN,)
    # AI analyst providers (D-031). A missing key skips that provider.
    groq_api_key: str | None = field(default=None, repr=False)
    gemini_api_key: str | None = field(default=None, repr=False)
    groq_model: str = DEFAULT_GROQ_MODEL
    gemini_model: str = DEFAULT_GEMINI_MODEL
    # Precompute list summaries in the background at startup, so the first dashboard load
    # after a restart is fast (D-049). On for real runs; tests construct Settings directly
    # and leave it off, so no background thread races the database.
    warm_summary_cache: bool = False
    # Personal sandboxes (D-050): lifetime, and new sandboxes per client address per hour.
    sandbox_hours: float = 24.0
    sandboxes_per_hour: int = 10
    sandboxes_per_hour_total: int = 300
    # Playground AI answers (D-058): live LLM runs per UTC day, for all visitors together
    # and per sandbox. Cached and recorded answers are free. Protects the ~10/day budget.
    playground_ai_per_day: int = 6
    playground_ai_per_sandbox: int = 3

    # "production" (EXPERIMENTLAB_ENV) refuses settings that would be unsafe in public.
    environment: str = "development"

    def __post_init__(self) -> None:
        if not self.database_url:
            raise ValueError("DATABASE_URL is required")
        if self.environment not in ("development", "production"):
            raise ValueError("EXPERIMENTLAB_ENV must be 'development' or 'production'")
        if self.environment == "production":
            self._check_production()
        for origin in self.dashboard_origins:
            if "*" in origin or not origin.startswith(("http://", "https://")):
                raise ValueError(f"dashboard origin must be an explicit http(s) origin: {origin!r}")
            if origin.endswith("/"):
                raise ValueError(f"dashboard origin must not end with '/': {origin!r}")
        if self.admin_token is not None and len(self.admin_token) < MIN_ADMIN_TOKEN_LENGTH:
            raise ValueError(
                f"EXPERIMENTLAB_ADMIN_TOKEN must be at least {MIN_ADMIN_TOKEN_LENGTH} characters"
            )

    def _check_production(self) -> None:
        """Public deploys (D-061): an admin token, the dashboard's https origin only, and a
        database reached over TLS. Messages never include the values."""
        problems = []
        if self.admin_token is None:
            problems.append("set EXPERIMENTLAB_ADMIN_TOKEN")
        for origin in self.dashboard_origins:
            host = urlsplit(origin).hostname or ""
            if not origin.startswith("https://") or host in ("localhost", "127.0.0.1"):
                problems.append("EXPERIMENTLAB_DASHBOARD_ORIGIN must be the dashboard's https URL")
        url = urlsplit(self.database_url)
        if (url.hostname or "") in ("localhost", "127.0.0.1", "::1"):
            problems.append("DATABASE_URL points at a local database")
        if "sslmode=require" not in url.query and "sslmode=verify-full" not in url.query:
            problems.append("DATABASE_URL must use sslmode=require (or verify-full)")
        if problems:
            raise ValueError("production settings: " + "; ".join(problems))

    @classmethod
    def from_env(cls) -> Settings:
        url = os.environ.get("DATABASE_URL", "")
        if not url:
            raise RuntimeError("DATABASE_URL is not set (copy .env.example to .env)")
        token = os.environ.get("EXPERIMENTLAB_ADMIN_TOKEN") or None
        raw = os.environ.get("EXPERIMENTLAB_DASHBOARD_ORIGIN") or DEFAULT_DASHBOARD_ORIGIN
        origins = tuple(o.strip() for o in raw.split(",") if o.strip())
        return cls(
            database_url=url,
            admin_token=token,
            dashboard_origins=origins,
            groq_api_key=os.environ.get("GROQ_API_KEY") or None,
            gemini_api_key=os.environ.get("GEMINI_API_KEY") or None,
            groq_model=os.environ.get("GROQ_MODEL") or DEFAULT_GROQ_MODEL,
            gemini_model=os.environ.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL,
            warm_summary_cache=os.environ.get("EXPERIMENTLAB_WARM_CACHE", "1") != "0",
            sandbox_hours=float(os.environ.get("EXPERIMENTLAB_SANDBOX_HOURS") or 24),
            playground_ai_per_day=int(os.environ.get("EXPERIMENTLAB_PLAYGROUND_AI_PER_DAY") or 6),
            environment=os.environ.get("EXPERIMENTLAB_ENV") or "development",
        )
