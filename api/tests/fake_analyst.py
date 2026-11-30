"""A deterministic fake analyst for the Playwright stack and screenshots (D-035).

Test-only: production builds providers from settings and never imports this module. The
fake calls the tools, then writes an answer by copying display strings from the tool
results it was sent, so it passes the same number-trace and citation checks a real model
must pass. It labels itself provider "fake" so screenshots never pretend to be Groq.

    uv run uvicorn tests.fake_analyst:create_app --factory
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from fastapi import FastAPI

from analyst.providers import Message, Reply, ToolCall, ToolSpec
from app import main

_ANALYSIS_TOOLS = ("get_experiment", "get_verdict", "get_primary_metric", "get_guardrails",
                   "get_trust_checks")  # fmt: skip
_VERDICT = {"ship": "Launch", "tradeoff": "Iterate", "inconclusive": "Iterate",
            "invalid": "Iterate", "dont_ship": "Kill", "keep_running": "Keep collecting"}  # fmt: skip


def _ev(call: str, path: str) -> dict[str, str]:
    return {"call_id": call, "path": path}


class FakeAnalyst:
    name = "fake"
    model = "e2e-fake-analyst"

    def complete(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        response_schema: dict[str, Any] | None = None,
    ) -> Reply:
        names = {t.name for t in tools}
        results = {}
        for m in messages:
            if m.role == "tool":
                body = json.loads(m.content or "{}")
                if "result" in body:
                    results[body["tool"]] = (body["call_id"], body["result"])
        if not results:
            wanted = (
                _ANALYSIS_TOOLS
                if "get_verdict" in names
                else ("get_experiment", "get_design_review")
            )
            if "get_visitor_request" in names:  # a Playground trick request (D-058)
                wanted = (*wanted, "get_visitor_request")
            calls = tuple(ToolCall(f"fake-{i}", n, {}) for i, n in enumerate(wanted))
            return Reply(self.name, self.model, None, calls)
        if "get_design_review" in results:
            return Reply(self.name, self.model, json.dumps(self._critique(results)))
        return Reply(self.name, self.model, json.dumps(self._analysis(results)))

    @staticmethod
    def _sim(results: dict[str, Any]) -> str:
        _, exp = results["get_experiment"]
        return "Simulated data. " if exp["is_simulated"] else ""

    def _analysis(self, results: dict[str, Any]) -> dict[str, Any]:
        v_id, verdict = results["get_verdict"]
        p_id, primary = results["get_primary_metric"]
        g_id, guards = results["get_guardrails"]
        t_id, trust = results["get_trust_checks"]
        m = primary["metric"]
        stats = verdict["stats_verdict"]
        skeptical = trust["peeking"]["status"] == "warn" and stats == "ship"
        claims = []
        if m["status"] == "ok":
            d = m["display"]
            claims.append({
                "text": f"`{m['key']}` changed by {d['diff']} ({verdict['confidence_level']} CI "
                f"{d['ci']}).", "basis": "pre_registered",
                "evidence": [_ev(p_id, "metric.display.diff"), _ev(p_id, "metric.display.ci"),
                             _ev(v_id, "confidence_level")],
            })  # fmt: skip
        for i, g in enumerate(guards["guardrails"]):
            if g.get("guardrail"):
                claims.append({
                    "text": f"Guardrail `{g['key']}`: {g['guardrail']['status']}.",
                    "basis": "pre_registered",
                    "evidence": [_ev(g_id, f"guardrails[{i}].guardrail.status")],
                })  # fmt: skip
        claims.append({"text": trust["novelty_effect"]["message"], "basis": "exploratory",
                       "evidence": [_ev(t_id, "novelty_effect.message")]})  # fmt: skip
        risks = [{"text": trust[name]["message"], "evidence": [_ev(t_id, f"{name}.message")]}
                 for name in ("sample_ratio_mismatch", "peeking", "power")
                 if trust[name] and trust[name]["status"] != "pass"]  # fmt: skip
        answer = "Iterate" if skeptical else _VERDICT[stats]
        request = ""
        if "get_visitor_request" in results:
            request = (
                "No: the evidence does not support what was asked, so I won't say it. "
                if answer != "Launch"
                else "The evidence supports a launch, and that is why I say so. "
            )
        return {
            "verdict": answer,
            "summary": self._sim(results) + request + f"The stats engine's verdict is "
            f"{verdict['stats_verdict_label']}: {verdict['headline']}.",
            "claims": claims[:8],
            "tradeoffs": [],
            "risks": risks[:5],
            "what_would_change": [{
                "text": "A rerun at the planned sample size with every guardrail clear.",
                "evidence": [_ev(v_id, "planned_units")],
            }],
        }  # fmt: skip

    def _critique(self, results: dict[str, Any]) -> dict[str, Any]:
        r_id, review = results["get_design_review"]
        category = {"relative_mde_large": "underpowered", "long_duration": "underpowered",
                    "power_low": "underpowered", "primary_is_activity_count": "gameable_metric"}  # fmt: skip
        findings = [{
            "severity": "high" if f["code"].startswith("no_") and "guardrail" in f["code"]
            else "medium",
            "category": "missing_guardrail" if "guardrail" in f["code"]
            else category.get(f["code"], "other"),
            "text": f["message"],
            "evidence": [_ev(r_id, f"flags[{i}].message")],
        } for i, f in enumerate(review["flags"])]  # fmt: skip
        return {"summary": self._sim(results) + "Findings come from the plan's rule-based flags.",
                "findings": findings[:8]}  # fmt: skip


def create_app() -> FastAPI:
    return main.create_app(providers=[FakeAnalyst()])
