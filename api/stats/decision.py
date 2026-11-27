"""Guardrail status and the verdict under the pre-registered decision rule (D-023).

These are deterministic rules over stats-engine outputs. They do no inference of their
own: they read CIs, p-values and trust-check statuses that were computed elsewhere.

Guardrail (non-inferiority). "Harm" is the change in the guardrail's worse direction.
  pass  the upper CI bound of harm is below max_degradation (harm beyond the limit ruled out)
  fail  harm is significant (lower CI bound > 0) and its estimate exceeds max_degradation
  warn  anything else: the data can't rule out a breach

Verdict, in order of precedence:
  invalid       the sample ratio mismatch check failed
  keep_running  no primary result yet, or a fixed-horizon experiment still collecting
  ship          primary improved significantly and every guardrail passed
  tradeoff      primary improved significantly but a guardrail failed
  inconclusive  primary improved but a guardrail couldn't be cleared; or no significant
                effect while under-powered
  dont_ship     primary moved significantly the wrong way; or no significant effect at
                adequate power
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from scipy.stats import norm
from scipy.stats import t as t_dist

from stats._types import Serializable, Status
from stats._validation import check_alpha, check_finite, check_non_negative, check_positive

Direction = Literal["increase", "decrease"]
GuardrailStatus = Literal["pass", "warn", "fail", "insufficient_data"]
Verdict = Literal["ship", "tradeoff", "inconclusive", "dont_ship", "keep_running", "invalid"]


def se_from_ci(ci: tuple[float, float], alpha: float, df: float | None = None) -> float:
    """Standard error implied by a symmetric two-sided (1 - alpha) CI (normal, or t with df).

    Used where a method reports a CI but no SE (e.g. the percentile bootstrap, where the
    result is approximate because bootstrap CIs need not be symmetric).
    """
    alpha = check_alpha(alpha)
    lo, hi = check_finite("ci lower", ci[0]), check_finite("ci upper", ci[1])
    if hi < lo:
        raise ValueError(f"ci lower ({lo}) must not exceed upper ({hi})")
    crit = float(norm.ppf(1 - alpha / 2) if df is None else t_dist.ppf(1 - alpha / 2, df))
    return (hi - lo) / (2.0 * crit)


def normal_ci(estimate: float, se: float, alpha: float) -> tuple[float, float]:
    """Two-sided (1 - alpha) normal CI: estimate +/- z * se."""
    alpha = check_alpha(alpha)
    estimate = check_finite("estimate", estimate)
    se = check_non_negative("se", se)
    half = float(norm.ppf(1 - alpha / 2)) * se
    return (estimate - half, estimate + half)


@dataclass(frozen=True)
class GuardrailCheck(Serializable):
    status: GuardrailStatus
    harm: float  # change in the worse direction (positive = worse)
    harm_ci: tuple[float, float]
    max_degradation: float
    worse_direction: Direction
    message: str


def guardrail_check(
    diff: float, ci: tuple[float, float], worse_direction: Direction, max_degradation: float
) -> GuardrailCheck:
    if worse_direction not in ("increase", "decrease"):
        raise ValueError(
            f"worse_direction must be 'increase' or 'decrease', got {worse_direction!r}"
        )
    limit = check_positive("max_degradation", max_degradation)
    diff = check_finite("diff", diff)
    lo, hi = check_finite("ci lower", ci[0]), check_finite("ci upper", ci[1])
    if hi < lo:
        raise ValueError(f"ci lower ({lo}) must not exceed upper ({hi})")
    if worse_direction == "increase":
        harm, harm_ci = diff, (lo, hi)
    else:
        harm, harm_ci = -diff, (-hi, -lo)

    if harm_ci[1] < limit:
        status: GuardrailStatus = "pass"
        message = f"Within the limit: a degradation of more than {limit:g} is ruled out."
    elif harm_ci[0] > 0 and harm > limit:
        status = "fail"
        message = (
            f"Breached: the metric got significantly worse, by an estimated {harm:.3g}, "
            f"beyond the allowed {limit:g}."
        )
    else:
        status = "warn"
        message = (
            f"Inconclusive: the data can't rule out a degradation of more than {limit:g} "
            f"(worst case in the interval: {harm_ci[1]:.3g})."
        )
    return GuardrailCheck(status, harm, harm_ci, limit, worse_direction, message)


@dataclass(frozen=True)
class PrimaryOutcome:
    significant: bool  # under the pre-registered analysis method
    direction_ok: bool | None  # effect in the expected direction; None if not significant


@dataclass(frozen=True)
class Decision(Serializable):
    verdict: Verdict
    reasons: tuple[str, ...]


def decide(
    primary: PrimaryOutcome | None,
    guardrails: Mapping[str, GuardrailStatus],
    srm: Status,
    power: Status | None,
    novelty: Status | None,
    collecting: bool,
) -> Decision:
    """Apply the decision rule. `guardrails` maps guardrail metric key -> status."""
    caveats: list[str] = []
    if srm == "insufficient_data":
        caveats.append("Too few units to check the traffic split yet.")
    if novelty == "warn":
        caveats.append("The effect is shrinking over time (possible novelty effect).")

    if srm == "fail":
        return Decision(
            "invalid",
            ("Sample ratio mismatch: arm sizes don't match the planned split. Fix assignment "
             "or logging before reading any result.",),
        )  # fmt: skip

    failed = [k for k, s in guardrails.items() if s == "fail"]
    unclear = [k for k, s in guardrails.items() if s in ("warn", "insufficient_data")]
    breaches = [f"Guardrail {k} was breached." for k in failed]

    if primary is None:
        return Decision("keep_running", ("No primary-metric data yet.", *caveats))
    if collecting:
        return Decision(
            "keep_running",
            ("Fixed-horizon experiment still collecting: results aren't final until the "
             "planned sample size is reached.", *breaches, *caveats),
        )  # fmt: skip

    if primary.significant and primary.direction_ok:
        if failed:
            return Decision(
                "tradeoff", ("The primary metric improved significantly.", *breaches, *caveats)
            )
        if unclear:
            return Decision(
                "inconclusive",
                ("The primary metric improved significantly.",
                 *(f"Guardrail {k} could not be cleared: a breach isn't ruled out."
                   for k in unclear),
                 *caveats),
            )  # fmt: skip
        return Decision(
            "ship",
            ("The primary metric improved significantly.", "Every guardrail passed.", *caveats),
        )
    if primary.significant:
        return Decision(
            "dont_ship",
            ("The primary metric moved significantly in the wrong direction.", *breaches, *caveats),
        )
    if power == "warn":
        return Decision(
            "inconclusive",
            ("No significant effect on the primary metric.",
             "Under-powered: this can't distinguish 'no effect' from 'not enough data'.",
             *breaches, *caveats),
        )  # fmt: skip
    return Decision(
        "dont_ship",
        ("No significant effect on the primary metric, with adequate power to detect the "
         "pre-registered effect.", *breaches, *caveats),
    )  # fmt: skip


_PRIORITY: tuple[Verdict, ...] = (
    "invalid",
    "ship",
    "tradeoff",
    "keep_running",
    "inconclusive",
    "dont_ship",
)


def overall_verdict(
    per_variant: Sequence[tuple[str, Verdict]],
) -> tuple[Verdict | Literal["not_started"], str | None]:
    """Experiment-level verdict from per-treatment verdicts: (verdict, deciding variant)."""
    if not per_variant:
        return "not_started", None
    best = min(per_variant, key=lambda vv: _PRIORITY.index(vv[1]))
    return best[1], best[0]


def keep_collecting(
    collecting: bool,
    srm: Status,
    guardrails: Mapping[str, GuardrailStatus],
    checks: Mapping[str, Status | None],
) -> bool:
    """The deterministic "Keep collecting" rule, applied before the AI analyst (D-042).

    True when a fixed-horizon experiment is still running below its planned sample
    (`collecting`, as computed for the verdict) and nothing needs a decision now: the
    traffic split hasn't failed, no guardrail has failed (harm already detected is a
    reason to stop), and no diagnostic in `checks` (novelty, heavy-user concentration)
    warns or fails. Power and peeking are deliberately not inputs: below the planned
    sample they warn by construction. Sequential designs never get here, because their
    always-valid results may conclude early (`collecting` is False for them).
    """
    if not collecting or srm == "fail":
        return False
    if any(s == "fail" for s in guardrails.values()):
        return False
    return not any(s in ("warn", "fail") for s in checks.values())
