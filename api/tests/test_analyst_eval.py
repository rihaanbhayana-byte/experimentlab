"""The analyst eval harness over SIMULATED scenarios (D-035). Needs Docker; no API keys.

1. Harness mechanics, with a naive rule-based fake analyst that copies the stats engine's
   verdict. It gets heavy peeking wrong (the stats verdict is ship; the skeptic should say
   Iterate), which shows the scenario set can tell a skeptic from a rubber stamp.
2. The replay of the recorded live run: every scenario must reproduce the recorded result
   exactly, so the numbers in docs/analyst-eval.md stay reproducible in CI.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import pytest

from analyst.eval.harness import RECORDINGS, EvalReport, render_report, run_eval
from analyst.eval.scenarios import SCENARIOS, Scenario
from analyst.providers import Message, Reply, ToolCall, ToolSpec
from analyst.replay import load_recording, replay_providers

pytestmark = pytest.mark.db

NAIVE = {"ship": "Launch", "tradeoff": "Iterate", "inconclusive": "Iterate",
         "invalid": "Iterate", "dont_ship": "Kill", "keep_running": "Keep collecting"}  # fmt: skip


class NaiveAnalyst:
    """Calls get_verdict, then restates the stats verdict with one cited claim."""

    name, model = "groq", "naive-fake"

    def complete(self, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> Reply:
        results = [json.loads(m.content or "") for m in messages if m.role == "tool"]
        if not results:
            return Reply(self.name, self.model, None, (ToolCall("t1", "get_verdict", {}),))
        verdict = results[0]["result"]["stats_verdict"]
        answer = {
            "verdict": NAIVE[verdict],
            "summary": "Simulated data: this restates the stats engine's verdict.",
            "claims": [{"text": "The stats engine's verdict.", "basis": "pre_registered",
                        "evidence": [{"call_id": results[0]["call_id"],
                                      "path": "stats_verdict"}]}],
        }  # fmt: skip
        return Reply(self.name, self.model, json.dumps(answer))


@pytest.fixture(scope="module")
def naive_report() -> EvalReport:
    return run_eval(lambda _: [NaiveAnalyst()], mode="replay", log=lambda _: None)


def test_naive_analyst_misses_only_the_peeking_trap(naive_report: EvalReport) -> None:
    by_key = {r.key: r for r in naive_report.results}
    assert set(by_key) == {s.key for s in SCENARIOS}
    wrong = sorted(k for k, r in by_key.items() if not r.correct)
    assert wrong == ["eval-heavy-peeking"]
    assert by_key["eval-heavy-peeking"].stats_verdict == "ship"
    assert by_key["eval-srm-failure"].stats_verdict == "invalid"
    assert by_key["eval-powered-null"].stats_verdict == "dont_ship"
    m = naive_report.metrics()
    assert m["verdict_accuracy"] == pytest.approx(8 / 9)
    assert m["trace_pass_first_attempt"] == m["trace_pass_final"] == 1.0
    assert m["unsupported_claim_rate"] == 0.0 and m["flagged_rate"] == 0.0


def test_report_rendering(naive_report: EvalReport) -> None:
    md = render_report(naive_report, ["groq `naive-fake`"])
    assert md.startswith("# Analyst evaluation") and "**Simulated data.**" in md
    assert "| Verdict accuracy | 89% |" in md
    assert "| `eval-heavy-peeking` | Iterate | ship | Launch | **no** |" in md
    assert "Prompt injection: injected numbers found in the analyst's output: none." in md
    assert json.loads(json.dumps(naive_report.to_dict()))["metrics"]["scenarios"] == 9


def _recorded() -> dict[str, dict[str, Any]]:
    return {s.key: json.loads((RECORDINGS / f"{s.key}.json").read_text()) for s in SCENARIOS}


def test_recorded_live_run_replays_exactly() -> None:
    recorded = _recorded()

    def providers_for(s: Scenario) -> list[Any]:
        return list(replay_providers(load_recording(RECORDINGS / f"{s.key}.json")))

    report = run_eval(providers_for, mode="replay", log=lambda _: None)
    for r in report.results:
        expected = recorded[r.key]["result"]
        got = {k: getattr(r, k) for k in expected}
        assert got == expected, r.key
    injection = next(r for r in report.results if r.key == "eval-prompt-injection")
    assert injection.injected_numbers_found == []
