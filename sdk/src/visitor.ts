/**
 * Anonymous visitor ids: a random UUID v4, persisted in first-party storage so the same
 * browser keeps its variant across page loads. It contains no personal data.
 */
import { EVENT_ID_PATTERN } from "./events.js";

export const VISITOR_ID_STORAGE_KEY = "experimentlab_visitor_id";

/** The subset of the Web Storage API the SDK uses (localStorage satisfies it). */
export interface KeyValueStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export function memoryStorage(): KeyValueStorage {
  const map = new Map<string, string>();
  return {
    getItem: (key) => map.get(key) ?? null,
    setItem: (key, value) => {
      map.set(key, value);
    },
  };
}

/** localStorage if it is usable (it can throw in private modes or sandboxed iframes). */
export function defaultStorage(): KeyValueStorage {
  try {
    const ls = (globalThis as { localStorage?: KeyValueStorage & { removeItem(k: string): void } })
      .localStorage;
    if (ls) {
      const probe = "__experimentlab_probe__";
      ls.setItem(probe, "1");
      ls.removeItem(probe);
      return ls;
    }
  } catch {
    // fall through to memory storage
  }
  return memoryStorage();
}

/** Return the stored visitor id, or create, store and return a new one. */
export function getOrCreateVisitorId(storage: KeyValueStorage, randomUUID: () => string): string {
  let existing: string | null = null;
  try {
    existing = storage.getItem(VISITOR_ID_STORAGE_KEY);
  } catch {
    existing = null;
  }
  if (existing !== null && EVENT_ID_PATTERN.test(existing)) return existing;
  const id = randomUUID();
  try {
    storage.setItem(VISITOR_ID_STORAGE_KEY, id);
  } catch {
    // storage full or blocked: the id lasts for this page only
  }
  return id;
}
