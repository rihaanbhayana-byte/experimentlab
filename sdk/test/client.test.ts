import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  EVENT_ID_PATTERN,
  ExperimentLabError,
  VISITOR_ID_STORAGE_KEY,
  assign,
  browserPageHidden,
  createClient,
  defaultStorage,
  getOrCreateVisitorId,
  memoryStorage,
  uuidv4,
  type ClientOptions,
  type ExperimentConfig,
  type RejectedEvent,
  type WireEvent,
} from "../src/index.js";

const CONFIG: ExperimentConfig = {
  experiment_key: "landing-hero",
  salt: "3f9a1c0d7e2b4a65",
  variants: [
    { key: "control", weight: 5000 },
    { key: "treatment", weight: 5000 },
  ],
  preregistration_sha256: "a".repeat(64),
};

function ok(body: unknown = { accepted: 1, duplicates: 0, rejected: [] }): Response {
  return new Response(JSON.stringify(body), { status: 200 });
}

function sequentialIds(): () => string {
  let n = 0;
  return () => `00000000-0000-4000-8000-${(n++).toString(16).padStart(12, "0")}`;
}

interface Harness {
  fetchMock: ReturnType<typeof vi.fn>;
  errors: { error: ExperimentLabError; rejected?: readonly RejectedEvent[] }[];
  sentBatches: () => WireEvent[][];
}

function harness(responses: (Response | Error)[] = []): Harness {
  const fetchMock = vi.fn(async () => {
    const next = responses.shift() ?? ok();
    if (next instanceof Error) throw next;
    return next;
  });
  return {
    fetchMock,
    errors: [],
    sentBatches: () =>
      fetchMock.mock.calls.map(
        (call) => (JSON.parse((call as unknown as [string, RequestInit])[1].body as string) as {
          events: WireEvent[];
        }).events,
      ),
  };
}

function client(h: Harness, overrides: Partial<ClientOptions> = {}) {
  return createClient({
    ingestUrl: "https://ingest.test/",
    storage: memoryStorage(),
    fetch: h.fetchMock as unknown as typeof fetch,
    sendBeacon: null,
    onPageHidden: null,
    IntersectionObserver: null,
    randomUUID: sequentialIds(),
    now: () => 1_764_115_200_000,
    random: () => 0,
    retryBaseDelayMs: 1000,
    onError: (error, rejected) => h.errors.push({ error, ...(rejected ? { rejected } : {}) }),
    ...overrides,
  });
}

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("visitor ids", () => {
  it("creates a UUID once and reuses it from storage", () => {
    const storage = memoryStorage();
    const h = harness();
    const a = client(h, { storage, randomUUID: uuidv4 });
    const b = client(h, { storage, randomUUID: uuidv4 });
    expect(a.visitorId).toMatch(EVENT_ID_PATTERN);
    expect(b.visitorId).toBe(a.visitorId);
    expect(storage.getItem(VISITOR_ID_STORAGE_KEY)).toBe(a.visitorId);
  });

  it("uses an explicit visitorId and replaces a corrupt stored one", () => {
    expect(client(harness(), { visitorId: "user-123" }).visitorId).toBe("user-123");
    const storage = memoryStorage();
    storage.setItem(VISITOR_ID_STORAGE_KEY, "not-a-uuid");
    const id = getOrCreateVisitorId(storage, uuidv4);
    expect(id).toMatch(EVENT_ID_PATTERN);
    expect(storage.getItem(VISITOR_ID_STORAGE_KEY)).toBe(id);
  });

  it("survives storage that throws", () => {
    const broken = {
      getItem: () => {
        throw new Error("blocked");
      },
      setItem: () => {
        throw new Error("blocked");
      },
    };
    expect(getOrCreateVisitorId(broken, uuidv4)).toMatch(EVENT_ID_PATTERN);
  });

  it("defaultStorage uses localStorage when usable, memory otherwise", () => {
    const backing = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (k: string) => backing.get(k) ?? null,
      setItem: (k: string, v: string) => backing.set(k, v),
      removeItem: (k: string) => backing.delete(k),
    });
    defaultStorage().setItem("k", "v");
    expect(backing.get("k")).toBe("v");

    vi.stubGlobal("localStorage", {
      setItem: () => {
        throw new Error("quota");
      },
    });
    const fallback = defaultStorage();
    fallback.setItem("k", "v");
    expect(fallback.getItem("k")).toBe("v");

    vi.stubGlobal("localStorage", undefined);
    expect(defaultStorage().getItem("missing")).toBeNull();
  });

  it("uuidv4 falls back to getRandomValues", () => {
    const real = globalThis.crypto;
    vi.stubGlobal("crypto", { getRandomValues: (a: Uint8Array<ArrayBuffer>) => real.getRandomValues(a) });
    for (let i = 0; i < 50; i++) expect(uuidv4()).toMatch(EVENT_ID_PATTERN);
  });
});

