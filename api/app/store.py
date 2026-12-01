"""Database access for experiments and pre-registrations.

Functions take a psycopg connection in autocommit mode and open their own transaction for
writes. State checks here give friendly 404/409 errors; the database triggers in
migrations/001_experiments.sql are the backstop that enforces immutability regardless.
"""

from __future__ import annotations

import json
import secrets
import uuid
from collections.abc import Sequence
from datetime import datetime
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
    ActivityItem,
    AmendmentCreate,
    AmendmentOut,
    AnalystRunOut,
    ConfigOut,
    DecisionRecordOut,
    ExperimentCreate,
    ExperimentOut,
    OfflineEvalCreate,
    OfflineEvalOut,
    PreRegistration,
    PreRegistrationOut,
    ToolCallOut,
    VariantOut,
)
from assignment import Variant

Connection = psycopg.Connection[Any]

# The one owner workspace (migration 006). Every experiment created with the admin token,
# and every experiment that existed before sandboxes, belongs to it.
OWNER_WORKSPACE = uuid.UUID(int=0)
SANDBOX_LIMIT = 5


class NotFoundError(Exception):
    pass


class ConflictError(Exception):
    pass


class UnprocessableError(Exception):
    pass


def _new_salt() -> str:
    return secrets.token_hex(8)


def create_experiment(
    conn: Connection,
    data: ExperimentCreate,
    *,
    salt: str | None = None,
    workspace_id: uuid.UUID = OWNER_WORKSPACE,
) -> ExperimentOut:
    """Create an experiment with a draft pre-registration. `salt` is for seed scripts and
    tests that need reproducible assignment; the API always generates a random one.
    A sandbox experiment is stored as simulated whatever `is_simulated` says (trigger)."""
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        try:
            cur.execute(
                "insert into experiments (key, name, salt, is_simulated, workspace_id)"
                " values (%s, %s, %s, %s, %s) returning id",
                (data.key, data.name, salt or _new_salt(), data.is_simulated, workspace_id),
            )
        except psycopg.errors.UniqueViolation:
            raise ConflictError(f"experiment {data.key!r} already exists") from None
        except psycopg.errors.CheckViolation as e:
            if "at most" not in str(e):
                raise
            raise ConflictError(
                f"Your sandbox already has {SANDBOX_LIMIT} experiments, the most it can hold."
            ) from None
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
        "select e.id, e.key, e.name, e.salt, e.is_simulated, e.created_at, e.workspace_id,"
        " (e.workspace_id <> '00000000-0000-0000-0000-000000000000') as is_sandbox,"
        " p.draft, p.locked_at, p.canonical, p.sha256,"
        " experimentlab_status(e.id) as status,"
        " (select at from experiment_lifecycle l"
        "   where l.experiment_id = e.id and l.event = 'started') as started_at,"
        " (select at from experiment_lifecycle l"
        "   where l.experiment_id = e.id and l.event = 'stopped') as stopped_at,"
        " (select at from experiment_lifecycle l"
        "   where l.experiment_id = e.id and l.event = 'concluded') as concluded_at"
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
        is_sandbox=row["is_sandbox"],
        created_at=row["created_at"],
        status=row["status"],
        started_at=row["started_at"],
        stopped_at=row["stopped_at"],
        concluded_at=row["concluded_at"],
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


def _in_workspaces(alias: str) -> str:
    """SQL filter on the named `ws` parameter (a uuid array); NULL means every workspace."""
    return f"(%(ws)s::uuid[] is null or {alias}.workspace_id = any(%(ws)s::uuid[]))"


def _ws(workspaces: Sequence[uuid.UUID] | None) -> dict[str, Any]:
    return {"ws": None if workspaces is None else list(workspaces)}


def list_experiment_keys(
    conn: Connection, workspaces: Sequence[uuid.UUID] | None = None
) -> list[str]:
    """Experiment keys in `workspaces` (None: all), newest first."""
    return [
        r[0]
        for r in conn.execute(
            "select e.key from experiments e join preregistrations p on p.experiment_id = e.id"
            f" where {_in_workspaces('e')} order by e.created_at desc, e.id desc",
            _ws(workspaces),
        )
    ]


# --- Workspaces and sandboxes (migration 006, D-050) ------------------------------------


def experiment_workspace(conn: Connection, key: str) -> uuid.UUID:
    row = conn.execute("select workspace_id from experiments where key = %s", (key,)).fetchone()
    if row is None:
        raise NotFoundError(f"experiment {key!r} not found")
    return uuid.UUID(str(row[0]))


