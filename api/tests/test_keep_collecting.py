"""stats.decision.keep_collecting: the deterministic "Keep collecting" rule (D-042).

Written before the implementation. A fixed-horizon experiment that is still running
below its planned sample, with no trust problem needing a decision, gets "Keep
collecting" without asking the LLM.
"""

from __future__ import annotations

import itertools

import pytest

from stats.decision import keep_collecting

CLEAN = {"srm": "pass", "guardrails": {"latency": "pass", "cost": "warn"},
         "checks": {"novelty_effect": "pass", "concentration": None}}  # fmt: skip


def _kc(**over: object) -> bool:
    args = {"collecting": True, **CLEAN, **over}
    return keep_collecting(**args)  # type: ignore[arg-type]


def test_clean_collecting_experiment_keeps_collecting() -> None:
    assert _kc() is True


def test_not_collecting_never_short_circuits() -> None:
    # Stopped, at/after the planned sample, or a sequential design (always-valid results
    # may conclude early): the analyst decides.
    assert _kc(collecting=False) is False


@pytest.mark.parametrize("srm", ["fail"])
def test_failed_traffic_split_needs_a_decision(srm: str) -> None:
    assert _kc(srm=srm) is False


@pytest.mark.parametrize("srm", ["pass", "insufficient_data"])
def test_srm_pass_or_too_early_is_fine(srm: str) -> None:
    assert _kc(srm=srm) is True


def test_a_failed_guardrail_needs_a_decision() -> None:
    # Harm already detected is a reason to stop, not to keep collecting.
    assert _kc(guardrails={"latency": "fail", "cost": "pass"}) is False


@pytest.mark.parametrize("status", ["warn", "insufficient_data", "pass"])
def test_unclear_guardrails_are_expected_below_plan(status: str) -> None:
    assert _kc(guardrails={"latency": status}) is True


@pytest.mark.parametrize(("check", "status"), [("novelty_effect", "warn"),
                                               ("concentration", "warn"),
                                               ("novelty_effect", "fail")])  # fmt: skip
def test_diagnostic_warnings_need_a_decision(check: str, status: str) -> None:
    assert _kc(checks={**CLEAN["checks"], check: status}) is False  # type: ignore[dict-item]


def test_power_and_peeking_are_not_inputs() -> None:
    # Below the planned sample they warn by construction (even this look is a peek), so
    # they are deliberately not part of the rule's signature.
    import inspect

    assert set(inspect.signature(keep_collecting).parameters) == {
        "collecting",
        "srm",
        "guardrails",
        "checks",
    }


def test_truth_table_is_exhaustive_and_deterministic() -> None:
    statuses = ["pass", "warn", "fail", "insufficient_data", None]
    for collecting, srm, g, n in itertools.product([True, False], statuses[:4], statuses[:4],
                                                    statuses):  # fmt: skip
        got = keep_collecting(collecting, srm, {"g": g}, {"novelty_effect": n})  # type: ignore[arg-type,dict-item]
        expected = collecting and srm != "fail" and g != "fail" and n not in ("warn", "fail")
        assert got is expected
