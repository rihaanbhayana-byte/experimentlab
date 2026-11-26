"""End-to-end: simulated users -> SDK -> Worker -> Postgres -> DuckDB -> stats engine.

Everything runs locally as real processes: Postgres in Docker (testcontainers), the API
under uvicorn, the ingest Worker under `wrangler dev` (workerd), and visitors in Node
through the built SDK. Nothing is deployed and no account is used.

SIMULATED DATA (CLAUDE.md rule 5): the experiment is created with is_simulated = true and
every visitor is synthetic; printed output is labelled "Simulated".
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest

from analytics import (
    connect_postgres,
    conversion_counts,
    exposure_counts,
    load_experiment,
    ratio_stats,
    request_values,
)
from app import store
from app.schemas import ExperimentCreate
from stats.proportions import two_proportion_ztest
from stats.quantiles import bootstrap_quantile_diff
from stats.ratio import ratio_diff_test
from stats.trust import srm_check
from tests import factories
from tests.factories import ADMIN_TOKEN, AUTH

pytestmark = [pytest.mark.db, pytest.mark.e2e]

REPO = Path(__file__).resolve().parents[2]
BROWSER_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 Safari/605.1.15"
USERS = 4000
SEED = 20261126
INJECTED_SIGNUP_LIFT = 0.04  # 10% -> 14%
E2E_SALT = "e2e0fixed0salt01"  # test-only; production salts come from secrets.token_hex


@dataclass(frozen=True)
class Stack:
    api: str
    ingest: str
    database_url: str


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_healthy(url: str, proc: subprocess.Popen[bytes], log: Path, timeout: float = 90) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"{url} exited early:\n{log.read_text()[-3000:]}")
        try:
            if httpx.get(url, timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise RuntimeError(f"{url} not healthy after {timeout}s:\n{log.read_text()[-3000:]}")


def _start(cmd: list[str], cwd: Path, env: dict[str, str], log: Path) -> subprocess.Popen[bytes]:
    with log.open("wb") as fh:
        return subprocess.Popen(
            cmd, cwd=cwd, env={**os.environ, **env}, stdout=fh, stderr=subprocess.STDOUT,
            start_new_session=True,  # own process group, so workerd children are cleaned up too
        )  # fmt: skip


def _stop(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is None:
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)


@pytest.fixture(scope="module")
def stack(database_url: str, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    for tool in ("node", "npx"):
        if shutil.which(tool) is None:
            pytest.fail(f"{tool} is required for the end-to-end test")
    for pkg in ("sdk", "ingest"):
        if not (REPO / pkg / "node_modules").is_dir():
            pytest.fail(f"run `npm install` in {pkg}/ before the end-to-end test")
    subprocess.run(["npm", "run", "build"], cwd=REPO / "sdk", check=True, capture_output=True)

    # workerd resolves "localhost" to ::1 first; the container port is published on IPv4.
    db = database_url.replace("@localhost:", "@127.0.0.1:")
    logs = tmp_path_factory.mktemp("e2e-logs")
    api_port, ingest_port, inspector_port = _free_port(), _free_port(), _free_port()

    api = _start(
        [sys.executable, "-m", "uvicorn", "app.main:create_app", "--factory",
         "--host", "127.0.0.1", "--port", str(api_port), "--log-level", "warning"],
        REPO / "api",
        {"DATABASE_URL": db, "EXPERIMENTLAB_ADMIN_TOKEN": ADMIN_TOKEN},
        logs / "api.log",
    )  # fmt: skip
    worker = _start(
        ["npx", "wrangler", "dev", "--ip", "127.0.0.1", "--port", str(ingest_port),
         "--inspector-port", str(inspector_port), "--var", f"DATABASE_URL:{db}"],
        REPO / "ingest",
        {"WRANGLER_SEND_METRICS": "false", "CI": "1", "NO_COLOR": "1"},
        logs / "worker.log",
    )  # fmt: skip
    try:
        _wait_healthy(f"http://127.0.0.1:{api_port}/health", api, logs / "api.log")
        _wait_healthy(f"http://127.0.0.1:{ingest_port}/health", worker, logs / "worker.log")
        yield Stack(f"http://127.0.0.1:{api_port}", f"http://127.0.0.1:{ingest_port}", db)
    finally:
        _stop(worker)
        _stop(api)


def _post_events(
    stack: Stack, events: list[dict[str, Any]], ua: str = BROWSER_UA
) -> dict[str, Any]:
    r = httpx.post(
        f"{stack.ingest}/v1/events",
        content=json.dumps({"events": events}),
        headers={"Content-Type": "text/plain", "User-Agent": ua},
        timeout=10,
    )
    assert r.status_code == 200, r.text
    return dict(r.json())


def _track(key: str) -> dict[str, Any]:
    return {
        "event_id": str(uuid.uuid4()),
        "type": "track",
        "experiment_key": key,
        "unit_id": "probe-visitor",
        "name": "signup",
        "client_ts": int(time.time() * 1000),
    }


def _admin(stack: Stack, method: str, path: str, **kw: Any) -> dict[str, Any]:
    r = httpx.request(method, f"{stack.api}{path}", headers=AUTH, timeout=10, **kw)
    assert r.status_code in (200, 201), r.text
    return dict(r.json())


def _create_with_fixed_salt(stack: Stack, key: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Create and lock in-process with a fixed salt, so assignment (and therefore every
    number below) is identical on every run. The API's create/lock endpoints are covered
    by test_api.py; start/stop below still go through the HTTP API."""
    monkeypatch.setattr(store, "_new_salt", lambda: E2E_SALT)
    with psycopg.connect(stack.database_url, autocommit=True) as c:
        store.create_experiment(
            c, ExperimentCreate.model_validate(factories.experiment(key=key, is_simulated=True))
        )
        store.lock(c, key)


