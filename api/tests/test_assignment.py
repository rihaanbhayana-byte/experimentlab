import hashlib

import pytest

from assignment import (
    BUCKETS,
    AssignmentError,
    Variant,
    assign,
    bucket,
    encode_unit_id,
    hash_input,
    validate_variants,
)

TWO_WAY = [Variant("control", 5000), Variant("treatment", 5000)]


def test_bucket_hand_computed_from_hashlib() -> None:
    digest = hashlib.sha256(b"my-salt:user-42").digest()
    expected = int.from_bytes(digest[:4], "big") % 10_000
    assert bucket("my-salt", "user-42") == expected
    assert hash_input("my-salt", "user-42") == b"my-salt:user-42"


def test_bucket_range_and_determinism() -> None:
    for i in range(2000):
        b = bucket("salt", f"u{i}")
        assert 0 <= b < BUCKETS
        assert b == bucket("salt", f"u{i}")


def test_salt_changes_assignment() -> None:
    a = [bucket("salt-a", f"u{i}") for i in range(200)]
    b = [bucket("salt-b", f"u{i}") for i in range(200)]
    assert a != b


def test_unicode_not_normalized() -> None:
    # Precomposed and combining forms are different bytes and are hashed as given.
    assert encode_unit_id("é") != encode_unit_id("é")


def test_cumulative_ranges() -> None:
    variants = [Variant("a", 1000), Variant("b", 2000), Variant("c", 7000)]
    # find units on each side of the boundaries by brute force
    seen: dict[int, str] = {}
    i = 0
    while not {999, 1000, 2999, 3000} <= seen.keys():
        uid = f"x{i}"
        seen.setdefault(bucket("s", uid), uid)
        i += 1
    assert assign("s", variants, seen[999]) == "a"
    assert assign("s", variants, seen[1000]) == "b"
    assert assign("s", variants, seen[2999]) == "b"
    assert assign("s", variants, seen[3000]) == "c"


def test_accepts_mappings_and_variants() -> None:
    as_dicts = [{"key": "control", "weight": 5000}, {"key": "treatment", "weight": 5000}]
    assert assign("s", as_dicts, "u1") == assign("s", TWO_WAY, "u1")
    assert validate_variants(as_dicts) == tuple(TWO_WAY)


def test_error_codes() -> None:
    with pytest.raises(AssignmentError) as e:
        assign("bad salt", TWO_WAY, "u")
    assert e.value.code == "invalid_salt"
    with pytest.raises(AssignmentError) as e:
        assign("s", TWO_WAY[:1], "u")
    assert e.value.code == "invalid_variants"
    with pytest.raises(AssignmentError) as e:
        assign("s", TWO_WAY, "")
    assert e.value.code == "invalid_unit_id"
    assert isinstance(e.value, ValueError)


def test_variants_must_be_list_of_objects() -> None:
    with pytest.raises(AssignmentError):
        validate_variants("ab")  # type: ignore[arg-type]
    with pytest.raises(AssignmentError):
        validate_variants([1, 2])  # type: ignore[list-item]
