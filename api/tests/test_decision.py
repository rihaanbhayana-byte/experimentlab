"""Guardrail status and the pre-registered verdict (D-023). Pure rules, no data."""

from __future__ import annotations

import math

import pytest
from scipy.stats import norm
from scipy.stats import t as t_dist

from stats.decision import (
    PrimaryOutcome,
    decide,
    guardrail_check,
    overall_verdict,
    se_from_ci,
)

# --- guardrails ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("diff", "ci", "worse", "limit", "status"),
    [
        # Harm confidently below the limit: non-inferiority shown.
        (5.0, (-10.0, 20.0), "increase", 50.0, "pass"),
        (-0.001, (-0.004, 0.002), "increase", 0.01, "pass"),
        # Worse direction "decrease": harm is the negated diff.
        (0.01, (-0.002, 0.02), "decrease", 0.01, "pass"),
        (-0.03, (-0.04, -0.02), "decrease", 0.01, "fail"),
        # Significant harm beyond the limit.
        (0.02, (0.012, 0.028), "increase", 0.01, "fail"),
        (0.02, (0.005, 0.035), "increase", 0.01, "fail"),
        # Point estimate beyond the limit but not significantly harmful: inconclusive.
        (0.02, (-0.005, 0.045), "increase", 0.01, "warn"),
        # Point estimate within the limit but the CI reaches past it: inconclusive.
        (0.004, (-0.006, 0.014), "increase", 0.01, "warn"),
        # Upper bound exactly at the limit is not "below" it.
        (0.0, (-0.01, 0.01), "increase", 0.01, "warn"),
    ],
)
def test_guardrail_check(
    diff: float, ci: tuple[float, float], worse: str, limit: float, status: str
) -> None:
    res = guardrail_check(diff, ci, worse, limit)  # type: ignore[arg-type]
    assert res.status == status
    assert res.max_degradation == limit
    assert res.message


def test_guardrail_harm_orientation() -> None:
    res = guardrail_check(-0.03, (-0.04, -0.02), "decrease", 0.01)
    assert res.harm == pytest.approx(0.03)
    assert res.harm_ci == pytest.approx((0.02, 0.04))
    up = guardrail_check(12.0, (2.0, 22.0), "increase", 100.0)
    assert up.harm == 12.0 and up.harm_ci == (2.0, 22.0)


def test_guardrail_rejects_bad_input() -> None:
    with pytest.raises(ValueError, match="max_degradation"):
        guardrail_check(0.0, (-1.0, 1.0), "increase", 0.0)
    with pytest.raises(ValueError, match="ci"):
        guardrail_check(0.0, (1.0, -1.0), "increase", 1.0)
    with pytest.raises(ValueError, match="worse_direction"):
        guardrail_check(0.0, (-1.0, 1.0), "up", 1.0)  # type: ignore[arg-type]


# --- se_from_ci ------------------------------------------------------------------------


def test_se_from_ci_normal_and_t() -> None:
    z = float(norm.ppf(0.975))
    assert se_from_ci((1.0 - 2 * z, 1.0 + 2 * z), 0.05) == pytest.approx(2.0)
    crit = float(t_dist.ppf(0.95, 7.5))
    assert se_from_ci((-crit * 3, crit * 3), 0.10, df=7.5) == pytest.approx(3.0)
    assert se_from_ci((2.0, 2.0), 0.05) == 0.0
    with pytest.raises(ValueError):
        se_from_ci((1.0, 0.0), 0.05)
    with pytest.raises(ValueError):
        se_from_ci((0.0, math.inf), 0.05)


# --- verdict ---------------------------------------------------------------------------

WIN = PrimaryOutcome(significant=True, direction_ok=True)
LOSS = PrimaryOutcome(significant=True, direction_ok=False)
FLAT = PrimaryOutcome(significant=False, direction_ok=None)


