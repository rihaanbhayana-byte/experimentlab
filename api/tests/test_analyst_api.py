"""Phase 5 API: analyst endpoints, conclude, frozen memos, and their database triggers.

Experiments here are SIMULATED (smaller copies of the seed demos, with their own keys and
salts) or synthetic test fixtures. The LLM is a scripted replay; no test calls a live
model or needs an API key.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from analyst.providers import Message, Reply, ToolSpec
from analyst.replay import ReplayProvider, replay_providers
from app.main import create_app
from app.settings import Settings
from scripts import seed_demo
from tests import factories
from tests.analyst_helpers import answer, claim, error, point, tools
from tests.factories import ADMIN_TOKEN, AUTH

pytestmark = pytest.mark.db

Conn = psycopg.Connection[Any]
DEMOS = {d.key: d for d in seed_demo.DEMOS}
TIPS, RECS, SUPPORT = "an-tips", "an-recs", "an-support"


class Script:
    """Swappable scripted replies behind fixed groq/gemini providers."""

    def __init__(self) -> None:
        self.current: list[ReplayProvider] = replay_providers([])

    def set(self, *entries: dict[str, Any]) -> None:
        self.current = replay_providers(list(entries))

    @property
    def requests(self) -> list[tuple[str, list[Message]]]:
        return self.current[0].requests


class _Delegate:
    def __init__(self, script: Script, index: int, name: str) -> None:
        self.script, self.index, self.name, self.model = script, index, name, f"{name}-test"

    def complete(
        self, messages: Sequence[Message], tools_: Sequence[ToolSpec], schema: Any = None
    ) -> Reply:
        return self.script.current[self.index].complete(messages, tools_, schema)


@pytest.fixture(scope="module")
def script() -> Script:
    return Script()


@pytest.fixture(scope="module")
def ac(database_url: str, script: Script) -> Iterator[TestClient]:
    """API client whose analyst answers from `script`."""
    app = create_app(
        Settings(database_url=database_url, admin_token=ADMIN_TOKEN),
        providers=[_Delegate(script, 0, "groq"), _Delegate(script, 1, "gemini")],
    )
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def seeded(database_url: str) -> list[str]:
    small = [
        dataclasses.replace(DEMOS["ai-onboarding-tips"], key=TIPS, salt="anTips01", units=4000),
        dataclasses.replace(DEMOS["ai-product-recs"], key=RECS, salt="anRecs02", units=3000),
        dataclasses.replace(DEMOS["support-model-upgrade"], key=SUPPORT, salt="anSupport03",
                            units=1500, views_at=()),
    ]  # fmt: skip
    with psycopg.connect(database_url, autocommit=True) as c:
        now = datetime.now(UTC)
        return [d.key for d in small if seed_demo.seed_one(c, d, now, lambda _: None)]


def iterate_answer() -> dict[str, Any]:
    """An answer with no numbers, valid for any experiment whose stats verdict isn't 'ship'."""
    return {
        "verdict": "Iterate",
        "summary": "Simulated data: the case for launching is not strong enough yet.",
        "claims": [claim("The pre-registered verdict is not a clear launch.",
                         ("c2", "stats_verdict"))],
        "risks": [point("Guardrails were checked.", ("c2", "per_variant[0].reasons"))],
    }  # fmt: skip


def script_analysis(script: Script, out: dict[str, Any] | None = None) -> None:
    out = out or iterate_answer()
    script.set(tools("get_experiment", "get_verdict"), answer(out), answer(out))


def _views(conn: Conn, key: str) -> int:
    row = conn.execute("select count(*) from result_views v join experiments e"
                       " on e.id = v.experiment_id where e.key = %s", (key,)).fetchone()  # fmt: skip
    assert row is not None
    return int(row[0])


# --- configuration and auth ----------------------------------------------------------------


def test_no_provider_configured_is_503(client: TestClient, seeded: list[str]) -> None:
    r = client.post(f"/experiments/{TIPS}/analyst/analysis", headers=AUTH)
    assert r.status_code == 503
    assert "GROQ_API_KEY" in r.json()["detail"]


