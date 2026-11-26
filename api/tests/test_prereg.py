"""Canonical hashing, schema validation and sample-size planning (no database)."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

import pytest
from pydantic import ValidationError

from app.planning import plan_sample_size
from app.prereg import (
    amendment_document,
    canonical_json,
    chain_sha256,
    experiment_section,
    locked_document,
    sha256_hex,
    verify_chain,
)
from app.schemas import AmendmentCreate, ExperimentCreate, PreRegistration
from assignment import Variant
from stats.power import power_proportions, sample_size_means, sample_size_proportions
from tests import factories

TWO_WAY = (Variant("control", 5000), Variant("treatment", 5000))

# --- canonical form and hashing --------------------------------------------------------


def test_canonical_json_reference() -> None:
    assert canonical_json({"b": 1, "a": [1.5, "é"], "c": None}) == '{"a":[1.5,"é"],"b":1,"c":null}'


def test_canonical_json_rejects_nan() -> None:
    with pytest.raises(ValueError):
        canonical_json({"x": float("nan")})


def test_sha256_nist_reference() -> None:
    assert sha256_hex("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_chain_hash_definition() -> None:
    prev = "0" * 64
    assert chain_sha256(prev, "doc") == hashlib.sha256(f"{prev}\ndoc".encode()).hexdigest()


def test_canonical_form_ignores_input_key_order() -> None:
    a = PreRegistration.model_validate(factories.prereg())
    reordered = dict(reversed(list(factories.prereg().items())))
    b = PreRegistration.model_validate(reordered)
    plan = plan_sample_size(a, TWO_WAY)
    exp = experiment_section("k", "s", TWO_WAY)
    assert canonical_json(locked_document(exp, a, plan)) == canonical_json(
        locked_document(exp, b, plan)
    )


def test_locked_document_shape() -> None:
    p = PreRegistration.model_validate(factories.prereg())
    doc = locked_document(experiment_section("k", "salt", TWO_WAY), p, plan_sample_size(p, TWO_WAY))
    assert set(doc) == {"schema_version", "experiment", "preregistration", "planned_sample_size"}
    assert doc["experiment"] == {
        "key": "k",
        "salt": "salt",
        "variants": [{"key": "control", "weight": 5000}, {"key": "treatment", "weight": 5000}],
    }
    assert json.loads(canonical_json(doc)) == doc
    amend = amendment_document(1, "why", doc["experiment"], p, plan_sample_size(p, TWO_WAY))
    assert amend["amendment"] == {"seq": 1, "reason": "why"}


def test_verify_chain() -> None:
    lock_c = "locked"
    lock_s = sha256_hex(lock_c)
    a1 = ("a1", chain_sha256(lock_s, "a1"), lock_s)
    a2 = ("a2", chain_sha256(a1[1], "a2"), a1[1])
    assert verify_chain(lock_c, lock_s, [])
    assert verify_chain(lock_c, lock_s, [a1, a2])
    assert not verify_chain("tampered", lock_s, [a1, a2])
    assert not verify_chain(lock_c, lock_s, [a2])  # missing link
    assert not verify_chain(lock_c, lock_s, [("a1-edited", a1[1], a1[2])])


# --- schema validation -----------------------------------------------------------------


def _metric(**kw: Any) -> dict[str, Any]:
    return {"key": "signup", "type": "proportion", "direction": "increase", "baseline": 0.1, **kw}


@pytest.mark.parametrize(
    ("label", "overrides"),
    [
        ("mde sign vs direction", {"mde": -0.02}),
        ("zero mde", {"mde": 0.0}),
        ("baseline + mde above 1", {"primary_metric": _metric(baseline=0.99)}),
        ("proportion without baseline", {"primary_metric": _metric(baseline=None)}),
        ("mean without sigma", {"primary_metric": {"key": "m", "type": "mean", "direction": "increase"}}),
        ("baseline on a mean", {"primary_metric": {"key": "m", "type": "mean", "direction": "increase", "sigma": 1, "baseline": 0.1}}),
        ("sigma on a proportion", {"primary_metric": _metric(sigma=1.0)}),
        ("non-positive sigma", {"primary_metric": {"key": "m", "type": "mean", "direction": "increase", "sigma": 0}}),
        ("baseline out of range", {"primary_metric": _metric(baseline=1.5)}),
        ("ratio without planned units", {"primary_metric": {"key": "r", "type": "ratio", "direction": "decrease"}, "mde": -0.01}),
        ("planned units for a proportion", {"planned_total_units": 1000}),
        ("quantile metric without quantile", {"primary_metric": {"key": "q", "type": "quantile", "direction": "decrease"}, "mde": -5.0, "planned_total_units": 10}),
        ("quantile on a non-quantile metric", {"primary_metric": _metric(quantile=0.5)}),
        ("duplicate metric keys", {"secondary_metrics": [{"key": "signup", "type": "mean", "direction": "increase"}]}),
        ("unknown field", {"surprise": True}),
        ("alpha out of range", {"alpha": 0.6}),
        ("blank hypothesis", {"hypothesis": "   "}),
        ("NUL in text", {"hypothesis": "a\x00b"}),
        ("lone surrogate in text", {"decision_rule": "ship \ud800"}),
        ("NaN mde", {"mde": float("nan")}),
        ("guardrail quantile missing", {"guardrails": [{"metric_key": "lat", "type": "quantile", "worse_direction": "increase", "max_degradation": 1.0}]}),
        ("guardrail non-positive degradation", {"guardrails": [{"metric_key": "lat", "type": "mean", "worse_direction": "increase", "max_degradation": 0}]}),
    ],
)  # fmt: skip
def test_invalid_preregistrations(label: str, overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        PreRegistration.model_validate(factories.prereg(**overrides))


def test_valid_ratio_and_quantile_preregistrations() -> None:
    ratio = PreRegistration.model_validate(
        factories.prereg(
            primary_metric={"key": "cost_per_success", "type": "ratio", "direction": "decrease"},
            mde=-0.001,
            planned_total_units=20000,
        )
    )
    assert ratio.planned_total_units == 20000
    q = PreRegistration.model_validate(
        factories.prereg(
            primary_metric={"key": "latency", "type": "quantile", "direction": "decrease", "quantile": 0.95},
            mde=-50.0,
            planned_total_units=5000,
        )
    )  # fmt: skip
    assert q.primary_metric.quantile == 0.95


@pytest.mark.parametrize(
    "variants",
    [
        [{"key": "a", "weight": 10000}],
        [{"key": "a", "weight": 5000}, {"key": "b", "weight": 4000}],
        [{"key": "a", "weight": True}, {"key": "b", "weight": 9999}],
        [{"key": "a", "weight": "5000"}, {"key": "b", "weight": 5000}],
        [{"key": "Bad", "weight": 5000}, {"key": "b", "weight": 5000}],
    ],
)
def test_invalid_experiment_variants(variants: list[dict[str, Any]]) -> None:
    with pytest.raises(ValidationError):
        ExperimentCreate.model_validate(factories.experiment(variants=variants))


def test_invalid_experiment_key_and_amendment_reason() -> None:
    with pytest.raises(ValidationError):
        ExperimentCreate.model_validate(factories.experiment(key="Bad Key"))
    with pytest.raises(ValidationError):
        AmendmentCreate.model_validate({"reason": " ", "preregistration": factories.prereg()})


# --- sample-size planning --------------------------------------------------------------


def test_plan_two_way_proportion_matches_stats_engine() -> None:
    p = PreRegistration.model_validate(factories.prereg())
    plan = plan_sample_size(p, TWO_WAY)
    assert sample_size_proportions(0.10, 0.02).n_control == 3841
    assert plan.method == "computed"
    assert plan.total_units == 7682
    assert plan.per_variant == {"control": 3841, "treatment": 3841}
    assert plan.control_variant == "control"


def test_plan_two_way_mean() -> None:
    p = PreRegistration.model_validate(
        factories.prereg(
            primary_metric={"key": "m", "type": "mean", "direction": "increase", "sigma": 1.0},
            mde=0.2,
        )
    )
    plan = plan_sample_size(p, TWO_WAY)
    assert plan.total_units == 2 * sample_size_means(1.0, 0.2).n_control == 786


@pytest.mark.parametrize(
    "variants",
    [
        (Variant("control", 2000), Variant("treatment", 8000)),
        (Variant("control", 8000), Variant("treatment", 2000)),
        (Variant("control", 3334), Variant("b", 3333), Variant("c", 3333)),
        (Variant("control", 5000), Variant("b", 1000), Variant("c", 4000)),
    ],
)
def test_plan_powers_every_comparison(variants: tuple[Variant, ...]) -> None:
    p = PreRegistration.model_validate(factories.prereg())
    plan = plan_sample_size(p, variants)
    n_c = plan.per_variant["control"]
    for t in variants[1:]:
        assert power_proportions(n_c, plan.per_variant[t.key], 0.10, 0.12) >= 0.80
    assert plan.per_variant == {
        v.key: math.ceil(plan.total_units * v.weight / 10000) for v in variants
    }


def test_plan_provided_for_ratio() -> None:
    p = PreRegistration.model_validate(
        factories.prereg(
            primary_metric={"key": "cps", "type": "ratio", "direction": "decrease"},
            mde=-0.001,
            planned_total_units=9001,
        )
    )
    plan = plan_sample_size(p, TWO_WAY)
    assert plan.method == "provided"
    assert plan.total_units == 9001
    assert plan.per_variant == {"control": 4501, "treatment": 4501}