describe("exposure", () => {
  it("reading the variant logs nothing; expose() logs exactly once", async () => {
    const h = harness();
    const c = client(h);
    const exp = c.experiment(CONFIG);
    expect(exp.variant).toBe(assign(CONFIG, c.visitorId));
    expect(c.pendingCount()).toBe(0);
    exp.expose();
    exp.expose();
    c.experiment(CONFIG).expose(); // a second handle for the same experiment
    await c.flush();
    expect(h.sentBatches()).toEqual([
      [
        {
          event_id: "00000000-0000-4000-8000-000000000001", // ...000 became the visitor id
          type: "exposure",
          experiment_key: "landing-hero",
          unit_id: c.visitorId,
          variant: exp.variant,
          client_ts: 1_764_115_200_000,
        },
      ],
    ]);
  });

  it("exposeOnVisible waits until the element is visible enough", async () => {
    let callback: ((entries: { isIntersecting: boolean; intersectionRatio: number }[]) => void) | undefined;
    const observed: unknown[] = [];
    const disconnect = vi.fn();
    class FakeObserver {
      constructor(cb: typeof callback, readonly options?: { threshold?: number }) {
        callback = cb;
      }
      observe(el: unknown) {
        observed.push(el);
      }
      disconnect = disconnect;
    }
    const h = harness();
    const c = client(h, { IntersectionObserver: FakeObserver });
    const el = { id: "hero" };
    c.experiment(CONFIG).exposeOnVisible(el, 0.5);
    expect(observed).toEqual([el]);
    callback!([{ isIntersecting: false, intersectionRatio: 0 }]);
    callback!([{ isIntersecting: true, intersectionRatio: 0.3 }]);
    expect(c.pendingCount()).toBe(0);
    callback!([{ isIntersecting: true, intersectionRatio: 0.6 }]);
    expect(c.pendingCount()).toBe(1);
    expect(disconnect).toHaveBeenCalledOnce();

    const cancel = c.experiment({ ...CONFIG, experiment_key: "other" }).exposeOnVisible(el);
    cancel();
    expect(disconnect).toHaveBeenCalledTimes(2);
  });

  it("expose({segment}) sends a version 2 exposure with the segment", async () => {
    const h = harness();
    const c = client(h);
    const exp = c.experiment(CONFIG);
    exp.expose({ segment: "mobile" });
    exp.expose({ segment: "desktop" }); // still once per experiment
    await c.flush();
    const event = h.sentBatches()[0]![0];
    expect(event).toMatchObject({ type: "exposure", schema_version: 2, segment: "mobile" });
  });

  it("rejects an invalid segment synchronously, before anything is logged", () => {
    const c = client(harness());
    const exp = c.experiment(CONFIG);
    for (const segment of ["Mobile", "a@b.com", "", "x".repeat(33)]) {
      expect(() => exp.expose({ segment })).toThrow(ExperimentLabError);
      expect(() => exp.exposeOnVisible({}, 0.5, { segment })).toThrow(ExperimentLabError);
    }
    expect(c.pendingCount()).toBe(0);
  });

  it("exposeOnVisible passes the segment through", async () => {
    const h = harness();
    const c = client(h);
    c.experiment(CONFIG).exposeOnVisible({}, 0.5, { segment: "free_plan" });
    await c.flush();
    expect(h.sentBatches()[0]![0]).toMatchObject({ schema_version: 2, segment: "free_plan" });
  });

  it("without IntersectionObserver, exposeOnVisible exposes immediately", () => {
    const c = client(harness());
    const cancel = c.experiment(CONFIG).exposeOnVisible({});
    expect(c.pendingCount()).toBe(1);
    expect(() => cancel()).not.toThrow();
  });
});

