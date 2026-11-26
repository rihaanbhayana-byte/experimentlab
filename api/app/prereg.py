"""Canonical form and hashing of locked pre-registrations and amendments (D-010).

The canonical form is JSON with sorted keys, no whitespace, UTF-8 (non-ASCII kept as-is),
and no NaN/Infinity. The database re-computes SHA-256 over the same UTF-8 text when a
pre-registration is locked or amended, so the hash is verified in two places.

Amendments form a hash chain:  sha256_n = SHA-256(sha256_{n-1} + "\\n" + canonical_n),
where sha256_0 is the hash of the original locked document.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from typing import Any

from app.planning import PlannedSampleSize
from app.schemas import PreRegistration
from assignment import Variant

SCHEMA_VERSION = 1


def canonical_json(obj: Any) -> str:
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def chain_sha256(previous_sha256: str, canonical: str) -> str:
    return sha256_hex(previous_sha256 + "\n" + canonical)


def experiment_section(key: str, salt: str, variants: Sequence[Variant]) -> dict[str, Any]:
    return {
        "key": key,
        "salt": salt,
        "variants": [{"key": v.key, "weight": v.weight} for v in variants],
    }


def locked_document(
    experiment: dict[str, Any], prereg: PreRegistration, plan: PlannedSampleSize
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "experiment": experiment,
        "preregistration": prereg.model_dump(mode="json"),
        "planned_sample_size": plan.to_dict(),
    }


def amendment_document(
    seq: int,
    reason: str,
    experiment: dict[str, Any],
    prereg: PreRegistration,
    plan: PlannedSampleSize,
) -> dict[str, Any]:
    return {
        **locked_document(experiment, prereg, plan),
        "amendment": {"seq": seq, "reason": reason},
    }


def verify_chain(
    lock_canonical: str, lock_sha256: str, amendments: Sequence[tuple[str, str, str]]
) -> bool:
    """Check the locked hash and every link. `amendments` is (canonical, sha256, previous)."""
    if sha256_hex(lock_canonical) != lock_sha256:
        return False
    previous = lock_sha256
    for canonical, sha, prev in amendments:
        if prev != previous or chain_sha256(prev, canonical) != sha:
            return False
        previous = sha
    return True
