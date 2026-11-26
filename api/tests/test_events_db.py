"""Phase 3 database rules: lifecycle, events, and SQL assignment parity (raw SQL)."""

from __future__ import annotations

import json
import uuid
from typing import Any

import psycopg
import pytest

from app import store
from app.schemas import ExperimentCreate
from scripts.generate_assignment_vectors import CONFIGS, OUTPUT
from tests import factories

pytestmark = pytest.mark.db

Conn = psycopg.Connection[Any]
VECTORS = json.loads(OUTPUT.read_text(encoding="ascii"))


def _experiment(conn: Conn, *, lock: bool = True, start: bool = True, stop: bool = False) -> int:
    body = ExperimentCreate.model_validate(factories.experiment())
    store.create_experiment(conn, body)
    if lock:
        store.lock(conn, body.key)
    if start:
        store.start(conn, body.key)
    if stop:
        store.stop(conn, body.key)
    row = conn.execute("select id from experiments where key = %s", (body.key,)).fetchone()
    assert row is not None
    return int(row[0])


def _assigned(conn: Conn, exp_id: int, unit: str) -> str:
    row = conn.execute("select experimentlab_assign(%s, %s)", (exp_id, unit)).fetchone()
    assert row is not None
    return str(row[0])


def _insert(conn: Conn, exp_id: int, **overrides: Any) -> Any:
    row: dict[str, Any] = {
        "event_id": str(uuid.uuid4()),
        "experiment_id": exp_id,
        "type": "track",
        "unit_id": "visitor-1",
        "variant": None,
        "name": "signup",
        "value": 1.0,
        "client_ts": "2026-11-26T00:00:00Z",
    }
    row.update(overrides)
    return conn.execute(
        "insert into events (event_id, experiment_id, type, unit_id, variant, name, value, client_ts)"
        " values (%(event_id)s, %(experiment_id)s, %(type)s, %(unit_id)s, %(variant)s, %(name)s,"
        " %(value)s, %(client_ts)s) on conflict (event_id) do nothing returning event_id",
        row,
    ).fetchone()


# --- SQL assignment parity with the shared vectors -------------------------------------


def test_sql_bucket_matches_shared_vectors(conn: Conn) -> None:
    cases = VECTORS["cases"]
    rows = conn.execute(
        "select experimentlab_bucket(s, u) from unnest(%s::text[], %s::text[]) as t(s, u)",
        ([c["salt"] for c in cases], [c["unit_id"] for c in cases]),
    ).fetchall()
    assert [r[0] for r in rows] == [c["bucket"] for c in cases]


@pytest.mark.parametrize(
    ("salt_index", "config"),
    [(0, "three_way"), (1, "five_way"), (2, "skewed_10_90"), (3, "tiny_arm")],
)
def test_sql_assign_matches_shared_vectors(conn: Conn, salt_index: int, config: str) -> None:
    salt = VECTORS["cases"] and sorted({c["salt"] for c in VECTORS["cases"]})[salt_index]
    with conn.transaction():
        row = conn.execute(
            "insert into experiments (key, name, salt) values (%s, 'vectors', %s) returning id",
            (factories.new_key(), salt),
        ).fetchone()
        assert row is not None
        for i, v in enumerate(CONFIGS[config]):
            conn.execute(
                "insert into variants (experiment_id, position, key, weight) values (%s, %s, %s, %s)",
                (row[0], i, v["key"], v["weight"]),
            )
    cases = [c for c in VECTORS["cases"] if c["salt"] == salt]
    got = conn.execute(
        "select experimentlab_assign(%s, u) from unnest(%s::text[]) as t(u)",
        (row[0], [c["unit_id"] for c in cases]),
    ).fetchall()
    assert [r[0] for r in got] == [c["variants"][config] for c in cases]


# --- lifecycle -------------------------------------------------------------------------


def test_lifecycle_rules(conn: Conn) -> None:
    draft = _experiment(conn, lock=False, start=False)
    with pytest.raises(psycopg.errors.RestrictViolation, match="only start after"):
        conn.execute("insert into experiment_lifecycle values (%s, 'started')", (draft,))

    locked = _experiment(conn, start=False)
    with pytest.raises(psycopg.errors.RestrictViolation, match="only stop after"):
        conn.execute("insert into experiment_lifecycle values (%s, 'stopped')", (locked,))

    running = _experiment(conn)
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute("insert into experiment_lifecycle values (%s, 'started')", (running,))
    for sql in (
        "update experiment_lifecycle set at = now() - interval '1 day' where experiment_id = %s",
        "delete from experiment_lifecycle where experiment_id = %s",
    ):
        with pytest.raises(psycopg.errors.RestrictViolation, match="append-only"):
            conn.execute(sql, (running,))
    with pytest.raises(psycopg.errors.RestrictViolation, match="truncate"):
        conn.execute("truncate experiment_lifecycle")


