"""Grading a Playground decision (simulator.grading): the table in docs/design.md §8.5,
specialised to the three scenarios, plus points for waiting for the planned sample."""

from __future__ import annotations

import pytest

from simulator.grading import PATIENCE_POINTS, POINTS, grade
from simulator.scenarios import SCENARIOS

EARLY, COST, WIN = (SCENARIOS[k].truth for k in ("early-winner", "hidden-cost", "real-win"))


@pytest.mark.parametrize(
    ("truth", "decision", "outcome"),
    [
        (EARLY, "kill", "right"), (EARLY, "iterate", "acceptable"), (EARLY, "launch", "wrong"),
        (COST, "iterate", "right"), (COST, "kill", "acceptable"), (COST, "launch", "wrong"),
        (WIN, "launch", "right"), (WIN, "iterate", "wrong"), (WIN, "kill", "wrong"),
    ],
)  # fmt: skip
def test_outcome_table(truth, decision, outcome) -> None:  # type: ignore[no-untyped-def]
    g = grade(truth, decision, day=20, planned_day=10)
    assert g.outcome == outcome
    assert g.score == POINTS[outcome] + PATIENCE_POINTS


def test_waiting_for_the_planned_sample_earns_the_patience_points() -> None:
    assert grade(WIN, "launch", day=10, planned_day=10).score == 100
    early = grade(WIN, "launch", day=5, planned_day=10)
    assert early.outcome == "right" and not early.waited
    assert early.score == POINTS["right"] + PATIENCE_POINTS // 2
    assert any("before the planned sample" in r for r in early.reasons)
    assert grade(WIN, "launch", day=1, planned_day=14).score == POINTS["right"] + 2


def test_a_wrong_early_launch_scores_little_and_says_why() -> None:
    g = grade(EARLY, "launch", day=2, planned_day=10)
    assert g.outcome == "wrong" and g.score == PATIENCE_POINTS // 5
    assert g.headline == "Wrong call"
    assert EARLY.why not in g.reasons  # the reveal shows it once, under Hidden truth
    assert g.reasons[0] == "That call goes against what really happened."


def test_scores_stay_in_range() -> None:
    for truth in (EARLY, COST, WIN):
        for decision in ("launch", "iterate", "kill"):
            for day in range(1, 30):
                assert 0 <= grade(truth, decision, day, 10).score <= 100  # type: ignore[arg-type]


def test_invalid_input() -> None:
    with pytest.raises(ValueError):
        grade(WIN, "ship", 3, 10)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        grade(WIN, "launch", 0, 10)
