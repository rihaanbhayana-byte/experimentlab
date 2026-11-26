"""Database access for experiments and pre-registrations.

Functions take a psycopg connection in autocommit mode and open their own transaction for
writes. State checks here give friendly 404/409 errors; the database triggers in
migrations/001_experiments.sql are the backstop that enforces immutability regardless.
"""

from __future__ import annotations

import json
import secrets
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.planning import plan_sample_size
from app.prereg import (
    amendment_document,
    canonical_json,
    chain_sha256,
    experiment_section,
    locked_document,
    sha256_hex,
    verify_chain,
)
from app.schemas import (
    AmendmentCreate,
    AmendmentOut,
    ConfigOut,
    ExperimentCreate,
    ExperimentOut,
    OfflineEvalCreate,
    OfflineEvalOut,
    PreRegistration,
    PreRegistrationOut,
    VariantOut,
)
from assignment import Variant

Connection = psycopg.Connection[Any]


class NotFoundError(Exception):
    pass


class ConflictError(Exception):
    pass


class UnprocessableError(Exception):
    pass


def _new_salt() -> str:
    return secrets.token_hex(8)


def create_experiment(
    conn: Connection, data: ExperimentCreate, *, salt: str | None = None
) -> ExperimentOut:
    """Create an experiment with a draft pre-registration. `salt` is for seed scripts and
    tests that need reproducible assignment; the API always generates a random one."""
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        try:
            cur.execute(
                "insert into experiments (key, name, salt, is_simulated)"
                " values (%s, %s, %s, %s) returning id",
                (data.key, data.name, salt or _new_salt(), data.is_simulated),
            )
        except psycopg.errors.UniqueViolation:
            raise ConflictError(f"experiment {data.key!r} already exists") from None
        row = cur.fetchone()
        assert row is not None
        cur.executemany(
            "insert into variants (experiment_id, position, key, weight) values (%s, %s, %s, %s)",
            [(row["id"], i, v.key, v.weight) for i, v in enumerate(data.variants)],
        )
        cur.execute(
            "insert into preregistrations (experiment_id, draft) values (%s, %s)",
            (row["id"], Jsonb(data.preregistration.model_dump(mode="json"))),
        )
    return get_experiment(conn, data.key)


def _load(
    cur: psycopg.Cursor[dict[str, Any]], key: str, *, for_update: bool = False
) -> dict[str, Any]:
    cur.execute(
        "select e.id, e.key, e.name, e.salt, e.is_simulated, e.created_at,"
        " p.draft, p.locked_at, p.canonical, p.sha256,"
        " experimentlab_status(e.id) as status,"
        " (select at from experiment_lifecycle l"
        "   where l.experiment_id = e.id and l.event = 'started') as started_at,"
        " (select at from experiment_lifecycle l"
        "   where l.experiment_id = e.id and l.event = 'stopped') as stopped_at"
        " from experiments e join preregistrations p on p.experiment_id = e.id"
        " where e.key = %s" + (" for update of p" if for_update else ""),
        (key,),
    )
    row = cur.fetchone()
    if row is None:
        raise NotFoundError(f"experiment {key!r} not found")
    cur.execute(
        "select key, weight from variants where experiment_id = %s order by position", (row["id"],)
    )
    row["variants"] = [Variant(v["key"], v["weight"]) for v in cur.fetchall()]
    return row


def _amendments(cur: psycopg.Cursor[dict[str, Any]], experiment_id: int) -> list[dict[str, Any]]:
    cur.execute(
        "select seq, reason, canonical, sha256, previous_sha256, created_at"
        " from preregistration_amendments where experiment_id = %s order by seq",
        (experiment_id,),
    )
    return cur.fetchall()


