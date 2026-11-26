"""Python side of the cross-language parity contract (sdk/test/vectors.test.ts is the TS side)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from assignment import AssignmentError, assign, bucket, hash_input
from scripts.generate_assignment_vectors import OUTPUT, build_vectors, render

VECTORS: dict[str, Any] = json.loads(OUTPUT.read_text(encoding="ascii"))


def test_vector_file_is_up_to_date() -> None:
    """The committed file must be exactly what the generator produces from current code."""
    assert Path(__file__).resolve().parents[2] / "testdata" / "assignment_vectors.json" == OUTPUT
    assert OUTPUT.read_text(encoding="ascii") == render(build_vectors()), (
        "testdata/assignment_vectors.json is stale: run "
        "`uv run python -m scripts.generate_assignment_vectors` and review the diff"
    )


def test_nist_sha256_anchors() -> None:
    for case in VECTORS["sha256_cases"]:
        assert hashlib.sha256(case["input"].encode()).hexdigest() == case["sha256"]


def test_vector_file_coverage() -> None:
    buckets = {c["bucket"] for c in VECTORS["cases"]}
    assert {0, 4999, 5000, 9999} <= buckets
    lengths = {len(hash_input(c["salt"], c["unit_id"])) for c in VECTORS["cases"]}
    assert {55, 56, 63, 64, 65, 119, 120, 128} <= lengths
    assert any(len(c["unit_id"].encode()) == 1024 for c in VECTORS["cases"])
    assert len(VECTORS["cases"]) > 300
    assert {c["code"] for c in VECTORS["invalid_cases"]} == {
        "invalid_salt",
        "invalid_unit_id",
        "invalid_variants",
    }


@pytest.mark.parametrize(
    "case", VECTORS["cases"], ids=lambda c: f"{c['salt'][:8]}|{c['unit_id'][:20]!r}"
)
def test_valid_case(case: dict[str, Any]) -> None:
    raw = hash_input(case["salt"], case["unit_id"])
    assert hashlib.sha256(raw).hexdigest() == case["sha256"]
    assert bucket(case["salt"], case["unit_id"]) == case["bucket"]
    for name, expected in case["variants"].items():
        assert assign(case["salt"], VECTORS["configs"][name], case["unit_id"]) == expected


@pytest.mark.parametrize("case", VECTORS["invalid_cases"], ids=lambda c: c["name"])
def test_invalid_case(case: dict[str, Any]) -> None:
    with pytest.raises(AssignmentError) as exc:
        assign(case["salt"], case["variants"], case["unit_id"])
    assert exc.value.code == case["code"]
