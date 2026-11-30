# ExperimentLab

An experimentation platform for AI features: every variant is measured on user behavior,
quality, latency and cost, and offline evals are linked to online A/B results. Product
spec: [`docs/spec.md`](docs/spec.md). Design: [`docs/design.md`](docs/design.md).
Decisions: [`docs/decisions.md`](docs/decisions.md). Contributor guide: [`CLAUDE.md`](CLAUDE.md).

## Run locally

1. Open **Docker Desktop** and wait until it says it's running.
2. From the repository root, run:

   ```bash
   make dev
   ```

Then open <http://localhost:5174/app>. Ctrl+C stops everything.

`make dev` starts Postgres in Docker, applies migrations, seeds three **Simulated** example
experiments (skipping ones that exist), and runs the API (port 8000, auto-reload) and the
dashboard (port 5174) with their logs combined. The first run also creates `.env` from
`.env.example` and installs dependencies; it needs [uv](https://docs.astral.sh/uv/) and
Node.js. If Docker isn't running or a port is taken, it says what to do in one sentence.

**No setup needed to try it.** With no admin token, the dashboard runs in **sandbox mode**:
you can create, save, lock and run experiments in a personal sandbox. They're labeled
Sandbox and Simulated, private to that browser, receive no real traffic, and expire after
24 hours. The admin token (`EXPERIMENTLAB_ADMIN_TOKEN` in `.env`, pasted into Settings) is
only for real experiments.

The footer shows whether the API, the database and AI are working; hover over one for the
fix. AI needs `GROQ_API_KEY` or `GEMINI_API_KEY` in `.env` (free tiers).

`make dev` always uses the local Docker database. Its data stays in the
`experimentlab-pgdata` volume across restarts; `docker compose down -v` deletes it.

## Tests

See the Commands section of [`CLAUDE.md`](CLAUDE.md): `cd api && uv run pytest`,
`cd web && npm run check`, `cd web && npm run e2e`.
