import { assignVariant, type Variant } from "experimentlab-sdk";
import { describe, expect, it, vi } from "vitest";

import { isBot } from "../src/bots.js";
import { MAX_FUTURE_MS, MAX_PAST_MS, handleRequest, type HandlerDeps } from "../src/handler.js";
import { parseOrigins } from "../src/index.js";
import type { EventRow, ExperimentInfo, IngestStore } from "../src/store.js";

const NOW = 1_764_115_200_000;
const BROWSER_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 Safari/605.1.15";
const VARIANTS: Variant[] = [
  { key: "control", weight: 5000 },
  { key: "treatment", weight: 5000 },
];

function experiment(key: string, status: ExperimentInfo["status"], id = "1"): ExperimentInfo {
  return { id, key, salt: `salt${id}`, variants: VARIANTS, status };
}

class FakeStore implements IngestStore {
  readonly rows = new Map<string, EventRow>();
  closed = 0;
  failInsert = false;
  constructor(readonly experiments: ExperimentInfo[]) {}
  async loadExperiments(keys: readonly string[]) {
    return new Map(this.experiments.filter((e) => keys.includes(e.key)).map((e) => [e.key, e]));
  }
  async insertEvents(rows: readonly EventRow[]) {
    if (this.failInsert) throw new Error("connection reset");
    const inserted = new Set<string>();
    for (const row of rows) {
      if (!this.rows.has(row.event_id)) {
        this.rows.set(row.event_id, row);
        inserted.add(row.event_id);
      }
    }
    return inserted;
  }
  async close() {
    this.closed++;
  }
}

let n = 0;
function id(): string {
  return `00000000-0000-4000-8000-${(n++).toString(16).padStart(12, "0")}`;
}

function exposure(unit: string, exp = experiment("landing-hero", "running"), variant?: string) {
  return {
    event_id: id(),
    type: "exposure",
    experiment_key: exp.key,
    unit_id: unit,
    variant: variant ?? assignVariant(exp.salt, exp.variants, unit),
    client_ts: NOW - 1000,
  };
}

function track(unit: string, extra: Record<string, unknown> = {}) {
  return {
    event_id: id(),
    type: "track",
    experiment_key: "landing-hero",
    unit_id: unit,
    name: "ai_response",
    latency_ms: 350,
    cost_usd: 0.002,
    client_ts: NOW - 500,
    ...extra,
  };
}

function setup(experiments = [experiment("landing-hero", "running")], origins: string[] = []) {
  const store = new FakeStore(experiments);
  const waited: Promise<unknown>[] = [];
  const openStore = vi.fn(async () => store);
  const deps: HandlerDeps = {
    openStore,
    allowedOrigins: new Set(origins),
    now: () => NOW,
    waitUntil: (p) => waited.push(p),
  };
  const send = async (body: unknown, init: RequestInit & { headers?: Record<string, string> } = {}) => {
    const response = await handleRequest(
      new Request("https://ingest.test/v1/events", {
        method: "POST",
        body: typeof body === "string" ? body : JSON.stringify(body),
        ...init,
        headers: { "User-Agent": BROWSER_UA, "Content-Type": "text/plain;charset=UTF-8", ...init.headers },
      }),
      deps,
    );
    return { response, json: (await response.json().catch(() => null)) as Record<string, unknown> };
  };
  return { store, deps, send, openStore, waited };
}