def test_analyst_endpoints_need_admin(ac: TestClient, seeded: list[str]) -> None:
    for path, body in ((f"/experiments/{TIPS}/analyst/analysis", None),
                       (f"/experiments/{TIPS}/analyst/critique", None),
                       (f"/experiments/{TIPS}/conclude",
                        {"decision": "Kill", "rationale": "x", "decided_by": "y"})):  # fmt: skip
        assert ac.post(path, json=body).status_code == 401


def test_all_providers_down_is_503_and_nothing_is_stored(
    ac: TestClient, script: Script, seeded: list[str]
) -> None:
    script.set(error("rate_limited", "groq"), error("server_error", "gemini", 500))
    r = ac.post(f"/experiments/{SUPPORT}/analyst/analysis", headers=AUTH)
    assert r.status_code == 503
    assert r.json()["detail"] == ("AI analyst unavailable: groq: rate_limited (HTTP 429); "
                                  "gemini: server_error (HTTP 500)")  # fmt: skip
    assert ac.get(f"/experiments/{SUPPORT}/analyst/latest?job=analysis").json() is None


# --- analysis ------------------------------------------------------------------------------


def test_analysis_is_stored_and_listed(ac: TestClient, script: Script, seeded: list[str]) -> None:
    script_analysis(script)
    r = ac.post(f"/experiments/{SUPPORT}/analyst/analysis", headers=AUTH)
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["job"] == "analysis" and run["is_simulated"] is True
    assert run["flagged"] is False and run["failures"] == [] and run["attempts"] == 1
    assert (run["provider"], run["model"]) == ("groq", "groq-test")
    assert run["verdict"] == "Iterate" and run["stats_verdict"] == "inconclusive"
    assert [t["tool"] for t in run["tool_calls"]] == ["get_experiment", "get_verdict"]
    ev = run["output"]["claims"][0]["evidence"][0]
    assert ev["tool"] == "get_verdict" and ev["value"] == "inconclusive"
    latest = ac.get(f"/experiments/{SUPPORT}/analyst/latest?job=analysis").json()
    assert latest == run
    assert ac.get(f"/experiments/{SUPPORT}/analyst/latest?job=critique").json() is None


def test_fallback_provider_is_reported(ac: TestClient, script: Script, seeded: list[str]) -> None:
    out = iterate_answer()
    script.set(error("rate_limited", "groq"), tools("get_experiment", "get_verdict",
               provider="gemini"), answer(out, "gemini"))  # fmt: skip
    run = ac.post(f"/experiments/{SUPPORT}/analyst/analysis", headers=AUTH).json()
    assert run["provider"] == "gemini" and run["fallbacks"] == ["groq: rate_limited (HTTP 429)"]


def test_made_up_number_is_flagged_and_kept_out_of_the_memo(
    ac: TestClient, script: Script, seeded: list[str]
) -> None:
    bad = iterate_answer()
    bad["claims"][0]["text"] = "Resolution rose by +9.99 pp."
    script_analysis(script, bad)
    run = ac.post(f"/experiments/{SUPPORT}/analyst/analysis", headers=AUTH).json()
    assert run["flagged"] is True and run["attempts"] == 2
    assert "'+9.99 pp'" in " ".join(run["failures"])
    memo = ac.get(f"/experiments/{SUPPORT}/memo").json()["markdown"]
    assert "+9.99" not in memo and "narrative is omitted" in memo


def test_running_analysis_logs_exactly_one_look(
    ac: TestClient, script: Script, conn: Conn, seeded: list[str]
) -> None:
    before = _views(conn, RECS)
    script_analysis(script)
    assert ac.post(f"/experiments/{RECS}/analyst/analysis", headers=AUTH).status_code == 200
    assert _views(conn, RECS) == before + 1


def test_launch_rail_through_the_api(ac: TestClient, script: Script, seeded: list[str]) -> None:
    out = {**iterate_answer(), "verdict": "Launch"}
    script_analysis(script, out)
    run = ac.post(f"/experiments/{SUPPORT}/analyst/analysis", headers=AUTH).json()
    assert run["flagged"] is True
    assert any('"Launch" is not allowed' in f for f in run["failures"])


# --- critique ------------------------------------------------------------------------------


