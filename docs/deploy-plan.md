# Free deploy plan (Phase 6, part 1: one public link)

**Goal:** one link anyone can open, land on the page, press **Try it live** and play the Playground. No login, and nothing that needs a credit card.

**Status (2026-11-30):** "Before deploying" items 1–5 are done (D-061). Nothing is deployed yet. Every step that creates an account or pushes code is yours to approve. `wrangler deploy` and `wrangler login` stay off until you say so (CLAUDE.md).

## Shape

```
 visitor ──► https://<project>.vercel.app   (Vercel Hobby, D-062; was Cloudflare Pages: the built dashboard, static, global CDN)
                 │  fetch (CORS: only this origin)
                 ▼
             https://experimentlab-api.onrender.com   (Render free web service: FastAPI + DuckDB + stats)
                 │  TLS
                 ▼
             Neon free Postgres   (experiments, sandboxes, playground runs, answer cache)
                 ▲
             Groq → Gemini (free API keys, server-side only)
```

**The link you share is the Pages URL.** The landing page is static, so it loads instantly even while the API is asleep.

## Why these three (checked 2026-11-30)

| Piece | Choice | Free terms that matter | Card? |
|---|---|---|---|
| Database | **Neon** Free | Permanent free plan. 1 GB storage per project, 100 CU-hours a month, scales to zero after 5 min idle. | No ([pricing](https://neon.com/pricing), [limits FAQ](https://neon.com/faqs/free-plan-limits-and-quotas)) |
| API | **Render** free web service | 0.1 CPU / **512 MB RAM**. Sleeps after 15 min idle and **takes about 1 min to wake**. 750 instance-hours a month. Ephemeral disk (fine: we keep nothing on disk). | The docs don't require one. Without a card, going over the bandwidth or build-minute limits **suspends** the service instead of billing you ([docs](https://render.com/docs/free)). |
| Dashboard | **Cloudflare Pages** | Static hosting, no sleep. | No |

**Rejected:**
- **Koyeb:** now asks for a card ([FAQ](https://www.koyeb.com/docs/faqs/pricing)).
- **Hugging Face Spaces:** 2026 reports say free Docker Spaces now need PRO ([forum](https://discuss.huggingface.co/t/official-community-complaint-revert-free-cpu-basic-spaces-and-remove-anti-developer-sdk-restrictions/177703)).
- **Fly.io and Cloud Run:** both need a card.
- **Render's free Postgres:** it is deleted after 30 days.

## Before deploying (code changes, about half a day)

1. **Fit in 512 MB.** Measured locally, the API peaks at about **590 MB** once the three scenarios are loaded. The fix keeps the same engine:
   - Warm one scenario at a time.
   - Keep each scenario's per-day results (small pydantic objects).
   - Then close that scenario's in-memory DuckDB and drop the generated events.
   - If a day is ever missing, rebuild that scenario on demand.

   Target: under 350 MB at steady state. A test will measure peak memory.
2. **Waking the API.** Free Render sleeps, so the first visitor could wait about a minute. Two fixes:
   - The landing page pings `/health` as soon as it loads, so the API is usually awake by the time someone clicks.
   - Every request already shows "The server is waking up (about 30–60 s)" after 4 s (`useAsync` slow state). The Playground's first request gets a 70 s timeout instead of 10 s, so that wait doesn't show as an error.
   - **Your call:** an external pinger (for example cron-job.org every 10 min) would keep it awake. That's 744 h a month, inside 750. Render's terms don't forbid it outright, but it's the grey part of using a free tier.
3. **Production settings:**
   - `EXPERIMENTLAB_DASHBOARD_ORIGIN` set to the Pages URL.
   - `VITE_API_URL` set to the Render URL at build time.
   - `uvicorn` without `--reload`, with `--proxy-headers` so the per-address sandbox rate limit sees real client addresses behind Render's proxy.
   - `/health` used as Render's health check.
4. **Recorded fallback answers:** run `scripts/record_playground_answers.py` once (12 live AI calls, about a day's Groq budget). Until then, an over-quota trick request gets a clear "try again tomorrow".
5. **Public-launch checks:**
   - The admin token is set (a long random value) only in Render's environment.
   - Neon's URL uses `sslmode=require`.
   - No `.env` file anywhere in the build.
   - The landing footer states the anonymous-ID and simulated-data policy.
   - Errors show no stack traces.
   - The Playwright journey runs against the deployed URL.

## Deploy steps (you create the accounts; I prepare every file)

1. **Neon:**
   - Sign up (GitHub login) and create the project `experimentlab` in the region nearest Render's (e.g. US East or Frankfurt).
   - Copy the connection string into a **local** `.env` line only long enough to run `make migrate-prod` and `make seed-prod` (new targets), which apply migrations 001–007 and seed the 3 simulated examples.
2. **Render:**
   - Create a "Web Service" from the GitHub repo, using a `render.yaml` I'll add (root `api/`, build `pip install uv && uv sync --frozen`, start `uv run uvicorn app.main:create_app --factory --host 0.0.0.0 --port $PORT --proxy-headers`).
   - Paste the secrets into Render's environment: `DATABASE_URL`, `EXPERIMENTLAB_ADMIN_TOKEN`, `GROQ_API_KEY`, `GEMINI_API_KEY`, `EXPERIMENTLAB_DASHBOARD_ORIGIN`.
   - Secrets never go in the repo.
3. **Cloudflare Pages:** connect the repo (root `web/`, build `npm ci && npm run build`, output `dist`, env `VITE_API_URL`), plus a `_redirects` file for client-side routes (`/* /index.html 200`).
4. **Smoke test:**
   - Open the Pages URL in a private window and play a scenario through to the reveal.
   - Run `npm run e2e:prod` (a read-mostly Playwright run against the live URLs).
5. **Share** `https://<your-project>.pages.dev`. A custom domain is optional, free on Pages, and needs a domain you own.

## Later in Phase 6 (not part of the first link)

- **The live experiment on the landing page:**
  - the SDK on the landing page itself
  - the Cloudflare Worker ingest (`wrangler deploy`, with your go-ahead)
  - a public results page
- **Its privacy review.**
- **Copilot and the AI quota** for the main app (Part 4), and Part 2 (Experiments workspace).

## Risks

- **Cold start:** a visitor may wait up to a minute on the first click after the API has been idle. This is mitigated by the ping and the waking message, not eliminated.
- **AI budget:** about 6 live AI answers a day across all visitors. Cached and recorded answers cover the rest, labeled as such. Heavy traffic means more "Saved answer" and "Recorded answer" labels, never a bill.
- **Neon storage:** sandboxes are purged after 24 h. Playground runs are a few rows each, and generated events are never stored. 1 GB is ample.
- **Free-tier terms change:** each limit above was checked on 2026-11-30. Re-check before launch day.