def _decide(**kw: object) -> tuple[str, tuple[str, ...]]:
    args: dict[str, object] = {
        "primary": WIN,
        "guardrails": {"latency_p95": "pass"},
        "srm": "pass",
        "power": "pass",
        "novelty": "pass",
        "collecting": False,
    }
    args.update(kw)
    res = decide(**args)  # type: ignore[arg-type]
    return res.verdict, res.reasons


def test_ship_when_primary_wins_and_guardrails_pass() -> None:
    verdict, reasons = _decide()
    assert verdict == "ship"
    assert any("guardrail" in r for r in reasons)


def test_srm_failure_invalidates_everything() -> None:
    assert _decide(srm="fail")[0] == "invalid"
    assert _decide(srm="fail", collecting=True, primary=LOSS)[0] == "invalid"


def test_collecting_means_keep_running() -> None:
    verdict, reasons = _decide(collecting=True, guardrails={"returns": "fail"})
    assert verdict == "keep_running"
    assert any("returns" in r for r in reasons)  # breaches are still surfaced


def test_no_primary_data_keeps_running() -> None:
    assert _decide(primary=None)[0] == "keep_running"


def test_tradeoff_when_a_guardrail_fails() -> None:
    verdict, reasons = _decide(guardrails={"latency_p95": "pass", "return_rate": "fail"})
    assert verdict == "tradeoff"
    assert any("return_rate" in r for r in reasons)


def test_win_with_inconclusive_guardrail_is_inconclusive() -> None:
    verdict, reasons = _decide(guardrails={"cost": "warn"})
    assert verdict == "inconclusive"
    assert any("cost" in r for r in reasons)
    assert _decide(guardrails={"cost": "insufficient_data"})[0] == "inconclusive"


def test_wrong_direction_is_dont_ship() -> None:
    assert _decide(primary=LOSS)[0] == "dont_ship"


def test_flat_result_depends_on_power() -> None:
    assert _decide(primary=FLAT, power="pass")[0] == "dont_ship"
    verdict, reasons = _decide(primary=FLAT, power="warn")
    assert verdict == "inconclusive"
    assert any("power" in r.lower() for r in reasons)


def test_breaches_are_listed_even_when_the_primary_is_flat() -> None:
    for primary, power in ((FLAT, "warn"), (FLAT, "pass"), (LOSS, "pass")):
        _, reasons = _decide(primary=primary, power=power, guardrails={"latency_p95": "fail"})
        assert "Guardrail latency_p95 was breached." in reasons


def test_novelty_warning_is_a_caveat_not_a_verdict_change() -> None:
    verdict, reasons = _decide(novelty="warn")
    assert verdict == "ship"
    assert any("novelty" in r.lower() for r in reasons)


def test_srm_insufficient_data_is_noted() -> None:
    verdict, reasons = _decide(srm="insufficient_data")
    assert verdict == "ship"
    assert any("split" in r.lower() for r in reasons)


def test_overall_verdict_priority() -> None:
    assert overall_verdict([]) == ("not_started", None)
    assert overall_verdict([("b", "dont_ship"), ("c", "ship")]) == ("ship", "c")
    assert overall_verdict([("b", "tradeoff"), ("c", "inconclusive")]) == ("tradeoff", "b")
    assert overall_verdict([("b", "invalid"), ("c", "ship")]) == ("invalid", "b")
    assert overall_verdict([("b", "dont_ship")]) == ("dont_ship", "b")
    assert overall_verdict([("b", "inconclusive"), ("c", "keep_running")]) == ("keep_running", "c")


def test_normal_ci_inverts_se_from_ci() -> None:
    from stats.decision import normal_ci

    z = float(norm.ppf(0.975))
    assert normal_ci(1.0, 0.5, 0.05) == pytest.approx((1.0 - 0.5 * z, 1.0 + 0.5 * z))
    assert se_from_ci(normal_ci(-3.0, 2.0, 0.1), 0.1) == pytest.approx(2.0)
    with pytest.raises(ValueError):
        normal_ci(0.0, -1.0, 0.05)
