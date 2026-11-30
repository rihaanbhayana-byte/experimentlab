"""List-summary cache (D-049): served from cache when nothing changed, recomputed per
experiment when its fingerprint changes, and always equal to a fresh computation.

The seeded experiments are SIMULATED copies with this module's own keys and salts.
"""

from __future__ import annotations

import dataclasses
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import store
from app.main import create_app
from app.schemas import ExperimentCreate, ExperimentSummary, OfflineEvalCreate
from app.settings import Settings
from app.summary_cache import Entry, SummaryCache, days_running
from scripts import seed_demo
from tests import factories
from tests.factories import ADMIN_TOKEN

Conn = psycopg.Connection[Any]
T0 = datetime(2026, 11, 1, tzinfo=UTC)


def _summary(**kw: Any) -> ExperimentSummary:
    base: dict[str, Any] = dict(
        key="k", name="n", is_simulated=True, created_at=T0, status="running",
        primary_metric={"key": "m", "type": "proportion", "direction": "increase"},
        amended=False, n_units=10, planned_units=100, progress=0.1, days_running=1.0,
        verdict="keep_running", verdict_variant=None, headline="h",
    )  # fmt: skip
    return ExperimentSummary.model_validate({**base, **kw})


# --- pure cache behavior ---------------------------------------------------------------


def test_hits_skip_compute_and_changes_recompute_only_that_key() -> None:
    cache = SummaryCache()
    calls: list[str] = []

    def compute(key: str) -> tuple[ExperimentSummary, datetime | None]:
        calls.append(key)
        return _summary(key=key, status="stopped", stopped_at=T0), T0

    fps = [("a", (1,)), ("b", (1,))]
    assert [s.key for s in cache.summaries(fps, compute, T0)] == ["a", "b"]
    assert calls == ["a", "b"]
    cache.summaries(fps, compute, T0)
    assert calls == ["a", "b"] and cache.hits == 2
    cache.summaries([("a", (1,)), ("b", (2,))], compute, T0)
    assert calls == ["a", "b", "b"]


def test_uncacheable_results_are_recomputed_and_removed_keys_forgotten() -> None:
    cache = SummaryCache()
    calls: list[str] = []

    def compute(key: str) -> tuple[ExperimentSummary, datetime | None]:
        calls.append(key)
        return _summary(key=key, verdict="error"), None

    for _ in range(2):
        cache.summaries([("x", (1,))], compute, T0, cacheable=lambda s: s.verdict != "error")
    assert calls == ["x", "x"]
    cache.summaries([("y", (1,))], lambda k: (_summary(key=k), None), T0)
    cache.summaries([], lambda k: (_summary(key=k), None), T0)
    assert cache.summaries([("y", (1,))], lambda k: (_summary(key=k), None), T0)
    assert cache.misses == 4  # y was forgotten when it left the list


def test_running_days_follow_the_clock_with_the_analyze_formula() -> None:
    start = T0 - timedelta(days=2)
    entry = Entry((1,), _summary(days_running=2.0), start)
    assert days_running(entry, T0 + timedelta(hours=12)) == pytest.approx(2.5)
    stopped = Entry((1,), _summary(status="stopped", stopped_at=T0, days_running=2.0), start)
    assert days_running(stopped, T0 + timedelta(days=9)) == pytest.approx(2.0)
    assert days_running(Entry((1,), _summary(days_running=None), None), T0) is None

    cache = SummaryCache()
    compute = lambda k: (_summary(key=k, days_running=2.0), start)  # noqa: E731
    cache.summaries([("r", (1,))], compute, T0)
    later = cache.summaries([("r", (1,))], compute, T0 + timedelta(days=1))
    assert later[0].days_running == pytest.approx(3.0)


# --- against the API and a real database -----------------------------------------------

TIPS, RECS = "sc-onboarding-tips", "sc-product-recs"


@pytest.fixture(scope="module")
def ac(database_url: str) -> Any:
    """A client with its own app instance, so its cache starts empty."""
    demos = {d.key: d for d in seed_demo.DEMOS}
    with psycopg.connect(database_url, autocommit=True) as c:
        for d in (dataclasses.replace(demos["ai-onboarding-tips"], key=TIPS, salt="scTips01"),
                  dataclasses.replace(demos["ai-product-recs"], key=RECS, salt="scRecs02")):  # fmt: skip
            seed_demo.seed_one(c, d, datetime.now(UTC), lambda _: None)
    app = create_app(Settings(database_url=database_url, admin_token=ADMIN_TOKEN))
    with TestClient(app) as client:
        yield client


