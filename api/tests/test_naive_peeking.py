"""False-positive rate of a naive fixed-horizon test checked at every look (Playground).

Reference values: the overall type I error of repeated two-sided tests at nominal 5% on
accumulating data with K equally spaced looks, from Armitage, McPherson & Rowe (1969),
"Repeated significance tests on accumulating data", JRSS A 132(2), Table 2, as reprinted
in Pocock (1977), Biometrika 64(2): K=2 0.083, K=3 0.107, K=4 0.126, K=5 0.142,
K=10 0.193, K=20 0.248.
"""

from __future__ import annotations

import itertools

import numpy as np
import pytest
from scipy.stats import norm

from stats.sequential import naive_peeking_false_positive_rate as fpr


@pytest.mark.parametrize(
    ("k", "expected"),
    [(2, 0.083), (3, 0.107), (4, 0.126), (5, 0.142), (10, 0.193), (20, 0.248)],
)
def test_armitage_mcpherson_rowe_reference_values(k: int, expected: float) -> None:
    looks = [1000 * (i + 1) for i in range(k)]
    assert fpr(looks, 0.05) == pytest.approx(expected, abs=0.0015)


def test_one_look_is_exactly_alpha() -> None:
    assert fpr([5000], 0.05) == pytest.approx(0.05, abs=1e-9)
    assert fpr([5000], 0.01) == pytest.approx(0.01, abs=1e-9)


def test_only_the_ratios_of_look_sizes_matter() -> None:
    assert fpr([10, 20, 30], 0.05) == pytest.approx(fpr([1000, 2000, 3000], 0.05), abs=1e-9)


def test_order_and_repeats_do_not_matter() -> None:
    # Looking twice at the same data is the same test twice: it adds no risk.
    assert fpr([3000, 1000, 2000, 2000], 0.05) == pytest.approx(fpr([1000, 2000, 3000], 0.05))


def test_nearly_independent_looks_approach_the_independent_bound() -> None:
    # A first look at 0.01% of the data is almost independent of the final one.
    assert fpr([1, 10_000], 0.05) == pytest.approx(1 - 0.95**2, abs=0.002)


def test_more_looks_never_lower_the_risk() -> None:
    rates = [fpr([500 * (i + 1) for i in range(k)], 0.05) for k in range(1, 9)]
    assert all(a < b for a, b in itertools.pairwise(rates))


def test_matches_a_seeded_monte_carlo_of_unequal_looks() -> None:
    looks = np.array([300, 800, 1500, 2600, 4000])
    rng = np.random.default_rng(20261130)
    paths = 200_000
    steps = rng.standard_normal((paths, len(looks))) * np.sqrt(np.diff(looks, prepend=0))
    z = np.cumsum(steps, axis=1) / np.sqrt(looks)
    sim = float(np.mean(np.any(np.abs(z) > norm.ppf(0.975), axis=1)))
    se = np.sqrt(sim * (1 - sim) / paths)
    assert fpr(looks.tolist(), 0.05) == pytest.approx(sim, abs=4 * se)


def test_deterministic() -> None:
    looks = [700, 1400, 2900, 4100]
    assert fpr(looks, 0.05) == fpr(looks, 0.05)


@pytest.mark.parametrize("bad", [[], [0, 100], [-5], [1.5]])
def test_invalid_looks(bad: list[float]) -> None:
    with pytest.raises(ValueError):
        fpr(bad, 0.05)  # type: ignore[arg-type]


def test_invalid_alpha() -> None:
    with pytest.raises(ValueError):
        fpr([100], 1.0)


def test_looks_a_hair_apart_count_once() -> None:
    assert fpr([100_000, 100_001], 0.05) == pytest.approx(0.05, abs=1e-6)
    with pytest.raises(ValueError):
        fpr([True], 0.05)  # type: ignore[list-item]
