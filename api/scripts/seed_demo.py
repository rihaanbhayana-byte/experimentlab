"""Seed three SIMULATED example experiments for the dashboard (Phase 4).

    uv run --env-file ../.env python -m scripts.seed_demo

SIMULATED DATA (CLAUDE.md rule 5): every experiment is created with is_simulated = true,
every visitor is synthetic, and the UI and memos label them "Simulated".

  ai-onboarding-tips     clear win: activation up, every guardrail passes        (stopped)
  ai-product-recs        tradeoff: purchases up, but returns breach a guardrail  (running)
  support-model-upgrade  under-powered: stopped at about a third of the plan     (stopped)

The script goes through the same store functions as the API (create, offline evals, lock,
start, stop), so the database triggers check everything: events are only accepted while
running, every exposure must match the deterministic assignment, and result views are
only logged while running. Salts and the RNG seed are fixed, so the numbers are the same
on every run. Existing experiments are skipped (locked experiments can't be deleted).
"""

from __future__ import annotations

import os
import sys
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import psycopg

from app import store
from app.db_check import DatabaseConfigError, check_database
from app.schemas import ExperimentCreate, OfflineEvalCreate
from assignment import Variant, assign

SEED = 20261126
HALF = [{"key": "control", "weight": 5000}, {"key": "treatment", "weight": 5000}]

Row = tuple[Any, ...]


def _ai_response(lat_median: float, cost: float, quality: float) -> dict[str, Any]:
    return {"lat_median": lat_median, "cost": cost, "quality": quality}


@dataclass(frozen=True)
class Arm:
    conversion: float  # P(primary conversion event)
    extra: dict[str, float]  # other per-unit event probabilities, by event name
    responses: float  # mean number of ai_response events per unit
    ai: dict[str, Any]


@dataclass(frozen=True)
class SegmentSpec:
    """A simulated segment: its share of visitors and, optionally, per-variant conversion
    rates that replace the arm's (D-038)."""

    name: str
    share: float
    conversion: dict[str, float] | None = None


@dataclass(frozen=True)
class Demo:
    key: str
    name: str
    salt: str
    preregistration: dict[str, Any]
    offline_evals: list[dict[str, Any]]
    units: int
    days: int
    arms: dict[str, Arm]
    conversion_event: str
    final_status: str  # "running" or "stopped"
    views_at: tuple[int, ...] = ()  # simulated interim looks (units seen at each view)
    tip_clicks: dict[str, float] | None = None
    # Share of each arm's visitors that never reach the database (simulated logging loss,
    # for the SRM eval scenario). Unset for the demos, so their data is unchanged.
    lost_units: dict[str, float] | None = None
    # Exposures carry a segment (wire schema version 2), drawn by share.
    segments: tuple[SegmentSpec, ...] = ()
    # Novelty: the treatment's conversion lift over control shrinks linearly with the day
    # of first exposure, to (1 - fade) of its size by the end. 0 = no fading.
    fade: float = 0.0
    # Heavy users: (share of treatment visitors, extra tip clicks each).
    heavy_users: tuple[float, float] | None = None


LATENCY_P95 = {
    "metric_key": "latency_p95",
    "type": "quantile",
    "quantile": 0.95,
    "worse_direction": "increase",
    "source": {"event": "ai_response", "field": "latency_ms"},
}
COST_PER_RESPONSE = {
    "metric_key": "cost_per_response",
    "type": "ratio",
    "worse_direction": "increase",
    "source": {
        "event": "ai_response",
        "field": "cost_usd",
        "denominator": {"event": "ai_response"},
    },
}
QUALITY_PER_RESPONSE = {
    "key": "answer_quality",
    "type": "ratio",
    "direction": "increase",
    "source": {"event": "ai_response", "field": "quality_score",
               "denominator": {"event": "ai_response"}},
}  # fmt: skip