describe("tracking and batching", () => {
  it("rejects invalid track input synchronously", () => {
    const c = client(harness());
    expect(() => c.experiment(CONFIG).track("Sign Up")).toThrow(ExperimentLabError);
    expect(() => c.track("landing-hero", "signup", { latency_ms: -1 })).toThrow(/latency_ms/);
    expect(c.pendingCount()).toBe(0);
  });

  it("sends a full batch immediately and a partial batch after the interval", async () => {
    const h = harness();
    const c = client(h, { maxBatchSize: 3, flushIntervalMs: 5000 });
    const exp = c.experiment(CONFIG);
    exp.track("signup");
    exp.track("ai_response", { latency_ms: 120, cost_usd: 0.002, quality_score: 0.9 });
    expect(h.fetchMock).not.toHaveBeenCalled();
    exp.track("signup", { value: 2 });
    await vi.advanceTimersByTimeAsync(0);
    expect(h.sentBatches()).toHaveLength(1);
    expect(h.sentBatches()[0]).toHaveLength(3);
    expect(h.sentBatches()[0]![1]).toMatchObject({
      type: "track",
      name: "ai_response",
      latency_ms: 120,
      cost_usd: 0.002,
      quality_score: 0.9,
    });

    exp.track("signup");
    await vi.advanceTimersByTimeAsync(4999);
    expect(h.sentBatches()).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(h.sentBatches()).toHaveLength(2);
  });

  it("posts text/plain JSON with keepalive to /v1/events", async () => {
    const h = harness();
    const c = client(h);
    c.track("landing-hero", "signup");
    await c.flush();
    const [url, init] = h.fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("https://ingest.test/v1/events");
    expect(init.method).toBe("POST");
    expect(init.keepalive).toBe(true);
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe("text/plain;charset=UTF-8");
  });

  it("drops the oldest event when the queue overflows", async () => {
    const h = harness();
    const c = client(h, { maxQueueSize: 2, maxBatchSize: 100 });
    c.track("landing-hero", "a");
    c.track("landing-hero", "b");
    c.track("landing-hero", "c");
    expect(h.errors.map((e) => e.error.code)).toEqual(["queue_overflow"]);
    await c.flush();
    expect(h.sentBatches()[0]!.map((e) => (e as { name: string }).name)).toEqual(["b", "c"]);
  });
});

describe("retries", () => {
  it("retries network errors, 429 and 5xx with backoff, resending the same event ids", async () => {
    const h = harness([
      new TypeError("offline"),
      new Response("", { status: 503 }),
      new Response("", { status: 429 }),
      ok(),
    ]);
    const c = client(h, { retryBaseDelayMs: 1000, random: () => 0 });
    c.track("landing-hero", "signup");
    const done = c.flush();
    await vi.advanceTimersByTimeAsync(0);
    expect(h.fetchMock).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(499); // backoff 1: 1000 * 2^0 * 0.5
    expect(h.fetchMock).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(h.fetchMock).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(1000); // backoff 2: 2000 * 0.5
    expect(h.fetchMock).toHaveBeenCalledTimes(3);
    await vi.advanceTimersByTimeAsync(2000); // backoff 3: 4000 * 0.5
    await done;
    expect(h.fetchMock).toHaveBeenCalledTimes(4);
    const ids = h.sentBatches().map((b) => b.map((e) => e.event_id));
    expect(new Set(ids.map((x) => x.join()))).toHaveProperty("size", 1);
    expect(h.errors).toEqual([]);
    expect(c.pendingCount()).toBe(0);
  });

  it("caps the backoff delay", async () => {
    const h = harness([new TypeError("x"), new TypeError("x"), ok()]);
    const c = client(h, { retryBaseDelayMs: 10_000, retryMaxDelayMs: 1000, random: () => 1 });
    c.track("landing-hero", "signup");
    const done = c.flush();
    await vi.advanceTimersByTimeAsync(1000);
    await vi.advanceTimersByTimeAsync(1000);
    await done;
    expect(h.fetchMock).toHaveBeenCalledTimes(3);
  });

  it("gives up after maxAttempts with delivery_failed", async () => {
    const h = harness(Array.from({ length: 5 }, () => new Response("", { status: 500 })));
    const c = client(h, { maxAttempts: 3, retryBaseDelayMs: 10 });
    c.track("landing-hero", "signup");
    const done = c.flush();
    await vi.advanceTimersByTimeAsync(1000);
    await done;
    expect(h.fetchMock).toHaveBeenCalledTimes(3);
    expect(h.errors.map((e) => [e.error.code, e.error.status])).toEqual([["delivery_failed", 500]]);
  });

  it("reports delivery_failed without a status after network errors", async () => {
    const h = harness([new TypeError("x"), new TypeError("x")]);
    const c = client(h, { maxAttempts: 2, retryBaseDelayMs: 10 });
    c.track("landing-hero", "signup");
    const done = c.flush();
    await vi.advanceTimersByTimeAsync(100);
    await done;
    expect(h.errors[0]!.error.code).toBe("delivery_failed");
    expect(h.errors[0]!.error.status).toBeUndefined();
  });

  it("does not retry other 4xx responses", async () => {
    const h = harness([new Response("bad", { status: 400 })]);
    const c = client(h);
    c.track("landing-hero", "signup");
    await c.flush();
    expect(h.fetchMock).toHaveBeenCalledTimes(1);
    expect(h.errors.map((e) => [e.error.code, e.error.status])).toEqual([["events_rejected", 400]]);
  });

  it("reports per-event rejections from a 200 response", async () => {
    const rejected = [{ index: 0, event_id: "x", reason: "experiment_not_running" }];
    const h = harness([ok({ accepted: 0, duplicates: 0, rejected })]);
    const c = client(h);
    c.track("landing-hero", "signup");
    await c.flush();
    expect(h.errors).toEqual([{ error: expect.any(ExperimentLabError), rejected }]);
  });

  it("tolerates a non-JSON 200 body and a throwing onError", async () => {
    const h = harness([new Response("ok", { status: 200 }), new Response("", { status: 400 })]);
    const c = client(h, {
      onError: () => {
        throw new Error("user bug");
      },
    });
    c.track("landing-hero", "a");
    await c.flush();
    c.track("landing-hero", "b");
    await expect(c.flush()).resolves.toBeUndefined();
  });
});