def _fresh(database_url: str) -> dict[str, dict[str, Any]]:
    """The list computed by a brand-new app (empty cache), keyed by experiment."""
    app = create_app(Settings(database_url=database_url, admin_token=ADMIN_TOKEN))
    with TestClient(app) as client:
        return {s["key"]: s for s in client.get("/experiments").json()}


def _rows(client: TestClient) -> dict[str, dict[str, Any]]:
    return {s["key"]: s for s in client.get("/experiments").json()}


def _same(a: dict[str, Any], b: dict[str, Any]) -> None:
    """Equal apart from days_running of running experiments (it moves with the clock)."""
    assert a.keys() == b.keys()
    for key in a:
        x, y = dict(a[key]), dict(b[key])
        if x["status"] == "running":
            assert x.pop("days_running") == pytest.approx(y.pop("days_running"), abs=1e-3)
        assert x == y, key


@pytest.mark.db
def test_cached_list_always_equals_a_fresh_computation(
    ac: TestClient, conn: Conn, database_url: str
) -> None:
    cache: SummaryCache = ac.app.state.summary_cache  # type: ignore[attr-defined]
    _same(_rows(ac), _fresh(database_url))
    misses = cache.misses
    _rows(ac)
    assert cache.misses == misses  # nothing changed: every experiment served from cache
    ac.get("/overview")
    assert cache.misses == misses  # the Overview shares the cache

    # A new event on the running experiment recomputes it, and only it.
    exp = store.get_experiment(conn, RECS)
    conn.execute(
        "insert into events (event_id, experiment_id, type, unit_id, name, value, client_ts)"
        " select %s, id, 'track', 'cache-probe', 'purchased', 1, %s from experiments where key = %s",
        (uuid.uuid4(), exp.started_at, RECS),
    )
    _same(_rows(ac), _fresh(database_url))
    assert cache.misses == misses + 1

    # A result view (it feeds the peeking check) invalidates too.
    ac.get(f"/experiments/{RECS}/results")
    _same(_rows(ac), _fresh(database_url))
    assert cache.misses == misses + 2

    # Lifecycle: stopping recomputes; status, stopped_at and readiness follow.
    store.stop(conn, RECS)
    rows = _rows(ac)
    assert rows[RECS]["status"] == "stopped" and rows[RECS]["stopped_at"]
    _same(rows, _fresh(database_url))


@pytest.mark.db
def test_plan_and_offline_eval_changes_invalidate(
    ac: TestClient, conn: Conn, database_url: str
) -> None:
    body = factories.experiment()
    key = str(body["key"])
    store.create_experiment(conn, ExperimentCreate.model_validate(body))
    assert _rows(ac)[key]["status"] == "draft"
    store.lock(conn, key)
    assert _rows(ac)[key]["status"] == "locked" and _rows(ac)[key]["locked_at"]
    store.add_offline_eval(conn, key, OfflineEvalCreate.model_validate(
        {"variant": "treatment", "metric_key": body["preregistration"]["primary_metric"]["key"],
         "eval_name": "judge", "offline_delta": 0.02, "offline_se": 0.01, "same_scale": True}
    ))  # fmt: skip
    store.start(conn, key)
    assert _rows(ac)[key]["status"] == "running"
    _same(_rows(ac), _fresh(database_url))


@pytest.mark.db
def test_health_reports_version_and_revision(client: TestClient) -> None:
    body = client.get("/health").json()
    assert body["status"] == "ok"
    from app.main import API_REVISION

    assert body["api_revision"] == API_REVISION and body["version"]


def test_dashboard_requires_the_api_revision_this_api_serves() -> None:
    """web/src/api/compat.ts must ask for exactly the revision the API serves."""
    import re
    from pathlib import Path

    from app.main import API_REVISION

    ts = (Path(__file__).resolve().parents[2] / "web/src/api/compat.ts").read_text()
    m = re.search(r"REQUIRED_API_REVISION\s*=\s*(\d+)", ts)
    assert m and int(m.group(1)) == API_REVISION