DEMOS = [
    Demo(
        key="ai-onboarding-tips",
        name="AI-written onboarding tips",
        salt="seedOnboardingTips01",
        preregistration={
            "hypothesis": "Personalised onboarding tips written by the assistant help new users "
            "reach their first successful project, raising 7-day activation.",
            "primary_metric": {"key": "activated", "type": "proportion", "direction": "increase",
                               "baseline": 0.20},
            "secondary_metrics": [
                {"key": "tip_clicks", "type": "mean", "direction": "increase",
                 "source": {"event": "tip_click", "field": "count"}},
                QUALITY_PER_RESPONSE,
            ],
            "guardrails": [
                {**LATENCY_P95, "max_degradation": 300.0},
                {**COST_PER_RESPONSE, "max_degradation": 0.002},
            ],
            "mde": 0.02, "alpha": 0.05, "power": 0.8,
            "analysis_method": "fixed_horizon", "multiple_comparison": "holm",
            "decision_rule": "Ship if activation rises significantly at the planned sample size "
            "and no guardrail (p95 latency +300 ms, cost per response +$0.002) is breached.",
        },
        offline_evals=[
            {"variant": "treatment", "metric_key": "activated", "same_scale": False,
             "eval_name": "Onboarding user study (n=240)", "offline_delta": 0.030,
             "offline_se": 0.012},
            {"variant": "treatment", "metric_key": "answer_quality", "same_scale": True,
             "eval_name": "LLM-judge helpfulness set v3", "offline_delta": 0.060,
             "offline_se": 0.010},
        ],
        units=13_600, days=14, conversion_event="activated", final_status="stopped",
        arms={
            "control": Arm(0.200, {}, 2.0, _ai_response(780.0, 0.0021, 0.70)),
            "treatment": Arm(0.236, {}, 2.0, _ai_response(805.0, 0.0024, 0.74)),
        },
        tip_clicks={"control": 1.2, "treatment": 1.6},
    ),
    Demo(
        key="ai-product-recs",
        name="LLM product recommendations",
        salt="seedProductRecs02",
        preregistration={
            "hypothesis": "Recommendations written by an LLM from the shopper's browsing "
            "context increase the share of visitors who purchase.",
            "primary_metric": {"key": "purchase", "type": "proportion", "direction": "increase",
                               "baseline": 0.08},
            "secondary_metrics": [],
            "guardrails": [
                {"metric_key": "returned", "type": "proportion", "worse_direction": "increase",
                 "max_degradation": 0.005, "source": {"event": "return_item"}},
                {**LATENCY_P95, "max_degradation": 400.0},
                {**COST_PER_RESPONSE, "max_degradation": 0.003},
            ],
            "mde": 0.015, "alpha": 0.05, "power": 0.8,
            "analysis_method": "fixed_horizon", "multiple_comparison": "holm",
            "decision_rule": "Ship if purchases rise significantly and the return rate does not "
            "rise by more than 0.5 percentage points; latency and cost guardrails must hold.",
        },
        offline_evals=[
            {"variant": "treatment", "metric_key": "purchase", "same_scale": False,
             "eval_name": "Offline replay on October sessions", "offline_delta": 0.025,
             "offline_se": 0.006},
        ],
        units=11_800, days=12, conversion_event="purchase", final_status="running",
        arms={
            "control": Arm(0.080, {"return_item": 0.020}, 1.0, _ai_response(650.0, 0.0030, 0.72)),
            "treatment": Arm(0.101, {"return_item": 0.036}, 1.0, _ai_response(690.0, 0.0034, 0.73)),
        },
    ),
    Demo(
        key="support-model-upgrade",
        name="Larger model for support chat",
        salt="seedSupportUpgrade03",
        preregistration={
            "hypothesis": "Answering support chats with the larger model resolves more "
            "conversations without a human agent.",
            "primary_metric": {"key": "resolved", "type": "proportion", "direction": "increase",
                               "baseline": 0.30},
            "secondary_metrics": [QUALITY_PER_RESPONSE],
            "guardrails": [
                {**LATENCY_P95, "max_degradation": 400.0},
                {**COST_PER_RESPONSE, "max_degradation": 0.01},
            ],
            "mde": 0.03, "alpha": 0.05, "power": 0.8,
            "analysis_method": "fixed_horizon", "multiple_comparison": "holm",
            "decision_rule": "Ship if the self-service resolution rate rises significantly at "
            "the planned sample size, with p95 latency within +400 ms and cost per response "
            "within +$0.01.",
        },
        offline_evals=[
            {"variant": "treatment", "metric_key": "resolved", "same_scale": False,
             "eval_name": "Support eval set (1,200 tickets)", "offline_delta": 0.080,
             "offline_se": 0.013},
        ],
        units=2_400, days=5, conversion_event="resolved", final_status="stopped",
        views_at=(700, 1500),
        arms={
            "control": Arm(0.300, {}, 3.0, _ai_response(1400.0, 0.0040, 0.68)),
            "treatment": Arm(0.320, {}, 3.0, _ai_response(1560.0, 0.0090, 0.71)),
        },
    ),
]  # fmt: skip


