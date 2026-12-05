"""Analyst runner: tool routing, provider fallback, the provenance check (including
rejecting made-up numbers), regeneration, and the verdict rails. No live LLM calls: every
reply is scripted. The experiments are SIMULATED recorded fixtures."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest

import analyst.runner as runner_mod
from analyst import AnalystUnavailableError, run_job
from analyst.runner import MAX_TOOL_ROUNDS
from analyst.tools import ToolContext
from tests.analyst_helpers import (
    GOOD_TOOLS,
    answer,
    claim,
    context,
    error,
    good_analysis,
    load_exp,
    providers,
    tools,
)


@pytest.fixture(autouse=True)
def _no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The last provider's one transient retry (D-066) sleeps; record waits instead."""
    waits: list[float] = []
    monkeypatch.setattr(runner_mod, "_sleep", waits.append)
    return waits


def test_good_answer_passes_first_time() -> None:
    ctx, results = context()
    run = run_job("analysis", ctx, providers(tools(*GOOD_TOOLS), answer(good_analysis())))
    assert not run.flagged, run.failures
    assert run.attempts == 1 and run.provider == "groq" and run.model == "groq-test"
    assert run.verdict == "Launch" and run.stats_verdict == "ship"
    assert run.is_simulated is True
    ev = run.output["claims"][0]["evidence"][0]  # type: ignore[index]
    assert ev == {"call_id": "c3", "tool": "get_primary_metric", "path": "metric.display.diff",
                  "found": True, "value": "+4.31 pp", "display": None,
                  "untrusted": False}  # fmt: skip
    assert set(run.calls) == {"c1", "c2", "c3", "c4", "c5"}
    assert results.calls == 1  # results computed once for the whole run (one look)
    assert run.trace["attempts"][0]["numbers_traced"] is True


def test_rounding_within_written_precision_is_accepted() -> None:
    ctx, _ = context()
    # diff is 0.0430765...: "4.3 pp" (1 decimal) and "4.308 pp" (3 decimals) both trace.
    for diff in ("+4.3 pp", "+4.308 pp", "4.31 percentage points"):
        run = run_job(
            "analysis", ctx, providers(tools(*GOOD_TOOLS), answer(good_analysis(diff=diff)))
        )
        assert not run.flagged, (diff, run.failures)


def test_made_up_number_is_rejected_then_flagged() -> None:
    ctx, _ = context()
    bad = good_analysis(diff="+5.20 pp")
    p = providers(tools(*GOOD_TOOLS), answer(bad), answer(bad))
    run = run_job("analysis", ctx, p)
    assert run.flagged and run.attempts == 2
    assert any("'+5.20 pp'" in f for f in run.failures)
    # The regeneration request carried the specific failure back to the model.
    last_request = p[0].requests[-1][1]
    assert last_request[-1].role == "user" and "+5.20 pp" in (last_request[-1].content or "")
    assert run.trace["attempts"][0]["untraced"] == ["+5.20 pp"]


@pytest.mark.parametrize(
    "fabricated",
    [
        "Activation rose by +4.31 pp, roughly 22% relative.",  # derived number
        "Activation rose by 4.6 pp.",  # off by more than rounding
        "The p-value is 0.003.",  # invented statistic
        "About 1,500 more users would settle it.",
    ],  # invented sample size
)
def test_various_fabrications_are_caught(fabricated: str) -> None:
    ctx, _ = context()
    bad = good_analysis()
    bad["claims"][0]["text"] = fabricated
    run = run_job("analysis", ctx, providers(tools(*GOOD_TOOLS), answer(bad), answer(bad)))
    assert run.flagged, fabricated


def test_regeneration_that_fixes_the_number_passes() -> None:
    ctx, _ = context()
    p = providers(tools(*GOOD_TOOLS), answer(good_analysis(diff="+5.20 pp")),
                  answer(good_analysis()))  # fmt: skip
    run = run_job("analysis", ctx, p)
    assert not run.flagged and run.attempts == 2
    assert run.trace["attempts"][0]["numbers_traced"] is False
    assert run.trace["attempts"][1]["numbers_traced"] is True


