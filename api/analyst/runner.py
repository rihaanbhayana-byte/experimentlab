"""Run one analyst job: tool loop -> JSON answer -> checks -> regenerate once -> flag (D-032).

Providers are tried in order (Groq, then Gemini). A `ProviderError` at any point moves to
the next provider and restarts the conversation there; tool outputs are cached in the
`ToolContext`, so a restart doesn't recompute results or log another look. If every
provider fails, `AnalystUnavailableError` is raised and nothing is stored.

Checks on every answer: the JSON schema (`analyst.schema`), number provenance and cited
evidence (`analyst.trace`), and the verdict rails (`analyst.rails`). A failing answer is
sent back once with the list of failures. If the second answer also fails, the run is
returned with `flagged=True`; the UI and memo show it as unverified.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from pydantic import ValidationError

from analyst.prompts import SYSTEM, USER, USER_WITH_VISITOR_REQUEST, regenerate_feedback
from analyst.providers import AnalystUnavailableError, Message, Provider, ProviderError, ToolCall
from analyst.rails import rail_failures
from analyst.schema import SECTIONS, AnalysisOutput, CritiqueOutput, Job, response_schema
from analyst.tools import ToolContext, ToolError, call_tool, tool_specs
from analyst.trace import check_output, resolve_evidence
from stats.decision import keep_collecting

MAX_TOOL_ROUNDS = 8
# When the last provider hits a brief blip (rate limit with a short Retry-After, 5xx, timeout)
# it gets one retry before giving up, so a visitor rarely lands on the recorded answer (D-066).
TRANSIENT_KINDS = frozenset({"rate_limited", "server_error", "timeout", "network"})
RETRY_WAIT_MAX = 6.0  # seconds; longer Retry-After values go straight to the next provider
_sleep = time.sleep  # patched in tests
MAX_CALLS_PER_ROUND = 12
_MODELS = {"analysis": AnalysisOutput, "critique": CritiqueOutput}


@dataclass
class AnalystRun:
    job: Job
    is_simulated: bool
    verdict: str | None
    stats_verdict: str | None
    output: dict[str, Any] | None  # validated answer, evidence resolved to cited values
    provider: str
    model: str
    attempts: int
    flagged: bool
    failures: list[str]  # why the final answer was flagged (empty when it passed)
    trace: dict[str, Any]  # per-attempt check results, fallbacks
    calls: dict[str, dict[str, Any]]  # call_id -> {tool, args, result}: the audit log

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class _State:
    calls: dict[str, dict[str, Any]] = field(default_factory=dict)
    n_calls: int = 0
    fallbacks: list[str] = field(default_factory=list)
    tokens: int = 0  # provider-billed tokens over every call in the run
    tokens_known: bool = True  # false if any provider didn't report usage
    retried: set[int] = field(default_factory=set)  # provider indexes already retried


def _execute(job: str, ctx: ToolContext, state: _State, call: ToolCall) -> str:
    state.n_calls += 1
    call_id = f"c{state.n_calls}"
    try:
        result = call_tool(job, ctx, call.name, call.arguments)
    except ToolError as e:
        return json.dumps({"call_id": call_id, "tool": call.name, "error": str(e)})
    result = _prune(result)
    state.calls[call_id] = {"tool": call.name, "args": dict(call.arguments), "result": result}
    # Compact JSON: free-tier token-per-minute limits are tight (D-031).
    return json.dumps(
        {"call_id": call_id, "tool": call.name, "result": result},
        default=str,
        separators=(",", ":"),
    )


def _prune(x: Any) -> Any:
    """Drop null fields: they carry no evidence and cost tokens."""
    if isinstance(x, dict):
        return {k: _prune(v) for k, v in x.items() if v is not None}
    if isinstance(x, list):
        return [_prune(v) for v in x]
    return x


def _fresh(job: str, ctx: ToolContext, feedback: list[str] | None) -> list[Message]:
    user = USER_WITH_VISITOR_REQUEST if job == "analysis" and ctx.visitor_request else USER[job]
    if feedback:
        user += "\n\n" + regenerate_feedback(feedback)
    return [Message("system", SYSTEM[job]), Message("user", user)]


def _converse(
    job: str,
    ctx: ToolContext,
    providers: Sequence[Provider],
    start: int,
    messages: list[Message] | None,
    state: _State,
    feedback: list[str] | None,
) -> tuple[str | None, int, list[Message]]:
    """Run the tool loop on providers[start:], falling back on errors.

    Returns (final text or None if the tool-round cap was hit, provider index, messages).
    """
    specs = tool_specs(job, ctx)
    schema = response_schema(job)
    idx = start
    msgs = messages
    while idx < len(providers):
        p = providers[idx]
        msgs = list(msgs) if msgs is not None else _fresh(job, ctx, feedback)
        try:
            for _ in range(MAX_TOOL_ROUNDS + 1):
                reply = p.complete(msgs, specs, schema)
                if reply.tokens is None:
                    state.tokens_known = False
                else:
                    state.tokens += reply.tokens
                if not reply.tool_calls:
                    msgs.append(Message("assistant", reply.text))
                    return reply.text, idx, msgs
                calls = reply.tool_calls[:MAX_CALLS_PER_ROUND]
                msgs.append(Message("assistant", reply.text, tool_calls=calls))
                for c in calls:
                    msgs.append(Message("tool", _execute(job, ctx, state, c), tool_call_id=c.id,
                                        name=c.name))  # fmt: skip
            return None, idx, msgs
        except ProviderError as e:
            state.fallbacks.append(str(e))
            wait = e.retry_after if e.retry_after is not None else 1.5
            last = idx == len(providers) - 1  # earlier providers fall back at once, as before
            if (
                last
                and e.kind in TRANSIENT_KINDS
                and wait <= RETRY_WAIT_MAX
                and idx not in state.retried
            ):
                state.retried.add(idx)  # one retry of the last provider before giving up
                _sleep(max(0.0, wait))
            else:
                idx += 1
            msgs = None  # a retry or the next provider starts a fresh conversation
    raise AnalystUnavailableError(state.fallbacks)


def _parse(text: str | None) -> tuple[Any, list[str]]:
    if text is None:
        return None, [f"No final answer within {MAX_TOOL_ROUNDS} tool-call rounds."]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None, ["The answer is not a JSON object."]
    try:
        return json.loads(text[start : end + 1]), []
    except ValueError:
        return None, ["The answer is not valid JSON."]


def _validate(
    job: Job, ctx: ToolContext, text: str | None, state: _State
) -> tuple[dict[str, Any] | None, list[str], dict[str, Any]]:
    data, failures = _parse(text)
    if failures:
        return None, failures, {"failures": failures}
    try:
        output = _MODELS[job].model_validate(data).model_dump(mode="json")
    except ValidationError as e:
        failures = [
            f"{'.'.join(str(p) for p in err['loc']) or 'answer'}: {err['msg']}"
            for err in e.errors()
        ]
        return None, failures, {"failures": failures}
    report = check_output(job, output, state.calls)
    failures += [
        f"The number {t!r} does not appear in any tool output."
        for t in dict.fromkeys(report.untraced)
    ]
    failures += [
        f"{u['section']}[{u['index']}] {u['reason']}"
        + (f" ({u['hint']})." if u.get("hint") else ".")
        for u in report.unsupported
    ]
    stats_verdict = ctx.results().verdict if job == "analysis" else None
    failures += rail_failures(
        job, output, is_simulated=ctx.exp.is_simulated, stats_verdict=stats_verdict,
        status=ctx.exp.status, calls=state.calls,
    )  # fmt: skip
    return output, failures, {**report.to_dict(), "failures": failures}


DETERMINISTIC = ("deterministic", "keep-collecting-rule")


def _keep_collecting_run(ctx: ToolContext) -> AnalystRun | None:
    """Answer "Keep collecting" without a model when the deterministic rule applies to
    every comparison (stats.decision.keep_collecting, D-042). The answer is built from
    real tool calls and passes the same checks as a model's answer."""
    r = ctx.results()
    if not r.comparisons or not all(
        keep_collecting(
            r.collecting,
            r.srm.status,  # type: ignore[arg-type]
            {g.key: g.guardrail.status for g in c.guardrails if g.guardrail},
            {"novelty_effect": c.novelty.status if c.novelty else None,  # type: ignore[dict-item]
             "concentration": c.concentration.status if c.concentration else None},
        )
        for c in r.comparisons
    ):  # fmt: skip
        return None
    state = _State()
    for name in ("get_verdict", "get_trust_checks"):
        _execute("analysis", ctx, state, ToolCall(f"rule-{name}", name, {}))
    sim = "Simulated data. " if ctx.exp.is_simulated else ""
    output: dict[str, Any] = {
        "verdict": "Keep collecting",
        "summary": f"{sim}This fixed-horizon experiment is still running below its planned "
        "sample, so its results aren't final, and no trust check or guardrail needs a "
        "decision now.",
        "claims": [
            {"text": "The experiment has not reached its planned sample size yet.",
             "basis": "pre_registered",
             "evidence": [{"call_id": "c1", "path": "collecting"},
                          {"call_id": "c1", "path": "progress_display"}]},
            {"text": "The traffic split check raises no problem.", "basis": "pre_registered",
             "evidence": [{"call_id": "c2", "path": "sample_ratio_mismatch.status"}]},
        ],
        "tradeoffs": [],
        "risks": [{"text": "Results viewed before the planned sample are interim looks; acting "
                   "on them would inflate false positives.",
                   "evidence": [{"call_id": "c2", "path": "peeking.status"}]}],
        "what_would_change": [{"text": "Reaching the planned sample size, or a trust check or "
                               "guardrail failing before then.",
                               "evidence": [{"call_id": "c1", "path": "planned_units"}]}],
    }  # fmt: skip
    parsed, failures, report = _validate("analysis", ctx, json.dumps(output), state)
    if failures or parsed is None:  # never expected; fall back to the analyst
        return None
    for section in SECTIONS["analysis"]:
        for item in parsed.get(section, []):
            item["evidence"] = resolve_evidence(item, state.calls)
    return AnalystRun(
        job="analysis", is_simulated=ctx.exp.is_simulated, verdict="Keep collecting",
        stats_verdict=r.verdict, output=parsed, provider=DETERMINISTIC[0],
        model=DETERMINISTIC[1], attempts=1, flagged=False, failures=[],
        trace={"attempts": [{"provider": DETERMINISTIC[0], **report}], "fallbacks": [],
               "tokens": 0, "deterministic": True},
        calls=state.calls,
    )  # fmt: skip