def _events(
    demo: Demo, exp_id: int, variants: list[Variant], now: datetime, rng: np.random.Generator
) -> Iterator[tuple[int, Row]]:
    """Yield (exposed-units-so-far, event row) in client-time order of exposure."""
    span = demo.days * 86400.0
    start = now - timedelta(seconds=span + 6 * 3600)
    offsets = np.sort(rng.uniform(0.0, span, demo.units))
    for i, offset in enumerate(offsets):
        unit = f"sim-{demo.key}-{i:05d}"
        variant = assign(demo.salt, variants, unit)
        if demo.lost_units and rng.random() < demo.lost_units.get(variant, 0.0):
            continue
        arm = demo.arms[variant]
        t0 = start + timedelta(seconds=float(offset))
        segment = _pick_segment(demo, rng)
        conversion = arm.conversion
        if segment is not None and segment.conversion:
            conversion = segment.conversion[variant]
        if demo.fade and variant != "control":
            base = demo.arms["control"].conversion
            conversion = base + (conversion - base) * (1.0 - demo.fade * float(offset) / span)

        def row(
            name: str | None,
            at: datetime,
            unit: str = unit,
            variant: str = variant,
            segment: SegmentSpec | None = segment,
            **fields: float,
        ) -> Row:
            seg = segment.name if (segment is not None and name is None) else None
            return (
                str(uuid.UUID(bytes=rng.bytes(16), version=4)), exp_id,
                "track" if name else "exposure", unit, None if name else variant, name,
                fields.get("value"), fields.get("latency_ms"), fields.get("cost_usd"),
                fields.get("quality_score"), at, 2 if seg else 1, seg,
            )  # fmt: skip

        yield i + 1, row(None, t0)
        ai = arm.ai
        for _ in range(1 + int(rng.poisson(arm.responses - 1.0))):
            at = t0 + timedelta(seconds=float(rng.uniform(5, 3600)))
            yield i + 1, row(
                "ai_response", at,
                latency_ms=round(float(ai["lat_median"] * rng.lognormal(0.0, 0.35)), 1),
                cost_usd=round(float(ai["cost"] * rng.lognormal(0.0, 0.25)), 6),
                quality_score=round(float(np.clip(rng.normal(ai["quality"], 0.15), 0, 1)), 3),
            )  # fmt: skip
        if rng.random() < conversion:
            yield (
                i + 1,
                row(
                    demo.conversion_event, t0 + timedelta(seconds=float(rng.uniform(60, 5 * 3600)))
                ),
            )
        for name, p in arm.extra.items():
            if rng.random() < p:
                yield i + 1, row(name, t0 + timedelta(seconds=float(rng.uniform(3600, 5 * 3600))))
        if demo.tip_clicks:
            rate = demo.tip_clicks[variant]
            if demo.fade and variant != "control":  # novelty on a mean metric too
                base_rate = demo.tip_clicks["control"]
                rate = base_rate + (rate - base_rate) * (1.0 - demo.fade * float(offset) / span)
            clicks = int(rng.poisson(rate))
            if demo.heavy_users and variant != "control" and rng.random() < demo.heavy_users[0]:
                clicks += int(rng.poisson(demo.heavy_users[1]))
            for _ in range(clicks):
                yield i + 1, row("tip_click", t0 + timedelta(seconds=float(rng.uniform(1, 1800))))


def _pick_segment(demo: Demo, rng: np.random.Generator) -> SegmentSpec | None:
    if not demo.segments:
        return None  # no draw: data for demos without segments is unchanged
    r = rng.random()
    for spec in demo.segments:
        r -= spec.share
        if r < 0:
            return spec
    return demo.segments[-1]


def _copy(conn: psycopg.Connection[Any], rows: list[Row]) -> None:
    with (
        conn.cursor() as cur,
        cur.copy(
            "COPY events (event_id, experiment_id, type, unit_id, variant, name, value,"
            " latency_ms, cost_usd, quality_score, client_ts, schema_version, segment) FROM STDIN"
        ) as copy,
    ):
        for r in rows:
            copy.write_row(r)


def seed_one(
    conn: psycopg.Connection[Any], demo: Demo, now: datetime, log: Callable[[str], None]
) -> bool:
    try:
        store.get_experiment(conn, demo.key)
        log(f"[Simulated] {demo.key}: already exists, skipped")
        return False
    except store.NotFoundError:
        pass
    body = ExperimentCreate.model_validate({
        "key": demo.key, "name": demo.name, "variants": HALF,
        "preregistration": demo.preregistration, "is_simulated": True,
    })  # fmt: skip
    store.create_experiment(conn, body, salt=demo.salt)
    for e in demo.offline_evals:
        store.add_offline_eval(conn, demo.key, OfflineEvalCreate.model_validate(e))
    store.lock(conn, demo.key)
    store.start(conn, demo.key)

    exp_id = conn.execute("select id from experiments where key = %s", (demo.key,)).fetchone()
    assert exp_id is not None
    variants = [Variant(v["key"], v["weight"]) for v in HALF]
    rng = np.random.default_rng([SEED, sum(demo.key.encode())])
    pending: list[Row] = []
    views = list(demo.views_at)
    total = 0
    for seen, r in _events(demo, exp_id[0], variants, now, rng):
        if views and seen > views[0]:
            with conn.transaction():
                _copy(conn, pending)
            pending.clear()
            store.record_view(conn, demo.key, views.pop(0))
        pending.append(r)
        total += 1
    with conn.transaction():
        _copy(conn, pending)
    if demo.final_status == "stopped":
        store.stop(conn, demo.key)
    log(f"[Simulated] {demo.key}: {demo.units:,} visitors, {total:,} events, {demo.final_status}")
    return True


def seed(conn: psycopg.Connection[Any], now: datetime | None = None,
         log: Callable[[str], None] = print) -> list[str]:  # fmt: skip
    """Seed every demo experiment that doesn't exist yet; returns the keys created."""
    now = now or datetime.now(UTC)
    return [d.key for d in DEMOS if seed_one(conn, d, now, log)]


def main() -> None:
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set (copy .env.example to .env)")
    try:
        check_database(url)
    except DatabaseConfigError as e:
        sys.exit(f"Can't seed: {e}")
    with psycopg.connect(url, autocommit=True) as conn:
        created = seed(conn)
    print(f"[Simulated] seeded {len(created)} experiment(s)")


if __name__ == "__main__":  # pragma: no cover
    main()
