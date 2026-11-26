"""Bootstrap inference for quantile metrics (latency p50/p95/p99).

Latency is measured per request, but users are the randomization unit and requests from
one user are correlated. Pass `*_clusters` (the user id of each request) to resample users
instead of requests; otherwise CIs are too narrow. See docs/decisions.md D-005.

Determinism: all randomness comes from `np.random.default_rng(seed)`. Control resamples
are drawn before treatment resamples, in fixed-size chunks, so results depend only on the
inputs and the seed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray

from stats._types import Serializable
from stats._validation import as_float_array, check_alpha, check_int, check_open_unit

_MAX_CHUNK_ELEMENTS = 2_000_000


@dataclass(frozen=True)
class QuantileDiffResult(Serializable):
    q: float
    quantile_control: float
    quantile_treatment: float
    diff: float  # treatment - control
    relative_diff: float | None  # None when the control quantile is 0
    ci: tuple[float, float]  # percentile bootstrap CI for diff
    p_value: float  # two-sided bootstrap p-value for diff == 0
    alpha: float
    n_resamples: int
    seed: int
    clustered: bool


@dataclass(frozen=True)
class _Arm:
    values: NDArray[np.float64]  # sorted by cluster when clustered
    starts: NDArray[np.int64] | None  # cluster start offsets into `values`
    lengths: NDArray[np.int64] | None


def _prepare_arm(name: str, values: ArrayLike, clusters: ArrayLike | None) -> _Arm:
    arr = as_float_array(name, values, min_size=1)
    if clusters is None:
        return _Arm(arr, None, None)
    ids = np.asarray(clusters).reshape(-1)
    if ids.size != arr.size:
        raise ValueError(f"{name}_clusters must have one id per value ({ids.size} != {arr.size})")
    order = np.argsort(ids, kind="stable")
    _, starts, lengths = np.unique(ids[order], return_index=True, return_counts=True)
    if starts.size < 2:
        raise ValueError(f"{name} needs at least 2 clusters for a cluster bootstrap")
    return _Arm(arr[order], starts.astype(np.int64), lengths.astype(np.int64))


def _bootstrap_quantiles(
    rng: np.random.Generator,
    arm: _Arm,
    qs: NDArray[np.float64],
    n_resamples: int,
    max_chunk_elements: int,
) -> NDArray[np.float64]:
    """Return shape (len(qs), n_resamples) bootstrap quantiles."""
    out = np.empty((qs.size, n_resamples))
    if arm.starts is None or arm.lengths is None:
        n = arm.values.size
        chunk = max(1, max_chunk_elements // n)
        for lo in range(0, n_resamples, chunk):
            hi = min(lo + chunk, n_resamples)
            idx = rng.integers(0, n, size=(hi - lo, n))
            out[:, lo:hi] = np.quantile(arm.values[idx], qs, axis=1, method="linear")
        return out

    k = arm.starts.size
    for b in range(n_resamples):
        chosen = rng.integers(0, k, size=k)
        lens = arm.lengths[chosen]
        offsets = np.cumsum(lens) - lens
        idx = np.arange(int(lens.sum())) + np.repeat(arm.starts[chosen] - offsets, lens)
        out[:, b] = np.quantile(arm.values[idx], qs, method="linear")
    return out


def _run(
    control: ArrayLike,
    treatment: ArrayLike,
    qs: Sequence[float],
    seed: int,
    n_resamples: int,
    alpha: float,
    control_clusters: ArrayLike | None,
    treatment_clusters: ArrayLike | None,
    max_chunk_elements: int,
) -> tuple[QuantileDiffResult, ...]:
    alpha = check_alpha(alpha)
    seed = check_int("seed", seed)
    n_resamples = check_int("n_resamples", n_resamples, minimum=1)
    if len(qs) == 0:
        raise ValueError("qs must contain at least one quantile")
    q_arr = np.array([check_open_unit("q", q) for q in qs])
    c = _prepare_arm("control", control, control_clusters)
    t = _prepare_arm("treatment", treatment, treatment_clusters)
    clustered = c.starts is not None or t.starts is not None

    rng = np.random.default_rng(seed)
    boot_c = _bootstrap_quantiles(rng, c, q_arr, n_resamples, max_chunk_elements)
    boot_t = _bootstrap_quantiles(rng, t, q_arr, n_resamples, max_chunk_elements)
    point_c = np.quantile(c.values, q_arr, method="linear")
    point_t = np.quantile(t.values, q_arr, method="linear")

    results = []
    for i, q in enumerate(q_arr):
        diffs = boot_t[i] - boot_c[i]
        lo, hi = np.quantile(diffs, [alpha / 2.0, 1.0 - alpha / 2.0], method="linear")
        below = (np.count_nonzero(diffs <= 0.0) + 1) / (n_resamples + 1)
        above = (np.count_nonzero(diffs >= 0.0) + 1) / (n_resamples + 1)
        qc, qt = float(point_c[i]), float(point_t[i])
        results.append(
            QuantileDiffResult(
                q=float(q),
                quantile_control=qc,
                quantile_treatment=qt,
                diff=qt - qc,
                relative_diff=(qt / qc - 1.0) if qc != 0.0 else None,
                ci=(float(lo), float(hi)),
                p_value=float(min(1.0, 2.0 * min(below, above))),
                alpha=alpha,
                n_resamples=n_resamples,
                seed=seed,
                clustered=clustered,
            )
        )
    return tuple(results)


def bootstrap_quantile_diff(
    control: ArrayLike,
    treatment: ArrayLike,
    q: float,
    *,
    seed: int,
    n_resamples: int = 2000,
    alpha: float = 0.05,
    control_clusters: ArrayLike | None = None,
    treatment_clusters: ArrayLike | None = None,
    _max_chunk_elements: int = _MAX_CHUNK_ELEMENTS,
) -> QuantileDiffResult:
    """Percentile-bootstrap CI and p-value for quantile(treatment) - quantile(control)."""
    return _run(
        control,
        treatment,
        [q],
        seed,
        n_resamples,
        alpha,
        control_clusters,
        treatment_clusters,
        _max_chunk_elements,
    )[0]


def latency_summary(
    control: ArrayLike,
    treatment: ArrayLike,
    *,
    seed: int,
    qs: Sequence[float] = (0.5, 0.95, 0.99),
    n_resamples: int = 2000,
    alpha: float = 0.05,
    control_clusters: ArrayLike | None = None,
    treatment_clusters: ArrayLike | None = None,
) -> tuple[QuantileDiffResult, ...]:
    """Bootstrap results for several quantiles from one shared set of resamples."""
    return _run(
        control,
        treatment,
        qs,
        seed,
        n_resamples,
        alpha,
        control_clusters,
        treatment_clusters,
        _MAX_CHUNK_ELEMENTS,
    )
