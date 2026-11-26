"""Database-level immutability (phase 2 exit criterion: locked pre-registrations can't be
modified). These tests bypass the application and write raw SQL, so they prove the
triggers enforce the rules on their own."""

from __future__ import annotations

import json
from typing import Any

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app import store
from app.prereg import canonical_json, chain_sha256, sha256_hex
from app.schemas import AmendmentCreate, ExperimentCreate
from tests import factories

pytestmark = pytest.mark.db

Conn = psycopg.Connection[Any]


def _create(conn: Conn, *, locked: bool, amendments: int = 0) -> int:
    body = ExperimentCreate.model_validate(factories.experiment())
    store.create_experiment(conn, body)
    if locked:
        store.lock(conn, body.key)
    for i in range(amendments):
        store.add_amendment(
            conn,
            body.key,
            AmendmentCreate(reason=f"amendment {i}", preregistration=body.preregistration),
        )
    row = conn.execute("select id from experiments where key = %s", (body.key,)).fetchone()
    assert row is not None
    return int(row[0])


def _lock_row(conn: Conn, exp_id: int) -> tuple[str, str]:
    row = conn.execute(
        "select canonical, sha256 from preregistrations where experiment_id = %s", (exp_id,)
    ).fetchone()
    assert row is not None
    return row[0], row[1]


# --- locked pre-registrations ----------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "update preregistrations set draft = '{\"hypothesis\": \"rewritten\"}' where experiment_id = %s",
        "update preregistrations set sha256 = repeat('0', 64) where experiment_id = %s",
        "update preregistrations set canonical = canonical || ' ' where experiment_id = %s",
        "update preregistrations set locked_at = null, canonical = null, sha256 = null where experiment_id = %s",
        "update preregistrations set updated_at = now() where experiment_id = %s",
        "delete from preregistrations where experiment_id = %s",
    ],
)  # fmt: skip
def test_locked_preregistration_cannot_be_modified(conn: Conn, sql: str) -> None:
    exp_id = _create(conn, locked=True)
    before = _lock_row(conn, exp_id)
    with pytest.raises(psycopg.errors.RestrictViolation, match="locked pre-registration"):
        conn.execute(sql, (exp_id,))
    assert _lock_row(conn, exp_id) == before


def test_draft_preregistration_can_be_edited(conn: Conn) -> None:
    exp_id = _create(conn, locked=False)
    conn.execute(
        "update preregistrations set draft = %s where experiment_id = %s",
        (Jsonb(factories.prereg(mde=0.03)), exp_id),
    )
    row = conn.execute(
        "select draft from preregistrations where experiment_id = %s", (exp_id,)
    ).fetchone()
    assert row is not None and row[0]["mde"] == 0.03


def test_lock_rejects_wrong_hash(conn: Conn) -> None:
    exp_id = _create(conn, locked=False)
    draft = conn.execute(
        "select draft from preregistrations where experiment_id = %s", (exp_id,)
    ).fetchone()
    assert draft is not None
    canonical = canonical_json({"experiment": {}, "preregistration": draft[0]})
    with pytest.raises(psycopg.errors.CheckViolation, match="sha256 does not match"):
        conn.execute(
            "update preregistrations set locked_at = now(), canonical = %s, sha256 = %s"
            " where experiment_id = %s",
            (canonical, "f" * 64, exp_id),
        )


def test_lock_rejects_canonical_that_differs_from_draft(conn: Conn) -> None:
    exp_id = _create(conn, locked=False)
    canonical = canonical_json({"experiment": {}, "preregistration": factories.prereg(mde=0.5)})
    with pytest.raises(psycopg.errors.CheckViolation, match="does not match the draft"):
        conn.execute(
            "update preregistrations set locked_at = now(), canonical = %s, sha256 = %s"
            " where experiment_id = %s",
            (canonical, sha256_hex(canonical), exp_id),
        )