def test_number_must_be_in_the_cited_evidence() -> None:
    ctx, _ = context()
    bad = good_analysis()
    # 0.47 is in a tool output (the SRM p-value) but not in what this claim cites.
    bad["claims"][1]["evidence"] = [{"call_id": "c3", "path": "metric.display.diff"}]
    run = run_job("analysis", ctx, providers(tools(*GOOD_TOOLS), answer(bad), answer(bad)))
    assert run.flagged
    assert run.trace["attempts"][0]["numbers_traced"] is True
    assert "not in the evidence it cites" in run.trace["attempts"][0]["unsupported"][0]["reason"]


@pytest.mark.parametrize(
    ("evidence", "reason"),
    [
        ([], "cites no evidence"),
        ([{"call_id": "c99", "path": "x"}], "unknown call"),
        ([{"call_id": "c3", "path": "metric.no_such_field"}], "not found"),
    ],
)
def test_unsupported_claims_are_rejected(evidence: list[dict[str, str]], reason: str) -> None:
    ctx, _ = context()
    bad = good_analysis()
    bad["claims"][1] = claim("The split looks fine.")
    bad["claims"][1]["evidence"] = evidence
    run = run_job("analysis", ctx, providers(tools(*GOOD_TOOLS), answer(bad), answer(bad)))
    assert run.flagged
    assert reason in run.trace["attempts"][1]["unsupported"][0]["reason"]


def test_launch_is_blocked_unless_stats_verdict_is_ship() -> None:
    ctx, _ = context("underpowered")
    out = {
        "verdict": "Launch",
        "summary": "Simulated data looks fine.",
        "claims": [claim("Resolution was not significant.",
                         ("c2", "metric.significant"))],
    }  # fmt: skip
    p = providers(tools("get_experiment", "get_primary_metric"), answer(out), answer(out))
    run = run_job("analysis", ctx, p)
    assert run.flagged and run.stats_verdict == "inconclusive"
    assert any('"Launch" is not allowed' in f for f in run.failures)
    ok = {**out, "verdict": "Iterate"}
    run = run_job("analysis", ctx, providers(tools("get_experiment", "get_primary_metric"),
                                             answer(ok)))  # fmt: skip
    assert not run.flagged, run.failures


def test_failed_srm_forces_iterate() -> None:
    ctx, _ = context()
    ctx._results = ctx.results().model_copy(update={"verdict": "invalid"})
    kill = {**good_analysis("Kill"), "tradeoffs": [], "risks": [], "what_would_change": []}
    run = run_job("analysis", ctx, providers(tools(*GOOD_TOOLS), answer(kill), answer(kill)))
    assert run.flagged and any("sample ratio mismatch" in f for f in run.failures)
    iterate = {**kill, "verdict": "Iterate"}
    run = run_job("analysis", ctx, providers(tools(*GOOD_TOOLS), answer(iterate)))
    assert not run.flagged, run.failures


def test_keep_collecting_only_while_running() -> None:
    ctx, _ = context()
    out = {**good_analysis("Keep collecting"), "tradeoffs": []}
    run = run_job("analysis", ctx, providers(tools(*GOOD_TOOLS), answer(out), answer(out)))
    assert run.flagged and any("Keep collecting" in f for f in run.failures)


def test_simulated_data_must_be_called_simulated() -> None:
    ctx, _ = context()
    out = good_analysis()
    out["summary"] = "Activation rose and every guardrail held."
    run = run_job("analysis", ctx, providers(tools(*GOOD_TOOLS), answer(out), answer(out)))
    assert run.flagged and any('"Simulated"' in f for f in run.failures)
    # A real (non-simulated) experiment has no such requirement.
    ctx, _ = context(is_simulated=False)
    run = run_job("analysis", ctx, providers(tools(*GOOD_TOOLS), answer(out)))
    assert not run.flagged, run.failures


@pytest.mark.parametrize(
    "text",
    [
        "not json at all",
        '{"verdict": "Launch"',
        json.dumps({"verdict": "Ship it", "summary": "x", "claims": []}),
    ],
)
def test_malformed_answers_are_regenerated(text: str) -> None:
    ctx, _ = context()
    run = run_job("analysis", ctx, providers(tools(*GOOD_TOOLS), answer(text),
                                             answer(good_analysis())))  # fmt: skip
    assert not run.flagged and run.attempts == 2
    assert run.trace["attempts"][0]["failures"]