def get_experiment(conn: Connection, key: str) -> ExperimentOut:
    with conn.cursor(row_factory=dict_row) as cur:
        row = _load(cur, key)
        amendments = _amendments(cur, row["id"])

    if row["locked_at"] is None:
        prereg = PreRegistrationOut(
            status="draft",
            document=PreRegistration.model_validate(row["draft"]),
            planned_sample_size=None,
            locked_at=None,
            sha256=None,
            current_sha256=None,
            integrity="draft",
            amendments=[],
        )
    else:
        current = json.loads(amendments[-1]["canonical"] if amendments else row["canonical"])
        ok = (
            verify_chain(
                row["canonical"],
                row["sha256"],
                [(a["canonical"], a["sha256"], a["previous_sha256"]) for a in amendments],
            )
            and json.loads(row["canonical"])["preregistration"] == row["draft"]
        )
        prereg = PreRegistrationOut(
            status="locked",
            document=PreRegistration.model_validate(current["preregistration"]),
            planned_sample_size=current["planned_sample_size"],
            locked_at=row["locked_at"],
            sha256=row["sha256"],
            current_sha256=amendments[-1]["sha256"] if amendments else row["sha256"],
            integrity="verified" if ok else "failed",
            amendments=[
                AmendmentOut(**{k: a[k] for k in AmendmentOut.model_fields}) for a in amendments
            ],
        )
    return ExperimentOut(
        key=row["key"],
        name=row["name"],
        is_simulated=row["is_simulated"],
        created_at=row["created_at"],
        status=row["status"],
        started_at=row["started_at"],
        stopped_at=row["stopped_at"],
        variants=[VariantOut(key=v.key, weight=v.weight) for v in row["variants"]],
        preregistration=prereg,
    )


_TRANSITIONS = {
    "started": ("locked", "only a locked, not-yet-started experiment can start"),
    "stopped": ("running", "only a running experiment can stop"),
}


def _transition(conn: Connection, key: str, event: str) -> ExperimentOut:
    required, message = _TRANSITIONS[event]
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        row = _load(cur, key, for_update=True)  # row lock serializes concurrent transitions
        if row["status"] != required:
            raise ConflictError(f"{message} (status: {row['status']})")
        cur.execute(
            "insert into experiment_lifecycle (experiment_id, event) values (%s, %s)",
            (row["id"], event),
        )
    return get_experiment(conn, key)


def start(conn: Connection, key: str) -> ExperimentOut:
    """Start collecting events. Requires a locked pre-registration; happens once."""
    return _transition(conn, key, "started")


def stop(conn: Connection, key: str) -> ExperimentOut:
    """Stop collecting events. Final: a stopped experiment cannot restart (D-016)."""
    return _transition(conn, key, "stopped")


def update_draft(conn: Connection, key: str, prereg: PreRegistration) -> ExperimentOut:
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        row = _load(cur, key, for_update=True)
        if row["locked_at"] is not None:
            raise ConflictError("pre-registration is locked; submit an amendment instead")
        cur.execute(
            "update preregistrations set draft = %s, updated_at = now() where experiment_id = %s",
            (Jsonb(prereg.model_dump(mode="json")), row["id"]),
        )
    return get_experiment(conn, key)


def lock(conn: Connection, key: str) -> ExperimentOut:
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        row = _load(cur, key, for_update=True)
        if row["locked_at"] is not None:
            raise ConflictError("pre-registration is already locked")
        prereg = PreRegistration.model_validate(row["draft"])
        doc = locked_document(
            experiment_section(row["key"], row["salt"], row["variants"]),
            prereg,
            plan_sample_size(prereg, row["variants"]),
        )
        canonical = canonical_json(doc)
        cur.execute(
            "update preregistrations set locked_at = now(), canonical = %s, sha256 = %s"
            " where experiment_id = %s",
            (canonical, sha256_hex(canonical), row["id"]),
        )
    return get_experiment(conn, key)


