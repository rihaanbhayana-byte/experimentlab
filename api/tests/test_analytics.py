"""Aggregation layer on an in-memory DuckDB with the production table shapes.

Every expected value is computed independently with numpy from the same rows.
(Synthetic test fixtures; the Postgres-attached path runs in test_e2e_pipeline.py.)
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import duckdb
import numpy as np
import pytest

import analytics
from analytics import (
    AggregationError,
    conversion_counts,
    exposure_counts,
    load_experiment,
    mean_stats,
    ratio_stats,
    request_values,
    segment_conversion_counts,
    segment_mean_stats,
    unit_totals,
)

T0 = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)

DDL = """
CREATE TABLE experiments (id BIGINT, key VARCHAR, is_simulated BOOLEAN);
CREATE TABLE variants (experiment_id BIGINT, position INTEGER, key VARCHAR, weight INTEGER);
CREATE TABLE experiment_lifecycle (experiment_id BIGINT, event VARCHAR, "at" TIMESTAMPTZ);
CREATE TABLE events (
    event_id UUID, experiment_id BIGINT, type VARCHAR, unit_id VARCHAR, variant VARCHAR,
    name VARCHAR, value DOUBLE, latency_ms DOUBLE, cost_usd DOUBLE, quality_score DOUBLE,
    client_ts TIMESTAMPTZ, received_at TIMESTAMPTZ, schema_version SMALLINT, segment VARCHAR
);
"""


class World:
    """Builds events and keeps an independent record of what each unit did."""

    def __init__(self) -> None:
        self.con = duckdb.connect()
        self.con.execute(DDL)
        self.con.execute("INSERT INTO experiments VALUES (1, 'exp', TRUE), (2, 'other', FALSE)")
        self.con.execute(
            "INSERT INTO variants VALUES (1, 0, 'control', 5000), (1, 1, 'treatment', 5000),"
            " (2, 0, 'a', 5000), (2, 1, 'b', 5000)"
        )
        self.con.execute(
            "INSERT INTO experiment_lifecycle VALUES (1, 'started', ?), (1, 'stopped', ?)",
            [T0, T0 + timedelta(days=7)],
        )

    def add(self, **row: Any) -> None:
        base = {
            "event_id": str(uuid.uuid4()),
            "experiment_id": 1,
            "variant": None,
            "name": None,
            "value": None,
            "latency_ms": None,
            "cost_usd": None,
            "quality_score": None,
            "client_ts": T0,
            "received_at": T0,
            "schema_version": 1,
            "segment": None,
        }
        base.update(row)
        self.con.execute(
            "INSERT INTO events VALUES ($event_id, $experiment_id, $type, $unit_id, $variant,"
            " $name, $value, $latency_ms, $cost_usd, $quality_score, $client_ts, $received_at,"
            " $schema_version, $segment)",
            base,
        )

    def expose(self, unit: str, variant: str, at: datetime = T0, exp: int = 1) -> None:
        self.add(type="exposure", unit_id=unit, variant=variant, client_ts=at, experiment_id=exp)

    def track(self, unit: str, name: str, at: datetime | None = None, **fields: Any) -> None:
        self.add(
            type="track",
            unit_id=unit,
            name=name,
            client_ts=at or T0 + timedelta(minutes=1),
            **fields,
        )


@pytest.fixture
def world() -> World:
    rng = np.random.default_rng(42)
    w = World()
    w.truth: dict[str, dict[str, Any]] = {}  # type: ignore[attr-defined]
    for i in range(60):
        unit = f"u{i}"
        variant = "control" if i % 2 == 0 else "treatment"
        w.expose(unit, variant)
        if i % 5 == 0:
            w.expose(unit, variant, at=T0 + timedelta(hours=1))  # repeat exposure: still one unit
        n_resp = int(rng.integers(0, 4))
        costs = rng.uniform(0.001, 0.01, n_resp).round(6)
        lats = rng.uniform(100, 900, n_resp).round(3)
        for c, lat in zip(costs, lats, strict=True):
            w.track(unit, "ai_response", cost_usd=float(c), latency_ms=float(lat), value=1.0)
        n_success = int(rng.integers(0, n_resp + 1))
        for _ in range(n_success):
            w.track(unit, "ai_success")
        converted = bool(rng.random() < (0.3 if variant == "treatment" else 0.15))
        if converted:
            w.track(unit, "signup", value=float(rng.integers(1, 50)))
        w.truth[unit] = {  # type: ignore[attr-defined]
            "variant": variant,
            "cost": float(costs.sum()),
            "n_resp": n_resp,
            "n_success": n_success,
            "lats": list(lats),
            "converted": converted,
        }
    # Noise that must be ignored:
    w.track("u0", "signup", at=T0 - timedelta(minutes=5), value=999.0)  # before exposure
    w.track("never-exposed", "signup", value=5.0)  # unit never exposed
    w.expose("u0", "a", exp=2)  # other experiment
    w.add(type="track", unit_id="u1", name="signup", value=100.0, experiment_id=2)
    return w


def _truth(world: World) -> dict[str, dict[str, Any]]:
    return world.truth  # type: ignore[attr-defined,no-any-return]


def test_load_experiment(world: World) -> None:
    exp = load_experiment(world.con, "exp")
    assert exp.id == 1
    assert exp.is_simulated is True
    assert exp.variants == ("control", "treatment")
    assert exp.started_at is not None and exp.stopped_at is not None
    with pytest.raises(AggregationError):
        load_experiment(world.con, "missing")


def test_exposure_counts(world: World) -> None:
    exp = load_experiment(world.con, "exp")
    assert exposure_counts(world.con, exp) == {"control": 30, "treatment": 30}


def test_conversion_counts_exclude_pre_exposure_and_unexposed(world: World) -> None:
    exp = load_experiment(world.con, "exp")
    expected = {}
    for v in ("control", "treatment"):
        units = [u for u, t in _truth(world).items() if t["variant"] == v]
        expected[v] = (sum(_truth(world)[u]["converted"] for u in units), len(units))
    assert conversion_counts(world.con, exp, "signup") == expected


def test_mean_stats_include_zeros(world: World) -> None:
    exp = load_experiment(world.con, "exp")
    got = mean_stats(world.con, exp, "ai_response", "cost_usd")
    for v in ("control", "treatment"):
        totals = np.array([t["cost"] for t in _truth(world).values() if t["variant"] == v])
        assert got[v].n == totals.size == 30
        assert got[v].mean == pytest.approx(totals.mean(), rel=1e-12)
        assert got[v].variance == pytest.approx(totals.var(ddof=1), rel=1e-9)

    counts = mean_stats(world.con, exp, "ai_response", "count")
    for v in ("control", "treatment"):
        n_resp = np.array([t["n_resp"] for t in _truth(world).values() if t["variant"] == v])
        assert counts[v].mean == pytest.approx(n_resp.mean())


def test_ratio_stats_cost_per_success(world: World) -> None:
    exp = load_experiment(world.con, "exp")
    got = ratio_stats(world.con, exp, ("ai_response", "cost_usd"), ("ai_success", "count"))
    for v in ("control", "treatment"):
        rows = [t for t in _truth(world).values() if t["variant"] == v]
        num = np.array([t["cost"] for t in rows])
        den = np.array([t["n_success"] for t in rows], dtype=float)
        ref = np.cov(num, den, ddof=1)
        assert got[v].n == 30
        assert got[v].mean_num == pytest.approx(num.mean())
        assert got[v].mean_den == pytest.approx(den.mean())
        assert got[v].var_num == pytest.approx(ref[0, 0], rel=1e-9)
        assert got[v].var_den == pytest.approx(ref[1, 1], rel=1e-9)
        assert got[v].cov == pytest.approx(ref[0, 1], rel=1e-9)


def test_request_values_for_cluster_bootstrap(world: World) -> None:
    exp = load_experiment(world.con, "exp")
    got = request_values(world.con, exp, "ai_response", "latency_ms")
    for v in ("control", "treatment"):
        values, units = got[v]
        expected = sorted(
            (u, lat) for u, t in _truth(world).items() if t["variant"] == v for lat in t["lats"]
        )
        got_pairs = sorted(zip(units.tolist(), values.tolist(), strict=True))
        assert [u for u, _ in got_pairs] == [u for u, _ in expected]
        assert [x for _, x in got_pairs] == pytest.approx([x for _, x in expected])
        assert values.dtype == np.float64
    with pytest.raises(ValueError):
        request_values(world.con, exp, "ai_response", "count")


def test_invalid_field() -> None:
    w = World()
    exp = load_experiment(w.con, "exp")
    with pytest.raises(ValueError):
        mean_stats(w.con, exp, "signup", "email")


def test_empty_and_tiny_variants() -> None:
    w = World()
    exp = load_experiment(w.con, "exp")
    assert exposure_counts(w.con, exp) == {"control": 0, "treatment": 0}
    assert mean_stats(w.con, exp, "signup") == {}
    w.expose("solo", "control")
    w.track("solo", "signup", value=3.0)
    single = mean_stats(w.con, exp, "signup")
    assert single["control"].n == 1
    assert single["control"].variance == 0.0  # NULL sample variance mapped for n < 2
    assert "treatment" not in single
    assert ratio_stats(w.con, exp, ("signup", "value"), ("signup", "count")) == {}


def test_unit_in_two_variants_is_an_integrity_error() -> None:
    w = World()
    exp = load_experiment(w.con, "exp")
    w.expose("u1", "control")
    w.expose("u1", "treatment")
    with pytest.raises(AggregationError, match="more than one variant"):
        exposure_counts(w.con, exp)


def test_tables_constant_matches_views_created() -> None:
    assert analytics.TABLES == ("experiments", "variants", "experiment_lifecycle", "events")


# --- cohorts and data window -----------------------------------------------------------


def _cohort_world() -> World:
    w = World()
    # Day 0: 3 control (1 converts), 2 treatment (2 convert). Day 1: 2 control (0), 2 treatment (1).
    plan = [
        ("c0", "control", 0, True), ("c1", "control", 0, False), ("c2", "control", 0, False),
        ("t0", "treatment", 0, True), ("t1", "treatment", 0, True),
        ("c3", "control", 1, False), ("c4", "control", 1, False),
        ("t2", "treatment", 1, True), ("t3", "treatment", 1, False),
    ]  # fmt: skip
    for unit, variant, day, converted in plan:
        at = T0 + timedelta(days=day, hours=3)
        w.expose(unit, variant, at=at)
        w.track(unit, "visit", at=at + timedelta(minutes=1), value=2.0 + day)
        w.track(unit, "visit", at=at + timedelta(minutes=2), value=1.0)
        if converted:
            # Converting days later still counts for the cohort of first exposure.
            w.track(unit, "signup", at=at + timedelta(days=2))
    w.expose("c0", "control", at=T0 + timedelta(days=1, hours=5))  # repeat: still cohort 0
    return w


def test_cohort_conversion_counts() -> None:
    w = _cohort_world()
    exp = load_experiment(w.con, "exp")
    assert analytics.cohort_conversion_counts(w.con, exp, "signup") == {
        0: {"control": (1, 3), "treatment": (2, 2)},
        1: {"control": (0, 2), "treatment": (1, 2)},
    }


def test_cohort_mean_stats() -> None:
    w = _cohort_world()
    exp = load_experiment(w.con, "exp")
    out = analytics.cohort_mean_stats(w.con, exp, "visit")
    # Every unit's total is 3.0 on day 0 and 4.0 on day 1.
    assert out[0]["control"].n == 3 and out[0]["control"].mean == pytest.approx(3.0)
    assert out[0]["control"].variance == 0.0
    assert out[1]["treatment"].mean == pytest.approx(4.0)
    assert set(out) == {0, 1}


def test_data_window() -> None:
    w = _cohort_world()
    exp = load_experiment(w.con, "exp")
    first, last = analytics.data_window(w.con, exp)  # type: ignore[misc]
    assert first == T0 + timedelta(hours=3)
    assert last == T0 + timedelta(days=3, hours=3)  # day-1 signup, two days later
    empty = World()
    assert analytics.data_window(empty.con, load_experiment(empty.con, "exp")) is None


def test_float_aggregates_are_bit_identical_across_thread_counts(world: World) -> None:
    exp = load_experiment(world.con, "exp")
    results = []
    for threads in (1, 4, 1, 8):
        world.con.execute(f"SET threads = {threads}")
        results.append((
            mean_stats(world.con, exp, "ai_response", "cost_usd"),
            ratio_stats(world.con, exp, ("ai_response", "cost_usd"), ("ai_response", "count")),
            analytics.cohort_mean_stats(world.con, exp, "ai_response", "latency_ms"),
        ))  # fmt: skip
    assert all(r == results[0] for r in results)  # exact equality, not approx


# --- Segments and per-unit totals (D-038) -------------------------------------------------


def test_segment_breakdown_uses_the_first_exposure() -> None:
    w = World()
    truth: dict[str, dict[str, list[int]]] = {}
    for i in range(40):
        unit, variant = f"s{i}", ("control" if i % 2 == 0 else "treatment")
        segment = ["mobile", "desktop", None][i % 3]
        w.add(type="exposure", unit_id=unit, variant=variant, segment=segment,
              schema_version=2 if segment else 1)  # fmt: skip
        # A later exposure with another segment must not move the unit.
        w.add(type="exposure", unit_id=unit, variant=variant, segment="tablet",
              schema_version=2, client_ts=T0 + timedelta(hours=1))  # fmt: skip
        converted = i % 4 == 0
        if converted:
            w.track(unit, "signup", value=float(i))
        if segment:
            cell = truth.setdefault(segment, {}).setdefault(variant, [0, 0, 0])
            cell[0] += converted
            cell[1] += 1
            cell[2] += i if converted else 0
    ref = load_experiment(w.con, "exp")
    counts = segment_conversion_counts(w.con, ref, "signup")
    assert set(counts) == {"mobile", "desktop"}  # no "tablet", and unsegmented units excluded
    for seg, arms in truth.items():
        for variant, (x, n, _) in arms.items():
            assert counts[seg][variant] == (x, n)
    means = segment_mean_stats(w.con, ref, "signup", "value")
    for seg, arms in truth.items():
        for variant, (_, n, total) in arms.items():
            assert means[seg][variant].n == n
            assert means[seg][variant].mean == pytest.approx(total / n)


def test_segments_empty_without_version_2_exposures(world: World) -> None:
    ref = load_experiment(world.con, "exp")
    assert segment_conversion_counts(world.con, ref, "signup") == {}
    assert segment_mean_stats(world.con, ref, "signup") == {}


def test_unit_totals_match_per_unit_truth(world: World) -> None:
    ref = load_experiment(world.con, "exp")
    totals = unit_totals(world.con, ref, "ai_response", "cost_usd")
    truth = _truth(world)
    for variant in ("control", "treatment"):
        expected = sorted(t["cost"] for t in truth.values() if t["variant"] == variant)
        assert sorted(totals[variant].tolist()) == pytest.approx(expected)