def test_critique_on_a_draft(ac: TestClient, script: Script) -> None:
    body = factories.experiment()
    assert ac.post("/experiments", json=body, headers=AUTH).status_code == 201
    critique = {
        "summary": "The plan has no quality or cost guardrail.",
        "findings": [{"severity": "high", "category": "missing_guardrail",
                      "text": "No guardrail covers quality or cost.",
                      "evidence": [{"call_id": "c2", "path": "missing_ai_dimensions"}]}],
    }  # fmt: skip
    script.set(tools("get_experiment", "get_design_review"), answer(critique))
    r = ac.post(f"/experiments/{body['key']}/analyst/critique", json={"daily_units": 400},
                headers=AUTH)  # fmt: skip
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["flagged"] is False and run["is_simulated"] is False and run["verdict"] is None
    # The fixture's latency guardrail declares no event source, so it covers nothing.
    assert run["output"]["findings"][0]["evidence"][0]["value"] == '["quality","latency","cost"]'
    review = next(t for t in run["tool_calls"] if t["tool"] == "get_design_review")
    assert review["args"] == {}
    first = script.requests[0][1]
    assert body["preregistration"]["hypothesis"] not in json.dumps([m.content for m in first])


def test_wrong_job_for_status_is_409(ac: TestClient, seeded: list[str]) -> None:
    body = factories.experiment()
    ac.post("/experiments", json=body, headers=AUTH)
    r = ac.post(f"/experiments/{body['key']}/analyst/analysis", headers=AUTH)
    assert r.status_code == 409 and "running or stopped" in r.json()["detail"]
    r = ac.post(f"/experiments/{TIPS}/analyst/critique", headers=AUTH)
    assert r.status_code == 409 and "haven't started" in r.json()["detail"]
    assert ac.post("/experiments/no-such-exp/analyst/analysis", headers=AUTH).status_code == 404
    assert ac.get("/experiments/no-such-exp/analyst/latest?job=analysis").status_code == 404
    assert ac.get(f"/experiments/{TIPS}/analyst/latest?job=bogus").status_code == 422


# --- conclude ------------------------------------------------------------------------------


def _conclude(ac: TestClient, key: str, **body: Any) -> Any:
    payload = {"decision": "Iterate", "rationale": "Returns rose; rework the ranking.",
               "decided_by": "Test PM", **body}  # fmt: skip
    return ac.post(f"/experiments/{key}/conclude", json=payload, headers=AUTH)


def test_conclude_running_experiment_stops_and_freezes_the_memo(
    ac: TestClient, script: Script, seeded: list[str]
) -> None:
    script_analysis(script)
    run = ac.post(f"/experiments/{RECS}/analyst/analysis", headers=AUTH).json()
    assert ac.get(f"/experiments/{RECS}").json()["status"] == "running"
    r = _conclude(ac, RECS, analysis_run_id=run["id"])
    assert r.status_code == 200, r.text
    exp = r.json()
    assert exp["status"] == "concluded"
    assert exp["stopped_at"] is not None and exp["concluded_at"] is not None

    memo = ac.get(f"/experiments/{RECS}/memo").json()
    assert memo["decision"]["human_decision"] == "Iterate"
    assert memo["decision"]["analyst_verdict"] == "Iterate"
    assert memo["decision"]["analyst_run_id"] == run["id"]
    md = memo["markdown"]
    assert md.startswith("# Decision memo") and "**Simulated data.**" in md
    assert "## Skeptic analyst's case against shipping (Simulated data)" in md
    assert "**Analyst recommendation: Iterate.** Simulated data:" in md
    assert "**Decision: Iterate** (agrees with the analyst)" in md
    assert "Decided by: Test PM" in md and "Returns rose; rework the ranking." in md
    assert "| Status | concluded |" in md
    assert "_Decision recorded on simulated data._" in md
    # Frozen: the same bytes every time, and nothing new is logged.
    assert ac.get(f"/experiments/{RECS}/memo").json()["markdown"] == md

    assert _conclude(ac, RECS).status_code == 409
    assert ac.post(f"/experiments/{RECS}/analyst/analysis", headers=AUTH).status_code == 409
    assert ac.post(f"/experiments/{RECS}/stop", headers=AUTH).status_code == 409
    assert ac.get(f"/experiments/{RECS}/results").status_code == 200
    rows = {s["key"]: s for s in ac.get("/experiments").json()}
    assert rows[RECS]["status"] == "concluded"
    # D-048: decided experiments have no readiness, and the feed records the decision.
    assert rows[RECS]["readiness"] is None and rows[RECS]["concluded_at"]
    feed = [a for a in ac.get("/activity", params={"limit": 100}).json()
            if a["experiment_key"] == RECS]  # fmt: skip
    assert feed[0]["kind"] in ("concluded", "stopped")
    assert {"kind": "concluded", "detail": "Iterate"}.items() <= next(
        a for a in feed if a["kind"] == "concluded"
    ).items()
    assert RECS not in {a["key"] for a in ac.get("/overview").json()["attention"]}


