"""Design v2 Overview (D-048): readiness, guardrail roll-up, attention reasons, KPI counts
and the activity feed.

The seeded experiments are SIMULATED (scripts/seed_demo.py); others are test fixtures.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import overview, store
from app.schemas import AmendmentCreate, ExperimentCreate, PreRegistration
from scripts import seed_demo
from tests import factories

Conn = psycopg.Connection[Any]
NOW = datetime(2026, 11, 29, 12, tzinfo=UTC)


# --- pure rules (no database) ---------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "verdict", "progress", "trust", "expected"),
    [
        ("draft", "not_started", None, None, None),
        ("locked", "not_started", None, None, None),
        ("concluded", "ship", 1.2, "pass", None),  # decided: readiness no longer applies
        ("running", "keep_running", 0.4, "insufficient_data", "collecting"),
        ("running", "keep_running", 0.4, "pass", "collecting"),
        ("running", "ship", 1.0, "pass", "ready"),  # reaching the plan exactly counts
        ("running", "ship", 0.999, "pass", "collecting"),
        ("stopped", "inconclusive", 0.3, "insufficient_data", "ready"),  # stopped: decide
        ("running", "ship", 1.2, "warn", "investigate"),  # trust beats reaching the plan
        ("stopped", "ship", 1.2, "fail", "investigate"),
        ("running", "invalid", 1.2, "fail", "investigate"),
        ("stopped", "error", None, None, "investigate"),
    ],
)
def test_readiness(
    status: str, verdict: str, progress: float | None, trust: str | None, expected: str | None
) -> None:
    assert overview.readiness(status, verdict, progress, trust) == expected


def test_guardrail_rollup() -> None:
    assert overview.guardrail_rollup([]) == {"held": 0, "breached": 0, "inconclusive": 0}
    assert overview.guardrail_rollup(["pass", "fail", "warn", "insufficient_data", "pass"]) == {
        "held": 2,
        "breached": 1,
        "inconclusive": 2,
    }


@dataclass
class S:
    status: str
    verdict: str = "keep_running"
    progress: float | None = None
    trust: str | None = None
    locked_at: datetime | None = None
    key: str = "k"
    name: str = "n"
    is_simulated: bool = False
    headline: str = ""
    readiness: Any = None


@pytest.mark.parametrize(
    ("s", "expected"),
    [
        (S("draft"), None),
        (S("concluded", "ship", 1.3, "fail"), None),  # decided: nothing to do
        (S("locked", locked_at=NOW - timedelta(days=6, hours=23)), None),
        (S("locked", locked_at=NOW - timedelta(days=7)), "locked_not_started"),
        (S("running", "error"), "error"),
        (S("running", "invalid", 1.2, "fail"), "invalid"),
        (S("running", "ship", 1.2, "fail"), "trust_fail"),
        (S("running", "ship", 1.2, "warn"), "trust_warn"),
        (S("running", "ship", 1.0, "pass"), "reached_plan"),
        (S("stopped", "ship", 1.1, "insufficient_data"), "reached_plan"),
        (S("stopped", "inconclusive", 0.3, "insufficient_data"), "stopped_undecided"),
        (S("running", "keep_running", 0.5, "insufficient_data"), None),
    ],
)
def test_attention_reason(s: S, expected: str | None) -> None:
    assert overview.attention_reason(s, NOW) == expected


def test_attention_orders_by_seriousness_then_list_order() -> None:
    rows = [
        S("stopped", "inconclusive", 0.3, key="a"),
        S("running", "ship", 1.1, "pass", key="b"),
        S("running", "error", key="c"),
        S("running", "ship", 1.1, "pass", key="d"),
        S("running", "keep_running", 0.2, key="e"),
    ]
    got = [(r, s.key) for r, s in overview.attention(rows, NOW)]
    assert got == [
        ("error", "c"),
        ("reached_plan", "b"),
        ("reached_plan", "d"),
        ("stopped_undecided", "a"),
    ]


def test_counts() -> None:
    rows = [
        S("draft", "not_started"),
        S("running", "ship", 1.1, "pass", readiness="ready"),
        S("running", "keep_running", 0.3, readiness="collecting"),
        S("stopped", "ship", 1.0, "warn", readiness="investigate"),
        S("concluded", "ship", 1.2, "pass"),  # decided launches aren't "recommended"
    ]
    assert overview.counts(rows) == {
        "total": 5,
        "running": 2,
        "ready": 1,
        "investigate": 1,
        "recommended_launch": 2,
    }


# --- API (database) -------------------------------------------------------------------


# This module's own copies of the SIMULATED demos (own keys and salts), so it never collides
# with other modules that seed the originals (same convention as test_analyst_api).
TIPS, RECS, SUPPORT = "ov-onboarding-tips", "ov-product-recs", "ov-support-model"


@pytest.fixture(scope="module")
def seeded(database_url: str) -> None:
    demos = {d.key: d for d in seed_demo.DEMOS}
    mine = [
        dataclasses.replace(demos["ai-onboarding-tips"], key=TIPS, salt="ovTips01"),
        dataclasses.replace(demos["ai-product-recs"], key=RECS, salt="ovRecs02"),
        dataclasses.replace(demos["support-model-upgrade"], key=SUPPORT, salt="ovSupport03"),
    ]
    with psycopg.connect(database_url, autocommit=True) as c:
        for d in mine:
            seed_demo.seed_one(c, d, datetime.now(UTC), lambda _: None)


@pytest.mark.db
def test_summary_fields_on_seeded(client: TestClient, seeded: None) -> None:
    rows = {s["key"]: s for s in client.get("/experiments").json()}
    tips = rows[TIPS]  # stopped, clear win, trust pass
    assert tips["readiness"] == "ready"
    assert tips["started_at"] and tips["stopped_at"] and tips["locked_at"]
    assert tips["concluded_at"] is None
    recs = rows[RECS]  # running guardrail tradeoff
    assert recs["stopped_at"] is None and recs["started_at"]
    assert recs["guardrails"]["breached"] >= 1
    for key in (TIPS, RECS, SUPPORT):
        s = rows[key]
        assert s["readiness"] == overview.readiness(
            s["status"], s["verdict"], s["progress"], s["trust"]
        )
        r = client.get(f"/experiments/{key}/results").json()
        statuses = [g["guardrail"]["status"] for c in r["comparisons"] for g in c["guardrails"]]
        assert s["guardrails"] == overview.guardrail_rollup(statuses)


@pytest.mark.db
def test_overview_matches_the_list(client: TestClient, seeded: None) -> None:
    listed = client.get("/experiments").json()
    got = client.get("/overview")
    assert got.status_code == 200, got.text
    body = got.json()

    def n(pred: Any) -> int:
        return sum(1 for s in listed if pred(s))

    assert body["counts"] == {
        "total": len(listed),
        "running": n(lambda s: s["status"] == "running"),
        "ready": n(lambda s: s["readiness"] == "ready"),
        "investigate": n(lambda s: s["readiness"] == "investigate"),
        "recommended_launch": n(
            lambda s: s["verdict"] == "ship" and s["status"] in ("running", "stopped")
        ),
    }
    assert body["has_simulated"] is True
    reasons = {a["key"]: a["reason"] for a in body["attention"]}
    assert reasons[TIPS] == "reached_plan"
    order = [overview.REASON_ORDER.index(a["reason"]) for a in body["attention"]]
    assert order == sorted(order)


@pytest.mark.db
def test_overview_does_not_log_a_look(client: TestClient, conn: Conn, seeded: None) -> None:
    before = store.view_ns(conn, RECS)
    client.get("/overview")
    assert store.view_ns(conn, RECS) == before


@pytest.mark.db
def test_activity_feed(client: TestClient, conn: Conn) -> None:
    body = factories.experiment()
    key = str(body["key"])
    store.create_experiment(conn, ExperimentCreate.model_validate(body))
    store.lock(conn, key)
    doc = PreRegistration.model_validate(body["preregistration"])
    store.add_amendment(
        conn,
        key,
        AmendmentCreate(
            reason="Added cost limit",
            preregistration=doc.model_copy(
                update={"decision_rule": doc.decision_rule + " Amended."}
            ),
        ),
    )
    store.start(conn, key)
    store.stop(conn, key)

    feed = client.get("/activity", params={"limit": 100}).json()
    mine = [a for a in feed if a["experiment_key"] == key]
    assert [a["kind"] for a in mine] == ["stopped", "started", "amended", "locked"]
    assert mine[2]["detail"] == "Added cost limit"
    assert all(a["detail"] is None for a in mine if a["kind"] != "amended")
    ats = [a["at"] for a in feed]
    assert ats == sorted(ats, reverse=True)
    assert len(client.get("/activity", params={"limit": 2}).json()) == 2
    assert client.get("/activity", params={"limit": 0}).status_code == 422
    assert client.get("/activity", params={"limit": 101}).status_code == 422