def run_job(job: Job, ctx: ToolContext, providers: Sequence[Provider]) -> AnalystRun:
    # A visitor's request gets a model's answer, so they can see it decline (D-058).
    if (
        job == "analysis"
        and not ctx.visitor_request
        and (rule := _keep_collecting_run(ctx)) is not None
    ):
        return rule
    if not providers:
        raise AnalystUnavailableError([])
    state = _State()
    attempts: list[dict[str, Any]] = []
    idx, messages = 0, None
    output: dict[str, Any] | None = None
    failures: list[str] = []
    feedback: list[str] | None = None
    for attempt in (1, 2):
        try:
            text, idx, messages = _converse(job, ctx, providers, idx, messages, state, feedback)
        except AnalystUnavailableError:
            if attempt == 1:
                raise
            failures = [*failures, "Regeneration failed: no provider could answer."]
            break
        parsed, failures, report = _validate(job, ctx, text, state)
        output = parsed if parsed is not None else output
        attempts.append({"provider": providers[idx].name, **report})
        if not failures:
            break
        if attempt == 1:
            feedback = failures
            messages = [*messages, Message("user", regenerate_feedback(failures))]

    if output is not None:
        for section in SECTIONS[job]:
            for item in output.get(section, []):
                item["evidence"] = resolve_evidence(item, state.calls)
    p = providers[idx]
    return AnalystRun(
        job=job,
        is_simulated=ctx.exp.is_simulated,
        verdict=output.get("verdict") if output else None,
        stats_verdict=ctx.results().verdict if job == "analysis" else None,
        output=output,
        provider=p.name,
        model=p.model,
        attempts=len(attempts),
        flagged=bool(failures),
        failures=failures,
        trace={
            "attempts": attempts,
            "fallbacks": state.fallbacks,
            "tokens": state.tokens if state.tokens_known else None,
        },
        calls=state.calls,
    )
