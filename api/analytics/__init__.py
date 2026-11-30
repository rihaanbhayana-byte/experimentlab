"""Per-user aggregation in DuckDB, feeding the stats engine (D-001, D-004, D-020).

Raw events are reduced to one row per exposed unit (user), then to per-variant
sufficient statistics: exactly the inputs `stats` takes. Inference never runs on raw
events; the one exception is latency quantiles, which need per-request values grouped by
user for the cluster bootstrap (D-005).

Attribution rules:
  * a unit is in the experiment once it has an exposure; its variant is the exposed one
    (the database guarantees it equals the deterministic assignment)
  * a unit's metric events count from its first exposure onward (client clock), so
    events before the variant was shown are excluded
  * units with no events of a metric count as zero, so means are over all exposed units

The SQL reads tables named `experiments`, `variants`, `experiment_lifecycle` and `events`.
`connect_postgres` maps those to the live Postgres tables (read-only); tests create them
directly in an in-memory DuckDB.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import duckdb
import numpy as np
from numpy.typing import NDArray

from stats.means import SampleStats
from stats.ratio import RatioStats

TABLES = ("experiments", "variants", "experiment_lifecycle", "events")

# Metric fields a caller may aggregate. "count" is the number of events per unit.
FIELDS: dict[str, str | None] = {
    "count": None,
    "value": "value",
    "latency_ms": "latency_ms",
    "cost_usd": "cost_usd",
    "quality_score": "quality_score",
}


class AggregationError(RuntimeError):
    pass


@dataclass(frozen=True)
class ExperimentRef:
    id: int
    key: str
    is_simulated: bool  # CLAUDE.md rule 5: anything shown from this must say "Simulated"
    variants: tuple[str, ...]
    started_at: datetime | None
    stopped_at: datetime | None


# Small, steady memory on a 512 MB free host (D-061). The data here is a few hundred
# thousand rows at most; inference happens in Python, not in DuckDB.
DUCKDB_THREADS = 2
DUCKDB_MEMORY_LIMIT = "192MB"


def connect_postgres(database_url: str) -> duckdb.DuckDBPyConnection:
    """In-memory DuckDB with the Postgres tables attached read-only as plain views."""
    con = duckdb.connect(config={"threads": DUCKDB_THREADS, "memory_limit": DUCKDB_MEMORY_LIMIT})
    con.execute("INSTALL postgres")
    con.execute("LOAD postgres")
    escaped = database_url.replace("'", "''")
    con.execute(f"ATTACH '{escaped}' AS pg (TYPE postgres, READ_ONLY)")
    for table in TABLES:
        con.execute(f"CREATE VIEW {table} AS SELECT * FROM pg.public.{table}")
    return con


class SharedPostgres:
    """One DuckDB per process with Postgres attached once; each request gets its own cursor
    (a separate connection to the same database, safe to use on its own thread). A fresh
    DuckDB per request cost ~50-80 ms to attach and left native memory behind each time."""

    def __init__(self, database_url: str) -> None:
        self._url = database_url
        self._base: duckdb.DuckDBPyConnection | None = None
        self._lock = threading.Lock()

    def cursor(self) -> duckdb.DuckDBPyConnection:
        with self._lock:
            if self._base is None:
                self._base = connect_postgres(self._url)
            return self._base.cursor()

    def close(self) -> None:
        with self._lock:
            if self._base is not None:
                self._base.close()
                self._base = None


def load_experiment(con: duckdb.DuckDBPyConnection, key: str) -> ExperimentRef:
    row = con.execute(
        "SELECT id, key, is_simulated FROM experiments WHERE key = ?", [key]
    ).fetchone()
    if row is None:
        raise AggregationError(f"experiment {key!r} not found")
    exp_id = int(row[0])
    variants = tuple(
        r[0]
        for r in con.execute(
            "SELECT key FROM variants WHERE experiment_id = ? ORDER BY position", [exp_id]
        ).fetchall()
    )
    lifecycle = dict(
        con.execute(
            'SELECT event, "at" FROM experiment_lifecycle WHERE experiment_id = ?', [exp_id]
        ).fetchall()
    )
    return ExperimentRef(
        exp_id, row[1], bool(row[2]), variants, lifecycle.get("started"), lifecycle.get("stopped")
    )


def _field_sql(field: str) -> str:
    if field not in FIELDS:
        raise ValueError(f"field must be one of {sorted(FIELDS)}, got {field!r}")
    column = FIELDS[field]
    # Floating-point sums run in a fixed order (by event id), so totals are bit-identical
    # however DuckDB parallelises the query: same events, same numbers (D-026).
    if column is None:
        return "COUNT(t.event_id)"
    return f"COALESCE(SUM(t.{column} ORDER BY t.event_id), 0)"


_EXPOSED = """
    exposed AS (
        SELECT unit_id,
               MIN(variant) AS variant,
               COUNT(DISTINCT variant) AS n_variants,
               MIN(client_ts) AS first_seen
        FROM events
        WHERE experiment_id = $exp AND type = 'exposure'
        GROUP BY unit_id
    )"""


def _per_unit(alias: str, name_param: str, field: str) -> str:
    return f"""
    {alias} AS (
        SELECT x.variant, x.unit_id, {_field_sql(field)} AS total
        FROM exposed x
        LEFT JOIN events t
          ON t.experiment_id = $exp AND t.type = 'track' AND t.name = ${name_param}
         AND t.unit_id = x.unit_id AND t.client_ts >= x.first_seen
        GROUP BY x.variant, x.unit_id
    )"""


def _check_exposures(con: duckdb.DuckDBPyConnection, exp: ExperimentRef) -> None:
    bad = con.execute(
        f"WITH {_EXPOSED} SELECT COUNT(*) FROM exposed WHERE n_variants > 1", {"exp": exp.id}
    ).fetchone()
    if bad and bad[0]:
        raise AggregationError(f"{bad[0]} unit(s) were exposed to more than one variant")


def exposure_counts(con: duckdb.DuckDBPyConnection, exp: ExperimentRef) -> dict[str, int]:
    """Exposed units per variant, in configured order (zeros included): the SRM input."""
    _check_exposures(con, exp)
    rows = dict(
        con.execute(
            f"WITH {_EXPOSED} SELECT variant, COUNT(*) FROM exposed GROUP BY variant",
            {"exp": exp.id},
        ).fetchall()
    )
    return {v: int(rows.get(v, 0)) for v in exp.variants}


def conversion_counts(
    con: duckdb.DuckDBPyConnection, exp: ExperimentRef, metric: str
) -> dict[str, tuple[int, int]]:
    """(units with at least one `metric` event, exposed units) per variant."""
    _check_exposures(con, exp)
    rows = con.execute(
        f"WITH {_EXPOSED}, {_per_unit('per_unit', 'name', 'count')}"
        " SELECT variant, COUNT(*) FILTER (WHERE total > 0), COUNT(*)"
        " FROM per_unit GROUP BY variant",
        {"exp": exp.id, "name": metric},
    ).fetchall()
    found = {r[0]: (int(r[1]), int(r[2])) for r in rows}
    return {v: found[v] for v in exp.variants if v in found}


def _variance(value: Any, n: int) -> float:
    # DuckDB returns NULL sample variance for n < 2; the stats engine rejects n < 2 anyway.
    return 0.0 if value is None or n < 2 else max(float(value), 0.0)


def mean_stats(
    con: duckdb.DuckDBPyConnection, exp: ExperimentRef, metric: str, field: str = "value"
) -> dict[str, SampleStats]:
    """Per-unit totals of `field` over `metric` events -> SampleStats per variant."""
    _check_exposures(con, exp)
    rows = con.execute(
        f"WITH {_EXPOSED}, {_per_unit('per_unit', 'name', field)}"
        " SELECT variant, COUNT(*), AVG(total ORDER BY unit_id), VAR_SAMP(total ORDER BY unit_id)"
        " FROM per_unit GROUP BY variant",
        {"exp": exp.id, "name": metric},
    ).fetchall()
    found = {r[0]: SampleStats(int(r[1]), float(r[2]), _variance(r[3], int(r[1]))) for r in rows}
    return {v: found[v] for v in exp.variants if v in found}


def ratio_stats(
    con: duckdb.DuckDBPyConnection,
    exp: ExperimentRef,
    numerator: tuple[str, str],
    denominator: tuple[str, str],
) -> dict[str, RatioStats]:
    """Per-unit (numerator, denominator) totals -> RatioStats per variant (delta method).

    Example, cost per successful outcome: numerator ("ai_response", "cost_usd"),
    denominator ("ai_success", "count").
    """
    _check_exposures(con, exp)
    rows = con.execute(
        f"WITH {_EXPOSED}, {_per_unit('num', 'num_name', numerator[1])},"
        f" {_per_unit('den', 'den_name', denominator[1])}"
        " SELECT num.variant, COUNT(*), AVG(num.total ORDER BY unit_id),"
        "        AVG(den.total ORDER BY unit_id), VAR_SAMP(num.total ORDER BY unit_id),"
        "        VAR_SAMP(den.total ORDER BY unit_id),"
        "        COVAR_SAMP(num.total, den.total ORDER BY unit_id)"
        " FROM num JOIN den USING (unit_id)"
        " GROUP BY num.variant",
        {"exp": exp.id, "num_name": numerator[0], "den_name": denominator[0]},
    ).fetchall()
    found = {}
    for variant, n, m_num, m_den, v_num, v_den, cov in rows:
        if int(n) < 2:
            continue
        found[variant] = RatioStats(
            int(n),
            float(m_num),
            float(m_den),
            _variance(v_num, int(n)),
            _variance(v_den, int(n)),
            float(cov) if cov is not None else 0.0,
        )
    return {v: found[v] for v in exp.variants if v in found}


def request_values(
    con: duckdb.DuckDBPyConnection, exp: ExperimentRef, metric: str, field: str
) -> dict[str, tuple[NDArray[np.float64], NDArray[np.str_]]]:
    """Per-request values of `field` with their unit ids, for the cluster bootstrap (D-005)."""
    _check_exposures(con, exp)
    column = FIELDS.get(field)
    if column is None:
        raise ValueError(f"request_values needs a numeric field, got {field!r}")
    rows = con.execute(
        f"WITH {_EXPOSED}"
        f" SELECT x.variant, t.{column}, t.unit_id"
        " FROM exposed x JOIN events t"
        "   ON t.experiment_id = $exp AND t.type = 'track' AND t.name = $name"
        "  AND t.unit_id = x.unit_id AND t.client_ts >= x.first_seen"
        f" WHERE t.{column} IS NOT NULL"
        " ORDER BY x.variant, t.unit_id, t.event_id",
        {"exp": exp.id, "name": metric},
    ).fetchall()
    out: dict[str, tuple[NDArray[np.float64], NDArray[np.str_]]] = {}
    for v in exp.variants:
        vals = [(float(r[1]), str(r[2])) for r in rows if r[0] == v]
        if vals:
            out[v] = (
                np.array([x[0] for x in vals], dtype=np.float64),
                np.array([x[1] for x in vals]),
            )
    return out


# --- Segments (exploratory, D-038) and per-unit values -----------------------------------

# A unit's segment is the one on its first exposure (client clock, then event id). Units
# whose first exposure carries no segment (wire version 1) are left out of breakdowns.
_SEGMENTED = """
    segmented AS (
        SELECT unit_id, FIRST(segment ORDER BY client_ts, event_id) AS segment
        FROM events
        WHERE experiment_id = $exp AND type = 'exposure'
        GROUP BY unit_id
    )"""


def segment_conversion_counts(
    con: duckdb.DuckDBPyConnection, exp: ExperimentRef, metric: str
) -> dict[str, dict[str, tuple[int, int]]]:
    """Per segment, per variant: (converted units, exposed units)."""
    _check_exposures(con, exp)
    rows = con.execute(
        f"WITH {_EXPOSED}, {_SEGMENTED}, {_per_unit('per_unit', 'name', 'count')}"
        " SELECT s.segment, p.variant, COUNT(*) FILTER (WHERE p.total > 0), COUNT(*)"
        " FROM per_unit p JOIN segmented s USING (unit_id)"
        " WHERE s.segment IS NOT NULL GROUP BY s.segment, p.variant"
        " ORDER BY s.segment, p.variant",
        {"exp": exp.id, "name": metric},
    ).fetchall()
    out: dict[str, dict[str, tuple[int, int]]] = {}
    for segment, variant, x, n in rows:
        out.setdefault(str(segment), {})[variant] = (int(x), int(n))
    return out


def segment_mean_stats(
    con: duckdb.DuckDBPyConnection, exp: ExperimentRef, metric: str, field: str = "value"
) -> dict[str, dict[str, SampleStats]]:
    """Per segment, per variant: per-unit SampleStats of `field` over `metric` events."""
    _check_exposures(con, exp)
    rows = con.execute(
        f"WITH {_EXPOSED}, {_SEGMENTED}, {_per_unit('per_unit', 'name', field)}"
        " SELECT s.segment, p.variant, COUNT(*), AVG(p.total ORDER BY p.unit_id),"
        "        VAR_SAMP(p.total ORDER BY p.unit_id)"
        " FROM per_unit p JOIN segmented s USING (unit_id)"
        " WHERE s.segment IS NOT NULL GROUP BY s.segment, p.variant"
        " ORDER BY s.segment, p.variant",
        {"exp": exp.id, "name": metric},
    ).fetchall()
    out: dict[str, dict[str, SampleStats]] = {}
    for segment, variant, n, mean, var in rows:
        out.setdefault(str(segment), {})[variant] = SampleStats(
            int(n), float(mean), _variance(var, int(n))
        )
    return out


def unit_totals(
    con: duckdb.DuckDBPyConnection, exp: ExperimentRef, metric: str, field: str = "value"
) -> dict[str, NDArray[np.float64]]:
    """Per-unit totals of `field` over `metric` events, per variant (zeros included), for
    the concentration check on mean metrics."""
    _check_exposures(con, exp)
    rows = con.execute(
        f"WITH {_EXPOSED}, {_per_unit('per_unit', 'name', field)}"
        " SELECT variant, total FROM per_unit ORDER BY variant, unit_id",
        {"exp": exp.id, "name": metric},
    ).fetchall()
    out: dict[str, NDArray[np.float64]] = {}
    for v in exp.variants:
        vals = [float(r[1]) for r in rows if r[0] == v]
        if vals:
            out[v] = np.array(vals, dtype=np.float64)
    return out


# --- Cohorts (novelty check) and data window ----------------------------------------------

# Whole days since the experiment's first exposure.
_COHORT_DAY = "CAST(FLOOR((EPOCH(x.first_seen) - EPOCH(b.t0)) / 86400) AS INTEGER)"


def cohort_conversion_counts(
    con: duckdb.DuckDBPyConnection, exp: ExperimentRef, metric: str
) -> dict[int, dict[str, tuple[int, int]]]:
    """Per cohort (day of first exposure, 0-based), per variant: (converted, exposed)."""
    _check_exposures(con, exp)
    rows = con.execute(
        f"WITH {_EXPOSED}, {_per_unit('per_unit', 'name', 'count')},"
        " base AS (SELECT MIN(first_seen) AS t0 FROM exposed)"
        f" SELECT {_COHORT_DAY} AS day, p.variant,"
        "        COUNT(*) FILTER (WHERE p.total > 0), COUNT(*)"
        " FROM per_unit p JOIN exposed x USING (unit_id) CROSS JOIN base b"
        " GROUP BY day, p.variant ORDER BY day, p.variant",
        {"exp": exp.id, "name": metric},
    ).fetchall()
    out: dict[int, dict[str, tuple[int, int]]] = {}
    for day, variant, x, n in rows:
        out.setdefault(int(day), {})[variant] = (int(x), int(n))
    return out


def cohort_mean_stats(
    con: duckdb.DuckDBPyConnection, exp: ExperimentRef, metric: str, field: str = "value"
) -> dict[int, dict[str, SampleStats]]:
    """Per cohort (day of first exposure, 0-based), per variant: per-unit SampleStats."""
    _check_exposures(con, exp)
    rows = con.execute(
        f"WITH {_EXPOSED}, {_per_unit('per_unit', 'name', field)},"
        " base AS (SELECT MIN(first_seen) AS t0 FROM exposed)"
        f" SELECT {_COHORT_DAY} AS day, p.variant, COUNT(*), AVG(p.total ORDER BY p.unit_id),"
        "        VAR_SAMP(p.total ORDER BY p.unit_id)"
        " FROM per_unit p JOIN exposed x USING (unit_id) CROSS JOIN base b"
        " GROUP BY day, p.variant ORDER BY day, p.variant",
        {"exp": exp.id, "name": metric},
    ).fetchall()
    out: dict[int, dict[str, SampleStats]] = {}
    for day, variant, n, mean, var in rows:
        out.setdefault(int(day), {})[variant] = SampleStats(
            int(n), float(mean), _variance(var, int(n))
        )
    return out


def data_window(
    con: duckdb.DuckDBPyConnection, exp: ExperimentRef
) -> tuple[datetime, datetime] | None:
    """(first exposure, last event) by client clock, or None before any exposure."""
    row = con.execute(
        "SELECT MIN(client_ts) FILTER (WHERE type = 'exposure'), MAX(client_ts)"
        " FROM events WHERE experiment_id = ?",
        [exp.id],
    ).fetchone()
    if row is None or row[0] is None:
        return None
    return row[0], row[1]