def test_conclude_without_a_run_analyzes_first(
    ac: TestClient, script: Script, seeded: list[str]
) -> None:
    script_analysis(script)
    r = _conclude(ac, TIPS, decision="Kill", rationale="Not worth the extra cost.")
    assert r.status_code == 200, r.text
    memo = ac.get(f"/experiments/{TIPS}/memo").json()
    assert memo["decision"]["human_decision"] == "Kill"
    assert "**Decision: Kill** (the analyst recommended Iterate)" in memo["markdown"]


def test_conclude_errors(
    ac: TestClient, script: Script, database_url: str, seeded: list[str]
) -> None:
    body = factories.experiment()
    ac.post("/experiments", json=body, headers=AUTH)
    assert _conclude(ac, body["key"]).status_code == 409  # draft
    assert _conclude(ac, SUPPORT, analysis_run_id=999_999).status_code == 404
    assert _conclude(ac, SUPPORT, rationale="  ").status_code == 422
    assert _conclude(ac, SUPPORT, decision="Keep collecting").status_code == 422
    # No stored analysis and no provider can answer: 503, and nothing is concluded.
    fresh = dataclasses.replace(DEMOS["support-model-upgrade"], key="an-unavailable",
                                salt="anUnavailable04", units=400, views_at=())  # fmt: skip
    with psycopg.connect(database_url, autocommit=True) as c:
        seed_demo.seed_one(c, fresh, datetime.now(UTC), lambda _: None)
    script.set(error("rate_limited", "groq"), error("rate_limited", "gemini"))
    assert _conclude(ac, "an-unavailable").status_code == 503
    assert ac.get("/experiments/an-unavailable").json()["status"] == "stopped"


def test_conclude_rejects_a_critique_run_or_another_experiments_run(
    ac: TestClient, script: Script, seeded: list[str]
) -> None:
    body = factories.experiment()
    ac.post("/experiments", json=body, headers=AUTH)
    script.set(tools("get_experiment"), answer({"summary": "Fine.", "findings": []}))
    crit = ac.post(f"/experiments/{body['key']}/analyst/critique", headers=AUTH).json()
    assert _conclude(ac, SUPPORT, analysis_run_id=crit["id"]).status_code == 404
    script_analysis(script)
    other = ac.post(f"/experiments/{SUPPORT}/analyst/analysis", headers=AUTH).json()
    lock = ac.post(f"/experiments/{body['key']}/preregistration/lock", headers=AUTH)
    assert lock.status_code == 200
    assert ac.post(f"/experiments/{body['key']}/start", headers=AUTH).status_code == 200
    assert _conclude(ac, body["key"], analysis_run_id=other["id"]).status_code == 404


# --- database triggers ---------------------------------------------------------------------


def test_analyst_runs_and_memos_are_append_only(conn: Conn, seeded: list[str]) -> None:
    for sql in ("update analyst_runs set flagged = not flagged",
                "delete from analyst_runs",
                "truncate analyst_runs cascade",
                "update decision_memos set human_decision = 'Launch'",
                "delete from decision_memos",
                "truncate decision_memos"):  # fmt: skip
        with pytest.raises(psycopg.errors.RestrictViolation) as e, conn.transaction():
            conn.execute(sql)
        assert "append-only" in str(e.value) or "truncate is not allowed" in str(e.value)


def _exp_id(conn: Conn, key: str) -> int:
    row = conn.execute("select id from experiments where key = %s", (key,)).fetchone()
    assert row is not None
    return int(row[0])


