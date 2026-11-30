"""Phase 4 API: list, results, Designer, memo, offline evals, peeking log, CORS.

The seeded experiments are SIMULATED (scripts/seed_demo.py, is_simulated = true); the
other experiments here are synthetic test fixtures.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import store
from app.main import create_app
from app.results import worst_status
from app.schemas import ExperimentCreate, MetricSource, PreRegistration
from app.settings import Settings
from assignment import Variant, assign
from scripts import seed_demo
from stats.power import sample_size_proportions
from tests import factories
from tests.factories import AUTH

pytestmark = pytest.mark.db

Conn = psycopg.Connection[Any]
SEEDED = {
    "ai-onboarding-tips": "ship",
    "ai-product-recs": "tradeoff",
    "support-model-upgrade": "inconclusive",
}


@pytest.fixture(scope="module")
def seeded(database_url: str) -> list[str]:
    with psycopg.connect(database_url, autocommit=True) as c:
        created = seed_demo.seed(c, log=lambda _: None)
        assert seed_demo.seed(c, log=lambda _: None) == []  # idempotent: existing keys skipped
    return created


def _results(client: TestClient, key: str) -> dict[str, Any]:
    r = client.get(f"/experiments/{key}/results")
    assert r.status_code == 200, r.text
    return dict(r.json())


# --- seeded experiments ----------------------------------------------------------------


def test_list_shows_seeded_verdicts(client: TestClient, seeded: list[str]) -> None:
    assert set(seeded) == set(SEEDED)
    listed = client.get("/experiments")
    assert listed.status_code == 200, listed.text
    rows = {s["key"]: s for s in listed.json()}
    for key, verdict in SEEDED.items():
        s = rows[key]
        assert s["is_simulated"] is True
        assert s["verdict"] == verdict, s["headline"]
        assert s["primary_metric"]["type"] == "proportion"
        assert s["n_units"] > 0 and s["planned_units"] > 0
        assert s["days_running"] > 4
    assert rows["ai-product-recs"]["status"] == "running"
    assert rows["ai-onboarding-tips"]["status"] == "stopped"
    # D-045: hypothesis and a trust roll-up for the dashboard list.
    for key in SEEDED:
        assert rows[key]["hypothesis"]
        assert rows[key]["trust"] in ("pass", "warn", "fail", "insufficient_data")
    assert rows["ai-onboarding-tips"]["trust"] == "pass"
    r = _results(client, "support-model-upgrade")
    assert rows["support-model-upgrade"]["trust"] == worst_status(
        [r["srm"]["status"], r["peeking"]["status"]]
        + [c[k]["status"] for c in r["comparisons"] for k in ("power", "novelty") if c[k]]
    )


def test_worst_status_ranks_fail_warn_insufficient_pass() -> None:
    assert worst_status([]) is None
    assert worst_status(["pass", "pass"]) == "pass"
    assert worst_status(["pass", "insufficient_data"]) == "insufficient_data"
    assert worst_status(["insufficient_data", "warn", "pass"]) == "warn"
    assert worst_status(["warn", "fail", "pass"]) == "fail"


def test_clear_win(client: TestClient, seeded: list[str]) -> None:
    r = _results(client, "ai-onboarding-tips")
    assert r["is_simulated"] is True
    assert r["verdict"] == "ship" and r["verdict_variant"] == "treatment"
    assert r["headline"].startswith("Launch treatment")
    assert r["srm"]["status"] == "pass" and r["peeking"]["status"] == "pass"
    c = r["comparisons"][0]
    assert c["primary"]["significant"] is True and c["primary"]["diff"] > 0
    lo, hi = c["primary"]["ci"]
    assert lo < c["primary"]["diff"] < hi
    assert c["probability_of_improvement"]["method"] == "beta_binomial"
    assert c["probability_of_improvement"]["probability"] > 0.99
    assert c["power"]["status"] == "pass"
    assert {g["guardrail"]["status"] for g in c["guardrails"]} == {"pass"}
    dims = {m["dimension"] for m in [c["primary"], *c["secondaries"], *c["guardrails"]]}
    assert dims == {"behavior", "quality", "latency", "cost"}
    assert all(m["adjusted_p_value"] is not None for m in c["secondaries"])
    assert len(c["daily_effects"]) >= 10
    by_metric = {o["metric_key"]: o for o in c["offline_online"]}
    assert by_metric["activated"]["direction_agrees"] is True
    assert by_metric["activated"]["gap"] is None  # not on the same scale
    assert by_metric["answer_quality"]["gap"] is not None


def test_guardrail_tradeoff(client: TestClient, seeded: list[str]) -> None:
    r = _results(client, "ai-product-recs")
    assert r["verdict"] == "tradeoff"
    assert r["collecting"] is False and r["progress"] >= 1.0
    c = r["comparisons"][0]
    guard = {g["key"]: g["guardrail"]["status"] for g in c["guardrails"]}
    assert guard["returned"] == "fail"
    assert "Guardrail returned was breached." in c["decision"]["reasons"]


def test_underpowered(client: TestClient, seeded: list[str]) -> None:
    r = _results(client, "support-model-upgrade")
    assert r["verdict"] == "inconclusive"
    assert r["progress"] < 0.5
    c = r["comparisons"][0]
    assert c["primary"]["significant"] is False
    assert c["power"]["status"] == "warn"
    assert c["power"]["details"]["achieved_power"] < 0.8
    # Two simulated interim looks were logged while it ran.
    assert r["peeking"]["status"] == "warn"
    assert r["peeking"]["details"]["n_interim_looks"] == 2


def test_stopped_results_are_deterministic(client: TestClient, seeded: list[str]) -> None:
    assert _results(client, "ai-onboarding-tips") == _results(client, "ai-onboarding-tips")


def test_viewing_a_running_experiment_logs_a_look(
    client: TestClient, seeded: list[str], conn: Conn
) -> None:
    before = store.view_ns(conn, "ai-product-recs")
    r = _results(client, "ai-product-recs")
    after = store.view_ns(conn, "ai-product-recs")
    assert after == [*before, r["n_units"]]
    client.get("/experiments")  # listing doesn't count as a look
    client.get("/offline-online")
    assert store.view_ns(conn, "ai-product-recs") == after
    # Viewing a stopped experiment isn't an interim look.
    stopped = store.view_ns(conn, "ai-onboarding-tips")
    _results(client, "ai-onboarding-tips")
    assert store.view_ns(conn, "ai-onboarding-tips") == stopped


def test_memo(client: TestClient, seeded: list[str]) -> None:
    r = client.get("/experiments/ai-product-recs/memo")
    assert r.status_code == 200
    body = r.json()
    assert body["is_simulated"] is True
    assert body["filename"] == "decision-memo-ai-product-recs-SIMULATED.md"
    md = body["markdown"]
    exp = client.get("/experiments/ai-product-recs").json()
    assert "**Simulated data.**" in md
    assert exp["preregistration"]["sha256"] in md
    for section in ("## Scorecard", "## Can I trust this?", "## Offline vs online",
                    "## Skeptic analyst's case against shipping", "## Human decision"):  # fmt: skip
        assert section in md
    assert "_No analysis has been run yet._" in md  # narrative comes from the analyst (Phase 5)
    assert "**Verdict: Iterate.**" in md
    assert "breaches a guardrail" in md
    assert " ms |" in md  # latency values carry their unit


def test_offline_online_calibration(client: TestClient, seeded: list[str]) -> None:
    body = client.get("/offline-online").json()
    assert body["is_simulated"] is True
    keys = {row["experiment_key"] for row in body["rows"]}
    assert set(SEEDED) <= keys
    assert body["calibration"]["n"] >= 3
    assert body["calibration"]["status"] == "ok"


# --- not started, empty and other designs ---------------------------------------------


def _create(conn: Conn, prereg: dict[str, Any] | None = None, **kw: Any) -> str:
    body = factories.experiment(**kw)
    if prereg is not None:
        body["preregistration"] = prereg
    store.create_experiment(conn, ExperimentCreate.model_validate(body))
    return str(body["key"])


def test_results_need_a_started_experiment(client: TestClient, conn: Conn) -> None:
    key = _create(conn)
    assert client.get(f"/experiments/{key}/results").status_code == 409
    store.lock(conn, key)
    r = client.get(f"/experiments/{key}/memo")
    assert r.status_code == 409 and "not started" in r.json()["detail"]
    summary = next(s for s in client.get("/experiments").json() if s["key"] == key)
    assert summary["verdict"] == "not_started" and summary["headline"].startswith("Locked")
    assert summary["trust"] is None and summary["hypothesis"]
    assert client.get("/experiments/nope-nope/results").status_code == 404


def test_started_without_data(client: TestClient, conn: Conn) -> None:
    key = _create(conn)
    store.lock(conn, key)
    store.start(conn, key)
    r = _results(client, key)
    assert r["n_units"] == 0
    assert r["verdict"] == "keep_running"
    assert r["srm"]["status"] == "insufficient_data"
    assert r["days_running"] is not None and r["days_running"] < 0.1
    c = r["comparisons"][0]
    assert c["primary"]["status"] == "insufficient_data"
    assert c["power"]["status"] == "insufficient_data"
    # The factory's latency guardrail declares no source.
    assert c["guardrails"][0]["status"] == "no_source"
    assert c["guardrails"][0]["guardrail"]["status"] == "insufficient_data"


def _events(conn: Conn, key: str, rows: list[dict[str, Any]]) -> None:
    exp = store.get_experiment(conn, key)
    salt = store.get_config(conn, key).salt
    variants = [Variant(v.key, v.weight) for v in exp.variants]
    exp_id = conn.execute("select id from experiments where key = %s", (key,)).fetchone()[0]  # type: ignore[index]
    t0 = datetime.now(UTC) - timedelta(days=4)
    with conn.transaction():
        for r in rows:
            unit = r["unit"]
            day = r.get("day", 0)
            at = t0 + timedelta(days=day, minutes=r.get("minute", 0))
            if r.get("expose"):
                conn.execute(
                    "insert into events (event_id, experiment_id, type, unit_id, variant, client_ts)"
                    " values (%s, %s, 'exposure', %s, %s, %s)",
                    (str(uuid.uuid4()), exp_id, unit, assign(salt, variants, unit), at),
                )
            else:
                conn.execute(
                    "insert into events (event_id, experiment_id, type, unit_id, name, value,"
                    " latency_ms, cost_usd, quality_score, client_ts)"
                    " values (%s, %s, 'track', %s, %s, %s, %s, %s, %s, %s)",
                    (str(uuid.uuid4()), exp_id, unit, r["name"], r.get("value"),
                     r.get("latency_ms"), r.get("cost_usd"), r.get("quality_score"),
                     at + timedelta(minutes=1)),
                )  # fmt: skip


def test_sequential_mean_primary_with_every_metric_type(client: TestClient, conn: Conn) -> None:
    prereg = factories.prereg(
        primary_metric={"key": "time_on_page", "type": "mean", "direction": "increase",
                        "sigma": 10.0},
        secondary_metrics=[
            {"key": "signup", "type": "proportion", "direction": "increase"},
            {"key": "quality", "type": "ratio", "direction": "increase",
             "source": {"event": "ai_response", "field": "quality_score",
                        "denominator": {"event": "ai_response"}}},
            {"key": "orphan_ratio", "type": "ratio", "direction": "increase"},
        ],
        guardrails=[
            {"metric_key": "latency_p50", "type": "quantile", "quantile": 0.5,
             "worse_direction": "increase", "max_degradation": 1000.0,
             "source": {"event": "ai_response", "field": "latency_ms"}},
            {"metric_key": "cost", "type": "ratio", "worse_direction": "increase",
             "max_degradation": 1.0,
             "source": {"event": "ai_response", "field": "cost_usd",
                        "denominator": {"event": "never_happens"}}},
        ],
        mde=2.0, analysis_method="sequential", multiple_comparison="benjamini_hochberg",
    )  # fmt: skip
    key = _create(conn, prereg)
    store.lock(conn, key)
    store.start(conn, key)
    rows: list[dict[str, Any]] = []
    for i in range(120):
        unit, day = f"u{i}", i % 4
        rows.append({"unit": unit, "expose": True, "day": day})
        rows.append({"unit": unit, "name": "time_on_page", "value": float(i % 7 + day), "day": day})
        rows.append({"unit": unit, "name": "ai_response", "latency_ms": 100.0 + i,
                     "cost_usd": 0.01, "quality_score": (i % 5) / 5, "day": day})  # fmt: skip
        if i % 3 == 0:
            rows.append({"unit": unit, "name": "signup", "day": day})
    _events(conn, key, rows)

    r = _results(client, key)
    assert r["analysis_method"] == "sequential"
    assert r["collecting"] is False  # sequential designs can be read at any time
    c = r["comparisons"][0]
    assert c["primary"]["method"] == "welch_t"
    assert c["primary"]["always_valid"]["tau"] == 2.0
    assert c["probability_of_improvement"]["method"] == "normal_flat_prior"
    assert c["novelty"]["details"]["n_days"] == 4
    sec = {m["key"]: m for m in c["secondaries"]}
    assert sec["signup"]["method"] == "two_proportion_z"
    assert sec["quality"]["method"] == "delta_method"
    assert sec["orphan_ratio"]["status"] == "no_source"
    assert sec["signup"]["adjusted_p_value"] is not None
    guard = {g["key"]: g for g in c["guardrails"]}
    assert guard["latency_p50"]["method"] == "cluster_bootstrap"
    assert guard["latency_p50"]["guardrail"]["status"] in ("pass", "warn", "fail")
    assert guard["cost"]["status"] == "insufficient_data"
    assert r["peeking"]["status"] == "pass"


def test_novelty_needs_proportion_or_mean_primary(client: TestClient, conn: Conn) -> None:
    prereg = factories.prereg(
        primary_metric={"key": "latency", "type": "quantile", "quantile": 0.5,
                        "direction": "decrease",
                        "source": {"event": "ai_response", "field": "latency_ms"}},
        mde=-10.0, planned_total_units=1000, guardrails=[], secondary_metrics=[],
    )  # fmt: skip
    key = _create(conn, prereg)
    store.lock(conn, key)
    store.start(conn, key)
    rows: list[dict[str, Any]] = []
    for i in range(40):
        rows.append({"unit": f"u{i}", "expose": True})
        rows.append({"unit": f"u{i}", "name": "ai_response", "latency_ms": 100.0 + i})
    _events(conn, key, rows)
    c = _results(client, key)["comparisons"][0]
    assert c["novelty"]["status"] == "insufficient_data"
    assert c["daily_effects"] == []
    assert c["probability_of_improvement"]["method"] == "normal_flat_prior"


# --- Designer --------------------------------------------------------------------------


def test_plan_matches_stats_engine(client: TestClient) -> None:
    body = {
        "variants": factories.VARIANTS,
        "primary_metric": factories.PREREG["primary_metric"],
        "mde": 0.02,
        "daily_units": 500,
    }
    r = client.post("/plan", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    ref = sample_size_proportions(0.10, 0.02, 0.05, 0.8, 1.0)
    assert out["total_units"] == ref.n_total
    assert out["per_variant"] == {"control": ref.n_control, "treatment": ref.n_treatment}
    assert out["estimated_days"] == -(-ref.n_total // 500)
    assert out["method"] == "computed"
    assert out["baseline"] == 0.10 and out["target"] == pytest.approx(0.12)
    del body["daily_units"]
    assert client.post("/plan", json=body).json()["estimated_days"] is None


@pytest.mark.parametrize(
    "override",
    [
        {"mde": -0.02},  # sign doesn't match "increase"
        {"primary_metric": {"key": "x", "type": "ratio", "direction": "increase"}},  # no units
        {"variants": [{"key": "only", "weight": 10000}]},
        {"daily_units": 0},
    ],
)
def test_plan_validation(client: TestClient, override: dict[str, Any]) -> None:
    body = {"variants": factories.VARIANTS, "primary_metric": factories.PREREG["primary_metric"],
            "mde": 0.02, **override}  # fmt: skip
    assert client.post("/plan", json=body).status_code == 422


def test_plan_provided_units(client: TestClient) -> None:
    body = {
        "variants": factories.VARIANTS,
        "primary_metric": {"key": "lat", "type": "quantile", "quantile": 0.95,
                           "direction": "decrease"},
        "mde": -50.0, "planned_total_units": 9000, "daily_units": 1000,
    }  # fmt: skip
    out = client.post("/plan", json=body).json()
    assert out["method"] == "provided" and out["total_units"] == 9000
    assert out["target"] is None
    assert out["estimated_days"] == 9


# --- offline evals ---------------------------------------------------------------------

EVAL = {"variant": "treatment", "metric_key": "signup", "eval_name": "Judge set",
        "offline_delta": 0.03, "offline_se": 0.01, "same_scale": False}  # fmt: skip


def test_offline_evals_only_before_start(client: TestClient, conn: Conn) -> None:
    key = _create(conn)
    r = client.post(f"/experiments/{key}/offline-evals", json=EVAL, headers=AUTH)
    assert r.status_code == 201, r.text
    assert client.post(f"/experiments/{key}/offline-evals", json=EVAL).status_code == 401
    bad = {**EVAL, "variant": "control"}
    r = client.post(f"/experiments/{key}/offline-evals", json=bad, headers=AUTH)
    assert r.status_code == 422 and "treatment" in r.json()["detail"]
    store.lock(conn, key)
    assert (
        client.post(f"/experiments/{key}/offline-evals", json=EVAL, headers=AUTH).status_code == 201
    )
    store.start(conn, key)
    r = client.post(f"/experiments/{key}/offline-evals", json=EVAL, headers=AUTH)
    assert r.status_code == 409
    listed = client.get(f"/experiments/{key}/offline-evals").json()
    assert [e["eval_name"] for e in listed] == ["Judge set", "Judge set"]


def _exp_id(conn: Conn, key: str) -> int:
    row = conn.execute("select id from experiments where key = %s", (key,)).fetchone()
    assert row is not None
    return int(row[0])


def test_offline_eval_triggers(conn: Conn) -> None:
    key = _create(conn)
    eid = _exp_id(conn, key)
    insert = (
        "insert into offline_evals (experiment_id, variant, metric_key, eval_name,"
        " offline_delta, offline_se, same_scale) values (%s, %s, 'signup', 'e', 0.1, 0.01, false)"
    )
    with pytest.raises(psycopg.errors.CheckViolation, match="control"):
        conn.execute(insert, (eid, "control"))
    conn.execute(insert, (eid, "treatment"))
    with pytest.raises(psycopg.errors.RestrictViolation, match="append-only"):
        conn.execute("update offline_evals set offline_delta = 1 where experiment_id = %s", (eid,))
    with pytest.raises(psycopg.errors.RestrictViolation, match="append-only"):
        conn.execute("delete from offline_evals where experiment_id = %s", (eid,))
    store.lock(conn, key)
    store.start(conn, key)
    with pytest.raises(psycopg.errors.RestrictViolation, match="before the experiment starts"):
        conn.execute(insert, (eid, "treatment"))


def test_result_view_triggers(conn: Conn) -> None:
    key = _create(conn)
    eid = _exp_id(conn, key)
    with pytest.raises(psycopg.errors.RestrictViolation, match="only logged while"):
        store.record_view(conn, key, 10)
    store.lock(conn, key)
    store.start(conn, key)
    conn.execute(
        "insert into result_views (experiment_id, n_units, viewed_at) values (%s, 5, %s)",
        (eid, "2000-01-01T00:00:00Z"),
    )
    row = conn.execute(
        "select viewed_at from result_views where experiment_id = %s", (eid,)
    ).fetchone()
    assert row is not None and row[0].year > 2000  # server clock, not the supplied time
    with pytest.raises(psycopg.errors.RestrictViolation, match="append-only"):
        conn.execute("update result_views set n_units = 1 where experiment_id = %s", (eid,))
    with pytest.raises(psycopg.errors.RestrictViolation, match="append-only"):
        conn.execute("delete from result_views where experiment_id = %s", (eid,))
    store.stop(conn, key)
    with pytest.raises(psycopg.errors.RestrictViolation):
        store.record_view(conn, key, 10)
    assert store.view_ns(conn, key) == [5]


# --- CORS ------------------------------------------------------------------------------


def _preflight(client: TestClient, origin: str) -> Any:
    return client.options(
        "/experiments",
        headers={"Origin": origin, "Access-Control-Request-Method": "POST",
                 "Access-Control-Request-Headers": "authorization,content-type"},
    )  # fmt: skip


def test_cors_allows_only_the_dashboard_origin(client: TestClient) -> None:
    ok = _preflight(client, "http://localhost:5173")
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "authorization" in ok.headers["access-control-allow-headers"].lower()
    bad = _preflight(client, "https://evil.example")
    assert "access-control-allow-origin" not in bad.headers
    simple = client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in simple.headers


def test_cors_origin_from_settings(database_url: str) -> None:
    app = create_app(
        Settings(database_url=database_url, dashboard_origins=("https://dash.example",))
    )
    with TestClient(app) as c:
        assert _preflight(c, "https://dash.example").headers["access-control-allow-origin"] == (
            "https://dash.example"
        )
        assert "access-control-allow-origin" not in _preflight(c, "http://localhost:5173").headers


@pytest.mark.parametrize(
    "origin", ["*", "https://*.example", "localhost:5173", "https://a.example/"]
)
def test_settings_reject_wildcard_and_malformed_origins(origin: str) -> None:
    with pytest.raises(ValueError, match="origin"):
        Settings(database_url="postgresql://x", dashboard_origins=(origin,))


def test_settings_read_dashboard_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://x")
    monkeypatch.setenv("EXPERIMENTLAB_DASHBOARD_ORIGIN", "https://a.example, https://b.example")
    assert Settings.from_env().dashboard_origins == ("https://a.example", "https://b.example")
    monkeypatch.delenv("EXPERIMENTLAB_DASHBOARD_ORIGIN")
    assert Settings.from_env().dashboard_origins == ("http://localhost:5173",)


# --- metric sources --------------------------------------------------------------------


def test_documents_without_sources_hash_as_before() -> None:
    dumped = PreRegistration.model_validate(factories.PREREG).model_dump(mode="json")
    assert "source" not in dumped["primary_metric"]
    assert "source" not in dumped["guardrails"][0]


@pytest.mark.parametrize(
    ("metric", "match"),
    [
        ({"type": "ratio", "source": {"event": "a"}}, "denominator"),
        ({"type": "mean", "source": {"event": "a", "denominator": {"event": "b"}}}, "only ratio"),
        ({"type": "proportion", "source": {"event": "a", "field": "value"}}, "counts events"),
        ({"type": "quantile", "quantile": 0.5, "source": {"event": "a"}}, "per-request"),
    ],
)
def test_metric_source_validation(metric: dict[str, Any], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        PreRegistration.model_validate(
            factories.prereg(secondary_metrics=[{"key": "m", "direction": "increase", **metric}])
        )


def test_source_dimension() -> None:
    assert MetricSource(event="a", field="latency_ms").dimension == "latency"
    assert MetricSource(event="a", field="cost_usd").dimension == "cost"
    assert MetricSource(event="a", field="quality_score").dimension == "quality"
    assert MetricSource(event="a").dimension == "behavior"


def test_one_broken_experiment_does_not_hide_the_others(
    client: TestClient, seeded: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import analytics
    from app import results as results_module

    real = results_module.analyze

    def flaky(con: Any, exp: Any, *args: Any) -> Any:
        if exp.key == "ai-product-recs":
            raise analytics.AggregationError("2 unit(s) were exposed to more than one variant")
        return real(con, exp, *args)

    monkeypatch.setattr(results_module, "analyze", flaky)
    # An empty summary cache (D-049): unchanged data would otherwise be served from cache
    # without reaching the injected failure. Restored by hand: monkeypatch's undo deletes
    # attributes of a Starlette State instead of restoring them.
    from app.summary_cache import SummaryCache

    state = client.app.state  # type: ignore[attr-defined]
    session_cache = state.summary_cache
    state.summary_cache = SummaryCache()
    try:
        _broken_experiment_checks(client, monkeypatch, results_module, real)
    finally:
        state.summary_cache = session_cache


def _broken_experiment_checks(client: TestClient, monkeypatch: pytest.MonkeyPatch,
                              results_module: Any, real: Any) -> None:  # fmt: skip
    rows = {s["key"]: s for s in client.get("/experiments").json()}
    assert rows["ai-product-recs"]["verdict"] == "error"
    assert "more than one variant" in rows["ai-product-recs"]["headline"]
    assert rows["ai-onboarding-tips"]["verdict"] == "ship"
    r = client.get("/experiments/ai-product-recs/results")
    assert r.status_code == 409 and "can't be computed" in r.json()["detail"]
    keys = {row["experiment_key"] for row in client.get("/offline-online").json()["rows"]}
    assert "ai-product-recs" not in keys and "ai-onboarding-tips" in keys
    # Errors are never cached: once the failure clears, the next list load recovers.
    monkeypatch.setattr(results_module, "analyze", real)
    rows = {s["key"]: s for s in client.get("/experiments").json()}
    assert rows["ai-product-recs"]["verdict"] == "tradeoff"


@pytest.mark.parametrize(
    ("verdict", "progress", "significant", "expected"),
    [
        ("ship", 1.0, True, "Launch b: it won on the primary metric and every guardrail held"),
        ("tradeoff", 1.0, True, "B wins on the primary metric but breaches a guardrail"),
        (
            "inconclusive",
            1.0,
            True,
            "B improved the primary metric, but a guardrail can't be cleared yet",
        ),
        ("inconclusive", 0.3, False, "No significant effect, and too little data to rule one out"),
        ("dont_ship", 1.0, True, "B made the primary metric worse"),
        ("dont_ship", 1.0, False, "B had no worthwhile effect, with enough data to tell"),
        ("keep_running", 0.344, None, "Results aren't final: 34% of the planned sample so far"),
        ("keep_running", None, None, "No data yet"),
        (
            "invalid",
            0.5,
            None,
            "Traffic split is broken: fix assignment or logging before reading results",
        ),
        ("not_started", None, None, "Not started"),
    ],
)
def test_headlines(
    verdict: str, progress: float | None, significant: bool | None, expected: str
) -> None:
    from app.results import headline

    assert headline(verdict, "b", progress, significant) == expected