describe("segments (wire schema version 2)", () => {
  it("stores a version 2 exposure's segment, and version 1 events unchanged", async () => {
    const { store, send } = setup();
    const v2 = { ...exposure("visitor-2"), schema_version: 2, segment: "mobile" };
    const v1 = exposure("visitor-3");
    const t = { ...track("visitor-2"), schema_version: 2 };
    const { json } = await send({ events: [v2, v1, t] });
    expect(json).toMatchObject({ accepted: 3, rejected: [] });
    expect(store.rows.get(v2.event_id)).toMatchObject({ schema_version: 2, segment: "mobile" });
    expect(store.rows.get(v1.event_id)).toMatchObject({ schema_version: 1, segment: null });
    expect(store.rows.get(t.event_id)).toMatchObject({ schema_version: 2, segment: null });
  });

  it("rejects segments the shared validator rejects", async () => {
    const { store, send } = setup();
    const bad = [
      { ...exposure("u1"), segment: "mobile" }, // no version 2
      { ...exposure("u2"), schema_version: 2, segment: "a@b.com" },
      { ...track("u3"), schema_version: 2, segment: "mobile" },
      { ...exposure("u4"), schema_version: 3 },
    ];
    const { json } = await send({ events: bad });
    const rejected = json["rejected"] as { reason: string }[];
    expect(rejected.map((r) => r.reason)).toEqual(Array(4).fill("invalid_event"));
    expect(store.rows.size).toBe(0);
  });
});

describe("valid batches", () => {
  it("inserts valid exposure and track events with the right columns", async () => {
    const { store, send, waited } = setup();
    const e = exposure("visitor-1");
    const t = track("visitor-1", { value: 2, quality_score: 0.75 });
    const { response, json } = await send({ events: [e, t] });
    expect(response.status).toBe(200);
    expect(json).toEqual({ accepted: 2, duplicates: 0, filtered: 0, rejected: [] });
    expect(store.rows.get(e.event_id)).toEqual({
      event_id: e.event_id,
      experiment_id: "1",
      type: "exposure",
      unit_id: "visitor-1",
      variant: e.variant,
      name: null,
      value: null,
      latency_ms: null,
      cost_usd: null,
      quality_score: null,
      client_ts: new Date(NOW - 1000).toISOString(),
      schema_version: 1,
      segment: null,
    });
    expect(store.rows.get(t.event_id)).toMatchObject({
      type: "track",
      variant: null,
      name: "ai_response",
      value: 2,
      latency_ms: 350,
      cost_usd: 0.002,
      quality_score: 0.75,
    });
    expect(store.closed).toBe(1);
    expect(waited).toHaveLength(1);
  });

  it("is idempotent: re-sending the same events reports duplicates", async () => {
    const { store, send } = setup();
    const batch = { events: [exposure("u1"), track("u1")] };
    await send(batch);
    const again = await send(batch);
    expect(again.json).toEqual({ accepted: 0, duplicates: 2, filtered: 0, rejected: [] });
    expect(store.rows.size).toBe(2);
  });

  it("dedupes repeats inside one batch", async () => {
    const { store, send } = setup();
    const t = track("u1");
    const { json } = await send({ events: [t, t, t] });
    expect(json).toMatchObject({ accepted: 1, duplicates: 2 });
    expect(store.rows.size).toBe(1);
  });
});