def test_pipeline_detects_injected_lift(stack: Stack, monkeypatch: pytest.MonkeyPatch) -> None:
    key = "e2e-landing-hero"
    _create_with_fixed_salt(stack, key, monkeypatch)

    # Locked but not started: ingest must reject.
    before = _post_events(stack, [_track(key)])
    assert [r["reason"] for r in before["rejected"]] == ["experiment_not_running"]
    assert before["accepted"] == 0

    assert _admin(stack, "POST", f"/experiments/{key}/start")["status"] == "running"

    # Bots are filtered and nothing is stored.
    assert _post_events(stack, [_track(key)], ua="Googlebot/2.1")["filtered"] == 1

    started = time.monotonic()
    sim = subprocess.run(
        ["node", str(REPO / "e2e" / "simulate_users.mjs"), json.dumps({
            "sdkPath": str(REPO / "sdk" / "dist" / "index.js"),
            "apiUrl": stack.api,
            "ingestUrl": stack.ingest,
            "experimentKey": key,
            "users": USERS,
            "seed": SEED,
            "concurrency": 24,
        })],
        capture_output=True, text=True, timeout=600,
    )  # fmt: skip
    assert sim.returncode == 0, sim.stderr[-3000:]
    out = json.loads(sim.stdout)
    elapsed = time.monotonic() - started
    assert out["simulated"] is True
    assert out["errors"] == [], out["errors"][:5]  # no rejections, no delivery failures

    assert _admin(stack, "POST", f"/experiments/{key}/stop")["status"] == "stopped"
    after = _post_events(stack, [_track(key)])
    assert [r["reason"] for r in after["rejected"]] == ["experiment_not_running"]

    # --- Postgres: nothing lost, nothing double-counted -------------------------------
    with psycopg.connect(stack.database_url) as c:
        row = c.execute(
            "select count(*), count(distinct event_id),"
            " count(*) filter (where type = 'exposure'), count(distinct unit_id) filter (where type = 'exposure')"
            " from events where experiment_id = (select id from experiments where key = %s)",
            (key,),
        ).fetchone()
    assert row is not None
    total, distinct, exposures, exposed_units = row
    truth: dict[str, dict[str, float]] = out["truth"]
    assert total == distinct == out["events_generated"]
    assert exposures == exposed_units == sum(t["exposed"] for t in truth.values())
    assert out["duplicate_senders"] > 300 and out["lost_responses"] > 150  # faults really happened
    assert out["unexposed_visitors"] > 300

    # --- DuckDB aggregation (attached read-only) -> per-user sufficient statistics ------
    con = connect_postgres(stack.database_url)
    exp = load_experiment(con, key)
    assert exp.is_simulated is True
    assert exp.started_at is not None and exp.stopped_at is not None

    counts = exposure_counts(con, exp)
    assert counts == {v: int(t["exposed"]) for v, t in truth.items()}
    conv = conversion_counts(con, exp, "signup")
    assert conv == {v: (int(t["converted"]), int(t["exposed"])) for v, t in truth.items()}
    cost = ratio_stats(con, exp, ("ai_response", "cost_usd"), ("ai_response", "count"))
    quality = ratio_stats(con, exp, ("ai_response", "quality_score"), ("ai_response", "count"))
    for v, t in truth.items():
        assert cost[v].mean_num * cost[v].n == pytest.approx(t["cost_sum"], rel=1e-9)
        assert cost[v].mean_den * cost[v].n == pytest.approx(t["responses"], rel=1e-12)
        assert quality[v].mean_num * quality[v].n == pytest.approx(t["quality_sum"], rel=1e-9)
    latency = request_values(con, exp, "ai_response", "latency_ms")
    for v, t in truth.items():
        assert latency[v][0].sum() == pytest.approx(t["latency_sum"], rel=1e-9)
        assert latency[v][0].size == t["responses"]

    # --- Stats engine on the aggregates -------------------------------------------------
    srm = srm_check([counts["control"], counts["treatment"]], [5000, 5000])
    assert srm.status == "pass", srm.message

    (x_c, n_c), (x_t, n_t) = conv["control"], conv["treatment"]
    signup = two_proportion_ztest(x_c, n_c, x_t, n_t)
    assert signup.p_value < 0.01
    assert signup.ci[0] <= INJECTED_SIGNUP_LIFT <= signup.ci[1]

    cost_test = ratio_diff_test(cost["control"], cost["treatment"])
    assert cost_test.p_value < 0.001
    assert cost_test.relative_ci is not None
    assert cost_test.relative_ci[0] <= 0.25 <= cost_test.relative_ci[1]

    quality_test = ratio_diff_test(quality["control"], quality["treatment"])
    assert quality_test.p_value < 0.001
    assert quality_test.ci[0] <= 0.06 <= quality_test.ci[1]

    p50 = bootstrap_quantile_diff(
        latency["control"][0], latency["treatment"][0], 0.5, seed=SEED, n_resamples=500,
        control_clusters=latency["control"][1], treatment_clusters=latency["treatment"][1],
    )  # fmt: skip
    assert p50.ci[0] > 0  # treatment is slower
    assert 400 * 0.1 < p50.diff < 400 * 0.3  # injected +80 ms on a ~400 ms median

    print(
        f"\n  [Simulated] e2e: {USERS} visitors, {total} events stored in {elapsed:.1f}s;"
        f" {out['duplicate_senders']} duplicate senders and {out['lost_responses']} lost responses"
        f" deduped; {out['unexposed_visitors']} unexposed visitors excluded."
        f"\n  [Simulated] exposed {counts}; SRM p = {srm.details['p_value']:.3f}"
        f"\n  [Simulated] signup {x_c}/{n_c} -> {x_t}/{n_t}: diff {signup.diff:+.4f}"
        f" (95% CI {signup.ci[0]:+.4f}..{signup.ci[1]:+.4f}), p = {signup.p_value:.2g};"
        f" injected +{INJECTED_SIGNUP_LIFT}"
        f"\n  [Simulated] cost/response {cost_test.relative_lift:+.1%} (injected +25%),"
        f" quality/response {quality_test.diff:+.3f} (injected +0.06),"
        f" latency p50 {p50.diff:+.0f} ms (injected ~+80 ms)"
    )
