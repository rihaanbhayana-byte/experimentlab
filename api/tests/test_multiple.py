import numpy as np
import pytest
from statsmodels.stats.multitest import multipletests

from stats.multiple import benjamini_hochberg, holm

# Benjamini & Hochberg (1995), Section 4 example: 15 p-values.
BH_1995 = [
    0.0001, 0.0004, 0.0019, 0.0095, 0.0201, 0.0278, 0.0298, 0.0344,
    0.0459, 0.3240, 0.4262, 0.5719, 0.6528, 0.7590, 1.0000,
]  # fmt: skip


def test_bh_1995_reference_example() -> None:
    bh = benjamini_hochberg(BH_1995, alpha=0.05)
    assert sum(bh.reject) == 4
    assert bh.reject[:4] == (True, True, True, True)
    h = holm(BH_1995, alpha=0.05)
    assert sum(h.reject) == 3


@pytest.mark.parametrize("seed", [0, 1, 2, 3])
def test_matches_statsmodels(seed: int) -> None:
    rng = np.random.default_rng(seed)
    p = np.concatenate([rng.uniform(0, 0.01, 3), rng.uniform(0, 1, 12)])
    rng.shuffle(p)
    for ours, method in ((holm(p), "holm"), (benjamini_hochberg(p), "fdr_bh")):
        reject, adj, _, _ = multipletests(p, alpha=0.05, method=method)
        assert ours.adjusted == pytest.approx(tuple(adj), rel=1e-12)
        assert ours.reject == tuple(bool(x) for x in reject)


def test_original_order_preserved_and_capped() -> None:
    p = [0.9, 0.01, 0.5, 0.02]
    for r in (holm(p), benjamini_hochberg(p)):
        assert len(r.adjusted) == 4
        assert all(0.0 <= a <= 1.0 for a in r.adjusted)
        assert all(a >= raw for a, raw in zip(r.adjusted, p, strict=True))
        # adjusted p-values keep the ranking of raw p-values
        order_raw = np.argsort(p, kind="stable")
        assert list(np.array(r.adjusted)[order_raw]) == sorted(r.adjusted)


def test_empty_and_single() -> None:
    assert holm([]).adjusted == ()
    assert benjamini_hochberg([]).reject == ()
    assert holm([0.03]).adjusted == (0.03,)
    assert benjamini_hochberg([0.03]).reject == (True,)


@pytest.mark.parametrize("bad", [[-0.1], [1.1], [float("nan")]])
def test_invalid_pvalues(bad: list[float]) -> None:
    with pytest.raises(ValueError):
        holm(bad)
    with pytest.raises(ValueError):
        benjamini_hochberg(bad)
