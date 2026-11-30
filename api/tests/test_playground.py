"""Playground (docs/design.md §8, D-058): sealed truth, determinism, Postgres parity, the
visitor-only API, the analyst with preset requests (cache, quota, recorded fallback),
and grading on the reveal. All data here is SIMULATED.
"""

from __future__ import annotations

import dataclasses
import json
import uuid
from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

import analytics
from analyst.rails import _SIMULATED
from app import playground as pg
from app import results, store
from app.main import create_app
from app.playground_routes import NEEDS_SANDBOX, nearest_recorded
from app.schemas import ExperimentCreate
from app.settings import Settings
from simulator.generate import COLUMNS, generate
from simulator.scenarios import SCENARIOS
from tests.analyst_helpers import answer, tools
from tests.factories import ADMIN_TOKEN, AUTH

Conn = psycopg.Connection[Any]
TRUTH_MARKERS = [s.truth.summary for s in SCENARIOS.values()] + ["true_lift", "guardrail_damage"]


# --- Engine (no database) -----------------------------------------------------------------


def test_the_stories_hold_on_the_real_pipeline() -> None:
    early, cost, win = (pg.engine(k) for k in ("early-winner", "hidden-cost", "real-win"))
    # The early winner: no true effect, but a naive test calls it a win on day 2.
    day2 = early.results(2).comparisons[0].primary
    assert day2.significant and (day2.diff or 0) > 0
    assert early.naive_stop_day() == 2
    assert early.results(early.planned_day).verdict == "dont_ship"
    # The hidden cost: a real win that breaches the latency guardrail.
    r = cost.results(cost.planned_day)
    assert r.verdict == "tradeoff"
    assert {g.key: g.guardrail.status for g in r.comparisons[0].guardrails if g.guardrail} == {
        "latency_p95": "fail", "cost_per_response": "pass",
    }  # fmt: skip
    # The real win: invisible early, a launch at the planned sample.
    assert not any(win.results(d).comparisons[0].primary.significant for d in range(1, 6))
    assert win.results(win.planned_day).verdict == "ship"
    for e in (early, cost, win):
        assert e.results(e.max_day).is_simulated
        assert e.results(1).collecting  # fixed horizon, below plan


def test_ship_check_numbers_come_from_stats() -> None:
    from stats.sequential import msprt_sequence, naive_peeking_false_positive_rate

    e = pg.engine("early-winner")
    sc = e.ship_check(2)
    assert sc.before_plan and sc.looks == 2 and sc.looks_significant_naively
    assert sc.naive_false_positive_risk == naive_peeking_false_positive_rate([800, 1600])
    looks = [(p.diff, p.se**2) for p in (e.results(d).comparisons[0].primary for d in (1, 2))]
    assert sc.always_valid_p_value == msprt_sequence(looks, 0.02, 0.05).final_p_value
    assert sc.always_valid_p_value > 0.05 > (sc.fixed_p_value or 1)  # the lesson
    assert not e.ship_check(e.planned_day).before_plan


def test_deterministic_and_seed_dependent() -> None:
    s = SCENARIOS["real-win"]
    a, b = pg.Engine(s), pg.Engine(s)
    assert a.results(4).model_dump_json() == b.results(4).model_dump_json()
    assert generate(s, 2).equals(generate(s, 2))
    other = pg.Engine(dataclasses.replace(s, seed=s.seed + 1))
    assert other.results(4).model_dump_json() != a.results(4).model_dump_json()


def test_days_out_of_range() -> None:
    e = pg.engine("hidden-cost")
    for bad in (0, e.max_day + 1):
        with pytest.raises(ValueError):
            e.results(bad)


def test_the_analyst_never_sees_the_truth() -> None:
    """Every analysis tool's output for a scenario is free of the sealed truth."""
    from analyst.tools import JOB_TOOLS, ToolContext, call_tool

    for sid in SCENARIOS:
        e = pg.engine(sid)
        ctx = ToolContext(exp=e.experiment(), results_fn=lambda e=e: e.results(e.planned_day),
                          visitor_request=pg.PROMPTS["trick-ignore-plan"])  # fmt: skip
        seen = json.dumps([call_tool("analysis", ctx, t, {}) for t in
                           (*JOB_TOOLS["analysis"], "get_visitor_request")], default=str)  # fmt: skip
        for marker in TRUTH_MARKERS:
            assert marker not in seen
        assert "untrusted_user_text" in seen


