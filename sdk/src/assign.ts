/**
 * Deterministic variant assignment, identical to api/assignment (Python).
 *
 *   input   = UTF-8 bytes of  salt + ":" + unitId
 *   digest  = SHA-256(input)
 *   bucket  = big-endian uint32 of digest[0..3]  mod 10000
 *   variant = first variant whose cumulative weight (basis points) exceeds bucket
 *
 * Validation order: salt, then variants, then unitId (same as Python).
 */
import { ExperimentLabError } from "./errors.js";
import { sha256 } from "./sha256.js";

export const BUCKETS = 10_000;
export const MAX_UNIT_ID_BYTES = 1024;
export const MAX_VARIANTS = 20;

const SALT_PATTERN = /^[A-Za-z0-9_-]{1,64}$/;
const VARIANT_KEY_PATTERN = /^[a-z0-9][a-z0-9_-]{0,63}$/;
// A high surrogate not followed by a low one, or a low surrogate not preceded by a high one.
const LONE_SURROGATE = /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/;

const encoder = new TextEncoder();

export interface Variant {
  readonly key: string;
  /** Basis points; all weights in an experiment sum to 10000. */
  readonly weight: number;
}

export function validateSalt(salt: unknown): string {
  if (typeof salt !== "string" || !SALT_PATTERN.test(salt)) {
    throw new ExperimentLabError("invalid_salt", "salt must match [A-Za-z0-9_-]{1,64}");
  }
  return salt;
}

export function encodeUnitId(unitId: unknown): Uint8Array {
  if (typeof unitId !== "string") {
    throw new ExperimentLabError("invalid_unit_id", "unitId must be a string");
  }
  // TextEncoder would silently replace lone surrogates with U+FFFD; Python rejects them.
  if (LONE_SURROGATE.test(unitId)) {
    throw new ExperimentLabError(
      "invalid_unit_id",
      "unitId must be valid Unicode (no lone surrogates)",
    );
  }
  const bytes = encoder.encode(unitId);
  if (bytes.length < 1 || bytes.length > MAX_UNIT_ID_BYTES) {
    throw new ExperimentLabError(
      "invalid_unit_id",
      `unitId must be 1 to ${MAX_UNIT_ID_BYTES} bytes of UTF-8`,
    );
  }
  return bytes;
}

export function validateVariants(variants: unknown): readonly Variant[] {
  if (!Array.isArray(variants)) {
    throw new ExperimentLabError("invalid_variants", "variants must be a list");
  }
  if (variants.length < 2 || variants.length > MAX_VARIANTS) {
    throw new ExperimentLabError("invalid_variants", `need 2 to ${MAX_VARIANTS} variants`);
  }
  const out: Variant[] = [];
  const keys = new Set<string>();
  let total = 0;
  for (const v of variants as unknown[]) {
    if (typeof v !== "object" || v === null || Array.isArray(v)) {
      throw new ExperimentLabError("invalid_variants", "each variant must have a key and weight");
    }
    const { key, weight } = v as { key?: unknown; weight?: unknown };
    if (typeof key !== "string" || !VARIANT_KEY_PATTERN.test(key)) {
      throw new ExperimentLabError(
        "invalid_variants",
        "variant key must match [a-z0-9][a-z0-9_-]{0,63}",
      );
    }
    if (typeof weight !== "number" || !Number.isInteger(weight) || weight <= 0) {
      throw new ExperimentLabError("invalid_variants", "variant weight must be a positive integer");
    }
    keys.add(key);
    total += weight;
    out.push({ key, weight });
  }
  if (keys.size !== out.length) {
    throw new ExperimentLabError("invalid_variants", "variant keys must be unique");
  }
  if (total !== BUCKETS) {
    throw new ExperimentLabError("invalid_variants", `variant weights must sum to ${BUCKETS}`);
  }
  return out;
}

/** The exact bytes that are hashed: UTF-8 of `salt + ":" + unitId`. */
export function hashInput(salt: string, unitId: string): Uint8Array {
  const saltBytes = encoder.encode(validateSalt(salt)); // ASCII-only by validation
  const idBytes = encodeUnitId(unitId);
  const out = new Uint8Array(saltBytes.length + 1 + idBytes.length);
  out.set(saltBytes, 0);
  out[saltBytes.length] = 0x3a; // ":"
  out.set(idBytes, saltBytes.length + 1);
  return out;
}

/** Bucket in [0, 10000) for a unit within an experiment. */
export function bucketFor(salt: string, unitId: string): number {
  const d = sha256(hashInput(salt, unitId));
  const u32 = ((d[0]! << 24) | (d[1]! << 16) | (d[2]! << 8) | d[3]!) >>> 0;
  return u32 % BUCKETS;
}

/** Variant key for `unitId`. Same inputs always give the same variant, in any language. */
export function assignVariant(salt: string, variants: readonly Variant[], unitId: string): string {
  validateSalt(salt);
  const checked = validateVariants(variants);
  const bucket = bucketFor(salt, unitId);
  let cumulative = 0;
  for (const v of checked) {
    cumulative += v.weight;
    if (bucket < cumulative) return v.key;
  }
  /* c8 ignore next */
  throw new Error("unreachable: weights sum to BUCKETS");
}
