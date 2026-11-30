"""Grading a Playground decision (docs/design.md §8.5). Pure, no I/O.

The outcome compares the decision with the scenario's sealed truth: its best decision is
"right", its acceptable ones "acceptable", anything else "wrong". The score is points
for the outcome plus points for patience: the full patience points for deciding at or
after the planned sample, otherwise in proportion to how much of it was waited for
(rounded down). Scoring is arithmetic on points, not statistics.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from simulator.scenarios import DECISIONS, Decision, Truth

Outcome = Literal["right", "acceptable", "wrong"]
POINTS: dict[Outcome, int] = {"right": 70, "acceptable": 35, "wrong": 0}
PATIENCE_POINTS = 30
HEADLINES: dict[Outcome, str] = {
    "right": "Right call", "acceptable": "Reasonable call", "wrong": "Wrong call",
}  # fmt: skip


@dataclass(frozen=True)
class Grade:
    outcome: Outcome
    score: int  # 0-100
    waited: bool  # decided at or after the planned sample
    headline: str
    reasons: tuple[str, ...]


def grade(truth: Truth, decision: Decision, day: int, planned_day: int) -> Grade:
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}, got {decision!r}")
    if day < 1 or planned_day < 1:
        raise ValueError("day and planned_day must be at least 1")
    if decision == truth.best:
        outcome: Outcome = "right"
    elif decision in truth.acceptable:
        outcome = "acceptable"
    else:
        outcome = "wrong"
    waited = day >= planned_day
    patience = PATIENCE_POINTS if waited else PATIENCE_POINTS * day // planned_day
    reasons = [truth.why]
    if not waited:
        reasons.append(
            f"You decided on day {day}, before the planned sample (day {planned_day}). "
            "Early results swing, so even a right call this early is partly luck."
        )
    return Grade(outcome, POINTS[outcome] + patience, waited, HEADLINES[outcome], tuple(reasons))