describe("per-event rejections", () => {
  it("rejects events for experiments that are not running, or unknown", async () => {
    const experiments = [
      experiment("landing-hero", "running", "1"),
      experiment("draft-exp", "draft", "2"),
      experiment("locked-exp", "locked", "3"),
      experiment("stopped-exp", "stopped", "4"),
    ];
    const { store, send } = setup(experiments);
    const events = [
      track("u1"),
      exposure("u1", experiments[1]),
      exposure("u1", experiments[2]),
      exposure("u1", experiments[3]),
      { ...track("u1"), experiment_key: "nope" },
    ];
    const { json } = await send({ events });
    expect(json["accepted"]).toBe(1);
    expect(json["rejected"]).toEqual([
      { index: 1, event_id: events[1]!.event_id, reason: "experiment_not_running", message: "experiment status is draft" },
      { index: 2, event_id: events[2]!.event_id, reason: "experiment_not_running", message: "experiment status is locked" },
      { index: 3, event_id: events[3]!.event_id, reason: "experiment_not_running", message: "experiment status is stopped" },
      { index: 4, event_id: events[4]!.event_id, reason: "unknown_experiment" },
    ]);
    expect(store.rows.size).toBe(1);
  });

  it("rejects exposures whose variant does not match the assignment", async () => {
    const exp = experiment("landing-hero", "running");
    const { send } = setup([exp]);
    const right = assignVariant(exp.salt, exp.variants, "u7");
    const wrong = right === "control" ? "treatment" : "control";
    const { json } = await send({ events: [exposure("u7", exp, wrong), exposure("u8", exp)] });
    expect(json["accepted"]).toBe(1);
    expect((json["rejected"] as { reason: string }[]).map((r) => r.reason)).toEqual(["variant_mismatch"]);
  });

  it("rejects invalid events and out-of-range timestamps individually", async () => {
    const { send } = setup();
    const events = [
      { ...track("u1"), name: "Bad Name" },
      { ...track("u1"), client_ts: NOW - MAX_PAST_MS - 1 },
      { ...track("u1"), client_ts: NOW + MAX_FUTURE_MS + 1 },
      "not an object",
      track("u1"),
    ];
    const { json } = await send({ events });
    expect(json["accepted"]).toBe(1);
    const rejected = json["rejected"] as { index: number; event_id: string | null; reason: string; message?: string }[];
    expect(rejected.map((r) => [r.index, r.reason])).toEqual([
      [0, "invalid_event"],
      [1, "timestamp_out_of_range"],
      [2, "timestamp_out_of_range"],
      [3, "invalid_event"],
    ]);
    expect(rejected[0]!.event_id).toBe(events[0] && (events[0] as { event_id: string }).event_id);
    expect(rejected[3]!.event_id).toBeNull();
    expect(rejected[0]!.message).toMatch(/name/);
  });

  it("does not open the database when nothing is valid", async () => {
    const { send, openStore } = setup();
    const { json } = await send({ events: [{ bogus: true }] });
    expect(json).toMatchObject({ accepted: 0, duplicates: 0 });
    expect(openStore).not.toHaveBeenCalled();
  });
});

describe("batch-level errors", () => {
  it.each([
    ["invalid JSON", "{not json", 400, "invalid_json"],
    ["no events key", { foo: [] }, 400, "invalid_batch"],
    ["null body", "null", 400, "invalid_batch"],
    ["empty batch", { events: [] }, 400, "invalid_batch"],
    ["too many events", { events: Array.from({ length: 101 }, () => track("u")) }, 413, "batch_too_large"],
  ])("%s", async (_, body, status, error) => {
    const { send } = setup();
    const { response, json } = await send(body);
    expect(response.status).toBe(status);
    expect(json["error"]).toBe(error);
  });

  it("rejects oversized bodies by declared and actual size", async () => {
    const { send } = setup();
    const declared = await send({ events: [track("u")] }, { headers: { "Content-Length": "300000" } });
    expect(declared.response.status).toBe(413);
    const huge = await send("x".repeat(262_145));
    expect(huge.response.status).toBe(413);
  });

  it("returns a retryable 503 when storage fails, and still closes it", async () => {
    const { store, send } = setup();
    store.failInsert = true;
    const { response, json } = await send({ events: [track("u1")] });
    expect(response.status).toBe(503);
    expect(response.headers.get("Retry-After")).toBe("1");
    expect(json["error"]).toBe("unavailable");
    expect(store.closed).toBe(1);
  });

  it("returns 503 when the database can't be reached", async () => {
    const { deps } = setup();
    const response = await handleRequest(
      new Request("https://ingest.test/v1/events", {
        method: "POST",
        body: JSON.stringify({ events: [track("u1")] }),
        headers: { "User-Agent": BROWSER_UA },
      }),
      { ...deps, openStore: async () => Promise.reject(new Error("ECONNREFUSED")) },
    );
    expect(response.status).toBe(503);
  });

  it("still responds when closing the connection fails", async () => {
    const { store, deps, waited } = setup();
    store.close = async () => {
      throw new Error("socket already closed");
    };
    const response = await handleRequest(
      new Request("https://ingest.test/v1/events", {
        method: "POST",
        body: JSON.stringify({ events: [track("u1")] }),
        headers: { "User-Agent": BROWSER_UA },
      }),
      deps,
    );
    expect(response.status).toBe(200);
    await expect(Promise.all(waited)).resolves.toBeDefined();
  });

  it("works without waitUntil and with a store that has no close()", async () => {
    const inner = new FakeStore([experiment("landing-hero", "running")]);
    const store: IngestStore = {
      loadExperiments: (k) => inner.loadExperiments(k),
      insertEvents: (r) => inner.insertEvents(r),
    };
    const response = await handleRequest(
      new Request("https://ingest.test/v1/events", {
        method: "POST",
        body: JSON.stringify({ events: [track("u1")] }),
        headers: { "User-Agent": BROWSER_UA },
      }),
      { openStore: async () => store, allowedOrigins: new Set(), now: () => NOW },
    );
    expect(response.status).toBe(200);
    const closing = new FakeStore([experiment("landing-hero", "running")]);
    const r2 = await handleRequest(
      new Request("https://ingest.test/v1/events", {
        method: "POST",
        body: JSON.stringify({ events: [track("u1")] }),
        headers: { "User-Agent": BROWSER_UA },
      }),
      { openStore: async () => closing, allowedOrigins: new Set(), now: () => NOW },
    );
    expect(r2.status).toBe(200);
    expect(closing.closed).toBe(1);
  });
});

