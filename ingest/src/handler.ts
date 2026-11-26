/**
 * POST /v1/events: validate, filter bots, check experiments, dedupe, insert (D-019).
 *
 * Response contract (the SDK depends on it):
 *   200 {accepted, duplicates, filtered, rejected:[{index, event_id, reason, message?}]}
 *       per-event rejections are final; the client must not retry them
 *   400 malformed batch / 413 too large: not retryable
 *   503 storage unavailable: retryable (same event ids, deduped on insert)
 */
import {
  MAX_BATCH_BYTES,
  MAX_BATCH_EVENTS,
  assignVariant,
  validateWireEvent,
  type EventRejection,
  type WireEvent,
} from "experimentlab-sdk";

import { isBot } from "./bots.js";
import type { EventRow, ExperimentInfo, IngestStore } from "./store.js";

export const MAX_PAST_MS = 7 * 24 * 60 * 60 * 1000;
export const MAX_FUTURE_MS = 24 * 60 * 60 * 1000;

export interface HandlerDeps {
  /** Opened lazily so preflight, health and invalid requests never touch the database. */
  readonly openStore: () => Promise<IngestStore & { close?(): Promise<void> }>;
  readonly allowedOrigins: ReadonlySet<string>;
  readonly now: () => number;
  /** Lets the runtime finish work (closing the DB connection) after responding. */
  readonly waitUntil?: (promise: Promise<unknown>) => void;
}

interface Rejection {
  index: number;
  event_id: string | null;
  reason: EventRejection;
  message?: string;
}

const encoder = new TextEncoder();

function corsHeaders(request: Request, allowed: ReadonlySet<string>): Record<string, string> {
  const origin = request.headers.get("Origin");
  if (!origin || !allowed.has(origin)) return {};
  return {
    "Access-Control-Allow-Origin": origin,
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Max-Age": "86400",
    Vary: "Origin",
  };
}

function json(body: unknown, status: number, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store", ...headers },
  });
}

function toRow(event: WireEvent, experiment: ExperimentInfo): EventRow {
  const track = event.type === "track" ? event : null;
  return {
    event_id: event.event_id,
    experiment_id: experiment.id,
    type: event.type,
    unit_id: event.unit_id,
    variant: event.type === "exposure" ? event.variant : null,
    name: track ? track.name : null,
    value: track?.value ?? null,
    latency_ms: track?.latency_ms ?? null,
    cost_usd: track?.cost_usd ?? null,
    quality_score: track?.quality_score ?? null,
    client_ts: new Date(event.client_ts).toISOString(),
    schema_version: event.schema_version ?? 1,
    segment: event.type === "exposure" ? (event.segment ?? null) : null,
  };
}

export async function handleRequest(request: Request, deps: HandlerDeps): Promise<Response> {
  const url = new URL(request.url);
  const cors = corsHeaders(request, deps.allowedOrigins);

  if (url.pathname === "/health") return json({ status: "ok" }, 200);
  if (url.pathname !== "/v1/events") return json({ error: "not_found" }, 404);
  if (request.method === "OPTIONS") {
    return new Response(null, { status: Object.keys(cors).length ? 204 : 403, headers: cors });
  }
  if (request.method !== "POST") return json({ error: "method_not_allowed" }, 405, { Allow: "POST, OPTIONS" });

  const declared = Number(request.headers.get("Content-Length") ?? "0");
  if (declared > MAX_BATCH_BYTES) return json({ error: "batch_too_large" }, 413, cors);
  const text = await request.text();
  if (encoder.encode(text).length > MAX_BATCH_BYTES) return json({ error: "batch_too_large" }, 413, cors);

  let body: unknown;
  try {
    body = JSON.parse(text);
  } catch {
    return json({ error: "invalid_json" }, 400, cors);
  }
  const raw = (body as { events?: unknown } | null)?.events;
  if (!Array.isArray(raw) || raw.length === 0) {
    return json({ error: "invalid_batch", message: "expected {\"events\": [...]} with at least one event" }, 400, cors);
  }
  if (raw.length > MAX_BATCH_EVENTS) return json({ error: "batch_too_large" }, 413, cors);

  // Bots get a normal-looking response but nothing is stored.
  if (isBot(request.headers.get("User-Agent"))) {
    return json({ accepted: 0, duplicates: 0, filtered: raw.length, rejected: [] }, 200, cors);
  }

  const rejected: Rejection[] = [];
  const valid: { index: number; event: WireEvent }[] = [];
  const seen = new Set<string>();
  let duplicates = 0;
  const now = deps.now();

  raw.forEach((item, index) => {
    const result = validateWireEvent(item);
    if (!result.ok) {
      const id = (item as { event_id?: unknown } | null)?.event_id;
      rejected.push({ index, event_id: typeof id === "string" ? id : null, reason: "invalid_event", message: result.message });
      return;
    }
    const event = result.event;
    if (event.client_ts < now - MAX_PAST_MS || event.client_ts > now + MAX_FUTURE_MS) {
      rejected.push({ index, event_id: event.event_id, reason: "timestamp_out_of_range" });
      return;
    }
    if (seen.has(event.event_id)) {
      duplicates++; // repeated within this batch
      return;
    }
    seen.add(event.event_id);
    valid.push({ index, event });
  });

  if (valid.length === 0) {
    return json({ accepted: 0, duplicates, filtered: 0, rejected }, 200, cors);
  }

  let store: Awaited<ReturnType<HandlerDeps["openStore"]>> | undefined;
  try {
    store = await deps.openStore();
    const keys = [...new Set(valid.map((v) => v.event.experiment_key))];
    const experiments = await store.loadExperiments(keys);

    const rows: EventRow[] = [];
    for (const { index, event } of valid) {
      const experiment = experiments.get(event.experiment_key);
      if (!experiment) {
        rejected.push({ index, event_id: event.event_id, reason: "unknown_experiment" });
      } else if (experiment.status !== "running") {
        rejected.push({
          index,
          event_id: event.event_id,
          reason: "experiment_not_running",
          message: `experiment status is ${experiment.status}`,
        });
      } else if (
        event.type === "exposure" &&
        assignVariant(experiment.salt, experiment.variants, event.unit_id) !== event.variant
      ) {
        rejected.push({ index, event_id: event.event_id, reason: "variant_mismatch" });
      } else {
        rows.push(toRow(event, experiment));
      }
    }

    const inserted = await store.insertEvents(rows);
    duplicates += rows.length - inserted.size;
    rejected.sort((a, b) => a.index - b.index);
    return json({ accepted: inserted.size, duplicates, filtered: 0, rejected }, 200, cors);
  } catch {
    // Database unreachable, or a trigger caught a race (e.g. the experiment stopped
    // mid-request). Retrying with the same event ids is safe.
    return json({ error: "unavailable" }, 503, { ...cors, "Retry-After": "1" });
  } finally {
    if (store?.close) {
      const closing = store.close().catch(() => {});
      if (deps.waitUntil) deps.waitUntil(closing);
    }
  }
}
