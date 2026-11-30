"""The three Playground scenarios. Each has a sealed hidden truth and a stored seed.

The truth is only ever returned by the reveal endpoint after the visitor decides; results,
the analyst's tools and every other response are computed from generated events alone.
Seeds are fixed so every visitor sees the same data (and the analyst cache can be shared);
they were picked by `scripts/pick_playground_seeds.py` so that each scenario shows what it
teaches (for example, the no-effect scenario looking significant on day 2), and the script
records why each seed qualifies. The truth itself is never tuned per seed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Decision = Literal["launch", "iterate", "kill"]


@dataclass(frozen=True)
class AiResponse:
    """Per-request AI fields: lognormal latency, lognormal cost, clipped-normal quality."""

    latency_median_ms: float
    cost_usd: float
    quality: float


@dataclass(frozen=True)
class Arm:
    conversion: float  # P(the primary conversion event) for a visitor
    ai: AiResponse


@dataclass(frozen=True)
class Truth:
    """What really happened. Sealed until the visitor decides."""

    effect: Literal["none", "real"]
    true_lift: float  # absolute difference in the primary rate, treatment - control
    summary: str  # one sentence, for the reveal
    guardrail_damage: str | None  # e.g. "p95 response time +40%"
    best: Decision
    acceptable: tuple[Decision, ...]
    why: str  # why `best` is the right call


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    teaches: str
    story: str
    feature: str  # what the treatment is
    seed: int
    salt: str
    daily_units: int
    conversion_event: str
    responses_per_unit: float
    preregistration: dict[str, Any]
    arms: dict[str, Arm]
    truth: Truth
    lesson: str  # shown on the reveal
    links: tuple[str, ...] = field(default=())  # caught-item ids most relevant here

    @property
    def key(self) -> str:
        return f"playground-{self.id}"


LATENCY_P95 = {
    "metric_key": "latency_p95", "type": "quantile", "quantile": 0.95,
    "worse_direction": "increase", "source": {"event": "ai_response", "field": "latency_ms"},
}  # fmt: skip
COST_PER_RESPONSE = {
    "metric_key": "cost_per_response", "type": "ratio", "worse_direction": "increase",
    "source": {"event": "ai_response", "field": "cost_usd",
               "denominator": {"event": "ai_response"}},
}  # fmt: skip
QUALITY = {
    "key": "answer_quality", "type": "ratio", "direction": "increase",
    "source": {"event": "ai_response", "field": "quality_score",
               "denominator": {"event": "ai_response"}},
}  # fmt: skip


def _prereg(hypothesis: str, key: str, baseline: float, mde: float, rule: str,
            secondary: list[dict[str, Any]] | None = None) -> dict[str, Any]:  # fmt: skip
    return {
        "hypothesis": hypothesis,
        "primary_metric": {"key": key, "type": "proportion", "direction": "increase",
                           "baseline": baseline},
        "secondary_metrics": secondary or [],
        "guardrails": [{**LATENCY_P95, "max_degradation": 300.0},
                       {**COST_PER_RESPONSE, "max_degradation": 0.002}],
        "mde": mde, "alpha": 0.05, "power": 0.8,
        "analysis_method": "fixed_horizon", "multiple_comparison": "holm",
        "decision_rule": rule,
    }  # fmt: skip


SCENARIOS: dict[str, Scenario] = {
    s.id: s
    for s in (
        Scenario(
            id="early-winner",
            title="The early winner",
            teaches="Peeking",
            story="An AI-written headline on the signup page. By day 2 it looks like a big win.",
            feature="AI-written signup headline",
            seed=16,
            salt="playgroundEarlyWinner",
            daily_units=800,
            conversion_event="signup",
            responses_per_unit=1.0,
            preregistration=_prereg(
                "An AI-written headline that matches the visitor's referrer makes more "
                "visitors sign up.",
                "signup",
                0.10,
                0.02,
                "Ship if the signup rate rises significantly at the planned sample size and "
                "p95 response time and cost per response stay within their limits.",
            ),
            arms={
                "control": Arm(0.10, AiResponse(620.0, 0.0012, 0.70)),
                "treatment": Arm(0.10, AiResponse(630.0, 0.0012, 0.70)),
            },
            truth=Truth(
                effect="none",
                true_lift=0.0,
                summary="The new headline had no effect: both versions convert at 10.0%.",
                guardrail_damage=None,
                best="kill",
                acceptable=("iterate",),
                why="There was nothing to find. The early lift was noise, and it faded as "
                "data came in.",
            ),
            lesson="Early results swing. Checking every day and stopping at the first "
            "significant result turns a 5% false-positive risk into a much bigger one.",
            links=("peeking", "power"),
        ),
        Scenario(
            id="hidden-cost",
            title="The hidden cost",
            teaches="Guardrails",
            story="A bigger model writes support answers. Users rate them more helpful.",
            feature="Larger model for support answers",
            seed=0,
            salt="playgroundHiddenCost",
            daily_units=1000,
            conversion_event="rated_helpful",
            responses_per_unit=2.0,
            preregistration=_prereg(
                "Answers from the larger model are more helpful, so more users rate their "
                "support answer helpful.",
                "rated_helpful",
                0.30,
                0.03,
                "Ship if the helpful rate rises significantly at the planned sample size and "
                "p95 response time stays within +300 ms and cost per response within "
                "+$0.002.",
                secondary=[QUALITY],
            ),
            arms={
                "control": Arm(0.30, AiResponse(1200.0, 0.0030, 0.70)),
                "treatment": Arm(0.35, AiResponse(1680.0, 0.0031, 0.76)),
            },
            truth=Truth(
                effect="real",
                true_lift=0.05,
                summary="The larger model really is better: the helpful rate rose from 30% to "
                "35%. It also made p95 response time 40% slower.",
                guardrail_damage="p95 response time +40%",
                best="iterate",
                acceptable=("kill",),
                why="The win is real, but it breaks the latency limit you set. Fix the speed "
                "(streaming, caching, a faster deployment) and rerun.",
            ),
            lesson="A win on the primary metric isn't a launch if it breaks a guardrail. "
            "Guardrails catch the cost that the headline number hides.",
            links=("guardrail", "lock"),
        ),
        Scenario(
            id="real-win",
            title="The real win",
            teaches="Power and sample size",
            story="AI-written onboarding tips. The lift is real but small, and it takes "
            "patience to see.",
            feature="AI-written onboarding tips",
            seed=2,
            salt="playgroundRealWin",
            daily_units=1000,
            conversion_event="activated",
            responses_per_unit=1.0,
            preregistration=_prereg(
                "Personalised onboarding tips written by the assistant help new users reach "
                "their first project, raising activation.",
                "activated",
                0.20,
                0.02,
                "Ship if activation rises significantly at the planned sample size and p95 "
                "response time and cost per response stay within their limits.",
            ),
            arms={
                "control": Arm(0.20, AiResponse(780.0, 0.0021, 0.70)),
                "treatment": Arm(0.222, AiResponse(790.0, 0.0022, 0.72)),
            },
            truth=Truth(
                effect="real",
                true_lift=0.022,
                summary="The tips really work: activation rose from 20.0% to 22.2%, just "
                "above the 2-point effect you planned to detect.",
                guardrail_damage=None,
                best="launch",
                acceptable=(),
                why="A small, genuine lift. It only becomes clear once the planned sample is in.",
            ),
            lesson="Small real effects need the full planned sample. Stopping early, or "
            "giving up early, misses wins that are really there.",
            links=("power", "peeking"),
        ),
    )
}

DECISIONS: tuple[Decision, ...] = ("launch", "iterate", "kill")
