"""Multiple-comparison corrections for secondary metrics."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

from stats._types import Serializable
from stats._validation import check_alpha


@dataclass(frozen=True)
class MultipleTestResult(Serializable):
    method: Literal["holm", "benjamini_hochberg"]
    adjusted: tuple[float, ...]  # same order as the input
    reject: tuple[bool, ...]
    alpha: float


def _validate(pvalues: Sequence[float]) -> np.ndarray:
    p = np.asarray(pvalues, dtype=np.float64).reshape(-1)
    if p.size and (np.any(~np.isfinite(p)) or np.any(p < 0.0) or np.any(p > 1.0)):
        raise ValueError("p-values must be finite and in [0, 1]")
    return p


def holm(pvalues: Sequence[float], alpha: float = 0.05) -> MultipleTestResult:
    """Holm step-down correction; controls the family-wise error rate."""
    alpha = check_alpha(alpha)
    p = _validate(pvalues)
    m = p.size
    order = np.argsort(p, kind="stable")
    scaled = (m - np.arange(m)) * p[order]
    adj_sorted = np.minimum(np.maximum.accumulate(scaled), 1.0)
    adjusted = np.empty(m)
    adjusted[order] = adj_sorted
    return MultipleTestResult(
        "holm",
        tuple(float(x) for x in adjusted),
        tuple(bool(x <= alpha) for x in adjusted),
        alpha,
    )


def benjamini_hochberg(pvalues: Sequence[float], alpha: float = 0.05) -> MultipleTestResult:
    """Benjamini-Hochberg step-up correction; controls the false discovery rate."""
    alpha = check_alpha(alpha)
    p = _validate(pvalues)
    m = p.size
    order = np.argsort(p, kind="stable")
    scaled = p[order] * m / np.arange(1, m + 1)
    adj_sorted = np.minimum(np.minimum.accumulate(scaled[::-1])[::-1], 1.0)
    adjusted = np.empty(m)
    adjusted[order] = adj_sorted
    return MultipleTestResult(
        "benjamini_hochberg",
        tuple(float(x) for x in adjusted),
        tuple(bool(x <= alpha) for x in adjusted),
        alpha,
    )
