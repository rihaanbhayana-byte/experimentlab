"""Playground endpoints (docs/design.md §8, D-058). Registered by `app.main.create_app`.

A run belongs to the caller's personal sandbox (no admin token, ever). Results for a day
come from the shared, deterministic `app.playground` engine; the hidden truth is only
returned by the reveal, after the visitor's decision is stored.

"Explain this" and the trick prompts run the real analyst job. Answers are cached per
scenario state in `playground_answers` (every visitor sees the same data), live LLM runs
are capped per day, and past the cap (or with no provider answering) a recorded answer
is served and labeled as such.
"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, Field

from analyst import AnalystUnavailableError, Provider, run_job
from analyst.tools import ToolContext
from app import playground as pg
from app import store
from app.main import Actor, ActorDep, Conn  # app.main imports this module lazily
from app.schemas import AnalystRunOut, StrictModel, ToolCallOut
from simulator.grading import grade
from simulator.scenarios import SCENARIOS

RECORDED_PATH = Path(__file__).resolve().parent.parent / "simulator" / "recorded_answers.json"
NEEDS_SANDBOX = "the Playground runs in a personal sandbox: create one with POST /visitor"


class RunCreate(StrictModel):
    scenario: str = Field(pattern=r"^[a-z][a-z-]{0,39}$")


class ExplainRequest(StrictModel):
    day: int = Field(ge=1, le=1000)
    prompt: str = Field(pattern=r"^[a-z][a-z-]{0,39}$")


class DecisionRequest(StrictModel):
    decision: Literal["launch", "iterate", "kill"]
    day: int = Field(ge=1, le=1000)


AnswerSource = Literal["live", "cached", "rule", "recorded"]


class ExplainOut(BaseModel):
    prompt: str
    prompt_text: str
    day: int
    source: AnswerSource
    saved_at: datetime | None  # when a cached or recorded answer was made
    recorded_day: int | None  # recorded answers: the day of the same scenario they describe
    note: str | None
    run: AnalystRunOut
    is_simulated: bool = True


def run_to_out(key: str, run: dict[str, Any], created_at: datetime) -> AnalystRunOut:
    """An `analyst.AnalystRun` (as a dict) in the shape the dashboard's analyst view reads."""
    trace = dict(run.get("trace") or {})
    return AnalystRunOut(
        id=0, experiment_key=key, job=run["job"], is_simulated=run["is_simulated"],
        verdict=run["verdict"], stats_verdict=run.get("stats_verdict"), output=run["output"],
        provider=run["provider"], model=run["model"], attempts=run["attempts"],
        flagged=run["flagged"], failures=list(run.get("failures") or []),
        fallbacks=list(trace.get("fallbacks", [])), trace=trace,
        tool_calls=[ToolCallOut(call_id=k, tool=v["tool"], args=v.get("args", {}))
                    for k, v in (run.get("calls") or {}).items()],
        created_at=created_at,
    )  # fmt: skip


def load_recorded(path: Path = RECORDED_PATH) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return list(json.loads(path.read_text(encoding="utf-8")))


def nearest_recorded(
    recorded: list[dict[str, Any]], scenario: str, seed: int, prompt: str, day: int
) -> dict[str, Any] | None:
    """The recording of the same scenario and prompt closest to `day` (earlier on ties)."""
    same = [
        r for r in recorded
        if (r["scenario"], r["seed"], r["prompt"]) == (scenario, seed, prompt)
    ]  # fmt: skip
    if not same:
        return None
    return min(same, key=lambda r: (abs(r["day"] - day), r["day"]))