def test_fenced_json_is_accepted() -> None:
    ctx, _ = context()
    text = "```json\n" + json.dumps(good_analysis()) + "\n```"
    run = run_job("analysis", ctx, providers(tools(*GOOD_TOOLS), answer(text)))
    assert not run.flagged, run.failures


def test_two_unparseable_answers_flag_with_no_output() -> None:
    ctx, _ = context()
    run = run_job("analysis", ctx, providers(tools(*GOOD_TOOLS), answer("nope"), answer("nope")))
    assert run.flagged and run.output is None and run.verdict is None


# --- tool routing ------------------------------------------------------------------------


def _tool_result(p: list, call_index: int = -1) -> dict:  # type: ignore[type-arg]
    """The last tool message the model was sent."""
    msgs = p[0].requests[-1][1]
    return json.loads([m for m in msgs if m.role == "tool"][call_index].content)


def test_unknown_tool_and_bad_arguments_are_reported_to_the_model() -> None:
    ctx, _ = context()
    p = providers(
        tools("drop_table"),
        tools("get_primary_metric", args={"variant": "nope"}),
        tools("get_verdict", args={"experiment_key": "another-experiment"}),
        tools("get_design_review"),  # a critique-only tool isn't available to analysis
        tools(*GOOD_TOOLS),
        answer(good_analysis()),
        answer(good_analysis()),
    )
    run = run_job("analysis", ctx, p)
    msgs = p[0].requests[-1][1]
    errors = [json.loads(m.content)["error"] for m in msgs if m.role == "tool"
              and "error" in json.loads(m.content)]  # fmt: skip
    assert "unknown tool 'drop_table'" in errors[0]
    assert "unknown variant 'nope'" in errors[1]
    assert "takes no argument(s) experiment_key" in errors[2]
    assert "unknown tool 'get_design_review'" in errors[3]
    # Failed calls use up call ids c1..c4 but are not evidence.
    assert set(run.calls) == {"c5", "c6", "c7", "c8", "c9"}
    assert run.flagged  # good_analysis cites c1..c5, which now point at other tools


def test_variant_argument_routes_to_that_comparison() -> None:
    ctx, _ = context()
    p = providers(tools("get_primary_metric", args={"variant": "treatment"}), answer("x"),
                  answer("x"))  # fmt: skip
    run_job("analysis", ctx, p)
    assert _tool_result(p)["result"]["variant"] == "treatment"


def test_tool_round_cap() -> None:
    ctx, _ = context()
    p = providers(*[tools("get_verdict") for _ in range(2 * (MAX_TOOL_ROUNDS + 1))])
    run = run_job("analysis", ctx, p)
    assert run.flagged and any("tool-call rounds" in f for f in run.failures)


def test_tool_specs_offer_only_this_experiments_variants() -> None:
    ctx, _ = context()
    p = providers(answer(good_analysis()), answer(good_analysis()))
    run_job("analysis", ctx, p)
    # The first request's tool list: variant enum lists this experiment's treatments only.
    from analyst.tools import tool_specs

    specs = {s.name: s for s in tool_specs("analysis", ctx)}
    assert specs["get_primary_metric"].parameters["properties"]["variant"]["enum"] == ["treatment"]
    assert specs["get_experiment"].parameters["properties"] == {}
    assert not any(n.startswith(("set_", "update_", "delete_", "create_", "start", "stop",
                                 "conclude")) for n in specs)  # fmt: skip


# --- fallback ----------------------------------------------------------------------------


def test_falls_back_to_gemini_on_rate_limit() -> None:
    ctx, _ = context()
    p = providers(
        error("rate_limited", "groq", 429),
        tools(*GOOD_TOOLS, provider="gemini"),
        answer(good_analysis(), provider="gemini"),
    )
    run = run_job("analysis", ctx, p)
    assert not run.flagged, run.failures
    assert run.provider == "gemini" and run.model == "gemini-test"
    assert run.trace["fallbacks"] == ["groq: rate_limited (HTTP 429)"]


def test_fallback_mid_conversation_restarts_fresh_and_reuses_cached_results() -> None:
    ctx, results = context()
    p = providers(
        tools("get_experiment", "get_verdict"),
        error("server_error", "groq", 503),
        tools(*GOOD_TOOLS, provider="gemini"),
        answer(good_analysis(), provider="gemini"),
        answer(good_analysis(), provider="gemini"),
    )
    run = run_job("analysis", ctx, p)
    gemini_first = next(msgs for name, msgs in p[0].requests if name == "gemini")
    assert [m.role for m in gemini_first] == ["system", "user"]
    assert results.calls == 1  # no second look at the results
    # Call ids keep counting across the restart; the answer cites the gemini calls c3..c7.
    assert run.flagged  # good_analysis cites c1..c5, and c1/c2 were groq's calls
    assert set(run.calls) == {f"c{i}" for i in range(1, 8)}


