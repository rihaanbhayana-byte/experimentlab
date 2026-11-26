import { createHash } from "node:crypto";
import { describe, expect, it } from "vitest";

import { sha256, toHex } from "../src/sha256.js";

function nodeSha256(bytes: Uint8Array): string {
  return createHash("sha256").update(bytes).digest("hex");
}

/** Deterministic byte generator (LCG), so failures are reproducible. */
function bytesOfLength(n: number, seed: number): Uint8Array {
  const out = new Uint8Array(n);
  let x = seed >>> 0;
  for (let i = 0; i < n; i++) {
    x = (Math.imul(x, 1664525) + 1013904223) >>> 0;
    out[i] = x >>> 24;
  }
  return out;
}

describe("sha256", () => {
  it("matches node:crypto for every length 0..300 (covers all padding boundaries)", () => {
    for (let n = 0; n <= 300; n++) {
      const bytes = bytesOfLength(n, n + 1);
      expect(toHex(sha256(bytes)), `length ${n}`).toBe(nodeSha256(bytes));
    }
  });

  it("matches node:crypto for large and multi-block inputs", () => {
    for (const n of [1023, 1024, 1025, 4096, 100_000]) {
      const bytes = bytesOfLength(n, 7);
      expect(toHex(sha256(bytes))).toBe(nodeSha256(bytes));
    }
  });

  it("matches the NIST one-million-'a' vector", () => {
    const bytes = new Uint8Array(1_000_000).fill(0x61);
    expect(toHex(sha256(bytes))).toBe(
      "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0",
    );
  });

  it("returns 32 bytes and does not mutate its input", () => {
    const input = bytesOfLength(70, 3);
    const copy = input.slice();
    expect(sha256(input)).toHaveLength(32);
    expect(input).toEqual(copy);
  });

  it("toHex pads single-digit bytes", () => {
    expect(toHex(new Uint8Array([0, 1, 255]))).toBe("0001ff");
  });
});
