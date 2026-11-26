"""stats.power.units_to_detect: total units needed to detect a given effect, extrapolating
the current standard error as SE ∝ 1/sqrt(n). Used by the analyst's "what would change
the decision" tool (D-033)."""

from __future__ import annotations

import math

import pytest
from scipy.stats import norm

from stats.power import sample_size_means, units_to_detect


def test_matches_closed_form_sample_size_for_means() -> None:
    # sigma 1, 200 per arm -> se = sqrt(2/200) = 0.1. Detecting delta 0.2 with 80% power
    # needs 392.44 per arm (statsmodels reference in test_power.py): 784.9 total, rounded
    # up once to 785. sample_size_means rounds each arm up instead (393 + 393).
    se = math.sqrt(1 / 200 + 1 / 200)
    n = units_to_detect(0.2, se, 400, alpha=0.05, power=0.80)
    assert n == 785
    assert sample_size_means(1.0, 0.2).n_total - n == 1


def test_hand_computed_reference() -> None:
    # n * ((z_.975 + z_.8) * se / effect)^2 = 1000 * (2.8016 * 0.01 / 0.02)^2 = 1962.2 -> 1963
    z = norm.ppf(0.975) + norm.ppf(0.8)
    assert z == pytest.approx(2.801585, abs=1e-6)
    assert units_to_detect(0.02, 0.01, 1000) == 1963
    assert units_to_detect(-0.02, 0.01, 1000) == 1963  # sign doesn't matter


def test_already_enough_data_returns_fewer_units_than_now() -> None:
    assert units_to_detect(0.05, 0.01, 1000) < 1000


@pytest.mark.parametrize(
    ("effect", "se", "n"),
    [(0.0, 0.01, 100), (0.1, 0.0, 100), (0.1, -1.0, 100), (math.nan, 0.01, 100), (0.1, 0.01, 0)],
)
def test_rejects_invalid_inputs(effect: float, se: float, n: int) -> None:
    with pytest.raises(ValueError):
        units_to_detect(effect, se, n)


def test_deterministic() -> None:
    assert units_to_detect(0.013, 0.0071, 4321) == units_to_detect(0.013, 0.0071, 4321)
