"""Helpers for analyst tests: recorded fixtures and scripted provider replies.

The experiments here are SIMULATED (recorded from the seeded demo API). No test calls a
live model: providers are `analyst.replay` providers fed with scripted replies.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from analyst.replay import ReplayProvider, replay_providers
from analyst.tools import ToolContext
from app.results import ResultsOut
from app.schemas import ExperimentOut

FIXTURES = Path(__file__).parent / "fixtures" / "analyst"


def load_exp(name: str) -> ExperimentOut:
    return ExperimentOut.model_validate(
        json.loads((FIXTURES / f"experiment-{name}.json").read_text())
    )


def load_results(name: str) -> ResultsOut:
    return ResultsOut.model_validate(json.loads((FIXTURES / f"results-{name}.json").read_text()))


class CountingResults:
    def __init__(self, r: ResultsOut) -> None:
        self.r = r
        self.calls = 0

    def __call__(self) -> ResultsOut:
        self.calls += 1
        return self.r


def context(name: str = "ship", **exp_updates: Any) -> tuple[ToolContext, CountingResults]:
    exp = load_exp(name).model_copy(update=exp_updates)
    results = CountingResults(
        load_results(name).model_copy(
            update={k: v for k, v in exp_updates.items() if k in ("is_simulated", "status")}
        )
    )
    return ToolContext(exp=exp, results_fn=results), results


def tools(
    *names: str, provider: str = "groq", args: dict[str, Any] | None = None
) -> dict[str, Any]:
    """A reply that calls each named tool once (call ids are assigned c1, c2, ... in order)."""
    return {
        "provider": provider,
        "model": f"{provider}-test",
        "text": None,
        "tool_calls": [
            {"id": f"{provider}-{i}", "name": n, "arguments": dict(args or {})}
            for i, n in enumerate(names)
        ],
    }


def answer(obj: dict[str, Any] | str, provider: str = "groq") -> dict[str, Any]:
    return {
        "provider": provider,
        "model": f"{provider}-test",
        "text": obj if isinstance(obj, str) else json.dumps(obj),
        "tool_calls": [],
    }


def error(
    kind: str = "rate_limited", provider: str = "groq", status: int | None = 429
) -> dict[str, Any]:
    return {"provider": provider, "error": kind, "status": status}


def providers(*entries: dict[str, Any]) -> list[ReplayProvider]:
    return replay_providers(list(entries))


def claim(text: str, *evidence: tuple[str, str], basis: str = "pre_registered") -> dict[str, Any]:
    return {"text": text, "basis": basis,
            "evidence": [{"call_id": c, "path": p} for c, p in evidence]}  # fmt: skip


def point(text: str, *evidence: tuple[str, str]) -> dict[str, Any]:
    return {"text": text, "evidence": [{"call_id": c, "path": p} for c, p in evidence]}


# The calls in GOOD_TOOLS get ids c1..c5 in this order.
GOOD_TOOLS = ("get_experiment", "get_verdict", "get_primary_metric", "get_guardrails",
              "get_trust_checks")  # fmt: skip


def good_analysis(verdict: str = "Launch", diff: str = "+4.31 pp") -> dict[str, Any]:
    """A correct answer for the recorded `ship` experiment (ai-onboarding-tips)."""
    return {
        "verdict": verdict,
        "summary": "Simulated data: activation rose and every guardrail held, so the case "
        "against launching is weak.",
        "claims": [
            claim(f"Activation rose by {diff} (95% CI +2.93 pp to +5.69 pp).",
                  ("c3", "metric.display.diff"), ("c3", "metric.diff"), ("c3", "metric.display.ci"),
                  ("c2", "confidence_level")),
            claim("The traffic split is consistent with the plan (p = 0.47).",
                  ("c5", "sample_ratio_mismatch.message")),
        ],
        "tradeoffs": [point("p95 latency rose, but within its limit.",
                            ("c4", "guardrails[0].guardrail.status"))],
        "risks": [point("Results were checked for peeking before the planned sample.",
                        ("c5", "peeking.status"))],
        "what_would_change": [point("A guardrail breach on `cost_per_response`.",
                                    ("c4", "guardrails[1].guardrail.status"))],
    }  # fmt: skip