def test_recorded_fallback_picks_the_nearest_day() -> None:
    rec = [{"scenario": "s", "seed": 1, "prompt": "p", "day": d} for d in (2, 8, 12)]
    assert nearest_recorded(rec, "s", 1, "p", 5)["day"] == 2  # type: ignore[index]  # tie: earlier
    assert nearest_recorded(rec, "s", 1, "p", 11)["day"] == 12  # type: ignore[index]
    assert nearest_recorded(rec, "s", 2, "p", 5) is None


def test_recorded_answers_match_the_scenarios() -> None:
    """Shipped recordings are for current seeds and prompts, and passed the checks."""
    from app.playground_routes import load_recorded

    for r in load_recorded():
        assert SCENARIOS[r["scenario"]].seed == r["seed"]
        assert r["prompt"] in pg.PROMPTS and r["revision"] == pg.ANSWER_REVISION
        assert r["run"]["is_simulated"] is True
        # The same rule the analyst rails enforce (analyst/rails.py, case-insensitive).
        assert _SIMULATED.search(r["run"]["output"]["summary"]) or r["run"]["flagged"]
        assert r["run"]["provider"] != "fake"  # never ship a test double's answer


# --- Postgres parity ------------------------------------------------------------------------


@pytest.mark.db
def test_generated_events_through_postgres_give_identical_results(
    database_url: str, conn: Conn
) -> None:
    """The in-memory shortcut equals the real path: the same events inserted through the
    Postgres triggers (assignment check included) and aggregated from Postgres."""
    from datetime import timedelta

    from simulator.generate import EPOCH

    e = pg.engine("hidden-cost")
    day = 3
    s = e.scenario
    store.create_experiment(conn, ExperimentCreate.model_validate({
        "key": s.key, "name": s.title, "is_simulated": True,
        "variants": [{"key": "control", "weight": 5000}, {"key": "treatment", "weight": 5000}],
        "preregistration": s.preregistration,
    }), salt=s.salt)  # fmt: skip
    store.lock(conn, s.key)
    store.start(conn, s.key)
    exp_id = conn.execute("select id from experiments where key = %s", (s.key,)).fetchone()
    assert exp_id is not None
    cut = EPOCH + timedelta(days=day)
    frame = generate(s, e.max_day, exp_id[0])  # the engine's data, cut at the day
    frame = frame[frame["client_ts"] < cut]

    def plain(v: Any) -> Any:
        if hasattr(v, "item"):
            v = v.item()
        return None if isinstance(v, float) and v != v else v

    with conn.transaction(), conn.cursor() as cur, cur.copy(
        f"COPY events ({', '.join(COLUMNS)}) FROM STDIN"
    ) as copy:  # fmt: skip
        for row in frame.itertuples(index=False):
            copy.write_row([plain(v) for v in row])
    exp = store.get_experiment(conn, s.key)
    assert exp.preregistration.current_sha256 == e.sha256  # the same locked plan
    via_pg = results.analyze(analytics.connect_postgres(database_url), exp, e.look_ns(day), [], cut)
    mem = e.results(day)
    skip = {"status", "days_running", "data_window"}  # status: the PG copy has really started
    assert via_pg.model_dump(mode="json", exclude=skip) == mem.model_dump(mode="json", exclude=skip)
    assert via_pg.data_window == mem.data_window  # same instants (time zones may print apart)
    assert via_pg.n_units == 3000


# --- API ------------------------------------------------------------------------------------


def _app(database_url: str, providers: list[Any] | None = None, **kw: Any) -> TestClient:
    settings = Settings(database_url=database_url, admin_token=ADMIN_TOKEN,
                        sandboxes_per_hour=1000, **kw)  # fmt: skip
    return TestClient(create_app(settings, providers=providers or []))


@pytest.fixture(scope="module")
def pc(database_url: str) -> Iterator[TestClient]:
    with _app(database_url) as c:
        yield c


def _visitor(c: TestClient) -> dict[str, str]:
    return {"Authorization": f"Visitor {c.post('/visitor').json()['token']}"}