def _run_id(conn: Conn, key: str) -> int:
    row = conn.execute(
        "select r.id from analyst_runs r join experiments e on e.id = r.experiment_id"
        " where e.key = %s and r.job = 'analysis' order by r.id desc limit 1", (key,),
    ).fetchone()  # fmt: skip
    assert row is not None
    return int(row[0])


def test_memo_needs_a_concluded_experiment_and_a_matching_hash(
    conn: Conn, ac: TestClient, script: Script, seeded: list[str]
) -> None:
    from app.prereg import sha256_hex

    script_analysis(script)
    ac.post(f"/experiments/{SUPPORT}/analyst/analysis", headers=AUTH)
    eid, rid = _exp_id(conn, SUPPORT), _run_id(conn, SUPPORT)
    insert = ("insert into decision_memos (experiment_id, analyst_run_id, human_decision,"
              " rationale, decided_by, markdown, sha256, is_simulated)"
              " values (%s, %s, 'Kill', 'r', 'd', %s, %s, false)")  # fmt: skip
    with pytest.raises(psycopg.errors.RestrictViolation), conn.transaction():
        conn.execute(insert, (eid, rid, "memo", sha256_hex("memo")))  # not concluded
    with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
        conn.execute(insert, (eid, rid, "memo", sha256_hex("other")))
    with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
        conn.execute(insert, (eid, _run_id(conn, RECS), "memo", sha256_hex("memo")))


def test_concluded_needs_stopped_and_is_once(conn: Conn, ac: TestClient) -> None:
    body = factories.experiment()
    ac.post("/experiments", json=body, headers=AUTH)
    ac.post(f"/experiments/{body['key']}/preregistration/lock", headers=AUTH)
    ac.post(f"/experiments/{body['key']}/start", headers=AUTH)
    eid = _exp_id(conn, body["key"])
    with pytest.raises(psycopg.errors.RestrictViolation), conn.transaction():
        conn.execute("insert into experiment_lifecycle (experiment_id, event)"
                     " values (%s, 'concluded')", (eid,))  # fmt: skip
    row = conn.execute("select experimentlab_status(%s)", (eid,)).fetchone()
    assert row == ("running",)


def test_simulated_flag_on_memo_is_copied_from_the_experiment(
    conn: Conn, seeded: list[str]
) -> None:
    rows = conn.execute(
        "select m.is_simulated, e.is_simulated from decision_memos m"
        " join experiments e on e.id = m.experiment_id"
    ).fetchall()
    assert rows and all(a == b for a, b in rows)


def test_fake_analyst_for_playwright_passes_the_real_checks(
    database_url: str, seeded: list[str]
) -> None:
    """The Playwright stack's fake analyst must clear the same checks as a real model."""
    from tests.fake_analyst import FakeAnalyst

    with psycopg.connect(database_url, autocommit=True) as conn:
        for key, salt, base in (
            ("an-fake-1", "anFake05", "ai-onboarding-tips"),
            ("an-fake-2", "anFake06", "support-model-upgrade"),
        ):
            demo = dataclasses.replace(DEMOS[base], key=key, salt=salt, units=1500)
            seed_demo.seed_one(conn, demo, datetime.now(UTC), lambda _: None)
    app = create_app(Settings(database_url=database_url, admin_token=ADMIN_TOKEN),
                     providers=[FakeAnalyst()])  # fmt: skip
    with TestClient(app) as c:
        for key in ("an-fake-1", "an-fake-2"):
            run = c.post(f"/experiments/{key}/analyst/analysis", headers=AUTH).json()
            assert run["flagged"] is False, run["failures"]
            assert run["provider"] == "fake" and "Simulated data." in run["output"]["summary"]
        body = factories.experiment()
        c.post("/experiments", json=body, headers=AUTH)
        run = c.post(f"/experiments/{body['key']}/analyst/critique", json={"daily_units": 50},
                     headers=AUTH).json()  # fmt: skip
        assert run["flagged"] is False, run["failures"]
        assert {f["category"] for f in run["output"]["findings"]} >= {
            "missing_guardrail",
            "underpowered",
        }
