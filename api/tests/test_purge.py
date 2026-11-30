"""Purging expired sandboxes (design.md §7.4, migration 007, D-059).

Only purge_expired_sandboxes() deletes, only rows of visitor workspaces past expires_at,
and owner rows stay undeletable even with the purge flag forced on.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar

import psycopg
import pytest

from app import store
from app.schemas import AmendmentCreate, ExperimentCreate, OfflineEvalCreate
from tests import factories

pytestmark = pytest.mark.db
Conn = psycopg.Connection[Any]
TABLES = ("variants", "preregistrations", "preregistration_amendments", "experiment_lifecycle",
          "result_views", "offline_evals", "analyst_runs", "events")  # fmt: skip


class _Run:
    job, verdict, output, provider, model, attempts, flagged = (
        "analysis", "Kill", {"summary": "Simulated."}, "groq", "m", 1, False)  # fmt: skip
    calls: ClassVar[dict[str, Any]] = {}
    trace: ClassVar[dict[str, Any]] = {}
    failures: ClassVar[list[str]] = []
    stats_verdict = "dont_ship"


def _sandbox(conn: Conn, expires_in: float) -> uuid.UUID:
    digest = hashlib.sha256(uuid.uuid4().bytes).hexdigest()
    return store.create_sandbox(conn, digest, datetime.now(UTC) + timedelta(seconds=expires_in))


def _fill(conn: Conn, ws: uuid.UUID) -> str:
    """A sandbox experiment with a row in every table that refuses deletes."""
    body = ExperimentCreate.model_validate(factories.experiment())
    key = store.create_experiment(conn, body, workspace_id=ws).key
    store.add_offline_eval(conn, key, OfflineEvalCreate.model_validate({
        "variant": "treatment", "metric_key": body.preregistration.primary_metric.key,
        "eval_name": "judge", "offline_delta": 0.02, "offline_se": 0.01, "same_scale": True}))  # fmt: skip
    store.lock(conn, key)
    store.add_amendment(conn, key, AmendmentCreate(
        reason="Clarify", preregistration=body.preregistration.model_copy(
            update={"hypothesis": "Clarified"})))  # fmt: skip
    store.start(conn, key)
    store.record_view(conn, key, 10)
    store.insert_analyst_run(conn, key, _Run())
    run_id, _ = store.create_playground_run(conn, ws, "real-win", 2)
    store.decide_playground_run(conn, run_id, "launch", 3)
    return key


def _count(conn: Conn, ws: uuid.UUID) -> dict[str, int]:
    out = {}
    for t in TABLES:
        row = conn.execute(
            f"select count(*) from {t} x join experiments e on e.id = x.experiment_id"
            " where e.workspace_id = %s", (ws,)).fetchone()  # fmt: skip
        out[t] = row[0] if row else 0
    for sql, name in (
        ("select count(*) from experiments where workspace_id = %s", "experiments"),
        ("select count(*) from playground_runs where workspace_id = %s", "playground_runs"),
        ("select count(*) from playground_decisions d join playground_runs r on r.id = d.run_id"
         " where r.workspace_id = %s", "playground_decisions"),
        ("select count(*) from workspaces where id = %s", "workspaces"),
    ):  # fmt: skip
        row = conn.execute(sql, (ws,)).fetchone()
        out[name] = row[0] if row else 0
    return out


def test_an_expired_sandbox_is_purged_completely_and_nothing_else(conn: Conn) -> None:
    expiring, alive = _sandbox(conn, 1.5), _sandbox(conn, 3600)
    _fill(conn, expiring)
    _fill(conn, alive)
    owner = store.create_experiment(
        conn, ExperimentCreate.model_validate(factories.experiment())
    ).key
    store.lock(conn, owner)
    before_alive = _count(conn, alive)
    assert all(v >= 1 for k, v in _count(conn, expiring).items() if k != "events")

    # Before expiry, even the purge leaves it alone.
    store.purge_expired_sandboxes(conn)
    assert _count(conn, expiring)["experiments"] == 1
    time.sleep(1.6)

    assert store.purge_expired_sandboxes(conn) >= 1
    assert set(_count(conn, expiring).values()) == {0}
    assert _count(conn, alive) == before_alive
    assert store.get_experiment(conn, owner).preregistration.status == "locked"
    assert store.purge_expired_sandboxes(conn) == 0  # idempotent


def test_owner_rows_stay_undeletable_with_the_flag_forced_on(conn: Conn) -> None:
    key = store.create_experiment(conn, ExperimentCreate.model_validate(factories.experiment())).key
    store.lock(conn, key)
    store.start(conn, key)
    statements = [
        "delete from preregistrations where experiment_id = (select id from experiments where key = %s)",
        "delete from variants where experiment_id = (select id from experiments where key = %s)",
        "delete from experiment_lifecycle where experiment_id = (select id from experiments where key = %s)",
        "delete from experiments where key = %s",
    ]  # fmt: skip
    for sql in statements:
        with pytest.raises(psycopg.errors.RestrictViolation), conn.transaction():
            conn.execute("select set_config('experimentlab.purge', 'on', true)")
            conn.execute(sql, (key,))
    with pytest.raises(psycopg.errors.RestrictViolation), conn.transaction():
        conn.execute("select set_config('experimentlab.purge', 'on', true)")
        conn.execute("delete from workspaces where id = %s", (store.OWNER_WORKSPACE,))
    assert store.get_experiment(conn, key).status == "running"


def test_expired_rows_are_not_deletable_without_the_purge_function(conn: Conn) -> None:
    ws = _sandbox(conn, 1.0)
    key = _fill(conn, ws)
    time.sleep(1.1)
    for sql in (
        "delete from variants where experiment_id = (select id from experiments where key = %s)",
        "delete from experiments where key = %s",
    ):  # fmt: skip
        with pytest.raises(psycopg.errors.RestrictViolation):
            conn.execute(sql, (key,))
    with pytest.raises(psycopg.errors.RestrictViolation):
        conn.execute("delete from workspaces where id = %s", (ws,))
    store.purge_expired_sandboxes(conn)
    assert _count(conn, ws)["workspaces"] == 0


def test_the_flag_does_not_outlive_the_purge(conn: Conn) -> None:
    with conn.transaction():
        conn.execute("select purge_expired_sandboxes()")
        row = conn.execute("select current_setting('experimentlab.purge', true)").fetchone()
    assert row == ("off",)
