# ExperimentLab

An experimentation platform for AI features: every variant is measured on user behavior,
quality, latency and cost, and offline evals are linked to online A/B results. Product
spec: [`docs/spec.md`](docs/spec.md). Design: [`docs/design.md`](docs/design.md).
Decisions: [`docs/decisions.md`](docs/decisions.md). Contributor guide: [`CLAUDE.md`](CLAUDE.md).

## Run locally

Needs Docker Desktop (running), [uv](https://docs.astral.sh/uv/) and Node.js.

**Every time**, from the repository root, in two terminals:

```bash
# 1. Database + API (http://localhost:8000), auto-reloads on code changes
docker compose up -d --wait && cd api && uv run --env-file ../.env python -m app.migrate && uv run --env-file ../.env uvicorn app.main:create_app --factory --reload --port 8000
```

```bash
# 2. Dashboard (http://localhost:5174/app)
cd web && npm run dev -- --port 5174
```

Then open <http://localhost:5174/app>.

**First time only**, before the two commands above:

```bash
cp .env.example .env    # then set DATABASE_URL (below) and EXPERIMENTLAB_DASHBOARD_ORIGIN=http://localhost:5174
(cd api && uv sync) && (cd web && npm install)
docker compose up -d --wait
cd api && uv run --env-file ../.env python -m app.migrate && uv run --env-file ../.env python -m scripts.seed_demo
```

`DATABASE_URL` for the local Docker database (from `docker-compose.yml`; it only listens
on 127.0.0.1):

```
DATABASE_URL=postgresql://experimentlab:experimentlab@localhost:5432/experimentlab
```

The seed adds three **Simulated** example experiments so the Overview and Experiments
pages have content; it skips experiments that already exist. Data stays in the
`experimentlab-pgdata` Docker volume across restarts. To stop the database:
`docker compose down` (add `-v` to delete its data).

If the API can't use the database (a placeholder `DATABASE_URL`, Postgres not running,
or migrations not applied) it stops at startup with one line saying what to run.

Writes in the dashboard (creating, locking, starting experiments) need
`EXPERIMENTLAB_ADMIN_TOKEN` in `.env` (at least 32 characters), pasted into Settings.

## Tests

See the Commands section of [`CLAUDE.md`](CLAUDE.md): `cd api && uv run pytest`,
`cd web && npm run check`, `cd web && npm run e2e`.