describe("page hide", () => {
  it("beacons queued and mid-retry events when the page is hidden", async () => {
    let hide: (() => void) | undefined;
    const unsubscribe = vi.fn();
    const beacon = vi.fn((_url: string, _data: string) => true);
    const h = harness([new TypeError("offline")]);
    const c = client(h, {
      sendBeacon: beacon,
      maxBatchSize: 2,
      onPageHidden: (cb) => {
        hide = cb;
        return unsubscribe;
      },
    });
    c.track("landing-hero", "a");
    c.track("landing-hero", "b"); // full batch -> fetch fails, waits to retry
    await vi.advanceTimersByTimeAsync(0);
    c.track("landing-hero", "c"); // queued behind it
    hide!();
    expect(beacon).toHaveBeenCalledTimes(2);
    const beaconed = beacon.mock.calls.flatMap(
      ([url, data]) => (expect(url).toBe("https://ingest.test/v1/events"), JSON.parse(data).events),
    );
    expect(beaconed.map((e: { name: string }) => e.name)).toEqual(["a", "b", "c"]);
    // The mid-retry batch still retries (a duplicate the server dedupes); let it finish.
    const closing = c.close();
    await vi.advanceTimersByTimeAsync(60_000);
    await closing;
    expect(unsubscribe).toHaveBeenCalledOnce();
    expect(c.pendingCount()).toBe(0);
  });

  it("falls back to fetch keepalive when sendBeacon refuses or is missing", async () => {
    const h = harness();
    const c = client(h, { sendBeacon: () => false });
    c.track("landing-hero", "signup");
    c.flushWithBeacon();
    await vi.advanceTimersByTimeAsync(0);
    expect(h.fetchMock).toHaveBeenCalledOnce();

    const h2 = harness([new TypeError("offline")]);
    const c2 = client(h2, { sendBeacon: null });
    c2.track("landing-hero", "signup");
    c2.flushWithBeacon();
    await vi.advanceTimersByTimeAsync(0);
    expect(h2.fetchMock).toHaveBeenCalledOnce(); // fire and forget: no retry, no throw
  });

  it("uses navigator.sendBeacon by default", () => {
    const sendBeacon = vi.fn(() => true);
    vi.stubGlobal("navigator", { sendBeacon });
    const h = harness();
    const c = createClient({
      ingestUrl: "https://ingest.test",
      storage: memoryStorage(),
      fetch: h.fetchMock as unknown as typeof fetch,
      onPageHidden: null,
    });
    c.track("landing-hero", "signup");
    c.flushWithBeacon();
    expect(sendBeacon).toHaveBeenCalledOnce();
  });

  it("browserPageHidden listens for visibilitychange and pagehide", () => {
    const docListeners = new Map<string, () => void>();
    const winListeners = new Map<string, () => void>();
    const doc = {
      visibilityState: "visible",
      addEventListener: (t: string, f: () => void) => docListeners.set(t, f),
      removeEventListener: (t: string) => docListeners.delete(t),
    };
    vi.stubGlobal("document", doc);
    vi.stubGlobal("addEventListener", (t: string, f: () => void) => winListeners.set(t, f));
    vi.stubGlobal("removeEventListener", (t: string) => winListeners.delete(t));
    const onHidden = vi.fn();
    const unsubscribe = browserPageHidden(onHidden);
    docListeners.get("visibilitychange")!();
    expect(onHidden).not.toHaveBeenCalled();
    doc.visibilityState = "hidden";
    docListeners.get("visibilitychange")!();
    winListeners.get("pagehide")!();
    expect(onHidden).toHaveBeenCalledTimes(2);
    unsubscribe();
    expect(docListeners.size + winListeners.size).toBe(0);
  });

  it("browserPageHidden is a no-op outside a browser", () => {
    vi.stubGlobal("document", undefined);
    expect(() => browserPageHidden(() => {})()).not.toThrow();
  });

  it("the default client wiring works in Node (no document, real timers and fetch)", () => {
    const c = createClient({ ingestUrl: "https://ingest.test", storage: memoryStorage() });
    expect(c.visitorId).toMatch(EVENT_ID_PATTERN);
    expect(c.pendingCount()).toBe(0);
  });
});