class SandboxQuota:
    """Live playground answers per sandbox per UTC day, in process memory only."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._used: dict[tuple[str, uuid.UUID], int] = {}

    def used(self, ws: uuid.UUID) -> int:
        with self._lock:
            return self._used.get((datetime.now(UTC).date().isoformat(), ws), 0)

    def spend(self, ws: uuid.UUID) -> None:
        day = datetime.now(UTC).date().isoformat()
        with self._lock:
            self._used = {k: v for k, v in self._used.items() if k[0] == day}
            self._used[(day, ws)] = self._used.get((day, ws), 0) + 1


def add_playground_routes(app: FastAPI, providers: list[Provider]) -> None:

    settings = app.state.settings
    recorded = load_recorded()
    quota = SandboxQuota()

    def _visitor(actor: Actor) -> uuid.UUID:
        if actor.kind != "visitor" or actor.workspace is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, NEEDS_SANDBOX)
        return actor.workspace

    def _run(conn: store.Connection, run_id: uuid.UUID, actor: Actor) -> dict[str, Any]:
        return store.get_playground_run(conn, run_id, [_visitor(actor)])

    def _engine(row: dict[str, Any]) -> pg.Engine:
        e = pg.engine(row["scenario"])
        if e.scenario.seed != row["seed"]:  # a scenario's seed changed after this run began
            raise store.ConflictError("this run's scenario has changed; start a new run")
        return e

    def _day(e: pg.Engine, day: int) -> int:
        if day > e.max_day:
            raise store.UnprocessableError(f"day must be between 1 and {e.max_day}")
        return day

    @app.get("/playground/scenarios")
    def list_scenarios() -> list[pg.ScenarioOut]:
        """The scenarios, without their hidden truth. Public."""
        return [pg.scenario_out(pg.engine(sid)) for sid in SCENARIOS]

    @app.post("/playground/runs", status_code=201)
    def create_run(body: RunCreate, conn: Conn, actor: ActorDep) -> pg.RunOut:
        ws = _visitor(actor)
        if body.scenario not in SCENARIOS:
            raise store.NotFoundError(f"unknown scenario {body.scenario!r}")
        seed = SCENARIOS[body.scenario].seed
        run_id, created = store.create_playground_run(conn, ws, body.scenario, seed)
        return pg.run_out({"id": run_id, "scenario": body.scenario, "seed": seed,
                           "created_at": created})  # fmt: skip

    @app.get("/playground/runs/{run_id}")
    def get_run(run_id: uuid.UUID, conn: Conn, actor: ActorDep) -> pg.RunOut:
        return pg.run_out(_run(conn, run_id, actor))

    @app.get("/playground/runs/{run_id}/days/{day}")
    def get_day(run_id: uuid.UUID, day: int, conn: Conn, actor: ActorDep) -> pg.DayOut:
        """Results at the end of `day` (one look per day played), and what shipping now
        would mean. The same response for every visitor of the scenario."""
        if day < 1:
            raise store.UnprocessableError("day must be at least 1")
        e = _engine(_run(conn, run_id, actor))
        _day(e, day)
        return pg.DayOut(day=day, results=e.results(day), ship_check=e.ship_check(day))

    @app.post("/playground/runs/{run_id}/explain")
    def explain(run_id: uuid.UUID, body: ExplainRequest, conn: Conn, actor: ActorDep) -> ExplainOut:
        ws = _visitor(actor)
        e = _engine(_run(conn, run_id, actor))
        day = _day(e, body.day)
        if body.prompt not in pg.PROMPTS:
            raise store.UnprocessableError(f"prompt must be one of {', '.join(pg.PROMPTS)}")
        sid, seed, key = e.scenario.id, e.scenario.seed, e.scenario.key

        def out(
            source: AnswerSource, run: dict[str, Any], at: datetime | None,
            recorded_day: int | None = None, note: str | None = None,
        ) -> ExplainOut:  # fmt: skip
            return ExplainOut(
                prompt=body.prompt, prompt_text=pg.PROMPTS[body.prompt], day=day,
                source=source, saved_at=at if source in ("cached", "recorded") else None,
                recorded_day=recorded_day, note=note,
                run=run_to_out(key, run, at or datetime.now(UTC)),
            )  # fmt: skip

        found = store.get_playground_answer(conn, sid, seed, day, body.prompt,
                                            pg.ANSWER_REVISION)  # fmt: skip
        if found is not None:
            source, run, at = found
            return out("rule" if source == "rule" else "cached", run, at)

        def ctx() -> ToolContext:
            return ToolContext(
                exp=e.experiment(), results_fn=lambda: e.results(day),
                visitor_request=None if body.prompt == "explain" else pg.PROMPTS[body.prompt],
            )  # fmt: skip

        # The deterministic keep-collecting rule needs no model (D-042) and costs nothing.
        if body.prompt == "explain":
            try:
                rule = run_job("analysis", ctx(), []).to_dict()
            except AnalystUnavailableError:
                rule = None
            if rule is not None:
                at = store.insert_playground_answer(conn, sid, seed, day, body.prompt,
                                                    pg.ANSWER_REVISION, "rule", rule)  # fmt: skip
                return out("rule", rule, at)

        reason = None
        if not providers:
            reason = "No AI provider is configured on this server"
        elif store.live_playground_answers_today(conn) >= settings.playground_ai_per_day:
            reason = "Today's shared AI budget for the Playground is used up"
        elif quota.used(ws) >= settings.playground_ai_per_sandbox:
            reason = "You've used your live AI answers for today"
        if reason is None:
            try:
                live = run_job("analysis", ctx(), providers).to_dict()
            except AnalystUnavailableError:
                reason = "The AI providers are busy or out of quota right now"
            else:
                quota.spend(ws)
                at = store.insert_playground_answer(conn, sid, seed, day, body.prompt,
                                                    pg.ANSWER_REVISION, "live", live)  # fmt: skip
                return out("live", live, at)

        rec = nearest_recorded(recorded, sid, seed, body.prompt, day)
        if rec is None:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                                f"{reason}, and there's no recorded answer for this yet. "
                                "Try again tomorrow.")  # fmt: skip
        when = (
            ""
            if rec["day"] == day
            else f" It was recorded on day {rec['day']} of this "
            "scenario, so its numbers are from that day."
        )
        return out("recorded", rec["run"], datetime.fromisoformat(rec["recorded_at"]),
                   rec["day"], f"{reason}, so this is a recorded answer.{when}")  # fmt: skip

    @app.post("/playground/runs/{run_id}/decision")
    def decide(
        run_id: uuid.UUID, body: DecisionRequest, conn: Conn, actor: ActorDep
    ) -> pg.RevealOut:
        """Record the visitor's decision (final), then reveal the hidden truth."""
        row = _run(conn, run_id, actor)
        _day(_engine(row), body.day)
        store.decide_playground_run(conn, run_id, body.decision, body.day)
        return reveal(run_id, conn, actor)

    @app.get("/playground/runs/{run_id}/reveal")
    def reveal(run_id: uuid.UUID, conn: Conn, actor: ActorDep) -> pg.RevealOut:
        row = _run(conn, run_id, actor)
        if not row.get("decision"):
            raise store.ConflictError("the hidden truth is revealed once you decide")
        e = _engine(row)
        t, day = e.scenario.truth, row["day"]
        g = grade(t, row["decision"], day, e.planned_day)
        r = e.results(day)
        return pg.RevealOut(
            run=pg.run_out(row),
            truth=pg.TruthOut(effect=t.effect, true_lift=t.true_lift, summary=t.summary,
                              guardrail_damage=t.guardrail_damage, best=t.best, why=t.why),
            lesson=e.scenario.lesson,
            grade=pg.GradeOut(outcome=g.outcome, score=g.score, waited=g.waited,
                              headline=g.headline, reasons=list(g.reasons)),
            verdict_at_decision=r.verdict, headline_at_decision=r.headline,
            ship_check=e.ship_check(day), naive_stop_day=e.naive_stop_day(),
            caught=pg.caught(e, day),
        )  # fmt: skip