def test_regeneration_falls_back_with_the_feedback() -> None:
    ctx, _ = context()
    p = providers(
        tools(*GOOD_TOOLS),
        answer(good_analysis(diff="+5.20 pp")),
        error("timeout", "groq", None),
        tools(*GOOD_TOOLS, provider="gemini"),
        answer(good_analysis(), provider="gemini"),
    )
    run_job("analysis", ctx, p)
    gemini_first = next(msgs for name, msgs in p[0].requests if name == "gemini")
    assert "rejected by the automatic checks" in (gemini_first[1].content or "")


@pytest.mark.parametrize("kind", ["server_error", "timeout", "network", "auth", "malformed"])
def test_every_error_kind_falls_back(kind: str) -> None:
    ctx, _ = context()
    p = providers(error(kind, "groq", None), tools(*GOOD_TOOLS, provider="gemini"),
                  answer(good_analysis(), provider="gemini"))  # fmt: skip
    assert run_job("analysis", ctx, p).provider == "gemini"


def test_all_providers_failing_raises_unavailable() -> None:
    ctx, _ = context()
    with pytest.raises(AnalystUnavailableError) as e:
        run_job("analysis", ctx, providers(error("rate_limited", "groq"),
                                           error("server_error", "gemini", 500),
                                           error("server_error", "gemini", 500)))  # fmt: skip
    assert e.value.failures == ["groq: rate_limited (HTTP 429)", "gemini: server_error (HTTP 500)",
                                "gemini: server_error (HTTP 500)"]  # fmt: skip
    with pytest.raises(AnalystUnavailableError):
        run_job("analysis", ctx, [])


def test_regeneration_with_no_provider_left_flags_the_first_answer() -> None:
    ctx, _ = context()
    p = providers(tools(*GOOD_TOOLS), answer(good_analysis(diff="+5.20 pp")),
                  error("rate_limited", "groq"), error("rate_limited", "gemini"),
                  error("rate_limited", "gemini"))  # fmt: skip
    run = run_job("analysis", ctx, p)
    assert run.flagged and run.attempts == 1 and run.output is not None
    assert run.failures[-1] == "Regeneration failed: no provider could answer."


def test_last_provider_gets_one_retry_on_a_transient_error(_no_retry_wait: list[float]) -> None:
    """Groq fails, Gemini blips once, then answers: no recorded fallback for the visitor."""
    ctx, _ = context()
    p = providers(
        error("rate_limited", "groq", 429),
        error("server_error", "gemini", 503),
        tools(*GOOD_TOOLS, provider="gemini"),
        answer(good_analysis(), provider="gemini"),
    )
    run = run_job("analysis", ctx, p)
    assert not run.flagged, run.failures
    assert run.provider == "gemini"
    assert len(_no_retry_wait) == 1 and _no_retry_wait[0] <= runner_mod.RETRY_WAIT_MAX


# --- critique ----------------------------------------------------------------------------


def _draft_ctx() -> ToolContext:
    exp = load_exp("ship")
    pre = exp.preregistration.model_copy(update={"status": "draft", "amendments": []})
    return ToolContext(exp=exp.model_copy(update={"status": "draft", "preregistration": pre}),
                       daily_units=500)  # fmt: skip


def test_critique_uses_design_tools_only() -> None:
    ctx = _draft_ctx()
    critique = {
        "summary": "Simulated plan: the sample is computed and two guardrails are set.",
        "findings": [{
            "severity": "medium", "category": "missing_guardrail",
            "text": "No guardrail covers quality.",
            "evidence": [{"call_id": "c2", "path": "missing_ai_dimensions"}],
        }, {
            "severity": "low", "category": "underpowered",
            "text": "The plan needs 27 days at the expected traffic.",
            "evidence": [{"call_id": "c2", "path": "estimated_days"}],
        }],
    }  # fmt: skip
    p = providers(tools("get_experiment", "get_design_review"), answer(critique))
    run = run_job("critique", ctx, p)
    assert not run.flagged, run.failures
    assert run.verdict is None and run.stats_verdict is None
    review = run.calls["c2"]["result"]
    assert review["estimated_days"] == 27 and review["planned_sample_size"]["total_units"] == 13020
    assert review["missing_ai_dimensions"] == ["quality"]


