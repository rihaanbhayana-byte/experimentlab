# Assignment specification

How ExperimentLab assigns a unit (a user, visitor or device) to a variant. Every
implementation (Python `api/assignment`, TypeScript `sdk/src/assign.ts`, and any future
SDK) must follow this exactly. Conformance is defined by
[`testdata/assignment_vectors.json`](../testdata/assignment_vectors.json): an
implementation is correct when it reproduces every value in that file.

## Algorithm

```
input   = UTF-8 bytes of   salt + ":" + unit_id
digest  = SHA-256(input)                                  # 32 bytes
bucket  = uint32_big_endian(digest[0..3]) mod 10000       # 0 ≤ bucket < 10000
variant = the first variant, in configured order, whose cumulative weight > bucket
```

**Example:** variants `control: 1000, b: 2000, c: 7000` give cumulative weights 1000, 3000 and 10000.

| Bucket range | Variant |
|---|---|
| 0–999 | `control` |
| 1000–2999 | `b` |
| 3000–9999 | `c` |

Taking a 32-bit value mod 10,000 introduces a bias of about 2 × 10⁻⁶ relative per bucket (2³² = 429,496 × 10,000 + 7,296). That is far below anything an experiment can detect, and the 500,000-unit bucket uniformity test confirms it.

## Inputs and validation

Validate in this order and stop at the first failure: **salt, then variants, then unit id**.

| Input | Rule | Error code |
|---|---|---|
| `salt` | String matching `^[A-Za-z0-9_-]{1,64}$`. It can never contain `:`, so `salt + ":" + unit_id` is unambiguous. The server generates it (16 hex characters) and it never changes. | `invalid_salt` |
| `variants` | 2 to 20 items in order; the first is the control. Each `key` matches `^[a-z0-9][a-z0-9_-]{0,63}$` and is unique. Each `weight` is a positive integer (not a boolean, not a float, not a string). Weights sum to exactly 10,000 basis points. | `invalid_variants` |
| `unit_id` | A string of 1 to 1,024 bytes once encoded as UTF-8. Lone UTF-16 surrogates are rejected; JavaScript's `TextEncoder` would otherwise silently turn them into U+FFFD and disagree with Python. | `invalid_unit_id` |

**Unicode is not normalized.** `"é"` (U+00E9) and `"é"` are different unit ids with different buckets. Callers must pass ids consistently.

## Properties guaranteed by tests

- **Deterministic:** the same salt, variants and unit id always give the same variant, in every language.
- **Calibrated:** across 200,000 simulated units, every allocation in the vector file passes the sample ratio mismatch check, for both sequential and UUID-style ids. Bucket counts over 500,000 units are uniform across all 10,000 buckets.
- **Independent across experiments:** each experiment has its own salt, so assignments in two experiments are statistically independent.
- **Stable after lock:** the salt and variants are part of the locked pre-registration's SHA-256 document. Neither the database nor the API allows them to change, and amendments cannot change them.

## Updating the vectors

The vector file is generated, never hand-edited:

```bash
cd api && uv run python -m scripts.generate_assignment_vectors
```

`tests/test_assignment_vectors.py` fails if the committed file differs from the generator's output. Any change to the algorithm changes the vectors, and both test suites will fail until both implementations agree. Changing the algorithm reassigns every unit, so it must never happen to a running experiment.
