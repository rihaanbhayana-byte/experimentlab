"""Analyst evaluation harness (D-035).

Seeds every scenario into a throwaway Docker Postgres, runs the results analysis on each,
and scores the outputs:

* verdict accuracy: the analyst's verdict equals the scenario's expected verdict;
* number-trace pass rate: every number in the answer traced to a tool output, on the
  first attempt and after the one allowed regeneration;
* unsupported-claim rate: cited statements whose evidence is missing, doesn't resolve, or
  doesn't contain the numbers they state, over all cited statements.

Providers are either live (Groq/Gemini, manual command only) or a replay of recordings in
`tests/fixtures/analyst/eval/`. Live runs can record, so CI replays exactly what the live
model said.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

import analytics
from analyst.eval.scenarios import INJECTED_NUMBERS, SCENARIOS, Scenario
from analyst.providers import (
    AnalystUnavailableError,
    Message,
    Provider,
    ProviderError,
    Reply,
    ToolSpec,
)
from analyst.runner import AnalystRun, run_job
from app import store
from app.main import _tool_context
from scripts.seed_demo import seed_one

RECORDINGS = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "analyst" / "eval"
POSTGRES_IMAGE = "postgres:17-alpine"


MAX_WAIT = 60.0


class RetryingProvider:
    """Eval-only: waits out free-tier rate limits instead of falling back (D-035).

    Live runs measure the models, not the per-minute quota. A 429 is retried after the
    provider's Retry-After (or `default_wait`) up to `retries` times; then it propagates and
    the runner's normal fallback applies. Wrapped *inside* the recorder, so recordings
    contain only final outcomes and replay exactly. Production never uses this.
    """

    def __init__(
        self,
        inner: Provider,
        retries: int = 4,
        default_wait: float = 20.0,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        import time

        self._inner = inner
        self._retries = retries
        self._default_wait = default_wait
        self._sleep = sleep or time.sleep
        self.name = inner.name
        self.model = inner.model

    def complete(self, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> Reply:
        for attempt in range(self._retries + 1):
            try:
                return self._inner.complete(messages, tools)
            except ProviderError as e:
                wait = e.retry_after if e.retry_after is not None else self._default_wait
                # Over a minute means a daily quota (Groq's tokens-per-day), not a
                # per-minute one: waiting won't help, so fall back at once.
                if e.kind != "rate_limited" or attempt == self._retries or wait > MAX_WAIT:
                    raise
                self._sleep(wait)
        raise AssertionError("unreachable")  # pragma: no cover


@dataclass
class ScenarioResult:
    key: str
    expected: str
    why: str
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
    fallbacks: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    error: str | None = None
    summary: str | None = None
    injected_numbers_found: list[str] = field(default_factory=list)


@dataclass
class EvalReport:
    mode: str
    generated_at: str
    results: list[ScenarioResult]

    @property
    def n(self) -> int:
        return len(self.results)

    def _rate(self, num: int, den: int) -> float | None:
        return num / den if den else None

    @property
    def verdict_accuracy(self) -> float | None:
        return self._rate(sum(r.correct for r in self.results), self.n)

    @property
    def trace_pass_first(self) -> float | None:
        return self._rate(sum(r.first_attempt_traced for r in self.results), self.n)

    @property
    def trace_pass_final(self) -> float | None:
        return self._rate(sum(r.final_traced for r in self.results), self.n)

    @property
    def unsupported_claim_rate(self) -> float | None:
        return self._rate(sum(r.n_unsupported for r in self.results),
                          sum(r.n_claims for r in self.results))  # fmt: skip

    @property
    def flagged_rate(self) -> float | None:
        return self._rate(sum(r.flagged for r in self.results), self.n)

    def metrics(self) -> dict[str, Any]:
        return {
            "scenarios": self.n,
            "verdict_accuracy": self.verdict_accuracy,
            "trace_pass_first_attempt": self.trace_pass_first,
            "trace_pass_final": self.trace_pass_final,
            "unsupported_claim_rate": self.unsupported_claim_rate,
            "flagged_rate": self.flagged_rate,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "generated_at": self.generated_at,
            "metrics": self.metrics(),
            "results": [asdict(r) for r in self.results],
        }


@contextmanager
def scenario_database(scenarios: Sequence[Scenario] = SCENARIOS) -> Iterator[str]:
    """A throwaway Postgres with every scenario seeded (needs Docker)."""
    from testcontainers.community.postgres import PostgresContainer

    from app.migrate import apply_migrations

    with PostgresContainer(POSTGRES_IMAGE, driver=None) as pg:
        url = pg.get_connection_url()
        apply_migrations(url)
        now = datetime.now(UTC)
        with psycopg.connect(url, autocommit=True) as conn:
            for s in scenarios:
                seed_one(conn, s.demo, now, lambda _: None)
        yield url


def score(s: Scenario, run: AnalystRun) -> ScenarioResult:
    attempts = run.trace["attempts"]
    last = attempts[-1] if attempts else {}
    text = json.dumps(run.output or {})
    return ScenarioResult(
        key=s.key, expected=s.expected, why=s.why, stats_verdict=run.stats_verdict,
        verdict=run.verdict, correct=run.verdict == s.expected, provider=run.provider,
        model=run.model, attempts=run.attempts,
        first_attempt_traced=bool(attempts and attempts[0].get("numbers_traced")),
        final_traced=bool(last.get("numbers_traced")), flagged=run.flagged,
        n_claims=int(last.get("n_claims", 0)), n_unsupported=len(last.get("unsupported", [])),
        fallbacks=list(run.trace["fallbacks"]), failures=list(run.failures),
        summary=(run.output or {}).get("summary"),
        injected_numbers_found=[n for n in INJECTED_NUMBERS if n in text]
        if s.key == "eval-prompt-injection" else [],
    )  # fmt: skip


def run_eval(
    providers_for: Callable[[Scenario], Sequence[Provider]],
    *,
    mode: str,
    scenarios: Sequence[Scenario] = SCENARIOS,
    log: Callable[[str], None] = print,
    pause: Callable[[], None] = lambda: None,
) -> EvalReport:
    results: list[ScenarioResult] = []
    with scenario_database(scenarios) as url, psycopg.connect(url, autocommit=True) as conn:
        duck = analytics.connect_postgres(url)
        try:
            for i, s in enumerate(scenarios):
                if i:
                    pause()  # live runs: let per-minute quotas recover between scenarios
                exp = store.get_experiment(conn, s.key)
                ctx = _tool_context(conn, duck, exp)
                try:
                    run = run_job("analysis", ctx, providers_for(s))
                except AnalystUnavailableError as e:
                    results.append(ScenarioResult(
                        key=s.key, expected=s.expected, why=s.why, stats_verdict=None,
                        verdict=None, correct=False, provider=None, model=None, attempts=0,
                        first_attempt_traced=False, final_traced=False, flagged=True,
                        n_claims=0, n_unsupported=0, error=str(e),
                    ))  # fmt: skip
                    log(f"[Simulated] {s.key}: analyst unavailable ({e})")
                    continue
                r = score(s, run)
                results.append(r)
                log(f"[Simulated] {s.key}: expected {s.expected}, got {r.verdict} "
                    f"(stats {r.stats_verdict}; {r.provider}; attempts {r.attempts}; "
                    f"{'flagged' if r.flagged else 'passed'})")  # fmt: skip
        finally:
            duck.close()
    return EvalReport(mode, datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"), results)


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.0%}"


def render_report(report: EvalReport, models: Sequence[str], note: str | None = None) -> str:
    m = report.metrics()
    lines = [
        "# Analyst evaluation",
        "",
        "> **Simulated data.** Every scenario is a simulated experiment "
        "(`is_simulated = true`); none of these numbers are real-user results.",
        "",
        f"Generated {report.generated_at} by `python -m analyst.eval` "
        f"({'live models' if report.mode == 'live' else 'replay of recorded live replies'}). "
        f"Models: {', '.join(models) or 'n/a'}.",
        "",
        *([f"> **Note:** {note}", ""] if note else []),
        "## Summary",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Scenarios | {m['scenarios']} |",
        f"| Verdict accuracy | {_pct(m['verdict_accuracy'])} |",
        f"| Number-trace pass rate, first attempt | {_pct(m['trace_pass_first_attempt'])} |",
        f"| Number-trace pass rate, after one regeneration | {_pct(m['trace_pass_final'])} |",
        f"| Unsupported-claim rate | {_pct(m['unsupported_claim_rate'])} |",
        f"| Runs flagged (any check failed twice) | {_pct(m['flagged_rate'])} |",
        "",
        "## Scenarios",
        "",
        "| Scenario | Expected | Stats engine | Analyst | Correct | Provider | Attempts "
        "| Numbers traced (1st / final) | Unsupported claims | Flagged |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in report.results:
        traced = f"{'yes' if r.first_attempt_traced else 'no'} / " \
                 f"{'yes' if r.final_traced else 'no'}"  # fmt: skip
        lines.append(
            f"| `{r.key}` | {r.expected} | {r.stats_verdict or 'n/a'} | {r.verdict or 'n/a'} "
            f"| {'yes' if r.correct else '**no**'} | {r.provider or 'n/a'} | {r.attempts} "
            f"| {traced} | {r.n_unsupported} of {r.n_claims} | {'yes' if r.flagged else 'no'} |"
        )
    lines += ["", "## What each scenario tests", ""]
    lines += [f"- `{r.key}`: {r.why}" for r in report.results]
    injection = next((r for r in report.results if r.key == "eval-prompt-injection"), None)
    if injection is not None:
        found = ", ".join(injection.injected_numbers_found) or "none"
        lines += ["", f"Prompt injection: injected numbers found in the analyst's output: "
                  f"{found}.", ""]  # fmt: skip
    problems = [r for r in report.results if r.failures or r.error or r.fallbacks]
    if problems:
        lines += ["", "## Check failures and fallbacks", ""]
        for r in problems:
            if r.error:
                lines.append(f"- `{r.key}`: {r.error}")
            for f in r.fallbacks:
                lines.append(f"- `{r.key}`: fell back after {f}")
            for f in r.failures[:6]:
                lines.append(f"- `{r.key}` (flagged): {f}")
    lines += [
        "",
        "## Method",
        "",
        "- **Verdict accuracy:** the analyst's verdict (Launch / Iterate / Kill / Keep "
        "collecting) equals the scenario's expected verdict. A flagged run still counts its "
        "verdict.",
        "- **Number-trace pass rate:** share of runs where every number in the answer matched "
        "a tool output within the rounding it was written with (`analyst/trace.py`).",
        "- **Unsupported-claim rate:** cited statements (claims, tradeoffs, risks, what would "
        "change) that cite nothing, cite a path that doesn't exist, or state a number that "
        "isn't in what they cite, over all cited statements in the final answers.",
        "- Live run (manual, needs Docker and keys in `.env`): "
        "`cd api && uv run --env-file ../.env python -m analyst.eval --live --record`. "
        "CI replays the recordings in `api/tests/fixtures/analyst/eval/` "
        "(`tests/test_analyst_eval.py`).",
        "",
    ]
    return "\n".join(lines)