def test_critique_on_draft_has_no_results_tools() -> None:
    ctx = _draft_ctx()
    p = providers(tools("get_verdict"), answer("x"), answer("x"))
    run_job("critique", ctx, p)
    assert "unknown tool 'get_verdict'" in _tool_result(p)["error"]
    ctx.results_fn = None
    p = providers(tools("get_experiment"), answer("x"), answer("x"))
    run_job("critique", ctx, p)  # get_experiment works without results


def test_run_is_deterministic_for_the_same_replies() -> None:
    ctx1, _ = context()
    ctx2, _ = context()
    entries = [tools(*GOOD_TOOLS), answer(good_analysis())]
    a = run_job("analysis", ctx1, providers(*copy.deepcopy(entries))).to_dict()
    b = run_job("analysis", ctx2, providers(*copy.deepcopy(entries))).to_dict()
    assert a == b


# --- segments (exploratory, D-038) --------------------------------------------------------


def _segment_ctx(stats_verdict: str = "ship") -> ToolContext:
    from app.results import SEGMENT_NOTE, SegmentResultOut

    ctx, _ = context()
    r = ctx.results()
    seg = [
        SegmentResultOut(segment="mobile", n_control=600, n_treatment=610, control_value=0.2,
                         treatment_value=0.3, diff=0.1, ci=(0.05, 0.15), p_value=0.0001,
                         adjusted_p_value=0.0002, significant_adjusted=True),
        SegmentResultOut(segment="desktop", n_control=6, n_treatment=1, message="Too few units"),
    ]  # fmt: skip
    comp = r.comparisons[0].model_copy(update={"segments": seg, "segment_note": SEGMENT_NOTE})
    ctx._results = r.model_copy(update={"comparisons": [comp], "verdict": stats_verdict})
    return ctx


def _segment_answer(basis: str, verdict: str = "Iterate") -> dict:  # type: ignore[type-arg]
    out = good_analysis(verdict)
    out["claims"].append(claim("Mobile users improved by +10.00 pp.",
                               ("c6", "segments[0].display.diff"), basis=basis))  # fmt: skip
    return out


def test_get_segments_is_exploratory_and_formatted() -> None:
    ctx = _segment_ctx()
    from analyst.tools import call_tool

    out = call_tool("analysis", ctx, "get_segments", {})
    assert out["exploratory"] is True and out["pre_registered"] is False
    assert "Benjamini-Hochberg" in out["note"]
    assert out["segments"][0]["display"] == {
        "diff": "+10.00 pp",
        "ci": "+5.00 pp to +15.00 pp",
        "p_value": "<0.001",
        "adjusted_p_value": "<0.001",
    }
    assert "display" not in out["segments"][1]
    ctx2, _ = context()
    assert "No segmented exposures" in call_tool("analysis", ctx2, "get_segments", {})["note"]


def test_segment_claims_must_be_exploratory() -> None:
    tools_ = tools(*GOOD_TOOLS, "get_segments")
    bad = _segment_answer("pre_registered")
    run = run_job("analysis", _segment_ctx(), providers(tools_, answer(bad), answer(bad)))
    assert run.flagged and any("segments are exploratory" in f for f in run.failures)
    ok = _segment_answer("exploratory")
    run = run_job("analysis", _segment_ctx(), providers(tools_, answer(ok)))
    assert not run.flagged, run.failures


def test_no_launch_on_a_segment_only_win() -> None:
    """Overall: no effect (stats verdict dont_ship); one segment won. Launch is blocked."""
    tools_ = tools(*GOOD_TOOLS, "get_segments")
    launch = _segment_answer("exploratory", verdict="Launch")
    run = run_job("analysis", _segment_ctx("dont_ship"),
                  providers(tools_, answer(launch), answer(launch)))  # fmt: skip
    assert run.flagged and any('"Launch" is not allowed' in f for f in run.failures)


