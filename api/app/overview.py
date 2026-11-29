"""Overview rules for the dashboard (docs/design.md §2.3, §5.2; D-048).

Pure functions over API values that already exist (status, verdict, progress, trust-check
statuses). They rank and count; they compute no statistics (CLAUDE.md rule 1), so the
dashboard can show these signals without doing any logic of its own.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Literal, Protocol

Readiness = Literal["ready", "collecting", "investigate"]
AttentionReason = Literal[
    "error", "invalid", "trust_fail", "trust_warn", "reached_plan", "stopped_undecided",
    "locked_not_started",
]  # fmt: skip

# Display order on the Overview: broken first, then untrustworthy, then ready to decide.
REASON_ORDER: tuple[AttentionReason, ...] = (
    "error", "invalid", "trust_fail", "trust_warn", "reached_plan", "stopped_undecided",
    "locked_not_started",
)  # fmt: skip

# A locked plan that hasn't started for this long is worth a nudge.
LOCKED_STALE_AFTER = timedelta(days=7)

_GUARDRAIL_BUCKET = {"pass": "held", "fail": "breached", "warn": "inconclusive",
                     "insufficient_data": "inconclusive"}  # fmt: skip


class SummaryLike(Protocol):
    status: str
    verdict: str
    progress: float | None
    trust: str | None
    locked_at: datetime | None


def readiness(
    status: str, verdict: str, progress: float | None, trust: str | None
) -> Readiness | None:
    """Statistical readiness, separate from lifecycle and recommendation.

    Only started, undecided experiments have one. "investigate" wins over everything:
    a broken or untrustworthy result shouldn't read as ready."""
    if status not in ("running", "stopped"):
        return None
    if verdict in ("invalid", "error") or trust in ("warn", "fail"):
        return "investigate"
    if status == "stopped" or (progress is not None and progress >= 1):
        return "ready"
    return "collecting"


def guardrail_rollup(statuses: Sequence[str]) -> dict[str, int]:
    """Counts guardrail checks (one per guardrail and treatment variant) as held,
    breached or inconclusive."""
    out = {"held": 0, "breached": 0, "inconclusive": 0}
    for s in statuses:
        out[_GUARDRAIL_BUCKET.get(s, "inconclusive")] += 1
    return out


def attention_reason(s: SummaryLike, now: datetime) -> AttentionReason | None:
    """Why an experiment needs the PM's attention, or None."""
    if s.status == "locked":
        if s.locked_at is not None and now - s.locked_at >= LOCKED_STALE_AFTER:
            return "locked_not_started"
        return None
    if s.status not in ("running", "stopped"):
        return None
    if s.verdict == "error":
        return "error"
    if s.verdict == "invalid":
        return "invalid"
    if s.trust == "fail":
        return "trust_fail"
    if s.trust == "warn":
        return "trust_warn"
    if s.progress is not None and s.progress >= 1:
        return "reached_plan"
    if s.status == "stopped":
        return "stopped_undecided"
    return None


class FullSummary(SummaryLike, Protocol):
    key: str
    name: str
    is_simulated: bool
    headline: str
    readiness: Readiness | None


def counts(summaries: Sequence[FullSummary]) -> dict[str, int]:
    """The Overview KPI cards. Recommended launches are undecided experiments whose
    verdict under the pre-registered decision rule is "ship" (shown as Launch)."""
    return {
        "total": len(summaries),
        "running": sum(s.status == "running" for s in summaries),
        "ready": sum(s.readiness == "ready" for s in summaries),
        "investigate": sum(s.readiness == "investigate" for s in summaries),
        "recommended_launch": sum(
            s.verdict == "ship" and s.status in ("running", "stopped") for s in summaries
        ),
    }


def attention(
    summaries: Sequence[FullSummary], now: datetime
) -> list[tuple[AttentionReason, FullSummary]]:
    """Experiments needing attention, most serious reason first; ties keep list order
    (newest first)."""
    tagged = [(r, s) for s in summaries if (r := attention_reason(s, now)) is not None]
    return sorted(tagged, key=lambda t: REASON_ORDER.index(t[0]))