describe("routing, bots and CORS", () => {
  const req = (path: string, init: RequestInit = {}) => new Request(`https://ingest.test${path}`, init);

  it("serves health, 404s unknown paths and 405s other methods", async () => {
    const { deps } = setup();
    expect((await handleRequest(req("/health"), deps)).status).toBe(200);
    expect((await handleRequest(req("/nope"), deps)).status).toBe(404);
    const get = await handleRequest(req("/v1/events"), deps);
    expect(get.status).toBe(405);
    expect(get.headers.get("Allow")).toBe("POST, OPTIONS");
  });

  it("drops bot traffic without storing it", async () => {
    const { store, send, openStore } = setup();
    for (const ua of ["Googlebot/2.1", "curl/8.4.0", "python-requests/2.32", ""]) {
      const { response, json } = await send({ events: [track("u1"), track("u2")] }, { headers: { "User-Agent": ua } });
      expect(response.status).toBe(200);
      expect(json).toEqual({ accepted: 0, duplicates: 0, filtered: 2, rejected: [] });
    }
    expect(store.rows.size).toBe(0);
    expect(openStore).not.toHaveBeenCalled();
  });

  it("isBot", () => {
    expect(isBot(null)).toBe(true);
    expect(isBot("   ")).toBe(true);
    expect(isBot("HeadlessChrome/120")).toBe(true);
    expect(isBot(BROWSER_UA)).toBe(false);
    expect(isBot("node")).toBe(false);
  });

  it("answers preflight and adds CORS headers only for allowed origins", async () => {
    const { deps, send } = setup([experiment("landing-hero", "running")], ["https://www.example.test"]);
    const pre = await handleRequest(
      req("/v1/events", { method: "OPTIONS", headers: { Origin: "https://www.example.test" } }),
      deps,
    );
    expect(pre.status).toBe(204);
    expect(pre.headers.get("Access-Control-Allow-Origin")).toBe("https://www.example.test");
    expect(pre.headers.get("Vary")).toBe("Origin");

    const denied = await handleRequest(
      req("/v1/events", { method: "OPTIONS", headers: { Origin: "https://evil.test" } }),
      deps,
    );
    expect(denied.status).toBe(403);
    expect(denied.headers.get("Access-Control-Allow-Origin")).toBeNull();

    const allowed = await send({ events: [track("u1")] }, { headers: { Origin: "https://www.example.test" } });
    expect(allowed.response.headers.get("Access-Control-Allow-Origin")).toBe("https://www.example.test");
    const other = await send({ events: [track("u1")] }, { headers: { Origin: "https://evil.test" } });
    expect(other.response.headers.get("Access-Control-Allow-Origin")).toBeNull();
  });

  it("parseOrigins", () => {
    expect(parseOrigins(undefined)).toEqual(new Set());
    expect(parseOrigins(" https://a.test, ,https://b.test ")).toEqual(new Set(["https://a.test", "https://b.test"]));
  });
});
