"""Decision memo (Markdown), template-filled from stats-engine outputs (spec feature 4).

Every number in the template comes from a ResultsOut produced by app.results; this module
only formats. The skeptic section is the AI analyst's narrative (Phase 5): only a run that
passed the number-trace check is printed, so every number in it traces to a stats-engine
tool output (D-032). Simulated experiments say so at the top of the memo and again in the
analyst section (CLAUDE.md rule 5).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from app.results import VERDICT_LABELS as VERDICT_LABEL
from app.results import MetricResultOut, ResultsOut
from app.schemas import AnalystRunOut, ExperimentOut

DIMENSIONS = (("behavior", "Behavior"), ("quality", "Quality"), ("latency", "Latency"),
              ("cost", "Cost"))  # fmt: skip


STATUS_LABEL = {
    "pass": "Pass",
    "warn": "Warn",
    "fail": "Fail",
    "insufficient_data": "Not enough data",
}


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _fmt(x: float | None, kind: str = "num") -> str:
    if x is None:
        return "n/a"
    if kind == "prob":
        if x > 0.999:
            return ">99.9%"
        return "<0.1%" if x < 0.001 else f"{x:.1%}"
    if kind == "pct":
        return f"{x:.2%}"
    if kind == "progress":
        return f"{x:.0%}"
    if kind == "pp":
        return f"{x * 100:+.2f} pp"
    if kind == "rel":
        return f"{x:+.1%}"
    if kind == "signed":
        return f"{x:+.4g}"
    if kind == "ms":
        return f"{x:,.0f} ms"
    if kind == "ms_signed":
        return f"{x:+,.1f} ms"
    if kind == "usd":
        return f"${x:.4g}"
    if kind == "usd_signed":
        return f"{'+' if x >= 0 else '-'}${abs(x):.3g}"
    return f"{x:.4g}"


def _value_kind(m: MetricResultOut) -> tuple[str, str]:
    """(kind for arm values, kind for differences)."""
    if m.type == "proportion":
        return ("pct", "pp")
    field = m.source.field if m.source else None
    if field == "latency_ms":
        return ("ms", "ms_signed")
    if field == "cost_usd":
        return ("usd", "usd_signed")
    return ("num", "signed")


def _ci(m: MetricResultOut, kind: str) -> str:
    if m.ci is None:
        return "n/a"
    return f"{_fmt(m.ci[0], kind)} to {_fmt(m.ci[1], kind)}"


def _pval(p: float) -> str:
    return "<0.001" if p < 0.001 else f"{p:.2g}"


def _p(m: MetricResultOut) -> str:
    if m.p_value is None:
        return "n/a"
    text = _pval(m.p_value)
    if m.adjusted_p_value is not None:
        text += f" (adj. {_pval(m.adjusted_p_value)})"
    return text


def _name(m: MetricResultOut) -> str:
    name = f"`{m.key}`"
    if m.quantile is not None:
        name += f" (p{m.quantile * 100:g})"
    return name


def _scorecard_rows(metrics: Iterable[MetricResultOut]) -> list[str]:
    rows = []
    for m in metrics:
        if m.status != "ok":
            na = " | ".join(["n/a"] * 5)
            rows.append(f"| {_name(m)} | {m.role} | {na} | {_cell(m.message or '')} |")
            continue
        v, d = _value_kind(m)
        status = ""
        if m.guardrail is not None:
            status = f"{STATUS_LABEL[m.guardrail.status]}: {_cell(m.guardrail.message)}"
        elif m.significant is not None:
            status = "Significant" if m.significant else "Not significant"
        rows.append(
            f"| {_name(m)} | {m.role} | {_fmt(m.control_value, v)} | {_fmt(m.treatment_value, v)}"
            f" | {_fmt(m.diff, d)} | {_ci(m, d)} | {_p(m)} | {status} |"
        )
    return rows


_PROVIDER_LABEL = {"groq": "Groq", "gemini": "Gemini", "deterministic": "deterministic rule"}


def _evidence(item: Mapping[str, Any]) -> str:
    refs = [
        f"`{e['tool']}` {e['path']}"
        for e in item.get("evidence", [])
        if e.get("found") and e.get("tool")
    ]
    return f" _(evidence: {'; '.join(refs)})_" if refs else ""


def _points(title: str, items: list[Mapping[str, Any]]) -> list[str]:
    if not items:
        return []
    return [f"### {title}", "", *[f"- {i['text']}{_evidence(i)}" for i in items], ""]


def _skeptic(run: AnalystRunOut | None, simulated: bool) -> list[str]:
    title = "## Skeptic analyst's case against shipping" + (" (Simulated data)" if simulated
                                                             else "")  # fmt: skip
    out = [title, ""]
    if run is None:
        return [*out, "_No analysis has been run yet._", ""]
    who = f"{_PROVIDER_LABEL.get(run.provider, run.provider)} (`{run.model}`)"
    when = f"{run.created_at:%Y-%m-%d %H:%M UTC}"
    if run.flagged or run.output is None:
        return [
            *out,
            f"_The analysis by {who} on {when} failed the automatic number-trace and citation "
            "checks after one regeneration, so its narrative is omitted. Only verified "
            "analyst text appears in a decision memo._",
            "",
        ]
    o = run.output
    claims = o.get("claims", [])
    author = (
        f"_Decided by the deterministic Keep-collecting rule ({when}), without the AI "
        "analyst. Every number below was checked against the stats-engine tool outputs it "
        "cites._"
        if run.provider == "deterministic"
        else f"_Written by the AI analyst ({who}, {when}). Every number below was checked "
        "against the stats-engine tool outputs it cites._"
    )
    out += [
        author,
        "",
        f"**Analyst recommendation: {o['verdict']}.** {o['summary']}",
        "",
        *_points("Pre-registered conclusions",
                 [c for c in claims if c["basis"] == "pre_registered"]),
        *_points("Exploratory observations", [c for c in claims if c["basis"] == "exploratory"]),
        *_points("Tradeoffs", o.get("tradeoffs", [])),
        *_points("Risks", o.get("risks", [])),
        *_points("What would change the decision", o.get("what_would_change", [])),
    ]  # fmt: skip
    return out


def render_memo(
    exp: ExperimentOut,
    r: ResultsOut,
    analyst: AnalystRunOut | None = None,
    decision: Mapping[str, Any] | None = None,
) -> str:
    """`decision` (on Conclude): human_decision, rationale, decided_by, decided_at."""
    pre = exp.preregistration
    doc = pre.document
    level = f"{1 - r.alpha:.0%}"
    out: list[str] = [f"# Decision memo: {exp.name}", ""]
    if r.is_simulated:
        out += [
            "> **Simulated data.** Every number in this memo comes from simulated users, not "
            "real-user results.",
            "",
        ]
    sample = f"{r.n_units:,} units"
    if r.planned_units:
        sample += f" ({_fmt(r.progress, 'progress')} of the planned {r.planned_units:,})"
    if r.days_running is not None:
        sample += f" over {r.days_running:.1f} days"
    out += [
        "| Field | Value |",
        "|---|---|",
        f"| Experiment | `{exp.key}` |",
        f"| Status | {exp.status} |",
        f"| Pre-registration | locked {pre.locked_at:%Y-%m-%d %H:%M UTC} |"
        if pre.locked_at
        else "| Pre-registration | draft |",
        f"| SHA-256 (original) | `{pre.sha256}` |",
    ]
    if pre.amendments:
        out.append(f"| SHA-256 (current, after {len(pre.amendments)} amendment(s)) | "
                   f"`{pre.current_sha256}` |")  # fmt: skip
    out += [
        f"| Hash chain | {pre.integrity} |",
        f"| Analysis | {doc.analysis_method.replace('_', '-')}, alpha {doc.alpha:g}, "
        f"{doc.multiple_comparison.replace('_', '-')} correction for secondaries |",
        f"| Sample | {sample} |",
        "",
        "## Hypothesis",
        "",
        doc.hypothesis,
        "",
        "## Amendments",
        "",
    ]
    if pre.amendments:
        out += [
            f"- **#{a.seq}** ({a.created_at:%Y-%m-%d}): {a.reason} (`{a.sha256[:16]}…`)"
            for a in pre.amendments
        ]
        out += ["", "_This experiment was amended after locking._"]
    else:
        out.append("None.")
    out.append("")

    for c in r.comparisons:
        p = c.primary
        heading = f"## Primary metric: {_name(p)}"
        if len(r.comparisons) > 1:
            heading += f" ({c.variant} vs {r.control_variant})"
        out += [heading, "", "Pre-registered. Expected direction: "
                f"{doc.primary_metric.direction}. MDE {doc.mde:g}.", ""]  # fmt: skip
        if p.status == "ok":
            v, d = _value_kind(p)
            out += [
                f"| {r.control_variant} | {c.variant} | Difference | {level} CI | Relative"
                " | p-value |",
                "|---|---|---|---|---|---|",
                f"| {_fmt(p.control_value, v)} | {_fmt(p.treatment_value, v)} | {_fmt(p.diff, d)}"
                f" | {_ci(p, d)} | {_fmt(p.relative_lift, 'rel')} | {_p(p)} |",
                "",
            ]
            if p.always_valid is not None:
                lo, hi = p.always_valid.ci
                out += [f"Always-valid (mSPRT) p-value {_fmt(p.always_valid.p_value)}, "
                        f"CI {_fmt(lo, d)} to {_fmt(hi, d)}.", ""]  # fmt: skip
            if c.probability_of_improvement is not None:
                pi = c.probability_of_improvement
                method = (
                    f"Beta-binomial, Beta({pi.prior[0]}, {pi.prior[1]}) prior"
                    if pi.prior
                    else "normal approximation, flat prior"
                )
                out += [
                    f"Probability of improvement: {_fmt(pi.probability, 'prob')} ({method}).",
                    "",
                ]
        else:
            out += [p.message or "Not available.", ""]

        out += ["## Scorecard", ""]
        metrics = [p, *c.secondaries, *c.guardrails]
        for dim, label in DIMENSIONS:
            rows = [m for m in metrics if m.dimension == dim]
            if not rows:
                continue
            out += [
                f"### {label}",
                "",
                f"| Metric | Role | {r.control_variant} | {c.variant} | Difference | {level} CI"
                " | p-value | Status |",
                "|---|---|---|---|---|---|---|---|",
                *_scorecard_rows(rows),
                "",
            ]

        out += ["## Can I trust this?", "", "| Check | Status | Explanation |", "|---|---|---|"]
        for check in (r.srm, r.peeking, c.novelty, c.power, c.concentration):
            if check is None:
                continue
            title = check.name.replace("_", " ").capitalize()
            out.append(f"| {title} | {STATUS_LABEL.get(check.status, check.status)} | "
                       f"{_cell(check.message)} |")  # fmt: skip
        out.append("")

        out += ["## Offline vs online", ""]
        if c.offline_online:
            out += [
                "| Eval | Metric | Offline delta | Online delta | Direction agrees | Gap"
                " | Gap p-value |",
                "|---|---|---|---|---|---|---|",
            ]
            for o in c.offline_online:
                agrees = (
                    "n/a" if o.direction_agrees is None else ("Yes" if o.direction_agrees else "No")
                )
                out.append(
                    f"| {_cell(o.eval_name)} | `{o.metric_key}` | {_fmt(o.offline_delta, 'signed')}"
                    f" | {_fmt(o.online_delta, 'signed')} | {agrees} | {_fmt(o.gap, 'signed')}"
                    f" | {_fmt(o.p_value)} |"
                )
            out.append("")
        else:
            out += ["No offline eval results were recorded before launch.", ""]

        if c.segments:
            _, d = _value_kind(p)
            out += [
                "## Segments (exploratory)",
                "",
                f"_{c.segment_note}_",
                "",
                f"| Segment | n ({r.control_variant} / {c.variant}) | Difference | {level} CI"
                " | p-value | BH-adjusted p |",
                "|---|---|---|---|---|---|",
            ]
            for sg in c.segments:
                if sg.diff is None:
                    out.append(f"| {sg.segment} | {sg.n_control:,} / {sg.n_treatment:,} | n/a | "
                               f"n/a | n/a | {_cell(sg.message or '')} |")  # fmt: skip
                    continue
                ci = "n/a" if sg.ci is None else f"{_fmt(sg.ci[0], d)} to {_fmt(sg.ci[1], d)}"
                adj = "n/a" if sg.adjusted_p_value is None else _pval(sg.adjusted_p_value)
                out.append(
                    f"| {sg.segment} | {sg.n_control:,} / {sg.n_treatment:,} | {_fmt(sg.diff, d)}"
                    f" | {ci} | {_pval(sg.p_value) if sg.p_value is not None else 'n/a'} | {adj} |"
                )
            out.append("")

    out += [
        *_skeptic(analyst, r.is_simulated),
        "## Recommendation under the pre-registered decision rule",
        "",
        f"> {doc.decision_rule}",
        "",
        f"**Verdict: {VERDICT_LABEL[r.verdict]}.** {r.headline}.",
        "",
    ]
    for c in r.comparisons:
        prefix = f"{c.variant}: " if len(r.comparisons) > 1 else ""
        out += [f"- {prefix}{reason}" for reason in c.decision.reasons]
    out += ["", "## Human decision", ""]
    if decision is None:
        out += ["_Not decided yet: the experiment is concluded from the Results page._", ""]
    else:
        recommended = analyst.verdict if analyst and not analyst.flagged else None
        agrees = ""
        if recommended:
            agrees = (" (agrees with the analyst)" if recommended == decision["human_decision"]
                      else f" (the analyst recommended {recommended})")  # fmt: skip
        out += [
            f"- **Decision: {decision['human_decision']}**{agrees}",
            f"- Decided by: {_cell(decision['decided_by'])}",
            f"- Date: {decision['decided_at']:%Y-%m-%d %H:%M UTC}",
            f"- Rationale: {_cell(decision['rationale'])}",
            "",
        ]
        if r.is_simulated:
            out += ["_Decision recorded on simulated data._", ""]
    return "\n".join(out)
