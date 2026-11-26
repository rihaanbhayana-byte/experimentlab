"""Decision memo (Markdown), template-filled from stats-engine outputs (spec feature 4).

Every number comes from a ResultsOut produced by app.results; this module only formats.
Narrative sections written by the AI analyst stay empty until Phase 5. Simulated
experiments say so at the top of the memo (CLAUDE.md rule 5).
"""

from __future__ import annotations

from collections.abc import Iterable

from app.results import MetricResultOut, ResultsOut
from app.schemas import ExperimentOut

DIMENSIONS = (("behavior", "Behavior"), ("quality", "Quality"), ("latency", "Latency"),
              ("cost", "Cost"))  # fmt: skip

VERDICT_LABEL = {
    "ship": "Ship",
    "tradeoff": "Tradeoff",
    "inconclusive": "Inconclusive",
    "dont_ship": "Don't ship",
    "keep_running": "Keep running",
    "invalid": "Invalid",
    "not_started": "Not started",
}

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


def _p(m: MetricResultOut) -> str:
    if m.p_value is None:
        return "n/a"
    text = f"{m.p_value:.3g}"
    if m.adjusted_p_value is not None:
        text += f" (adj. {m.adjusted_p_value:.3g})"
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


def render_memo(exp: ExperimentOut, r: ResultsOut) -> str:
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
        for check in (r.srm, r.peeking, c.novelty, c.power):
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

    out += [
        "## Skeptic analyst's case against shipping",
        "",
        "_Not written yet: the AI analyst fills this section in Phase 5._",
        "",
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
    out += [
        "",
        "## Human decision",
        "",
        "- Decision: ",
        "- Decided by: ",
        "- Date: ",
        "- Rationale: ",
        "",
    ]
    return "\n".join(out)
