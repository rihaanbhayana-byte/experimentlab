"""Seeded event generation for a Playground scenario. Pure: same scenario, same events.

Visitors arrive at `daily_units` per day, spread uniformly over each day, and are assigned
with the real `assignment.assign` (the same function the SDK and Postgres reproduce). Each
visitor gets one exposure, one or more `ai_response` events (lognormal latency and cost,
clipped-normal quality) and, with the arm's probability, the primary conversion event a
few hours later. Rows have the same columns as the `events` table.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd

from assignment import Variant, assign
from simulator.scenarios import Scenario

# Day 0 of every playground run, on the virtual clock. Fixed so results are reproducible.
EPOCH = datetime(2026, 1, 5, tzinfo=UTC)
VARIANTS = (Variant("control", 5000), Variant("treatment", 5000))
COLUMNS = ("event_id", "experiment_id", "type", "unit_id", "variant", "name", "value",
           "latency_ms", "cost_usd", "quality_score", "client_ts", "schema_version",
           "segment")  # fmt: skip


def generate(scenario: Scenario, days: int, experiment_id: int = 1) -> pd.DataFrame:
    """Every event of the first `days` days, in arrival order."""
    rng = np.random.Generator(np.random.PCG64([scenario.seed, sum(scenario.id.encode())]))
    rows: list[tuple[object, ...]] = []
    n = scenario.daily_units * days
    arrivals = np.sort(
        np.concatenate([d + rng.uniform(0.0, 1.0, scenario.daily_units) for d in range(days)])
    )

    def row(unit: str, at: datetime, variant: str | None, name: str | None,
            lat: float | None = None, cost: float | None = None,
            quality: float | None = None) -> tuple[object, ...]:  # fmt: skip
        return (
            str(uuid.UUID(bytes=rng.bytes(16), version=4)), experiment_id,
            "exposure" if name is None else "track", unit, variant, name, None,
            lat, cost, quality, at, 1, None,
        )  # fmt: skip

    for i in range(n):
        unit = f"pg-{scenario.id}-{i:06d}"
        variant = assign(scenario.salt, VARIANTS, unit)
        arm = scenario.arms[variant]
        t0 = EPOCH + timedelta(days=float(arrivals[i]))
        rows.append(row(unit, t0, variant, None))
        for _ in range(1 + int(rng.poisson(scenario.responses_per_unit - 1.0))):
            at = t0 + timedelta(seconds=float(rng.uniform(5, 3600)))
            rows.append(row(
                unit, at, None, "ai_response",
                lat=round(float(arm.ai.latency_median_ms * rng.lognormal(0.0, 0.35)), 1),
                cost=round(float(arm.ai.cost_usd * rng.lognormal(0.0, 0.25)), 6),
                quality=round(float(np.clip(rng.normal(arm.ai.quality, 0.15), 0, 1)), 3),
            ))  # fmt: skip
        if rng.random() < arm.conversion:
            at = t0 + timedelta(seconds=float(rng.uniform(60, 5 * 3600)))
            rows.append(row(unit, at, None, scenario.conversion_event))
    frame = pd.DataFrame(rows, columns=list(COLUMNS))
    frame["client_ts"] = pd.to_datetime(frame["client_ts"], utc=True)
    return frame
