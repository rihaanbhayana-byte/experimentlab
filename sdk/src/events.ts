/**
 * Event wire format, shared by the SDK (producer) and the ingest Worker (validator).
 * One source of truth for what a valid event is (docs/events.md, D-018).
 */
import { encodeUnitId } from "./assign.js";
import { ExperimentLabError } from "./errors.js";

export const MAX_BATCH_EVENTS = 100;
export const MAX_BATCH_BYTES = 256 * 1024;

export const EXPERIMENT_KEY_PATTERN = /^[a-z0-9][a-z0-9-]{0,62}$/;
export const VARIANT_KEY_PATTERN = /^[a-z0-9][a-z0-9_-]{0,63}$/;
export const EVENT_NAME_PATTERN = /^[a-z][a-z0-9_]{0,63}$/;
/** Lowercase UUID v4, as produced by crypto.randomUUID(). */
export const EVENT_ID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

export interface TrackProperties {
  /** Generic numeric value (e.g. revenue, time on page). */
  readonly value?: number | undefined;
  /** AI feature latency in milliseconds (>= 0). */
  readonly latency_ms?: number | undefined;
  /** AI feature cost in US dollars (>= 0). */
  readonly cost_usd?: number | undefined;
  /** Quality signal, e.g. an eval score or a user rating. */
  readonly quality_score?: number | undefined;
}

interface BaseEvent {
  /** Client-generated UUID v4; the server dedupes on it, so retries are safe. */
  readonly event_id: string;
  readonly experiment_key: string;
  readonly unit_id: string;
  /** Client clock, epoch milliseconds. The server also records its own receive time. */
  readonly client_ts: number;
}

export interface ExposureEvent extends BaseEvent {
  readonly type: "exposure";
  readonly variant: string;
}

export interface TrackEvent extends BaseEvent, TrackProperties {
  readonly type: "track";
  readonly name: string;
}

export type WireEvent = ExposureEvent | TrackEvent;

export interface EventBatch {
  readonly events: readonly WireEvent[];
}

export type EventRejection =
  | "invalid_event"
  | "unknown_experiment"
  | "experiment_not_running"
  | "variant_mismatch"
  | "timestamp_out_of_range";

export type ValidationResult =
  | { readonly ok: true; readonly event: WireEvent }
  | { readonly ok: false; readonly reason: "invalid_event"; readonly message: string };

const BASE_FIELDS = ["event_id", "type", "experiment_key", "unit_id", "client_ts"] as const;
const TRACK_NUMERIC = ["value", "latency_ms", "cost_usd", "quality_score"] as const;
const NON_NEGATIVE = new Set<string>(["latency_ms", "cost_usd"]);

function fail(message: string): ValidationResult {
  return { ok: false, reason: "invalid_event", message };
}

function numericError(field: string, value: unknown): string | null {
  if (typeof value !== "number" || !Number.isFinite(value)) return `${field} must be a finite number`;
  if (NON_NEGATIVE.has(field) && value < 0) return `${field} must be >= 0`;
  return null;
}

/** Validate untrusted JSON as a WireEvent. Unknown fields are rejected. */
export function validateWireEvent(raw: unknown): ValidationResult {
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) return fail("event must be an object");
  const e = raw as Record<string, unknown>;

  if (typeof e["event_id"] !== "string" || !EVENT_ID_PATTERN.test(e["event_id"])) {
    return fail("event_id must be a lowercase UUID v4");
  }
  if (typeof e["experiment_key"] !== "string" || !EXPERIMENT_KEY_PATTERN.test(e["experiment_key"])) {
    return fail("experiment_key is invalid");
  }
  try {
    encodeUnitId(e["unit_id"]);
  } catch (err) {
    return fail(err instanceof Error ? err.message : "unit_id is invalid");
  }
  const ts = e["client_ts"];
  if (typeof ts !== "number" || !Number.isInteger(ts) || ts <= 0) {
    return fail("client_ts must be a positive integer (epoch milliseconds)");
  }

  let allowed: readonly string[];
  if (e["type"] === "exposure") {
    if (typeof e["variant"] !== "string" || !VARIANT_KEY_PATTERN.test(e["variant"])) {
      return fail("exposure events need a valid variant");
    }
    allowed = [...BASE_FIELDS, "variant"];
  } else if (e["type"] === "track") {
    if (typeof e["name"] !== "string" || !EVENT_NAME_PATTERN.test(e["name"])) {
      return fail("track events need a name matching [a-z][a-z0-9_]{0,63}");
    }
    for (const field of TRACK_NUMERIC) {
      if (e[field] !== undefined) {
        const error = numericError(field, e[field]);
        if (error) return fail(error);
      }
    }
    allowed = [...BASE_FIELDS, "name", ...TRACK_NUMERIC];
  } else {
    return fail("type must be 'exposure' or 'track'");
  }

  const unknown = Object.keys(e).filter((k) => !allowed.includes(k));
  if (unknown.length > 0) return fail(`unknown field(s): ${unknown.join(", ")}`);
  return { ok: true, event: e as unknown as WireEvent };
}

/** Throw on invalid track() input: a programming error the caller should see immediately. */
export function assertTrackInput(name: unknown, props: TrackProperties): void {
  if (typeof name !== "string" || !EVENT_NAME_PATTERN.test(name)) {
    throw new ExperimentLabError("invalid_event", "event name must match [a-z][a-z0-9_]{0,63}");
  }
  for (const key of Object.keys(props)) {
    if (!(TRACK_NUMERIC as readonly string[]).includes(key)) {
      throw new ExperimentLabError("invalid_event", `unknown track property: ${key}`);
    }
    const value = (props as Record<string, unknown>)[key];
    if (value === undefined) continue;
    const error = numericError(key, value);
    if (error) throw new ExperimentLabError("invalid_event", error);
  }
}
