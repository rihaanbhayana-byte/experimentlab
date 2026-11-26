"""Generate testdata/assignment_vectors.json, the shared Python/TypeScript parity file.

Run from /api:  uv run python -m scripts.generate_assignment_vectors

The output is deterministic. `tests/test_assignment_vectors.py` fails if the committed
file differs from what this script produces, so the file can't drift from the code.
Independent anchors: `sha256_cases` are published NIST FIPS 180-2 values, checked by
both languages, so the vectors don't rely on Python alone.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

from assignment import BUCKETS, AssignmentError, assign, bucket, hash_input

OUTPUT = Path(__file__).resolve().parents[2] / "testdata" / "assignment_vectors.json"

NIST_SHA256 = [
    ("", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"),
    ("abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"),
    (
        "abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq",
        "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1",
    ),
]

CONFIGS: dict[str, list[dict[str, Any]]] = {
    "two_way_50_50": [{"key": "control", "weight": 5000}, {"key": "treatment", "weight": 5000}],
    "three_way": [
        {"key": "control", "weight": 3333},
        {"key": "variant-b", "weight": 3333},
        {"key": "variant_c", "weight": 3334},
    ],
    "skewed_10_90": [{"key": "control", "weight": 1000}, {"key": "treatment", "weight": 9000}],
    "tiny_arm": [{"key": "control", "weight": 9999}, {"key": "treatment", "weight": 1}],
    "five_way": [{"key": f"arm-{i}", "weight": 2000} for i in range(5)],
}

SALTS = ["landing-hero-7f3a9c", "A_b-9", "x", "S" * 64]

UNIT_IDS = [
    *(f"user-{i}" for i in range(40)),
    *(str(uuid.uuid5(uuid.NAMESPACE_URL, f"experimentlab-vector-{i}")) for i in range(10)),
    "0", "00", "-1", "1e10", "null", "undefined", "NaN",
    " user-1", "user-1 ", "tab\tid", "new\nline", "quote\"id", "back\\slash", "colon:id",
    "émile", "émile",  # precomposed vs combining: different bytes, not normalized
    "ß", "用户-42", "مستخدم", "🙂", "🙂🙂🙂", "\u00a0nbsp", "\uffff",
    "z" * 1024, "é" * 512,  # exactly the 1024-byte maximum
]  # fmt: skip

# Total SHA-256 input lengths around the 55/56/64-byte block-padding boundaries.
PADDING_LENGTHS = [55, 56, 57, 63, 64, 65, 119, 120, 121, 127, 128, 129]

# Buckets on and next to every cumulative weight boundary in CONFIGS.
BOUNDARY_BUCKETS = [0, 999, 1000, 3332, 3333, 3999, 4000, 4999, 5000, 6665, 6666, 9998, 9999]

INVALID_CASES: list[dict[str, Any]] = [
    {"name": "empty salt", "salt": "", "code": "invalid_salt"},
    {"name": "salt with colon", "salt": "a:b", "code": "invalid_salt"},
    {"name": "salt with space", "salt": "a b", "code": "invalid_salt"},
    {"name": "non-ascii salt", "salt": "sälz", "code": "invalid_salt"},
    {"name": "salt too long", "salt": "S" * 65, "code": "invalid_salt"},
    {"name": "salt not a string", "salt": 42, "code": "invalid_salt"},
    {"name": "empty unit id", "unit_id": "", "code": "invalid_unit_id"},
    {"name": "unit id 1025 bytes", "unit_id": "z" * 1025, "code": "invalid_unit_id"},
    {"name": "unit id 1026 bytes multibyte", "unit_id": "é" * 513, "code": "invalid_unit_id"},
    {"name": "lone high surrogate", "unit_id": "a\ud800b", "code": "invalid_unit_id"},
    {"name": "lone low surrogate", "unit_id": "\udc00", "code": "invalid_unit_id"},
    {"name": "unit id not a string", "unit_id": 12345, "code": "invalid_unit_id"},
    {"name": "unit id null", "unit_id": None, "code": "invalid_unit_id"},
    {"name": "single variant", "variants": [{"key": "a", "weight": 10000}], "code": "invalid_variants"},
    {"name": "no variants", "variants": [], "code": "invalid_variants"},
    {"name": "weights sum 9999", "variants": [{"key": "a", "weight": 5000}, {"key": "b", "weight": 4999}], "code": "invalid_variants"},
    {"name": "weights sum 10001", "variants": [{"key": "a", "weight": 5001}, {"key": "b", "weight": 5000}], "code": "invalid_variants"},
    {"name": "zero weight", "variants": [{"key": "a", "weight": 10000}, {"key": "b", "weight": 0}, {"key": "c", "weight": 0}], "code": "invalid_variants"},
    {"name": "negative weight", "variants": [{"key": "a", "weight": 10001}, {"key": "b", "weight": -1}], "code": "invalid_variants"},
    {"name": "fractional weight", "variants": [{"key": "a", "weight": 5000.5}, {"key": "b", "weight": 4999.5}], "code": "invalid_variants"},
    {"name": "string weight", "variants": [{"key": "a", "weight": "5000"}, {"key": "b", "weight": 5000}], "code": "invalid_variants"},
    {"name": "boolean weight", "variants": [{"key": "a", "weight": True}, {"key": "b", "weight": 9999}], "code": "invalid_variants"},
    {"name": "duplicate keys", "variants": [{"key": "a", "weight": 5000}, {"key": "a", "weight": 5000}], "code": "invalid_variants"},
    {"name": "uppercase key", "variants": [{"key": "Control", "weight": 5000}, {"key": "b", "weight": 5000}], "code": "invalid_variants"},
    {"name": "empty key", "variants": [{"key": "", "weight": 5000}, {"key": "b", "weight": 5000}], "code": "invalid_variants"},
    {"name": "missing weight", "variants": [{"key": "a"}, {"key": "b", "weight": 10000}], "code": "invalid_variants"},
    {"name": "variant not an object", "variants": ["a", "b"], "code": "invalid_variants"},
    {"name": "variants not a list", "variants": {"key": "a", "weight": 10000}, "code": "invalid_variants"},
    {"name": "21 variants", "variants": [{"key": f"v{i}", "weight": 500} for i in range(19)] + [{"key": "v19", "weight": 250}, {"key": "v20", "weight": 250}], "code": "invalid_variants"},
    {"name": "bad salt reported before bad unit id", "salt": "a:b", "unit_id": "", "code": "invalid_salt"},
    {"name": "bad variants reported before bad unit id", "variants": [], "unit_id": "", "code": "invalid_variants"},
]  # fmt: skip

DEFAULTS = {"salt": "valid-salt", "unit_id": "user-1", "variants": CONFIGS["two_way_50_50"]}


def _case(salt: str, unit_id: str) -> dict[str, Any]:
    return {
        "salt": salt,
        "unit_id": unit_id,
        "sha256": hashlib.sha256(hash_input(salt, unit_id)).hexdigest(),
        "bucket": bucket(salt, unit_id),
        "variants": {name: assign(salt, cfg, unit_id) for name, cfg in CONFIGS.items()},
    }


def _boundary_unit_ids(salt: str) -> list[str]:
    wanted = set(BOUNDARY_BUCKETS)
    found: dict[int, str] = {}
    i = 0
    while wanted - found.keys():
        uid = f"boundary-{i}"
        b = bucket(salt, uid)
        if b in wanted and b not in found:
            found[b] = uid
        i += 1
        if i > 2_000_000:  # pragma: no cover - would mean a broken hash
            raise RuntimeError("boundary search did not terminate")
    return [found[b] for b in BOUNDARY_BUCKETS]


def build_vectors() -> dict[str, Any]:
    for text, expected in NIST_SHA256:
        assert hashlib.sha256(text.encode()).hexdigest() == expected

    cases = []
    for salt in SALTS:
        ids = list(UNIT_IDS)
        ids += ["p" * (n - len(salt) - 1) for n in PADDING_LENGTHS if n - len(salt) - 1 >= 1]
        if salt == SALTS[0]:
            ids += _boundary_unit_ids(salt)
        cases += [_case(salt, uid) for uid in ids]

    invalid = []
    for spec in INVALID_CASES:
        case = {**DEFAULTS, **spec}
        try:
            assign(case["salt"], case["variants"], case["unit_id"])
        except AssignmentError as e:
            assert e.code == case["code"], (spec["name"], e.code)
        else:  # pragma: no cover
            raise AssertionError(f"invalid case did not raise: {spec['name']}")
        invalid.append(case)

    return {
        "version": 1,
        "description": (
            "Shared assignment test vectors for ExperimentLab. Python (api/assignment) and "
            "TypeScript (sdk) must reproduce every value. Generated by "
            "api/scripts/generate_assignment_vectors.py; do not edit by hand."
        ),
        "algorithm": {
            "input": "UTF-8 bytes of salt + ':' + unit_id",
            "hash": "SHA-256",
            "bucket": f"big-endian uint32 of digest bytes 0-3, modulo {BUCKETS}",
            "variant": "first variant (in order) whose cumulative weight exceeds the bucket",
            "validation_order": ["salt", "variants", "unit_id"],
        },
        "buckets": BUCKETS,
        "sha256_cases": [{"input": t, "sha256": h} for t, h in NIST_SHA256],
        "configs": CONFIGS,
        "cases": cases,
        "invalid_cases": invalid,
    }


def render(vectors: dict[str, Any]) -> str:
    # ensure_ascii keeps lone surrogates (invalid cases) representable as JSON escapes.
    return json.dumps(vectors, indent=1, ensure_ascii=True) + "\n"


def main() -> None:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(render(build_vectors()), encoding="ascii")
    print(f"wrote {OUTPUT}")


if __name__ == "__main__":
    main()
