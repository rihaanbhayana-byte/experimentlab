/** TypeScript side of the cross-language parity contract (Python side: api/tests/test_assignment_vectors.py). */
import { describe, expect, it } from "vitest";

import {
  BUCKETS,
  ExperimentLabError,
  assignVariant,
  bucketFor,
  hashInput,
  sha256,
  toHex,
  type Variant,
} from "../src/index.js";
import { VECTORS } from "./vectors.js";

describe("shared assignment vectors", () => {
  it("uses the same bucket count and file version", () => {
    expect(VECTORS.version).toBe(1);
    expect(VECTORS.buckets).toBe(BUCKETS);
    expect(VECTORS.cases.length).toBeGreaterThan(300);
  });

  it.each(VECTORS.sha256_cases.map((c) => [c.input.slice(0, 20), c] as const))(
    "NIST SHA-256 anchor %j",
    (_, c) => {
      expect(toHex(sha256(new TextEncoder().encode(c.input)))).toBe(c.sha256);
    },
  );

  it.each(VECTORS.cases.map((c) => [`${c.salt.slice(0, 8)}|${JSON.stringify(c.unit_id).slice(0, 24)}`, c] as const))(
    "valid case %s",
    (_, c) => {
      expect(toHex(sha256(hashInput(c.salt, c.unit_id)))).toBe(c.sha256);
      expect(bucketFor(c.salt, c.unit_id)).toBe(c.bucket);
      for (const [configName, expected] of Object.entries(c.variants)) {
        const variants = VECTORS.configs[configName] as Variant[];
        expect(assignVariant(c.salt, variants, c.unit_id)).toBe(expected);
      }
    },
  );

  it.each(VECTORS.invalid_cases.map((c) => [c.name, c] as const))("invalid case: %s", (_, c) => {
    let caught: unknown;
    try {
      assignVariant(c.salt as string, c.variants as Variant[], c.unit_id as string);
    } catch (err) {
      caught = err;
    }
    expect(caught).toBeInstanceOf(ExperimentLabError);
    expect((caught as ExperimentLabError).code).toBe(c.code);
  });
});