def create_sandbox(conn: Connection, token_sha256: str, expires_at: datetime) -> uuid.UUID:
    ws = uuid.uuid4()
    conn.execute(
        "insert into workspaces (id, kind, token_sha256, expires_at)"
        " values (%s, 'visitor', %s, %s)",
        (ws, token_sha256, expires_at),
    )
    return ws


def find_sandbox(conn: Connection, token_sha256: str) -> tuple[uuid.UUID, datetime] | None:
    """The sandbox for a token hash, with its expiry (expired ones too)."""
    row = conn.execute(
        "select id, expires_at from workspaces where kind = 'visitor' and token_sha256 = %s",
        (token_sha256,),
    ).fetchone()
    return None if row is None else (uuid.UUID(str(row[0])), row[1])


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


# --- AI analyst runs and conclude (D-036) -------------------------------------------------

_RUN_COLUMNS = (
    "r.id, e.key as experiment_key, r.job, e.is_simulated, r.verdict, r.output, r.evidence,"
    " r.provider, r.model, r.attempts, r.trace, r.flagged, r.created_at"
)


def _run_out(row: dict[str, Any]) -> AnalystRunOut:
    trace = dict(row["trace"])
    return AnalystRunOut(
        id=row["id"], experiment_key=row["experiment_key"], job=row["job"],
        is_simulated=row["is_simulated"], verdict=row["verdict"],
        stats_verdict=trace.pop("stats_verdict", None), output=row["output"],
        provider=row["provider"], model=row["model"], attempts=row["attempts"],
        flagged=row["flagged"], failures=trace.pop("failures", []),
        fallbacks=trace.get("fallbacks", []), trace=trace,
        tool_calls=[ToolCallOut(call_id=k, tool=v["tool"], args=v.get("args", {}))
                    for k, v in row["evidence"].items()],
        created_at=row["created_at"],
    )  # fmt: skip


def insert_analyst_run(conn: Connection, key: str, run: Any) -> AnalystRunOut:
    """Store an `analyst.AnalystRun` (append-only). `evidence` keeps the full tool log."""
    trace = {**run.trace, "failures": run.failures, "stats_verdict": run.stats_verdict}
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        row = _load(cur, key)
        cur.execute(
            "insert into analyst_runs (experiment_id, job, verdict, output, evidence, provider,"
            " model, attempts, trace, flagged) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
            " returning id",
            (row["id"], run.job, run.verdict, Jsonb(run.output), Jsonb(run.calls), run.provider,
             run.model, run.attempts, Jsonb(trace), run.flagged),
        )  # fmt: skip
        created = cur.fetchone()
        assert created is not None
    return get_analyst_run(conn, key, created["id"])


def get_analyst_run(conn: Connection, key: str, run_id: int) -> AnalystRunOut:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"select {_RUN_COLUMNS} from analyst_runs r join experiments e"
            " on e.id = r.experiment_id where e.key = %s and r.id = %s",
            (key, run_id),
        )
        row = cur.fetchone()
    if row is None:
        raise NotFoundError(f"analyst run {run_id} not found for experiment {key!r}")
    return _run_out(row)


def latest_analyst_run(conn: Connection, key: str, job: str) -> AnalystRunOut | None:
    with conn.cursor(row_factory=dict_row) as cur:
        _load(cur, key)  # 404 for an unknown experiment
        cur.execute(
            f"select {_RUN_COLUMNS} from analyst_runs r join experiments e"
            " on e.id = r.experiment_id where e.key = %s and r.job = %s"
            " order by r.id desc limit 1",
            (key, job),
        )
        row = cur.fetchone()
    return None if row is None else _run_out(row)


def conclude(
    conn: Connection,
    key: str,
    *,
    run: AnalystRunOut,
    decision: str,
    rationale: str,
    decided_by: str,
    markdown: str,
) -> ExperimentOut:
    """Conclude: stop (if running), record 'concluded' and the frozen memo, atomically."""
    if run.job != "analysis" or run.experiment_key != key:
        raise UnprocessableError("conclude needs an analysis run of this experiment")
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        row = _load(cur, key, for_update=True)
        if row["status"] not in ("running", "stopped"):
            raise ConflictError(
                f"only a running or stopped experiment can be concluded (status: {row['status']})"
            )
        if row["status"] == "running":
            cur.execute(
                "insert into experiment_lifecycle (experiment_id, event) values (%s, 'stopped')",
                (row["id"],),
            )
        cur.execute(
            "insert into experiment_lifecycle (experiment_id, event) values (%s, 'concluded')",
            (row["id"],),
        )
        cur.execute(
            "insert into decision_memos (experiment_id, analyst_run_id, analyst_verdict,"
            " human_decision, rationale, decided_by, markdown, sha256, is_simulated)"
            " values (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (row["id"], run.id, run.verdict, decision, rationale, decided_by, markdown,
             sha256_hex(markdown), row["is_simulated"]),
        )  # fmt: skip
    return get_experiment(conn, key)


