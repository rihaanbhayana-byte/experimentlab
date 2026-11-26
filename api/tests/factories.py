"""Payload builders for API and database tests. All experiments here are test fixtures."""

from __future__ import annotations

import copy
import uuid
from typing import Any

ADMIN_TOKEN = "test-admin-token-" + "x" * 32
AUTH = {"Authorization": f"Bearer {ADMIN_TOKEN}"}

PREREG: dict[str, Any] = {
    "hypothesis": "An AI-written hero explanation increases sign-up conversion.",
    "primary_metric": {
        "key": "signup",
        "type": "proportion",
        "direction": "increase",
        "baseline": 0.10,
    },
    "secondary_metrics": [{"key": "time_on_page", "type": "mean", "direction": "increase"}],
    "guardrails": [
        {
            "metric_key": "latency_p95",
            "type": "quantile",
            "quantile": 0.95,
            "worse_direction": "increase",
            "max_degradation": 200.0,
        }
    ],
    "mde": 0.02,
    "alpha": 0.05,
    "power": 0.8,
    "analysis_method": "fixed_horizon",
    "multiple_comparison": "holm",
    "decision_rule": "Ship if signup lifts significantly and no guardrail is breached.",
}

VARIANTS = [{"key": "control", "weight": 5000}, {"key": "treatment", "weight": 5000}]


def new_key() -> str:
    return f"t-{uuid.uuid4().hex[:16]}"


def prereg(**overrides: Any) -> dict[str, Any]:
    doc = copy.deepcopy(PREREG)
    doc.update(overrides)
    return doc


def experiment(key: str | None = None, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "key": key or new_key(),
        "name": "Landing hero test",
        "variants": copy.deepcopy(VARIANTS),
        "preregistration": prereg(),
    }
    body.update(overrides)
    return body
