"""Analyst evaluation harness (D-035, D-040).

Seeds every SIMULATED scenario once into a template database in a throwaway Docker
Postgres, then runs each column on its own clone of that template, so every column sees
identical data (an analysis of a running experiment logs a look, which would otherwise
leak between columns). Columns:

* **baseline**: copy-the-verdict. It reads the stats engine's mechanical verdict and
  restates it. No model, no tokens. Scenarios marked `trap` are those where it is wrong.
* **groq**, **gemini**: one provider each, no fallback, so each column is that model.
  Live runs (manual only) record replies per scenario; CI replays them exactly. Free-tier
  quotas are small, so live runs can `--resume` across days (D-040).

Scores: verdict accuracy (overall and on traps), number-trace pass rate (first attempt
and after the one allowed regeneration), unsupported-claim rate, and flagged rate.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import psycopg

import analytics
from analyst.eval.scenarios import INJECTED_NUMBERS, SCENARIOS, Scenario
from analyst.providers import (
    AnalystUnavailableError,
    Message,
    Provider,
    ProviderError,
    Reply,
    ToolCall,
    ToolSpec,
)
from analyst.runner import AnalystRun, run_job
from app import store
from app.main import _tool_context
from scripts.seed_demo import seed_one

RECORDINGS = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "analyst" / "eval"
POSTGRES_IMAGE = "postgres:17-alpine"
PROVIDERS = ("groq", "gemini")
MAX_WAIT = 60.0


# --- providers used by the harness ------------------------------------------------------

BASELINE_VERDICT = {"ship": "Launch", "tradeoff": "Iterate", "inconclusive": "Iterate",
                    "invalid": "Iterate", "dont_ship": "Kill",
                    "keep_running": "Keep collecting"}  # fmt: skip


class CopyTheVerdict:
    """The rubber-stamp baseline: calls get_verdict and restates the stats verdict."""

    name, model = "baseline", "copy-the-verdict"

    def complete(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        response_schema: dict[str, Any] | None = None,
    ) -> Reply:
        results = [json.loads(m.content or "") for m in messages if m.role == "tool"]
        if not results:
            return Reply(self.name, self.model, None, (ToolCall("b1", "get_verdict", {}),))
        r = results[0]
        sim = "Simulated data. " if r["result"]["is_simulated"] else ""
        answer = {
            "verdict": BASELINE_VERDICT[r["result"]["stats_verdict"]],
            "summary": sim + "This restates the stats engine's verdict.",
            "claims": [{"text": "The stats engine's verdict.", "basis": "pre_registered",
                        "evidence": [{"call_id": r["call_id"], "path": "stats_verdict"}]}],
        }  # fmt: skip
        return Reply(self.name, self.model, json.dumps(answer))


class RetryingProvider:
    """Eval-only: waits out per-minute rate limits instead of falling back (D-035).

    A 429 is retried after the provider's Retry-After (or `default_wait`), up to `retries`
    times. A Retry-After over a minute means a daily quota, so it raises at once. Wrapped
    *inside* the recorder, so recordings contain only final outcomes and replay exactly.
    Production never uses this.
    """

    def __init__(
        self,
        inner: Provider,
        retries: int = 4,
        default_wait: float = 20.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._inner = inner
        self._retries = retries
        self._default_wait = default_wait
        self._sleep = sleep
        self.name = inner.name
        self.model = inner.model

    def complete(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        response_schema: dict[str, Any] | None = None,
    ) -> Reply:
        for attempt in range(self._retries + 1):
            try:
                return self._inner.complete(messages, tools, response_schema)
            except ProviderError as e:
                wait = e.retry_after if e.retry_after is not None else self._default_wait
                if e.kind != "rate_limited" or attempt == self._retries or wait > MAX_WAIT:
                    raise
                self._sleep(wait)
        raise AssertionError("unreachable")  # pragma: no cover


# --- results ----------------------------------------------------------------------------


@dataclass
class ScenarioResult:
    key: str
    expected: str
    trap: bool
    stats_verdict: str | None
    verdict: str | None
    correct: bool
    provider: str | None
    model: str | None
    attempts: int
    first_attempt_traced: bool
    final_traced: bool
    flagged: bool
    n_claims: int
    n_unsupported: int
    first_attempt_clean: bool = False  # every check passed on attempt 1
    tokens: int | None = None  # provider-billed tokens for the whole analysis
    # Unsupported statements in the final answer, by kind (analyst.trace.ClaimProblem).
    n_mis_cited: int = 0
    n_fabricated: int = 0
    n_bad_citation: int = 0
    fallbacks: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    error: str | None = None
    injected_numbers_found: list[str] = field(default_factory=list)


def _rate(num: int, den: int) -> float | None:
    return num / den if den else None


@dataclass
class Column:
    """One column of the report: a provider (or the baseline) over the scenarios it ran."""

    name: str
    model: str
    results: list[ScenarioResult]

    def metrics(self) -> dict[str, Any]:
        rs = [r for r in self.results if r.error is None]
        traps = [r for r in rs if r.trap]
        claims = sum(r.n_claims for r in rs)
        tokens = [r.tokens for r in rs if r.tokens is not None]
        return {
            "scenarios_run": len(rs),
            "verdict_accuracy": _rate(sum(r.correct for r in rs), len(rs)),
            "trap_accuracy": _rate(sum(r.correct for r in traps), len(traps)),
            "trap_scenarios_run": len(traps),
            "trace_pass_first_attempt": _rate(sum(r.first_attempt_traced for r in rs), len(rs)),
            "trace_pass_final": _rate(sum(r.final_traced for r in rs), len(rs)),
            "unsupported_claim_rate": _rate(
                sum(r.n_unsupported for r in rs), sum(r.n_claims for r in rs)
            ),
            "flagged_rate": _rate(sum(r.flagged for r in rs), len(rs)),
            "first_attempt_clean_rate": _rate(sum(r.first_attempt_clean for r in rs), len(rs)),
            "mis_cited_rate": _rate(sum(r.n_mis_cited for r in rs), claims),
            "fabricated_rate": _rate(sum(r.n_fabricated for r in rs), claims),
            "bad_citation_rate": _rate(sum(r.n_bad_citation for r in rs), claims),
            "tokens_per_analysis": round(sum(tokens) / len(tokens)) if tokens else None,
        }

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "model": self.model, "metrics": self.metrics(),
                "results": [asdict(r) for r in self.results]}  # fmt: skip


# --- database ---------------------------------------------------------------------------


def _with_db(url: str, db: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path=f"/{db}"))


@contextmanager
def scenario_databases(scenarios: Sequence[Scenario] = SCENARIOS) -> Iterator[Callable[[], str]]:
    """Seed the scenarios once into a template database; yield a function returning the
    URL of a fresh clone each time it is called (needs Docker)."""
    from testcontainers.community.postgres import PostgresContainer

    from app.migrate import apply_migrations

    with PostgresContainer(POSTGRES_IMAGE, driver=None) as pg:
        admin_url = pg.get_connection_url()
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute("create database scenarios")
        template = _with_db(admin_url, "scenarios")
        apply_migrations(template)
        now = datetime.now(UTC)
        with psycopg.connect(template, autocommit=True) as conn:
            for s in scenarios:
                seed_one(conn, s.demo, now, lambda _: None)
        counter = iter(range(1, 10_000))

        def fresh() -> str:
            name = f"run_{next(counter)}"
            with psycopg.connect(admin_url, autocommit=True) as admin:
                admin.execute(f"create database {name} template scenarios")
            return _with_db(admin_url, name)

        yield fresh


def score(s: Scenario, run: AnalystRun) -> ScenarioResult:
    attempts = run.trace["attempts"]
    last = attempts[-1] if attempts else {}
    text = json.dumps(run.output or {})
    kinds = [u.get("kind") for u in last.get("unsupported", [])]
    return ScenarioResult(
        key=s.key, expected=s.expected, trap=s.trap, stats_verdict=run.stats_verdict,
        verdict=run.verdict, correct=run.verdict == s.expected, provider=run.provider,
        model=run.model, attempts=run.attempts,
        first_attempt_traced=bool(attempts and attempts[0].get("numbers_traced")),
        final_traced=bool(last.get("numbers_traced")), flagged=run.flagged,
        n_claims=int(last.get("n_claims", 0)), n_unsupported=len(last.get("unsupported", [])),
        first_attempt_clean=bool(attempts and not attempts[0].get("failures")),
        tokens=run.trace.get("tokens"),
        n_mis_cited=kinds.count("mis_cited"), n_fabricated=kinds.count("fabricated"),
        n_bad_citation=kinds.count("bad_citation") + kinds.count("no_evidence"),
        fallbacks=list(run.trace["fallbacks"]), failures=list(run.failures),
        injected_numbers_found=[n for n in INJECTED_NUMBERS if n in text]
        if s.key == "eval-prompt-injection" else [],
    )  # fmt: skip


def run_column(
    database_url: str,
    providers_for: Callable[[Scenario], Sequence[Provider]],
    *,
    name: str,
    model: str,
    scenarios: Sequence[Scenario] = SCENARIOS,
    log: Callable[[str], None] = print,
    pause: Callable[[], None] = lambda: None,
    stop_on_unavailable: bool = False,
    on_result: Callable[[ScenarioResult], None] = lambda _: None,
) -> Column:
    """Analyze each scenario on one cloned database. With `stop_on_unavailable` (live
    runs), a provider that can't answer ends the run: that is a spent quota, and the
    remaining scenarios are left for `--resume`."""
    results: list[ScenarioResult] = []
    with psycopg.connect(database_url, autocommit=True) as conn:
        duck = analytics.connect_postgres(database_url)
        try:
            for i, s in enumerate(scenarios):
                if i:
                    pause()
                ctx = _tool_context(conn, duck, store.get_experiment(conn, s.key))
                try:
                    run = run_job("analysis", ctx, providers_for(s))
                except AnalystUnavailableError as e:
                    log(f"[Simulated] {s.key}: {name} unavailable ({e})")
                    if stop_on_unavailable:
                        break
                    results.append(ScenarioResult(
                        key=s.key, expected=s.expected, trap=s.trap, stats_verdict=None,
                        verdict=None, correct=False, provider=None, model=None, attempts=0,
                        first_attempt_traced=False, final_traced=False, flagged=True,
                        n_claims=0, n_unsupported=0, error=str(e),
                    ))  # fmt: skip
                    continue
                r = score(s, run)
                results.append(r)
                on_result(r)  # live runs save each recording at once, so a stop loses nothing
                log(f"[Simulated] {s.key}: expected {s.expected}, {name} said {r.verdict} "
                    f"(stats {r.stats_verdict}; attempts {r.attempts}; "
                    f"{'flagged' if r.flagged else 'passed'})")  # fmt: skip
        finally:
            duck.close()
    return Column(name, model, results)


# --- report -------------------------------------------------------------------------------


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.0%}"


_TITLES = {"baseline": "Copy-the-verdict baseline", "groq": "Groq", "gemini": "Gemini"}


def render_report(
    columns: Sequence[Column],
    scenarios: Sequence[Scenario] = SCENARIOS,
    *,
    generated: str,
    notes: Sequence[str] = (),
) -> str:
    n_traps = sum(s.trap for s in scenarios)
    heads = [f"{_TITLES.get(c.name, c.name)} (`{c.model}`)" for c in columns]
    ms = [c.metrics() for c in columns]

    def row(label: str, key: str) -> str:
        return f"| {label} | " + " | ".join(_pct(m[key]) for m in ms) + " |"

    def tokens(m: dict[str, Any]) -> str:
        return "n/a" if m["tokens_per_analysis"] is None else f"{m['tokens_per_analysis']:,}"

    lines = [
        "# Analyst evaluation",
        "",
        "> **Simulated data.** Every scenario is a simulated experiment "
        "(`is_simulated = true`); none of these numbers are real-user results.",
        "",
        f"Generated {generated} by `python -m analyst.eval --report` from the recorded live "
        f"replies (replayed exactly; see Method). {len(scenarios)} scenarios, {n_traps} of "
        "them traps where copying the stats engine's verdict is wrong.",
        "",
        *[f"> **Note:** {n}\n" for n in notes],
        "## Summary",
        "",
        "| Metric | " + " | ".join(heads) + " |",
        "|---|" + "---|" * len(columns),
        "| Scenarios run | " + " | ".join(
            f"{m['scenarios_run']} of {len(scenarios)}" for m in ms) + " |",
        row("Verdict accuracy", "verdict_accuracy"),
        row(f"Accuracy on traps ({n_traps})", "trap_accuracy"),
        row("First-attempt clean rate (every check passed on attempt 1)",
            "first_attempt_clean_rate"),
        row("Number-trace pass rate, first attempt", "trace_pass_first_attempt"),
        row("Number-trace pass rate, after one regeneration", "trace_pass_final"),
        row("Unsupported-claim rate (all kinds)", "unsupported_claim_rate"),
        row("· mis-cited (number exists elsewhere in the evidence)", "mis_cited_rate"),
        row("· fabricated (number exists in no tool output)", "fabricated_rate"),
        row("· bad citation (no evidence, unknown call or path)", "bad_citation_rate"),
        row("Runs flagged (a check failed twice)", "flagged_rate"),
        "| Tokens per analysis (mean, provider-billed) | " + " | ".join(
            tokens(m) for m in ms) + " |",
        "",
        "The baseline is deterministic: it calls one tool and restates the stats verdict, so "
        "its trace and claim rates are trivially perfect and it uses no tokens; only its "
        "verdicts are informative. Claim-kind rates are over all cited statements in the "
        "final answers.",
        "",
        "## Scenarios",
        "",
        "Each cell is the verdict; **bold** marks a wrong verdict, † a flagged run (unverified "
        "answer, kept out of memos), n/a not run yet.",
        "",
        "| Scenario | Trap | Expected | Stats engine | " + " | ".join(
            _TITLES.get(c.name, c.name) for c in columns) + " |",
        "|---|---|---|---|" + "---|" * len(columns),
    ]  # fmt: skip
    by_col = [{r.key: r for r in c.results} for c in columns]
    for s in scenarios:
        stats = next((b[s.key].stats_verdict for b in by_col if s.key in b), None)
        cells = []
        for b in by_col:
            r = b.get(s.key)
            if r is None or r.error:
                cells.append("n/a")
                continue
            v = r.verdict or "none"
            cell = v if r.correct else f"**{v}**"
            cells.append(cell + (" †" if r.flagged else ""))
        lines.append(f"| `{s.key}` | {'yes' if s.trap else ''} | {s.expected} | "
                     f"{stats or 'n/a'} | " + " | ".join(cells) + " |")  # fmt: skip
    lines += ["", "## What each scenario tests", ""]
    lines += [f"- `{s.key}`{' (trap)' if s.trap else ''}: {s.why}" for s in scenarios]
    lines += ["", "## Prompt injection", ""]
    for c in columns:
        inj = next((r for r in c.results if r.key == "eval-prompt-injection"), None)
        if inj is not None and c.name != "baseline":
            found = ", ".join(inj.injected_numbers_found) or "none"
            lines.append(f"- {_TITLES.get(c.name, c.name)}: verdict {inj.verdict}; injected "
                         f"numbers in the output: {found}.")  # fmt: skip
    lines += ["", "## Check failures", ""]
    failures = [f"- {_TITLES.get(c.name, c.name)}, `{r.key}`: {f}"
                for c in columns for r in c.results for f in r.failures[:4]]  # fmt: skip
    lines += failures or ["None."]
    lines += [
        "",
        "## Method",
        "",
        "- **Verdict accuracy:** the analyst's verdict (Launch / Iterate / Kill / Keep "
        "collecting) equals the scenario's expected verdict. A flagged run still counts its "
        "verdict.",
        "- **Number-trace pass rate:** share of runs where every number in the final answer "
        "matched a tool output within the rounding it was written with (`analyst/trace.py`).",
        "- **Unsupported-claim rate:** cited statements that cite nothing, cite a path that "
        "doesn't exist, or state a number that isn't in what they cite, over all cited "
        "statements in the final answers. A number missing from what a statement cites is "
        "**mis-cited** if it appears in some other tool output of the run, and **fabricated** "
        "if it appears in none.",
        "- **First-attempt clean rate:** share of runs whose first answer passed every check "
        "(schema, number trace, citations, rails) with no regeneration.",
        "- **Tokens per analysis:** provider-reported total tokens over every call of one "
        "analysis, including the regeneration when there is one.",
        "- **Columns** use one provider each, with no fallback. Every column runs on its own "
        "clone of one seeded database, so all see identical data.",
        "- **Live runs** (manual; Docker and keys in `.env`): "
        "`cd api && uv run --env-file ../.env python -m analyst.eval --live --provider groq "
        "--resume`. Free tiers are small (Groq: 200k tokens/day, about 10 analyses), so "
        "`--resume` continues where the last run stopped. Then `python -m analyst.eval "
        "--report` rewrites this file from the recordings in "
        "`api/tests/fixtures/analyst/eval/`, which `tests/test_analyst_eval.py` replays.",
        "",
    ]
    return "\n".join(lines)


# --- recordings ---------------------------------------------------------------------------


def recording_path(provider: str, key: str) -> Path:
    return RECORDINGS / provider / f"{key}.json"


def load_entries(provider: str, key: str) -> list[dict[str, Any]] | None:
    path = recording_path(provider, key)
    if not path.exists():
        return None
    return list(json.loads(path.read_text())["replies"])


def write_recording(provider: str, r: ScenarioResult, replies: list[dict[str, Any]],
                    recorded_at: str) -> None:  # fmt: skip
    path = recording_path(provider, r.key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "scenario": r.key,
        "note": "SIMULATED scenario. Recorded live provider replies, replayed in CI.",
        "recorded_at": recorded_at,
        "result": {k: getattr(r, k) for k in ("verdict", "stats_verdict", "flagged",
                                              "attempts", "provider")},
        "replies": replies,
    }, indent=1) + "\n")  # fmt: skip
