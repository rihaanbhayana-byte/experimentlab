/**
 * Synchronous SHA-256 via @noble/hashes (audited, zero dependencies; see D-015).
 *
 * Browsers only expose SHA-256 asynchronously (crypto.subtle.digest), but assignment
 * must be synchronous so a variant can be chosen before first render. The test suite
 * checks this wrapper against NIST vectors, node:crypto and the shared assignment vectors.
 */
import { sha256 as nobleSha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";

/** SHA-256 digest of `bytes` (32 bytes). */
export function sha256(bytes: Uint8Array): Uint8Array {
  return nobleSha256(bytes);
}

export function toHex(bytes: Uint8Array): string {
  return bytesToHex(bytes);
}
