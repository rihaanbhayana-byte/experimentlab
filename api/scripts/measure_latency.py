"""Time every request the Overview and Experiments pages make, against a real local API.

    uv run python -m scripts.measure_latency            # needs Docker running

Starts a throwaway Postgres, applies migrations, seeds the three SIMULATED demo experiments,
runs the API under uvicorn on a free port, then times each request over HTTP: the first
(cold) call and the median of the next ten (warm). Then it adds one event to a running
experiment and times the next list call, to show the cost after invalidation.
"""

from __future__ import annotations

import os
import socket
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime

import httpx
import psycopg
from testcontainers.community.postgres import PostgresContainer

from app.migrate import apply_migrations
from scripts import seed_demo

# What each dashboard page requests on load (docs/design.md §5.2, §5.3).
PAGES = {
    "Overview": ["/health", "/overview", "/activity?limit=8"],
    "Experiments": ["/health", "/experiments"],
}
WARM_RUNS = 10


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _time(client: httpx.Client, path: str) -> float:
    t0 = time.perf_counter()
    r = client.get(path)
    r.raise_for_status()
    return (time.perf_counter() - t0) * 1000


def main() -> None:
    with PostgresContainer("postgres:17-alpine", driver=None) as pg:
        url = pg.get_connection_url()
        apply_migrations(url)
        with psycopg.connect(url, autocommit=True) as conn:
            seed_demo.seed(conn, log=lambda _: None)
        port = _free_port()
        env = {**os.environ, "DATABASE_URL": url}
        env.pop("EXPERIMENTLAB_ADMIN_TOKEN", None)
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:create_app", "--factory",
             "--port", str(port), "--log-level", "warning"],
            env=env,
        )  # fmt: skip
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=30) as client:
                for _ in range(100):
                    try:
                        client.get("/health")
                        break
                    except httpx.TransportError:
                        time.sleep(0.2)
                # The API warms its summary cache at startup (D-049). First: a visitor
                # arriving the moment the API is up, during warm-up.
                during = _time(client, "/experiments")
                print(f"/experiments the moment the API is up (during warm-up): {during:.0f} ms")
                time.sleep(3)  # then: a normal first visit, a few seconds after a restart
                print(f"{'page':<12} {'request':<20} {'cold ms':>8} {'warm ms (median)':>17}")
                for page, paths in PAGES.items():
                    for path in paths:
                        cold = _time(client, path)
                        warm = statistics.median(_time(client, path) for _ in range(WARM_RUNS))
                        print(f"{page:<12} {path:<20} {cold:>8.0f} {warm:>17.0f}")
                # A new event invalidates the running experiment's cached summary.
                with psycopg.connect(url, autocommit=True) as conn:
                    conn.execute(
                        "insert into events (event_id, experiment_id, type, unit_id, name,"
                        " value, client_ts) select gen_random_uuid(), id, 'track',"
                        " 'measure-unit', 'measure_probe', 1, %s from experiments"
                        " where key = 'ai-product-recs'",
                        (datetime.now(UTC),),
                    )
                after = _time(client, "/experiments")
                print(
                    f"{'Experiments':<12} {'/experiments':<20} {after:>8.0f}  (after a new event)"
                )
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    main()