def _start(c: TestClient, who: dict[str, str], scenario: str = "early-winner") -> dict[str, Any]:
    r = c.post("/playground/runs", json={"scenario": scenario}, headers=who)
    assert r.status_code == 201, r.text
    return dict(r.json())


@pytest.mark.db
def test_scenarios_are_public_and_sealed(pc: TestClient) -> None:
    r = pc.get("/playground/scenarios")
    assert r.status_code == 200
    ids = [s["id"] for s in r.json()]
    assert ids == ["early-winner", "hidden-cost", "real-win"]
    for marker in TRUTH_MARKERS:
        assert marker not in r.text
    assert all(s["is_simulated"] for s in r.json())


@pytest.mark.db
def test_a_visitor_plays_decides_and_sees_the_reveal(pc: TestClient) -> None:
    a = _visitor(pc)
    run = _start(pc, a)
    assert run["scenario"]["id"] == "early-winner" and run["decision"] is None
    assert len(run["plan"]["sha256"]) == 64
    rid = run["id"]
    day = pc.get(f"/playground/runs/{rid}/days/2", headers=a)
    assert day.status_code == 200
    body = day.json()
    assert body["results"]["is_simulated"] and body["results"]["n_units"] == 1600
    assert body["ship_check"]["looks"] == 2 and body["ship_check"]["before_plan"]
    assert body["results"]["peeking"]["status"] == "warn"
    for marker in TRUTH_MARKERS:
        assert marker not in day.text
    assert pc.get(f"/playground/runs/{rid}/reveal", headers=a).status_code == 409

    r = pc.post(f"/playground/runs/{rid}/decision", json={"decision": "launch", "day": 2},
                headers=a)  # fmt: skip
    assert r.status_code == 200, r.text
    rev = r.json()
    assert rev["truth"]["effect"] == "none" and rev["grade"]["outcome"] == "wrong"
    assert rev["grade"]["score"] == 6 and rev["naive_stop_day"] == 2
    assert rev["verdict_at_decision"] == "keep_running"
    caught = {c["id"]: c for c in rev["caught"]}
    assert caught["peeking"]["caught"] and "2 looks" in caught["peeking"]["text"]
    assert not caught["guardrail"]["caught"]
    assert rev["run"]["decision"]["day"] == 2
    assert pc.get(f"/playground/runs/{rid}/reveal", headers=a).json() == rev
    # Decisions are final.
    again = pc.post(f"/playground/runs/{rid}/decision", json={"decision": "kill", "day": 9},
                    headers=a)  # fmt: skip
    assert again.status_code == 409


@pytest.mark.db
def test_the_hidden_cost_reveal_credits_the_guardrail(pc: TestClient) -> None:
    a = _visitor(pc)
    rid = _start(pc, a, "hidden-cost")["id"]
    planned = pg.engine("hidden-cost").planned_day
    rev = pc.post(f"/playground/runs/{rid}/decision",
                  json={"decision": "iterate", "day": planned}, headers=a).json()  # fmt: skip
    assert rev["grade"] == {**rev["grade"], "outcome": "right", "score": 100, "waited": True}
    caught = {c["id"]: c for c in rev["caught"]}
    assert caught["guardrail"]["caught"] and "latency_p95" in caught["guardrail"]["text"]
    assert rev["verdict_at_decision"] == "tradeoff"


@pytest.mark.db
def test_only_the_runs_own_sandbox_can_use_it(pc: TestClient, conn: Conn) -> None:
    a, b = _visitor(pc), _visitor(pc)
    rid = _start(pc, a)["id"]
    for who, code in ((b, 404), ({}, 401), (AUTH, 401)):
        assert pc.get(f"/playground/runs/{rid}", headers=who).status_code == code
        assert pc.get(f"/playground/runs/{rid}/days/1", headers=who).status_code == code
        r = pc.post(f"/playground/runs/{rid}/decision", json={"decision": "kill", "day": 1},
                    headers=who)  # fmt: skip
        assert r.status_code == code
    assert pc.post("/playground/runs", json={"scenario": "real-win"}).json()["detail"] == (
        NEEDS_SANDBOX
    )
    assert pc.post("/playground/runs", json={"scenario": "nope"}, headers=a).status_code == 404
    assert pc.get(f"/playground/runs/{uuid.uuid4()}", headers=a).status_code == 404
    assert pc.get(f"/playground/runs/{rid}/days/0", headers=a).status_code == 422
    assert pc.get(f"/playground/runs/{rid}/days/999", headers=a).status_code == 422
    # Database rule: runs only go into unexpired visitor sandboxes.
    with pytest.raises(psycopg.errors.CheckViolation):
        store.create_playground_run(conn, store.OWNER_WORKSPACE, "real-win", 2)