def test_lock_cannot_edit_draft_at_the_same_time(conn: Conn) -> None:
    exp_id = _create(conn, locked=False)
    new_draft = factories.prereg(mde=0.04)
    canonical = canonical_json({"experiment": {}, "preregistration": new_draft})
    with pytest.raises(psycopg.errors.RestrictViolation, match="while locking"):
        conn.execute(
            "update preregistrations set draft = %s, locked_at = now(), canonical = %s,"
            " sha256 = %s where experiment_id = %s",
            (Jsonb(new_draft), canonical, sha256_hex(canonical), exp_id),
        )


def test_preregistration_cannot_be_inserted_already_locked(conn: Conn) -> None:
    row = conn.execute(
        "insert into experiments (key, name, salt) values (%s, 'x', %s) returning id",
        (factories.new_key(), factories.new_key().replace("-", "")),
    ).fetchone()
    assert row is not None
    with pytest.raises(psycopg.errors.RestrictViolation, match="created as drafts"):
        conn.execute(
            "insert into preregistrations (experiment_id, draft, locked_at, canonical, sha256)"
            " values (%s, '{}', now(), 'x', %s)",
            (row[0], sha256_hex("x")),
        )


def test_experiment_id_cannot_change(conn: Conn) -> None:
    a = _create(conn, locked=False)
    b_row = conn.execute(
        "insert into experiments (key, name, salt) values (%s, 'x', %s) returning id",
        (factories.new_key(), factories.new_key().replace("-", "")),
    ).fetchone()
    assert b_row is not None
    with pytest.raises(psycopg.errors.RestrictViolation, match="experiment_id cannot change"):
        conn.execute(
            "update preregistrations set experiment_id = %s where experiment_id = %s",
            (b_row[0], a),
        )


# --- experiments and variants ----------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "update experiments set salt = 'changed' where id = %s",
        "update experiments set name = 'renamed' where id = %s",
        "update experiments set is_simulated = not is_simulated where id = %s",
    ],
)
def test_experiments_are_immutable(conn: Conn, sql: str) -> None:
    exp_id = _create(conn, locked=False)
    with pytest.raises(psycopg.errors.RestrictViolation, match="experiments are immutable"):
        conn.execute(sql, (exp_id,))


def test_locked_experiment_cannot_be_deleted(conn: Conn) -> None:
    exp_id = _create(conn, locked=True)
    with pytest.raises(psycopg.errors.RestrictViolation, match="locked pre-registration"):
        conn.execute("delete from experiments where id = %s", (exp_id,))


@pytest.mark.parametrize(
    "sql",
    [
        "update variants set weight = 9000 where experiment_id = %s and position = 0",
        "update variants set key = 'renamed' where experiment_id = %s and position = 1",
        "delete from variants where experiment_id = %s",
    ],
)
def test_variants_are_immutable(conn: Conn, sql: str) -> None:
    exp_id = _create(conn, locked=False)
    with pytest.raises(psycopg.errors.RestrictViolation, match="variants are immutable"):
        conn.execute(sql, (exp_id,))


@pytest.mark.parametrize("weights", [[5000, 4000], [10000]])
def test_variant_allocation_checked_at_commit(conn: Conn, weights: list[int]) -> None:
    key = factories.new_key()
    with pytest.raises(psycopg.errors.CheckViolation, match="weights summing to 10000"):  # noqa: SIM117
        with conn.transaction():
            row = conn.execute(
                "insert into experiments (key, name, salt) values (%s, 'x', %s) returning id",
                (key, key.replace("-", "")),
            ).fetchone()
            assert row is not None
            for i, w in enumerate(weights):
                conn.execute(
                    "insert into variants (experiment_id, position, key, weight)"
                    " values (%s, %s, %s, %s)",
                    (row[0], i, f"v{i}", w),
                )
    assert conn.execute("select 1 from experiments where key = %s", (key,)).fetchone() is None


# --- amendments ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "update preregistration_amendments set reason = 'rewritten' where experiment_id = %s",
        "delete from preregistration_amendments where experiment_id = %s",
    ],
)
def test_amendments_are_append_only(conn: Conn, sql: str) -> None:
    exp_id = _create(conn, locked=True, amendments=1)
    with pytest.raises(psycopg.errors.RestrictViolation, match="append-only"):
        conn.execute(sql, (exp_id,))