def get_decision_memo(conn: Connection, key: str) -> tuple[DecisionRecordOut, str] | None:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "select m.* from decision_memos m join experiments e on e.id = m.experiment_id"
            " where e.key = %s",
            (key,),
        )
        row = cur.fetchone()
    if row is None:
        return None
    return DecisionRecordOut(**{k: row[k] for k in DecisionRecordOut.model_fields}), row["markdown"]


# --- Activity feed (design v2 §5.2, D-048) ----------------------------------------------

_ACTIVITY_SQL = """
select * from (
    select p.locked_at as at, 'locked' as kind, e.key, e.name, e.is_simulated, null as detail
      from preregistrations p join experiments e on e.id = p.experiment_id
     where p.locked_at is not null and {ws}
    union all
    select l.at, l.event, e.key, e.name, e.is_simulated,
           case when l.event = 'concluded' then m.human_decision end
      from experiment_lifecycle l join experiments e on e.id = l.experiment_id
      left join decision_memos m on m.experiment_id = e.id
     where {ws}
    union all
    select a.created_at, 'amended', e.key, e.name, e.is_simulated, a.reason
      from preregistration_amendments a join experiments e on e.id = a.experiment_id
     where {ws}
) feed
order by at desc, key
limit %(limit)s
""".format(ws=_in_workspaces("e"))


def list_activity(
    conn: Connection, limit: int, workspaces: Sequence[uuid.UUID] | None = None
) -> list[ActivityItem]:
    """Locks, starts, stops, conclusions and amendments in `workspaces`, newest first."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(_ACTIVITY_SQL, {"limit": limit, **_ws(workspaces)})
        return [
            ActivityItem(at=r["at"], kind=r["kind"], experiment_key=r["key"], name=r["name"],
                         is_simulated=r["is_simulated"], detail=r["detail"])
            for r in cur.fetchall()
        ]  # fmt: skip


# --- List fingerprints (D-049) --------------------------------------------------------------

_FINGERPRINT_SQL = """
select e.key,
       experimentlab_status(e.id) as status,
       p.updated_at, p.locked_at, p.sha256,
       (select count(*) from preregistration_amendments a where a.experiment_id = e.id) as n_amend,
       (select max(l.at) from experiment_lifecycle l where l.experiment_id = e.id) as lifecycle_at,
       coalesce(ev.n, 0) as n_events, ev.last_received,
       (select count(*) from offline_evals o where o.experiment_id = e.id) as n_evals,
       (select count(*) from result_views v where v.experiment_id = e.id) as n_views
  from experiments e
  join preregistrations p on p.experiment_id = e.id
  left join (select experiment_id, count(*) as n, max(received_at) as last_received
               from events group by experiment_id) ev on ev.experiment_id = e.id
 where {ws}
 order by e.created_at desc, e.id desc
