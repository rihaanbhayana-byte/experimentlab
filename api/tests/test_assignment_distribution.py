"""Allocation distribution: simulated units must split as configured (phase 2 exit criterion).

Simulated unit ids only; nothing here is real-user data.
"""

from __future__ import annotations

import uuid
from collections import Counter

import numpy as np
import pytest
from scipy.stats import chi2_contingency, chisquare

from assignment import BUCKETS, assign, bucket
from scripts.generate_assignment_vectors import CONFIGS
from stats.trust import srm_check
from tests.simulation import report

pytestmark = pytest.mark.simulation

N_UNITS = 200_000
SALT = "distribution-check-1"


def _sequential_ids(n: int) -> list[str]:
    return [f"user-{i}" for i in range(n)]


def _uuid_ids(n: int) -> list[str]:
    return [str(uuid.uuid5(uuid.NAMESPACE_DNS, f"unit-{i}")) for i in range(n)]


@pytest.mark.parametrize("config_name", sorted(CONFIGS))
@pytest.mark.parametrize("id_kind", ["sequential", "uuid"])
def test_allocation_passes_srm(config_name: str, id_kind: str) -> None:
    variants = CONFIGS[config_name]
    ids = _sequential_ids(N_UNITS) if id_kind == "sequential" else _uuid_ids(N_UNITS)
    counts = Counter(assign(SALT, variants, uid) for uid in ids)
    observed = [counts[v["key"]] for v in variants]
    result = srm_check(observed, [v["weight"] for v in variants])
    report(f"SRM p-value, {config_name}, {id_kind} ids", result.details["p_value"])
    assert result.status == "pass", result.message
    assert sum(observed) == N_UNITS


def test_buckets_uniform() -> None:
    buckets = np.array([bucket(SALT, uid) for uid in _sequential_ids(500_000)])
    counts = np.bincount(buckets, minlength=BUCKETS)
    p = float(chisquare(counts).pvalue)
    report("bucket uniformity chi-square p (500k units, 10000 buckets)", p)
    assert p > 0.001


def test_assignments_independent_across_experiments() -> None:
    """Different salts must give unrelated splits, so experiments don't confound each other."""
    two_way = CONFIGS["two_way_50_50"]
    ids = _sequential_ids(N_UNITS)
    a = [assign("experiment-a", two_way, uid) == "treatment" for uid in ids]
    b = [assign("experiment-b", two_way, uid) == "treatment" for uid in ids]
    table = np.zeros((2, 2), dtype=int)
    for x, y in zip(a, b, strict=True):
        table[int(x), int(y)] += 1
    p = float(chi2_contingency(table).pvalue)
    report("cross-experiment independence p (2x2 contingency)", p)
    assert p > 0.001