def test_lifecycle_at_is_server_time(conn: Conn) -> None:
    exp_id = _experiment(conn, start=False)
    conn.execute(
        "insert into experiment_lifecycle (experiment_id, event, at) values (%s, 'started', '2000-01-01')",
        (exp_id,),
    )
    row = conn.execute(
        "select at > now() - interval '1 minute' from experiment_lifecycle where experiment_id = %s",
        (exp_id,),
    ).fetchone()
    assert row == (True,)


@pytest.mark.parametrize(
    ("kwargs", "status"),
    [
        ({"lock": False, "start": False}, "draft"),
        ({"start": False}, "locked"),
        ({}, "running"),
        ({"stop": True}, "stopped"),
    ],
)
def test_status_function(conn: Conn, kwargs: dict[str, bool], status: str) -> None:
    exp_id = _experiment(conn, **kwargs)
    assert conn.execute("select experimentlab_status(%s)", (exp_id,)).fetchone() == (status,)


# --- events ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs", [{"lock": False, "start": False}, {"start": False}, {"stop": True}]
)
def test_events_only_for_running_experiments(conn: Conn, kwargs: dict[str, bool]) -> None:
    exp_id = _experiment(conn, **kwargs)
    with pytest.raises(psycopg.errors.RestrictViolation, match="is not running"):
        _insert(conn, exp_id)


def test_events_idempotent_on_event_id(conn: Conn) -> None:
    exp_id = _experiment(conn)
    event_id = str(uuid.uuid4())
    assert _insert(conn, exp_id, event_id=event_id) is not None
    assert _insert(conn, exp_id, event_id=event_id, value=999.0) is None  # ignored, not updated
    row = conn.execute(
        "select count(*), max(value) from events where event_id = %s", (event_id,)
    ).fetchone()
    assert row == (1, 1.0)


def test_exposure_variant_must_match_assignment(conn: Conn) -> None:
    exp_id = _experiment(conn)
    right = _assigned(conn, exp_id, "visitor-9")
    wrong = "treatment" if right == "control" else "control"
    base = {"type": "exposure", "unit_id": "visitor-9", "name": None, "value": None}
    assert _insert(conn, exp_id, variant=right, **base) is not None
    with pytest.raises(psycopg.errors.CheckViolation, match="does not match assignment"):
        _insert(conn, exp_id, variant=wrong, **base)


def test_received_at_is_server_time_and_events_are_immutable(conn: Conn) -> None:
    exp_id = _experiment(conn)
    event_id = str(uuid.uuid4())
    conn.execute(
        "insert into events (event_id, experiment_id, type, unit_id, name, client_ts, received_at)"
        " values (%s, %s, 'track', 'u', 'signup', now(), '2000-01-01')",
        (event_id, exp_id),
    )
    row = conn.execute(
        "select received_at > now() - interval '1 minute' from events where event_id = %s",
        (event_id,),
    ).fetchone()
    assert row == (True,)
    with pytest.raises(psycopg.errors.RestrictViolation, match="immutable"):
        conn.execute("update events set value = 5 where event_id = %s", (event_id,))


@pytest.mark.parametrize(
    "overrides",
    [
        {"type": "exposure", "variant": None, "name": None, "value": None},  # exposure w/o variant
        {"type": "track", "name": None},  # track w/o name
        {"type": "track", "variant": "control"},  # track with variant
        {"value": float("nan")},
        {"value": float("inf")},
        {"name": "Bad Name"},
        {"unit_id": ""},
        {"type": "click"},
    ],
)
def test_event_shape_constraints(conn: Conn, overrides: dict[str, Any]) -> None:
    exp_id = _experiment(conn)
    with pytest.raises((psycopg.errors.CheckViolation, psycopg.errors.RaiseException)):
        _insert(conn, exp_id, **overrides)


def test_negative_cost_and_latency_rejected(conn: Conn) -> None:
    exp_id = _experiment(conn)
    for column in ("cost_usd", "latency_ms"):
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                f"insert into events (event_id, experiment_id, type, unit_id, name, {column}, client_ts)"
                " values (%s, %s, 'track', 'u', 'x', -1, now())",
                (str(uuid.uuid4()), exp_id),
            )