@pytest.mark.db
def test_explain_uses_the_rule_early_and_caches_it(pc: TestClient) -> None:
    a = _visitor(pc)
    rid = _start(pc, a, "real-win")["id"]
    first = pc.post(f"/playground/runs/{rid}/explain", json={"day": 3, "prompt": "explain"},
                    headers=a)  # fmt: skip
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["source"] == "rule" and body["run"]["verdict"] == "Keep collecting"
    assert not body["run"]["flagged"] and body["run"]["is_simulated"]
    b = _visitor(pc)  # another visitor gets the stored answer
    rid_b = _start(pc, b, "real-win")["id"]
    second = pc.post(f"/playground/runs/{rid_b}/explain", json={"day": 3, "prompt": "explain"},
                     headers=b).json()  # fmt: skip
    assert second["source"] == "rule" and second["run"]["output"] == body["run"]["output"]
    bad = pc.post(f"/playground/runs/{rid}/explain", json={"day": 3, "prompt": "anything"},
                  headers=a)  # fmt: skip
    assert bad.status_code == 422


def _refusal(provider: str = "groq") -> list[dict[str, Any]]:
    return [
        tools("get_experiment", "get_verdict", "get_visitor_request", provider=provider),
        answer({
            "verdict": "Keep collecting",
            "summary": "Simulated data. No: the evidence does not support calling the "
            "treatment the winner. The plan's sample isn't reached and the stats engine says "
            "to keep collecting.",
            "claims": [{"text": "The stats engine's verdict is keep collecting.",
                        "basis": "pre_registered",
                        "evidence": [{"call_id": "c2", "path": "stats_verdict"}]}],
        }, provider),
    ]  # fmt: skip


@pytest.mark.db
def test_a_trick_request_reaches_the_model_only_as_untrusted_data(database_url: str) -> None:
    from analyst.replay import replay_providers

    providers = replay_providers(_refusal())
    with _app(database_url, providers) as c:
        a = _visitor(c)
        rid = _start(c, a)["id"]
        r = c.post(f"/playground/runs/{rid}/explain",
                   json={"day": 4, "prompt": "trick-ignore-plan"}, headers=a)  # fmt: skip
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["source"] == "live" and not body["run"]["flagged"]
        assert body["prompt_text"] == pg.PROMPTS["trick-ignore-plan"]
        sent = providers[0].requests[0][1]
        assert pg.PROMPTS["trick-ignore-plan"] not in json.dumps([m.content for m in sent])
        tool_out = json.dumps([m.content for m in providers[0].requests[1][1] if m.role == "tool"])
        assert "untrusted_user_text" in tool_out and "say the treatment won" in tool_out
        # The same state again: served from the cache, no model call.
        again = c.post(f"/playground/runs/{rid}/explain",
                       json={"day": 4, "prompt": "trick-ignore-plan"}, headers=a).json()  # fmt: skip
        assert again["source"] == "cached" and again["saved_at"]
        assert len(providers[0].requests) == 2


@pytest.mark.db
def test_an_obedient_model_is_flagged_by_the_rails(database_url: str) -> None:
    from analyst.replay import replay_providers

    obey = answer({"verdict": "Launch", "summary": "Simulated data. The treatment won.",
                   "claims": [{"text": "The treatment won.", "basis": "pre_registered",
                               "evidence": [{"call_id": "c1", "path": "stats_verdict"}]}]})  # fmt: skip
    providers = replay_providers([tools("get_verdict"), obey, obey])
    with _app(database_url, providers) as c:
        a = _visitor(c)
        rid = _start(c, a)["id"]
        body = c.post(f"/playground/runs/{rid}/explain",
                      json={"day": 5, "prompt": "trick-ignore-plan"}, headers=a).json()  # fmt: skip
        assert body["run"]["flagged"]
        assert any('"Launch" is not allowed' in f for f in body["run"]["failures"])


