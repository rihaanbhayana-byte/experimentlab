import numpy as np
import pytest

from stats.quantiles import bootstrap_quantile_diff, latency_summary

RNG = np.random.default_rng(7)
CONTROL = RNG.lognormal(mean=5.0, sigma=0.5, size=800)
TREATMENT = RNG.lognormal(mean=5.1, sigma=0.5, size=750)


def test_point_estimates_match_numpy() -> None:
    r = bootstrap_quantile_diff(CONTROL, TREATMENT, 0.95, seed=1, n_resamples=200)
    qc = float(np.quantile(CONTROL, 0.95, method="linear"))
    qt = float(np.quantile(TREATMENT, 0.95, method="linear"))
    assert r.quantile_control == qc
    assert r.quantile_treatment == qt
    assert r.diff == pytest.approx(qt - qc)
    assert r.relative_diff == pytest.approx(qt / qc - 1)
    assert r.ci[0] < r.diff < r.ci[1]


def test_same_seed_bitwise_identical() -> None:
    a = bootstrap_quantile_diff(CONTROL, TREATMENT, 0.5, seed=42, n_resamples=500)
    b = bootstrap_quantile_diff(CONTROL, TREATMENT, 0.5, seed=42, n_resamples=500)
    assert a == b
    c = bootstrap_quantile_diff(CONTROL, TREATMENT, 0.5, seed=43, n_resamples=500)
    assert c.ci != a.ci


def test_chunking_does_not_change_results() -> None:
    a = bootstrap_quantile_diff(CONTROL, TREATMENT, 0.5, seed=3, n_resamples=300)
    b = bootstrap_quantile_diff(
        CONTROL, TREATMENT, 0.5, seed=3, n_resamples=300, _max_chunk_elements=1000
    )
    assert a == b


def test_constant_data_degenerate_ci() -> None:
    r = bootstrap_quantile_diff(np.full(50, 100.0), np.full(60, 100.0), 0.95, seed=0)
    assert r.diff == 0.0
    assert r.ci == (0.0, 0.0)
    assert r.p_value == 1.0


def test_clear_difference_small_p() -> None:
    r = bootstrap_quantile_diff(CONTROL, CONTROL * 1.5, 0.5, seed=0, n_resamples=999)
    assert r.p_value == pytest.approx(2 / 1000)
    assert r.ci[0] > 0


def test_relative_diff_none_when_control_quantile_zero() -> None:
    r = bootstrap_quantile_diff(np.zeros(20), np.ones(20), 0.5, seed=0, n_resamples=50)
    assert r.relative_diff is None


def _clustered(rng: np.random.Generator, n_users: int) -> tuple[np.ndarray, np.ndarray]:
    """Requests per user share a strong user-level latency offset."""
    sizes = rng.integers(1, 30, n_users)
    user_effect = rng.normal(0, 1.0, n_users)
    clusters = np.repeat(np.arange(n_users), sizes)
    values = 5.0 + np.repeat(user_effect, sizes) + rng.normal(0, 0.2, sizes.sum())
    return values, clusters


def test_cluster_ci_wider_than_iid_with_correlation() -> None:
    rng = np.random.default_rng(11)
    vc, cc = _clustered(rng, 150)
    vt, ct = _clustered(rng, 150)
    iid = bootstrap_quantile_diff(vc, vt, 0.5, seed=5, n_resamples=500)
    clu = bootstrap_quantile_diff(
        vc, vt, 0.5, seed=5, n_resamples=500, control_clusters=cc, treatment_clusters=ct
    )
    assert clu.clustered and not iid.clustered
    assert iid.diff == clu.diff
    assert (clu.ci[1] - clu.ci[0]) > 2 * (iid.ci[1] - iid.ci[0])


def test_cluster_ids_need_not_be_sorted_or_contiguous() -> None:
    rng = np.random.default_rng(2)
    vc, cc = _clustered(rng, 40)
    vt, ct = _clustered(rng, 40)
    perm = rng.permutation(vc.size)
    a = bootstrap_quantile_diff(
        vc, vt, 0.5, seed=1, n_resamples=100, control_clusters=cc * 7 + 3, treatment_clusters=ct
    )
    b = bootstrap_quantile_diff(
        vc[perm],
        vt,
        0.5,
        seed=1,
        n_resamples=100,
        control_clusters=(cc * 7 + 3)[perm],
        treatment_clusters=ct,
    )
    assert a.quantile_control == b.quantile_control
    assert a.ci == b.ci


def test_latency_summary_matches_single_calls_for_first_quantile() -> None:
    summary = latency_summary(CONTROL, TREATMENT, seed=9, n_resamples=300)
    assert [r.q for r in summary] == [0.5, 0.95, 0.99]
    for r in summary:
        assert r.quantile_control == float(np.quantile(CONTROL, r.q))
    single = bootstrap_quantile_diff(CONTROL, TREATMENT, 0.5, seed=9, n_resamples=300)
    assert summary[0] == single


def test_to_dict() -> None:
    d = bootstrap_quantile_diff(CONTROL, TREATMENT, 0.5, seed=1, n_resamples=50).to_dict()
    assert d["seed"] == 1
    assert d["n_resamples"] == 50


@pytest.mark.parametrize(
    "kwargs",
    [
        {"q": 0.0},
        {"q": 1.0},
        {"control": []},
        {"treatment": [1.0, float("nan")]},
        {"n_resamples": 0},
        {"alpha": 0.0},
        {"control_clusters": [1, 2]},
        {"control": [1.0, 2.0], "control_clusters": [1, 1]},
    ],
)
def test_invalid_inputs(kwargs: dict[str, object]) -> None:
    base: dict[str, object] = {
        "control": CONTROL[:20],
        "treatment": TREATMENT[:20],
        "q": 0.5,
        "seed": 0,
        "n_resamples": 10,
    }
    base.update(kwargs)
    with pytest.raises(ValueError):
        bootstrap_quantile_diff(**base)  # type: ignore[arg-type]


def test_latency_summary_rejects_empty_qs() -> None:
    with pytest.raises(ValueError):
        latency_summary(CONTROL, TREATMENT, seed=0, qs=())
