/**
 * Browser/Node client: anonymous visitor id, exposure logging and event tracking.
 *
 * Delivery model (D-018):
 *   - events queue in memory and are sent in batches (size or interval, whichever first)
 *   - failed sends (network error, 429, 5xx) retry with exponential backoff and jitter,
 *     re-sending the SAME event ids, so the server's dedupe makes retries safe
 *   - other 4xx responses are not retried (the request itself is wrong)
 *   - when the page is hidden, everything pending goes out via navigator.sendBeacon,
 *     including a batch that is mid-retry (duplicates are deduped server-side)
 */
import { assign, type ExperimentConfig } from "./config.js";
import { ExperimentLabError } from "./errors.js";
import {
  assertTrackInput,
  MAX_BATCH_EVENTS,
  segmentError,
  type EventRejection,
  type TrackProperties,
  type WireEvent,
} from "./events.js";
import { defaultStorage, getOrCreateVisitorId, type KeyValueStorage } from "./visitor.js";

export interface Scheduler {
  setTimeout(fn: () => void, ms: number): unknown;
  clearTimeout(handle: unknown): void;
}

export interface RejectedEvent {
  readonly index: number;
  readonly event_id: string | null;
  readonly reason: EventRejection;
  readonly message?: string;
}

export interface IngestResponse {
  readonly accepted: number;
  readonly duplicates: number;
  readonly filtered?: number;
  readonly rejected: readonly RejectedEvent[];
}

/** Subscribe to "page is going away"; returns an unsubscribe function. */
export type PageHiddenSubscriber = (onHidden: () => void) => () => void;

type IntersectionObserverCtor = new (
  callback: (entries: { isIntersecting: boolean; intersectionRatio: number }[]) => void,
  options?: { threshold?: number },
) => { observe(el: unknown): void; disconnect(): void };

export interface ExposeOptions {
  /** Exploratory segment label for this unit, e.g. "mobile" (wire schema version 2). */
  readonly segment?: string;
}

export interface ClientOptions {
  /** Base URL of the ingest Worker, e.g. https://ingest.example.com */
  readonly ingestUrl: string;
  /** Use your own stable id instead of the anonymous one (e.g. a server-side user id). */
  readonly visitorId?: string;
  readonly storage?: KeyValueStorage;
  readonly fetch?: typeof fetch;
  /** Defaults to navigator.sendBeacon when available. */
  readonly sendBeacon?: ((url: string, data: string) => boolean) | null;
  readonly randomUUID?: () => string;
  readonly now?: () => number;
  readonly random?: () => number;
  readonly scheduler?: Scheduler;
  readonly onPageHidden?: PageHiddenSubscriber | null;
  readonly IntersectionObserver?: IntersectionObserverCtor | null;
  readonly flushIntervalMs?: number;
  readonly maxBatchSize?: number;
  readonly maxQueueSize?: number;
  readonly maxAttempts?: number;
  readonly retryBaseDelayMs?: number;
  readonly retryMaxDelayMs?: number;
  readonly onError?: (error: ExperimentLabError, rejected?: readonly RejectedEvent[]) => void;
}

const defaultScheduler: Scheduler = {
  setTimeout: (fn, ms) => globalThis.setTimeout(fn, ms),
  clearTimeout: (handle) => globalThis.clearTimeout(handle as ReturnType<typeof setTimeout>),
};