def _insert_amendment(conn: Conn, exp_id: int, **overrides: Any) -> None:
    lock_canonical, lock_sha = _lock_row(conn, exp_id)
    doc = json.loads(lock_canonical)
    doc["amendment"] = {"seq": 1, "reason": "r"}
    canonical = canonical_json(doc)
    values = {
        "seq": 1,
        "reason": "r",
        "canonical": canonical,
        "previous_sha256": lock_sha,
        "sha256": chain_sha256(lock_sha, canonical),
    }
    values.update(overrides)
    conn.execute(
        "insert into preregistration_amendments"
        " (experiment_id, seq, reason, canonical, sha256, previous_sha256)"
        " values (%(id)s, %(seq)s, %(reason)s, %(canonical)s, %(sha256)s, %(previous_sha256)s)",
        {"id": exp_id, **values},
    )


def test_valid_raw_amendment_is_accepted(conn: Conn) -> None:
    exp_id = _create(conn, locked=True)
    _insert_amendment(conn, exp_id)
    row = conn.execute(
        "select count(*) from preregistration_amendments where experiment_id = %s", (exp_id,)
    ).fetchone()
    assert row == (1,)


def test_amendment_requires_locked_preregistration(conn: Conn) -> None:
    exp_id = _create(conn, locked=False)
    with pytest.raises(psycopg.errors.RestrictViolation, match="require a locked"):
        conn.execute(
            "insert into preregistration_amendments"
            " (experiment_id, seq, reason, canonical, sha256, previous_sha256)"
            " values (%s, 1, 'r', '{}', %s, %s)",
            (exp_id, "a" * 64, "b" * 64),
        )


def test_amendment_wrong_seq(conn: Conn) -> None:
    exp_id = _create(conn, locked=True)
    with pytest.raises(psycopg.errors.CheckViolation, match="seq must be 1"):
        _insert_amendment(conn, exp_id, seq=2)


def test_amendment_broken_chain(conn: Conn) -> None:
    exp_id = _create(conn, locked=True)
    with pytest.raises(psycopg.errors.CheckViolation, match="does not chain"):
        _insert_amendment(conn, exp_id, previous_sha256="c" * 64)


def test_amendment_wrong_hash(conn: Conn) -> None:
    exp_id = _create(conn, locked=True)
    with pytest.raises(psycopg.errors.CheckViolation, match="does not match its chain input"):
        _insert_amendment(conn, exp_id, sha256="d" * 64)


def test_amendment_cannot_change_assignment(conn: Conn) -> None:
    exp_id = _create(conn, locked=True)
    lock_canonical, lock_sha = _lock_row(conn, exp_id)
    doc = json.loads(lock_canonical)
    doc["experiment"]["variants"][0]["weight"] = 9000
    doc["experiment"]["variants"][1]["weight"] = 1000
    canonical = canonical_json(doc)
    with pytest.raises(psycopg.errors.CheckViolation, match="cannot change the experiment"):
        _insert_amendment(
            conn, exp_id, canonical=canonical, sha256=chain_sha256(lock_sha, canonical)
        )


def test_second_amendment_must_chain_to_first(conn: Conn) -> None:
    exp_id = _create(conn, locked=True, amendments=1)
    _lock_row(conn, exp_id)
    with pytest.raises(psycopg.errors.CheckViolation, match="seq must be 2"):
        _insert_amendment(conn, exp_id)  # seq 1 again
    with pytest.raises(psycopg.errors.CheckViolation, match="does not chain"):
        _insert_amendment(conn, exp_id, seq=2)  # chains to the lock hash, not amendment 1


# --- truncate --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "table", ["experiments", "variants", "preregistrations", "preregistration_amendments"]
)
def test_truncate_is_blocked(conn: Conn, table: str) -> None:
    with pytest.raises(psycopg.errors.RestrictViolation, match="truncate is not allowed"):
        conn.execute(f"truncate {table} cascade")
