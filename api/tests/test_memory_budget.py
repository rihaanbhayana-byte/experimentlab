"""The API fits Render's free 512 MB with room to spare (D-061): under 350 MB steady.

A fresh Python process (so pytest's own memory doesn't count) runs the production app on
its own throwaway Postgres with the SIMULATED seed: startup warm-up, every list and
results page, a memo, offline vs online, and a full Playground run per scenario. It
reports the peak and the steady-state resident memory, both checked here.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.db
BUDGET_MB = 350  # steady state, after every kind of request (the user's target)
PEAK_MB = 450  # Render's free instance has 512 MB; keep 60 MB of headroom
API = Path(__file__).resolve().parents[1]

SCRIPT = r"""
import gc, json, os, resource, subprocess, sys, time
from fastapi.testclient import TestClient

def rss_mb():
    return int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())])) / 1024

def peak_mb():
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / 1e6 if sys.platform == "darwin" else peak / 1024  # bytes on macOS, KiB on Linux

if True:
    url = os.environ["MEMORY_TEST_DATABASE_URL"]
    from app.main import create_app
    from app.settings import Settings
    app = create_app(Settings(database_url=url, warm_summary_cache=True), providers=[])
    with TestClient(app) as c:
        time.sleep(3)  # the startup warm-up thread
        for path in ("/overview", "/experiments", "/activity", "/offline-online"):
            assert c.get(path).status_code == 200, path
        for key in ("ai-onboarding-tips", "ai-product-recs", "support-model-upgrade"):
            assert c.get(f"/experiments/{key}/results").status_code == 200
            assert c.get(f"/experiments/{key}/memo").status_code == 200
        who = {"Authorization": "Visitor " + c.post("/visitor").json()["token"]}
        for s in c.get("/playground/scenarios").json():
            rid = c.post("/playground/runs", json={"scenario": s["id"]}, headers=who).json()["id"]
            for day in range(1, s["max_day"] + 1):
                assert c.get(f"/playground/runs/{rid}/days/{day}", headers=who).status_code == 200
            c.post(f"/playground/runs/{rid}/explain", json={"day": 1, "prompt": "explain"}, headers=who)
            r = c.post(f"/playground/runs/{rid}/decision", json={"decision": "kill", "day": s["planned_day"]}, headers=who)
            assert r.status_code == 200
        gc.collect()
        print(json.dumps({"peak_mb": peak_mb(), "steady_mb": rss_mb()}))
"""


def test_the_api_stays_under_350_mb() -> None:
    import psycopg
    from testcontainers.community.postgres import PostgresContainer

    from app.migrate import apply_migrations
    from scripts import seed_demo

    # The database and the seed are set up here, so the measured process is only the API.
    with PostgresContainer("postgres:17-alpine", driver=None) as pg:
        url = pg.get_connection_url()
        apply_migrations(url)
        with psycopg.connect(url, autocommit=True) as conn:
            seed_demo.seed(conn, log=lambda _: None)
        out = subprocess.run(
            [sys.executable, "-c", SCRIPT], cwd=API, capture_output=True, text=True,
            timeout=600, env={"PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
                              "PYTHONPATH": str(API), "HOME": str(Path.home()),
                              "MEMORY_TEST_DATABASE_URL": url},
        )  # fmt: skip
    assert out.returncode == 0, out.stderr[-3000:]
    m = json.loads(out.stdout.strip().splitlines()[-1])
    print(f"\n[memory] peak {m['peak_mb']:.0f} MB, steady {m['steady_mb']:.0f} MB")
    assert m["steady_mb"] < BUDGET_MB, m
    assert m["peak_mb"] < PEAK_MB, m