def add_amendment(conn: Connection, key: str, data: AmendmentCreate) -> ExperimentOut:
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        row = _load(cur, key, for_update=True)
        if row["locked_at"] is None:
            raise ConflictError("pre-registration is still a draft; edit it or lock it first")
        amendments = _amendments(cur, row["id"])
        seq = len(amendments) + 1
        previous = amendments[-1]["sha256"] if amendments else row["sha256"]
        # Reuse the locked experiment section verbatim: amendments can't change assignment.
        experiment = json.loads(row["canonical"])["experiment"]
        variants = [Variant(v["key"], v["weight"]) for v in experiment["variants"]]
        doc = amendment_document(
            seq,
            data.reason,
            experiment,
            data.preregistration,
            plan_sample_size(data.preregistration, variants),
        )
        canonical = canonical_json(doc)
        cur.execute(
            "insert into preregistration_amendments"
            " (experiment_id, seq, reason, canonical, sha256, previous_sha256)"
            " values (%s, %s, %s, %s, %s, %s)",
            (row["id"], seq, data.reason, canonical, chain_sha256(previous, canonical), previous),
        )
    return get_experiment(conn, key)


def get_config(conn: Connection, key: str) -> ConfigOut:
    with conn.cursor(row_factory=dict_row) as cur:
        row = _load(cur, key)
    if row["locked_at"] is None:
        raise ConflictError("experiment has no locked pre-registration yet")
    # Serve exactly what was hashed at lock time.
    experiment = json.loads(row["canonical"])["experiment"]
    return ConfigOut(
        experiment_key=experiment["key"],
        salt=experiment["salt"],
        variants=[VariantOut(**v) for v in experiment["variants"]],
        preregistration_sha256=row["sha256"],
    )


def list_experiment_keys(conn: Connection) -> list[str]:
    """All experiment keys, newest first."""
    return [
        r[0]
        for r in conn.execute(
            "select e.key from experiments e join preregistrations p on p.experiment_id = e.id"
            " order by e.created_at desc, e.id desc"
        )
    ]


# --- Result views (peeking log, D-025) ---------------------------------------------------


def record_view(conn: Connection, key: str, n_units: int) -> None:
    """Log that results were viewed at `n_units`. Only running experiments log views."""
    conn.execute(
        "insert into result_views (experiment_id, n_units)"
        " select id, %s from experiments where key = %s",
        (n_units, key),
    )


def view_ns(conn: Connection, key: str) -> list[int]:
    return [
        r[0]
        for r in conn.execute(
            "select v.n_units from result_views v join experiments e on e.id = v.experiment_id"
            " where e.key = %s order by v.id",
            (key,),
        )
    ]


# --- Offline evals (D-025) ---------------------------------------------------------------


def add_offline_eval(conn: Connection, key: str, data: OfflineEvalCreate) -> OfflineEvalOut:
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        row = _load(cur, key, for_update=True)
        if row["status"] not in ("draft", "locked"):
            raise ConflictError(
                f"offline evals can only be added before the experiment starts (status: "
                f"{row['status']})"
            )
        variants = [v.key for v in row["variants"]]
        if data.variant not in variants[1:]:
            raise UnprocessableError(
                f"variant must be a treatment variant ({', '.join(variants[1:])}); offline "
                "deltas are treatment minus control"
            )
        cur.execute(
            "insert into offline_evals (experiment_id, variant, metric_key, eval_name,"
            " offline_delta, offline_se, same_scale)"
            " values (%s, %s, %s, %s, %s, %s, %s) returning created_at",
            (row["id"], data.variant, data.metric_key, data.eval_name, data.offline_delta,
             data.offline_se, data.same_scale),
        )  # fmt: skip
        created = cur.fetchone()
        assert created is not None
    return OfflineEvalOut(**data.model_dump(), created_at=created["created_at"])


def list_offline_evals(conn: Connection, key: str) -> list[OfflineEvalOut]:
    with conn.cursor(row_factory=dict_row) as cur:
        row = _load(cur, key)
        cur.execute(
            "select variant, metric_key, eval_name, offline_delta, offline_se, same_scale,"
            " created_at from offline_evals where experiment_id = %s order by id",
            (row["id"],),
        )
        return [OfflineEvalOut(**r) for r in cur.fetchall()]