/** RFC 4122 v4 UUID; uses crypto.randomUUID when present, else crypto.getRandomValues. */
export function uuidv4(): string {
  const c = globalThis.crypto;
  if (typeof c.randomUUID === "function") return c.randomUUID();
  const b = c.getRandomValues(new Uint8Array(16));
  b[6] = (b[6]! & 0x0f) | 0x40;
  b[8] = (b[8]! & 0x3f) | 0x80;
  const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

/** Default page-hide hook: visibilitychange→hidden and pagehide, when running in a browser. */
export const browserPageHidden: PageHiddenSubscriber = (onHidden) => {
  const doc = (globalThis as { document?: Document }).document;
  const win = globalThis as unknown as Partial<Window>;
  if (!doc || typeof win.addEventListener !== "function") return () => {};
  const onVisibility = () => {
    if (doc.visibilityState === "hidden") onHidden();
  };
  doc.addEventListener("visibilitychange", onVisibility);
  win.addEventListener("pagehide", onHidden);
  return () => {
    doc.removeEventListener("visibilitychange", onVisibility);
    win.removeEventListener?.("pagehide", onHidden);
  };
};

function defaultBeacon(): ((url: string, data: string) => boolean) | null {
  const nav = (globalThis as { navigator?: { sendBeacon?: (u: string, d: string) => boolean } })
    .navigator;
  return typeof nav?.sendBeacon === "function" ? nav.sendBeacon.bind(nav) : null;
}

export class ExperimentLabClient {
  readonly visitorId: string;
  readonly endpoint: string;

  private readonly fetchImpl: typeof fetch;
  private readonly beacon: ((url: string, data: string) => boolean) | null;
  private readonly randomUUID: () => string;
  private readonly now: () => number;
  private readonly random: () => number;
  private readonly scheduler: Scheduler;
  private readonly observerCtor: IntersectionObserverCtor | null;
  private readonly flushIntervalMs: number;
  private readonly maxBatchSize: number;
  private readonly maxQueueSize: number;
  private readonly maxAttempts: number;
  private readonly retryBaseDelayMs: number;
  private readonly retryMaxDelayMs: number;
  private readonly onError: ClientOptions["onError"];
  private readonly unsubscribePageHidden: () => void;

  private queue: WireEvent[] = [];
  private inFlight: WireEvent[] = [];
  private readonly exposed = new Set<string>();
  private timer: unknown = undefined;
  private flushing: Promise<void> | null = null;
  private closed = false;

  constructor(options: ClientOptions) {
    this.endpoint = `${options.ingestUrl.replace(/\/+$/, "")}/v1/events`;
    this.fetchImpl = options.fetch ?? globalThis.fetch.bind(globalThis);
    this.beacon = options.sendBeacon === undefined ? defaultBeacon() : options.sendBeacon;
    this.randomUUID = options.randomUUID ?? uuidv4;
    this.now = options.now ?? Date.now;
    this.random = options.random ?? Math.random;
    this.scheduler = options.scheduler ?? defaultScheduler;
    this.observerCtor =
      options.IntersectionObserver === undefined
        ? ((globalThis as { IntersectionObserver?: IntersectionObserverCtor })
            .IntersectionObserver ?? null)
        : options.IntersectionObserver;
    this.flushIntervalMs = options.flushIntervalMs ?? 5000;
    this.maxBatchSize = Math.min(options.maxBatchSize ?? 20, MAX_BATCH_EVENTS);
    this.maxQueueSize = options.maxQueueSize ?? 1000;
    this.maxAttempts = options.maxAttempts ?? 5;
    this.retryBaseDelayMs = options.retryBaseDelayMs ?? 1000;
    this.retryMaxDelayMs = options.retryMaxDelayMs ?? 30_000;
    this.onError = options.onError;
    this.visitorId =
      options.visitorId ??
      getOrCreateVisitorId(options.storage ?? defaultStorage(), this.randomUUID);
    const subscribe = options.onPageHidden === undefined ? browserPageHidden : options.onPageHidden;
    this.unsubscribePageHidden = subscribe ? subscribe(() => this.flushWithBeacon()) : () => {};
  }

  /** A handle for one experiment. Computing the variant never logs anything. */
  experiment(config: ExperimentConfig): Experiment {
    return new Experiment(this, config);
  }

  /** Record a metric event for an experiment the visitor is in. */
  track(experimentKey: string, name: string, props: TrackProperties = {}): void {
    assertTrackInput(name, props);
    this.enqueue({
      ...props,
      event_id: this.randomUUID(),
      type: "track",
      experiment_key: experimentKey,
      unit_id: this.visitorId,
      name,
      client_ts: this.now(),
    });
  }

  /** @internal Log an exposure once per experiment per client. */
  logExposure(experiment: Experiment, options: ExposeOptions = {}): void {
    const { segment } = options;
    if (segment !== undefined) {
      const error = segmentError(segment);
      if (error) throw new ExperimentLabError("invalid_event", error);
    }
    if (this.exposed.has(experiment.key)) return;
    this.exposed.add(experiment.key);
    const base = {
      event_id: this.randomUUID(),
      type: "exposure" as const,
      experiment_key: experiment.key,
      unit_id: this.visitorId,
      variant: experiment.variant,
      client_ts: this.now(),
    };
    // Without a segment the event stays in the original (version 1) format.
    this.enqueue(segment === undefined ? base : { ...base, schema_version: 2, segment });
  }

  /** @internal */
  observe(element: unknown, threshold: number, onVisible: () => void): () => void {
    if (!this.observerCtor) {
      onVisible(); // no IntersectionObserver: the element is rendered, count it as shown
      return () => {};
    }
    const observer = new this.observerCtor(
      (entries) => {
        if (entries.some((e) => e.isIntersecting && e.intersectionRatio >= threshold)) {
          observer.disconnect();
          onVisible();
        }
      },
      { threshold },
    );
    observer.observe(element);
    return () => observer.disconnect();
  }

  /** Events waiting to be delivered (queued or in flight). */
  pendingCount(): number {
    return this.queue.length + this.inFlight.length;
  }

  /** Send everything queued now. Resolves when delivery finished or was given up. */
  flush(): Promise<void> {
    this.clearTimer();
    this.flushing ??= this.drain().finally(() => {
      this.flushing = null;
    });
    return this.flushing;
  }

  /** Fire-and-forget delivery for page unload, via sendBeacon (fetch keepalive fallback). */
  flushWithBeacon(): void {
    this.clearTimer();
    const events = [...this.inFlight, ...this.queue];
    this.queue = [];
    for (let i = 0; i < events.length; i += this.maxBatchSize) {
      const body = JSON.stringify({ events: events.slice(i, i + this.maxBatchSize) });
      const queued = this.beacon ? this.beacon(this.endpoint, body) : false;
      if (!queued) {
        this.post(body).catch(() => {});
      }
    }
  }

  /** Flush, then stop timers and page listeners. */
  async close(): Promise<void> {
    this.closed = true;
    this.unsubscribePageHidden();
    await this.flush();
  }

  private enqueue(event: WireEvent): void {
    if (this.queue.length >= this.maxQueueSize) {
      this.queue.shift();
      this.emit(new ExperimentLabError("queue_overflow", "event queue full; dropped the oldest event"));
    }
    this.queue.push(event);
    if (this.queue.length >= this.maxBatchSize) {
      void this.flush();
    } else if (this.timer === undefined && !this.closed) {
      this.timer = this.scheduler.setTimeout(() => {
        this.timer = undefined;
        void this.flush();
      }, this.flushIntervalMs);
    }
  }

  private clearTimer(): void {
    if (this.timer !== undefined) {
      this.scheduler.clearTimeout(this.timer);
      this.timer = undefined;
    }
  }

  private async drain(): Promise<void> {
    while (this.queue.length > 0) {
      this.inFlight = this.queue.splice(0, this.maxBatchSize);
      await this.deliver(this.inFlight);
      this.inFlight = [];
    }
  }

  private post(body: string): Promise<Response> {
    // text/plain is CORS-safelisted, so cross-origin sends need no preflight (same as sendBeacon).
    return this.fetchImpl(this.endpoint, {
      method: "POST",
      headers: { "Content-Type": "text/plain;charset=UTF-8" },
      body,
      keepalive: true,
    });
  }

  private async deliver(batch: readonly WireEvent[]): Promise<void> {
    const body = JSON.stringify({ events: batch });
    for (let attempt = 1; ; attempt++) {
      let status = 0;
      try {
        const response = await this.post(body);
        status = response.status;
        if (response.ok) {
          const result = (await response.json().catch(() => null)) as IngestResponse | null;
          if (result && Array.isArray(result.rejected) && result.rejected.length > 0) {
            this.emit(
              new ExperimentLabError(
                "events_rejected",
                `${result.rejected.length} event(s) rejected by ingest`,
                status,
              ),
              result.rejected,
            );
          }
          return;
        }
      } catch {
        status = 0; // network error
      }
      const retryable = status === 0 || status === 429 || status >= 500;
      if (!retryable) {
        this.emit(
          new ExperimentLabError("events_rejected", `ingest refused the batch (HTTP ${status})`, status),
        );
        return;
      }
      if (attempt >= this.maxAttempts) {
        this.emit(
          new ExperimentLabError(
            "delivery_failed",
            `gave up after ${attempt} attempts`,
            status === 0 ? undefined : status,
          ),
        );
        return;
      }
      await this.sleep(this.backoff(attempt));
    }
  }

  /** Exponential backoff with jitter in [50%, 100%] of the capped delay. */
  private backoff(attempt: number): number {
    const capped = Math.min(this.retryMaxDelayMs, this.retryBaseDelayMs * 2 ** (attempt - 1));
    return capped * (0.5 + this.random() * 0.5);
  }

  private sleep(ms: number): Promise<void> {
    return new Promise((resolve) => {
      this.scheduler.setTimeout(resolve, ms);
    });
  }

  private emit(error: ExperimentLabError, rejected?: readonly RejectedEvent[]): void {
    try {
      this.onError?.(error, rejected);
    } catch {
      // never let a user callback break delivery
    }
  }
}

export class Experiment {
  readonly key: string;
  /** The assigned variant. Reading it has no side effects; call expose() when it is shown. */
  readonly variant: string;

  constructor(
    private readonly client: ExperimentLabClient,
    readonly config: ExperimentConfig,
  ) {
    this.key = config.experiment_key;
    this.variant = assign(config, client.visitorId);
  }

  /**
   * Log the exposure. Call it when the variant is actually rendered; repeat calls are no-ops.
   * `segment` (optional) labels the unit for exploratory breakdowns, e.g. "mobile".
   */
  expose(options: ExposeOptions = {}): void {
    this.client.logExposure(this, options);
  }

  /** Log the exposure once `element` is at least `threshold` visible. Returns a cancel function. */
  exposeOnVisible(element: unknown, threshold = 0.5, options: ExposeOptions = {}): () => void {
    if (options.segment !== undefined) {
      const error = segmentError(options.segment);
      if (error) throw new ExperimentLabError("invalid_event", error);
    }
    return this.client.observe(element, threshold, () => this.expose(options));
  }

  track(name: string, props: TrackProperties = {}): void {
    this.client.track(this.key, name, props);
  }
}

export function createClient(options: ClientOptions): ExperimentLabClient {
  return new ExperimentLabClient(options);
}
