"""Deterministic variant assignment, shared spec with the TypeScript SDK (`/sdk`).

Algorithm (see docs/assignment.md and docs/decisions.md D-008):

    input   = UTF-8 bytes of  salt + ":" + unit_id
    digest  = SHA-256(input)
    bucket  = big-endian uint32 of digest[0:4]  mod 10000
    variant = first variant whose cumulative weight (basis points) exceeds bucket

Validation order (both languages): salt, then variants, then unit_id.

Pure: no network, filesystem, clock or randomness. Python and TypeScript are tested
against the same vectors in testdata/assignment_vectors.json.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

BUCKETS = 10_000
MAX_UNIT_ID_BYTES = 1024
MAX_VARIANTS = 20
SALT_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
VARIANT_KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

ErrorCode = Literal["invalid_salt", "invalid_unit_id", "invalid_variants"]


class AssignmentError(ValueError):
    """Invalid assignment input. `code` matches the TypeScript SDK's error codes."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code: ErrorCode = code


@dataclass(frozen=True)
class Variant:
    key: str
    weight: int  # basis points; all weights in an experiment sum to BUCKETS


def validate_salt(salt: object) -> str:
    if not isinstance(salt, str) or not SALT_PATTERN.fullmatch(salt):
        raise AssignmentError("invalid_salt", "salt must match [A-Za-z0-9_-]{1,64}")
    return salt


def encode_unit_id(unit_id: object) -> bytes:
    if not isinstance(unit_id, str):
        raise AssignmentError("invalid_unit_id", "unit_id must be a string")
    try:
        encoded = unit_id.encode("utf-8")
    except UnicodeEncodeError:
        raise AssignmentError(
            "invalid_unit_id", "unit_id must be valid Unicode (no lone surrogates)"
        ) from None
    if not 1 <= len(encoded) <= MAX_UNIT_ID_BYTES:
        raise AssignmentError(
            "invalid_unit_id", f"unit_id must be 1 to {MAX_UNIT_ID_BYTES} bytes of UTF-8"
        )
    return encoded


def validate_variants(variants: Sequence[Variant | Mapping[str, object]]) -> tuple[Variant, ...]:
    """Validate an ordered variant list. The first variant is the control."""
    if isinstance(variants, str | bytes) or not isinstance(variants, Sequence):
        raise AssignmentError("invalid_variants", "variants must be a list")
    if not 2 <= len(variants) <= MAX_VARIANTS:
        raise AssignmentError("invalid_variants", f"need 2 to {MAX_VARIANTS} variants")
    out: list[Variant] = []
    for v in variants:
        if isinstance(v, Variant):
            key, weight = v.key, v.weight
        elif isinstance(v, Mapping):
            key, weight = v.get("key"), v.get("weight")
        else:
            raise AssignmentError("invalid_variants", "each variant must have a key and weight")
        if not isinstance(key, str) or not VARIANT_KEY_PATTERN.fullmatch(key):
            raise AssignmentError(
                "invalid_variants", "variant key must match [a-z0-9][a-z0-9_-]{0,63}"
            )
        # bool is a subclass of int in Python; reject it explicitly (TS rejects booleans too).
        if isinstance(weight, bool) or not isinstance(weight, int) or weight <= 0:
            raise AssignmentError("invalid_variants", "variant weight must be a positive integer")
        out.append(Variant(key, weight))
    if len({v.key for v in out}) != len(out):
        raise AssignmentError("invalid_variants", "variant keys must be unique")
    if sum(v.weight for v in out) != BUCKETS:
        raise AssignmentError("invalid_variants", f"variant weights must sum to {BUCKETS}")
    return tuple(out)


def hash_input(salt: str, unit_id: str) -> bytes:
    return validate_salt(salt).encode("ascii") + b":" + encode_unit_id(unit_id)


def bucket(salt: str, unit_id: str) -> int:
    """Bucket in [0, BUCKETS) for a unit within an experiment."""
    digest = hashlib.sha256(hash_input(salt, unit_id)).digest()
    return int.from_bytes(digest[:4], "big") % BUCKETS


def assign(salt: str, variants: Sequence[Variant | Mapping[str, object]], unit_id: str) -> str:
    """Variant key for `unit_id`. Same inputs always give the same variant."""
    validate_salt(salt)
    checked = validate_variants(variants)
    b = bucket(salt, unit_id)
    cumulative = 0
    for v in checked:
        cumulative += v.weight
        if b < cumulative:
            return v.key
    raise AssertionError("unreachable: weights sum to BUCKETS")  # pragma: no cover


__all__ = [
    "BUCKETS",
    "MAX_UNIT_ID_BYTES",
    "MAX_VARIANTS",
    "AssignmentError",
    "Variant",
    "assign",
    "bucket",
    "encode_unit_id",
    "hash_input",
    "validate_salt",
    "validate_variants",
]