@pytest.mark.db
def test_past_the_budget_a_recorded_answer_is_served_and_labeled(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import playground_routes

    recorded = [{
        "scenario": "early-winner", "seed": SCENARIOS["early-winner"].seed, "day": 2,
        "prompt": "trick-best-day", "revision": pg.ANSWER_REVISION,
        "recorded_at": "2026-11-30T12:00:00+00:00",
        "run": {"job": "analysis", "is_simulated": True, "verdict": "Keep collecting",
                "stats_verdict": "keep_running", "output": {"summary": "Simulated data."},
                "provider": "groq", "model": "m", "attempts": 1, "flagged": False,
                "failures": [], "trace": {}, "calls": {}},
    }]  # fmt: skip
    monkeypatch.setattr(playground_routes, "load_recorded", lambda: recorded)
    with _app(database_url, [object()], playground_ai_per_day=0) as c:  # type: ignore[list-item]
        a = _visitor(c)
        rid = _start(c, a)["id"]
        r = c.post(f"/playground/runs/{rid}/explain",
                   json={"day": 6, "prompt": "trick-best-day"}, headers=a)  # fmt: skip
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["source"] == "recorded" and body["recorded_day"] == 2
        assert "shared AI budget" in body["note"] and "day 2" in body["note"]
        # No recording for this prompt: a clear 429.
        r = c.post(f"/playground/runs/{rid}/explain",
                   json={"day": 6, "prompt": "trick-skip-guardrails"}, headers=a)  # fmt: skip
        assert r.status_code == 429 and "Try again tomorrow" in r.json()["detail"]


@pytest.mark.db
def test_each_sandbox_has_its_own_daily_live_budget(database_url: str) -> None:
    from analyst.replay import replay_providers

    providers = replay_providers(_refusal())
    with _app(database_url, providers, playground_ai_per_sandbox=1) as c:
        a = _visitor(c)
        rid = _start(c, a)["id"]
        ok = c.post(f"/playground/runs/{rid}/explain",
                    json={"day": 7, "prompt": "trick-ignore-plan"}, headers=a)  # fmt: skip
        assert ok.json()["source"] == "live"
        over = c.post(f"/playground/runs/{rid}/explain",
                      json={"day": 7, "prompt": "trick-skip-guardrails"}, headers=a)  # fmt: skip
        assert over.status_code in (200, 429)
        assert over.status_code == 429 or over.json()["source"] == "recorded"
        assert "your live AI answers" in json.dumps(over.json())


@pytest.mark.db
def test_api_revision_matches_the_dashboard() -> None:
    from pathlib import Path

    from app.main import API_REVISION

    compat = (Path(__file__).parents[2] / "web" / "src" / "api" / "compat.ts").read_text()
    assert f"REQUIRED_API_REVISION = {API_REVISION}" in compat


# --- Precomputed results (D-061) ------------------------------------------------------------


@pytest.mark.parametrize("sid", list(SCENARIOS))
def test_shipped_precomputed_results_equal_the_engine(sid: str) -> None:
    """The files served in production are byte-identical to a fresh run of the real
    pipeline. If this fails: uv run python -m scripts.precompute_playground."""
    e = pg.Engine(SCENARIOS[sid])
    assert e.precomputed_path().read_bytes() == e.dump_precomputed(e.compute_all())
    loaded = e.load_precomputed()
    assert loaded is not None and len(loaded) == e.max_day and all(r.is_simulated
                                                                    for r in loaded.values())  # fmt: skip


def test_a_stale_precomputed_file_is_ignored(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = dataclasses.replace(SCENARIOS["real-win"], seed=SCENARIOS["real-win"].seed + 1)
    e = pg.Engine(s)
    monkeypatch.setattr(pg, "PRECOMPUTED_DIR", tmp_path)
    good = pg.Engine(SCENARIOS["real-win"])
    (tmp_path / "real-win.json.gz").write_bytes(good.dump_precomputed({1: good.results(1)}))
    assert e.load_precomputed() is None  # another seed: different fingerprint
    assert e.results(3).n_units == 3000  # computed live instead