""".format(ws=_in_workspaces("e"))


def list_fingerprints(
    conn: Connection, workspaces: Sequence[uuid.UUID] | None = None
) -> list[tuple[str, tuple[Any, ...]]]:
    """Every experiment key (newest first) with a fingerprint of everything its results
    depend on: lifecycle, plan (draft edits, lock, amendments), events, offline evals and
    result views (the peeking check). One query for all experiments; if the fingerprint is
    unchanged, so are the results, apart from the clock (see app.summary_cache)."""
    rows = conn.execute(_FINGERPRINT_SQL, _ws(workspaces)).fetchall()
    return [(r[0], tuple(r[1:])) for r in rows]


# --- Purging expired sandboxes (design.md §7.4, migration 007) ----------------------------


def purge_expired_sandboxes(conn: Connection) -> int:
    """Delete every expired visitor sandbox and everything in it; returns how many. The
    database function is the only path that can delete these rows (D-059)."""
    with conn.transaction():
        row = conn.execute("select purge_expired_sandboxes()").fetchone()
    return int(row[0]) if row else 0


# --- Playground (design.md §8, migration 007) ---------------------------------------------

PLAYGROUND_RUN_LIMIT = 50


def create_playground_run(
    conn: Connection, workspace_id: uuid.UUID, scenario: str, seed: int
) -> tuple[uuid.UUID, datetime]:
    run_id = uuid.uuid4()
    try:
        row = conn.execute(
            "insert into playground_runs (id, workspace_id, scenario, seed)"
            " values (%s, %s, %s, %s) returning created_at",
            (run_id, workspace_id, scenario, seed),
        ).fetchone()
    except psycopg.errors.CheckViolation as e:
        if "at most" in str(e):
            raise ConflictError(
                f"This sandbox already has {PLAYGROUND_RUN_LIMIT} playground runs, the most "
                "it can hold. It expires within 24 hours; clear this site's data for a new one."
            ) from None
        raise
    assert row is not None
    return run_id, row[0]


def get_playground_run(
    conn: Connection, run_id: uuid.UUID, workspaces: Sequence[uuid.UUID]
) -> dict[str, Any]:
    """A run in one of `workspaces`, with its decision if made. Others are not found."""
    row = conn.execute(
        "select r.id, r.scenario, r.seed, r.created_at, d.decision, d.day, d.decided_at"
        " from playground_runs r left join playground_decisions d on d.run_id = r.id"
        " where r.id = %s and r.workspace_id = any(%s::uuid[])",
        (run_id, list(workspaces)),
    ).fetchone()
    if row is None:
        raise NotFoundError("playground run not found")
    keys = ("id", "scenario", "seed", "created_at", "decision", "day", "decided_at")
    return dict(zip(keys, row, strict=True))


def decide_playground_run(conn: Connection, run_id: uuid.UUID, decision: str, day: int) -> None:
    try:
        conn.execute(
            "insert into playground_decisions (run_id, decision, day) values (%s, %s, %s)",
            (run_id, decision, day),
        )
    except psycopg.errors.UniqueViolation:
        raise ConflictError("you already decided this run; start another to play again") from None


def get_playground_answer(
    conn: Connection, scenario: str, seed: int, day: int, prompt: str, revision: int
) -> tuple[str, dict[str, Any], datetime] | None:
    row = conn.execute(
        "select source, run, created_at from playground_answers"
        " where scenario = %s and seed = %s and day = %s and prompt = %s and revision = %s",
        (scenario, seed, day, prompt, revision),
    ).fetchone()
    return None if row is None else (row[0], dict(row[1]), row[2])


def insert_playground_answer(
    conn: Connection, scenario: str, seed: int, day: int, prompt: str, revision: int,
    source: str, run: dict[str, Any],
) -> datetime:  # fmt: skip
    """Store an answer; if another request stored the same one first, keep theirs."""
    row = conn.execute(
        "insert into playground_answers (scenario, seed, day, prompt, revision, source, run)"
        " values (%s, %s, %s, %s, %s, %s, %s)"
        " on conflict (scenario, seed, day, prompt, revision) do nothing returning created_at",
        (scenario, seed, day, prompt, revision, source, Jsonb(run)),
    ).fetchone()
    return row[0] if row else datetime.now().astimezone()


def live_playground_answers_today(conn: Connection) -> int:
    """Live (LLM) playground answers stored since midnight UTC: the shared daily budget."""
    row = conn.execute(
        "select count(*) from playground_answers where source = 'live'"
        " and created_at >= date_trunc('day', now() at time zone 'utc') at time zone 'utc'"
    ).fetchone()
    return int(row[0]) if row else 0


# --- Saved list summaries (migration 008, D-063) ------------------------------------------


def save_summary(
    conn: Connection, key: str, fingerprint: str, revision: str,
    summary: dict[str, Any], data_start: datetime | None,
) -> None:  # fmt: skip
    conn.execute(
        "insert into summary_cache (key, fingerprint, revision, summary, data_start)"
        " values (%s, %s, %s, %s, %s) on conflict (key) do update set"
        " fingerprint = excluded.fingerprint, revision = excluded.revision,"
        " summary = excluded.summary, data_start = excluded.data_start, updated_at = now()",
        (key, fingerprint, revision, Jsonb(summary), data_start),
    )


def saved_summaries(
    conn: Connection, revision: str
) -> list[tuple[str, str, dict[str, Any], datetime | None]]:
    """(key, fingerprint, summary, data_start) saved by this code revision."""
    rows = conn.execute(
        "select key, fingerprint, summary, data_start from summary_cache where revision = %s",
        (revision,),
    ).fetchall()
    return [(r[0], r[1], dict(r[2]), r[3]) for r in rows]
