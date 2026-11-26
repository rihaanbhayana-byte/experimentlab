import math

import pytest

from stats.sequential import msprt, msprt_sequence


def test_hand_computed_reference() -> None:
    # diff 0.3, V 0.01, tau 0.1:
    # log LR = 0.5*ln(0.5) + 0.01*0.09 / (2*0.01*0.02) = ln(0.5)/2 + 2.25
    r = msprt(diff=0.3, variance=0.01, tau=0.1, alpha=0.05)
    log_lr = 0.5 * math.log(0.5) + 2.25
    assert r.log_likelihood_ratio == pytest.approx(log_lr, rel=1e-12)
    assert r.p_value == pytest.approx(math.exp(-log_lr), rel=1e-12)
    assert r.p_value == pytest.approx(0.1491, abs=1e-4)
    half = math.sqrt(0.01 * 0.02 / 0.01 * (2 * math.log(20) + math.log(2)))
    assert half == pytest.approx(0.36564, abs=1e-5)
    assert r.ci == pytest.approx((0.3 - half, 0.3 + half), rel=1e-12)


def test_p_value_capped_at_one() -> None:
    r = msprt(diff=0.0, variance=0.01, tau=0.1)
    assert r.p_value == 1.0


def test_wider_than_fixed_horizon_ci() -> None:
    r = msprt(diff=0.1, variance=0.0004, tau=0.05)
    fixed_half = 1.959963984540054 * 0.02
    assert (r.ci[1] - r.ci[0]) / 2 > fixed_half


def test_huge_evidence_does_not_overflow() -> None:
    r = msprt(diff=10.0, variance=1e-6, tau=1.0)
    assert r.p_value == 0.0 or r.p_value < 1e-300
    assert math.isfinite(r.log_likelihood_ratio)


def test_sequence_running_min_and_nested_cis() -> None:
    looks = [(0.20, 0.04), (0.05, 0.02), (0.15, 0.01), (0.12, 0.005), (0.30, 0.0025)]
    seq = msprt_sequence(looks, tau=0.1)
    assert len(seq.p_values) == 5
    assert all(a >= b for a, b in zip(seq.p_values, seq.p_values[1:], strict=False))
    for (lo1, hi1), (lo2, hi2) in zip(seq.cis, seq.cis[1:], strict=False):
        assert lo2 >= lo1
        assert hi2 <= hi1
    # first look equals the single-look result
    first = msprt(0.20, 0.04, tau=0.1)
    assert seq.p_values[0] == first.p_value
    assert seq.cis[0] == first.ci
    assert seq.final_p_value == seq.p_values[-1]
    assert seq.final_ci == seq.cis[-1]


def test_sequence_empty_raises() -> None:
    with pytest.raises(ValueError):
        msprt_sequence([], tau=0.1)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"tau": 0.0},
        {"tau": -1.0},
        {"variance": 0.0},
        {"diff": float("nan")},
        {"alpha": 1.0},
    ],
)
def test_invalid_inputs(kwargs: dict[str, float]) -> None:
    base = {"diff": 0.1, "variance": 0.01, "tau": 0.1, "alpha": 0.05}
    base.update(kwargs)
    with pytest.raises(ValueError):
        msprt(**base)