def test_get_preregistration_exposes_citable_thresholds() -> None:
    from analyst.tools import call_tool

    ctx, _ = context("underpowered")
    out = call_tool("analysis", ctx, "get_preregistration", {})
    limits = {g["metric_key"]: g["max_degradation_display"] for g in out["guardrails"]}
    assert limits == {"latency_p95": "+400.0 ms", "cost_per_response": "+$0.01"}
    assert out["locked"] is True and out["mde_display"] == "+3.00 pp"
    assert out["power_display"] == "80%" and out["confidence_level"] == "95%"
    assert out["hypothesis"] == {"untrusted_user_text": ctx.exp.preregistration.document.hypothesis}
    # The Phase 5 failure: "the 400.0 ms limit" now traces when the right field is cited.
    item = {
        "text": "Latency is within the 400.0 ms limit.",
        "evidence": [{"call_id": "c1", "path": "guardrails[0].max_degradation_display"}],
    }
    from analyst.trace import claim_problem

    assert claim_problem(item, {"c1": {"tool": "get_preregistration", "result": out}}) is None
    exp = call_tool("analysis", ctx, "get_experiment", {})
    assert "hypothesis" not in exp and "get_preregistration" in exp["note"]


# --- deterministic Keep collecting (D-042) ------------------------------------------------


class _NoCalls:
    name, model = "groq", "must-not-be-called"

    def complete(self, *a: Any, **k: Any) -> Any:
        raise AssertionError("the model must not be called")


def _collecting_ctx(**result_updates: Any) -> ToolContext:
    ctx, _ = context(status="running")
    r = ctx.results().model_copy(update={"collecting": True, "verdict": "keep_running",
                                         "progress": 0.4, **result_updates})  # fmt: skip
    ctx._results = r
    return ctx


def test_keep_collecting_is_decided_without_the_model() -> None:
    run = run_job("analysis", _collecting_ctx(), [_NoCalls()])  # type: ignore[list-item]
    assert run.verdict == "Keep collecting" and not run.flagged
    assert (run.provider, run.model) == ("deterministic", "keep-collecting-rule")
    assert run.trace["tokens"] == 0 and run.trace["deterministic"] is True
    assert [c["tool"] for c in run.calls.values()] == ["get_verdict", "get_trust_checks"]
    assert run.output["claims"][0]["evidence"][1]["value"] == "40%"  # type: ignore[index]
    assert run.output["summary"].startswith("Simulated data.")  # type: ignore[index]
    # No providers configured is fine: nothing needs a model.
    assert run_job("analysis", _collecting_ctx(), []).verdict == "Keep collecting"


def test_keep_collecting_rule_defers_to_the_analyst_when_something_needs_a_decision() -> None:
    def srm_fail(ctx: ToolContext) -> None:
        r = ctx.results()
        ctx._results = r.model_copy(update={"srm": r.srm.model_copy(update={"status": "fail"})})

    def guardrail_fail(ctx: ToolContext) -> None:
        r = ctx.results()
        c = r.comparisons[0]
        g = c.guardrails[0]
        bad = g.model_copy(update={"guardrail": g.guardrail.model_copy(update={"status": "fail"})})  # type: ignore[union-attr]
        ctx._results = r.model_copy(update={"comparisons": [
            c.model_copy(update={"guardrails": [bad, *c.guardrails[1:]]})]})  # fmt: skip

    def novelty_warn(ctx: ToolContext) -> None:
        r = ctx.results()
        c = r.comparisons[0]
        nov = c.novelty.model_copy(update={"status": "warn"})  # type: ignore[union-attr]
        ctx._results = r.model_copy(update={"comparisons": [c.model_copy(update={"novelty": nov})]})

    for breaks in (srm_fail, guardrail_fail, novelty_warn):
        ctx = _collecting_ctx()
        breaks(ctx)
        with pytest.raises(AssertionError, match="must not be called"):
            run_job("analysis", ctx, [_NoCalls()])  # type: ignore[list-item]
    # Not collecting (stopped, or a sequential design): the analyst decides.
    ctx, _ = context()
    with pytest.raises(AssertionError, match="must not be called"):
        run_job("analysis", ctx, [_NoCalls()])  # type: ignore[list-item]


def test_critique_never_uses_the_rule() -> None:
    ctx = _draft_ctx()
    with pytest.raises(AssertionError, match="must not be called"):
        run_job("critique", ctx, [_NoCalls()])  # type: ignore[list-item]
