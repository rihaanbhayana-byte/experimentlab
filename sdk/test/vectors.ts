import { readFileSync } from "node:fs";

export interface ValidCase {
  salt: string;
  unit_id: string;
  sha256: string;
  bucket: number;
  variants: Record<string, string>;
}

export interface InvalidCase {
  name: string;
  salt: unknown;
  unit_id: unknown;
  variants: unknown;
  code: string;
}

export interface Vectors {
  version: number;
  buckets: number;
  sha256_cases: { input: string; sha256: string }[];
  configs: Record<string, { key: string; weight: number }[]>;
  cases: ValidCase[];
  invalid_cases: InvalidCase[];
}

/** The single shared vector file, also read by api/tests/test_assignment_vectors.py. */
export const VECTORS: Vectors = JSON.parse(
  readFileSync(new URL("../../testdata/assignment_vectors.json", import.meta.url), "ascii"),
) as Vectors;
