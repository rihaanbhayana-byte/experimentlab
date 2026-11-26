// End-to-end user simulation through the real SDK, API and ingest Worker.
//
// SIMULATED DATA (CLAUDE.md rule 5): every visitor here is synthetic, the experiment is
// created with is_simulated = true, and the output is only used by
// api/tests/test_e2e_pipeline.py.
//
// Usage: node simulate_users.mjs '<json options>'   (prints a JSON ground-truth summary)
//   options: { sdkPath, apiUrl, ingestUrl, experimentKey, users, seed, concurrency }
//
// Injected effects (treatment vs control):
//   signup conversion 10% -> 14%          (+0.04 absolute lift: the primary metric)
//   AI latency median 400 ms -> 480 ms     (lognormal, per request)
//   AI cost per response x1.25
//   AI quality score mean 0.70 -> 0.76
// Delivery faults injected so the pipeline's guarantees are exercised:
//   10% of visitors never see the variant (no exposure -> must be excluded)
//   10% of visitors' batches are sent twice (duplicates -> must be deduped)
//    5% of visitors lose the first response after the server stored it (SDK retries,
//       same event ids -> must be deduped)

const options = JSON.parse(process.argv[2]);
const sdk = await import(options.sdkPath);

// --- seeded randomness (mulberry32) ------------------------------------------------------
function mulberry32(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const rand = mulberry32(options.seed);
const normal = () => {
  const u = 1 - rand();
  const v = rand();
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
};
function seededUuid() {
  const b = Array.from({ length: 16 }, () => Math.floor(rand() * 256));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = b.map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

// --- the experiment config comes from the live API ---------------------------------------
const config = await sdk.fetchExperimentConfig(options.apiUrl, options.experimentKey);

const errors = [];
const truth = {};
for (const v of config.variants) {
  truth[v.key] = {
    exposed: 0,
    converted: 0,
    responses: 0,
    cost_sum: 0,
    quality_sum: 0,
    latency_sum: 0,
    successes: 0,
  };
}
let eventsGenerated = 0;
let unexposedVisitors = 0;
let duplicateSenders = 0;
let lostResponses = 0;

// Plan every visitor up front from the seeded stream, so results don't depend on timing.
const plans = Array.from({ length: options.users }, () => ({
  visitorUuid: seededUuid(),
  sees: rand() < 0.9,
  fault: rand(),
  responses: 1 + Math.floor(rand() * 3),
  draws: Array.from({ length: 3 }, () => ({ z: normal(), q: normal(), c: rand() })),
  conversionDraw: rand(),
  eventIds: Array.from({ length: 8 }, () => seededUuid()),
  jitter: rand(),
}));

async function runVisitor(plan) {
  const ids = [plan.visitorUuid, ...plan.eventIds];
  let attempt = 0;
  const fetchImpl = async (url, init) => {
    attempt++;
    if (plan.fault < 0.1) {
      await fetch(url, init); // first copy is stored...
      return fetch(url, init); // ...and the second is a duplicate
    }
    if (plan.fault < 0.15 && attempt === 1) {
      await fetch(url, init); // server stores the batch, but the client never hears back
      throw new TypeError("simulated lost response");
    }
    return fetch(url, init);
  };
  // Fake IntersectionObserver: the hero becomes visible only for visitors who scroll to it.
  class FakeObserver {
    constructor(callback) {
      this.callback = callback;
    }
    observe() {
      if (plan.sees) this.callback([{ isIntersecting: true, intersectionRatio: 1 }]);
    }
    disconnect() {}
  }
  const client = sdk.createClient({
    ingestUrl: options.ingestUrl,
    storage: sdk.memoryStorage(),
    fetch: fetchImpl,
    sendBeacon: null,
    onPageHidden: null,
    IntersectionObserver: FakeObserver,
    randomUUID: () => ids.shift() ?? seededUuid(),
    random: () => plan.jitter,
    retryBaseDelayMs: 20,
    maxBatchSize: 20,
    onError: (error, rejected) => errors.push({ code: error.code, message: error.message, rejected }),
  });

  const exp = client.experiment(config);
  const treatment = exp.variant !== config.variants[0].key;
  exp.exposeOnVisible({ id: "hero" });
  if (plan.sees) {
    truth[exp.variant].exposed++;
    eventsGenerated++;
  } else {
    unexposedVisitors++;
  }
  if (plan.fault < 0.1) duplicateSenders++;
  else if (plan.fault < 0.15) lostResponses++;

  for (let i = 0; i < plan.responses; i++) {
    const d = plan.draws[i];
    const latency = Math.exp(Math.log(treatment ? 480 : 400) + 0.35 * d.z);
    const cost = 0.002 * (1 + 0.3 * d.c) * (treatment ? 1.25 : 1);
    const quality = (treatment ? 0.76 : 0.7) + 0.1 * d.q;
    exp.track("ai_response", { latency_ms: latency, cost_usd: cost, quality_score: quality });
    eventsGenerated++;
    const success = quality > 0.65;
    if (success) {
      exp.track("ai_success");
      eventsGenerated++;
    }
    if (plan.sees) {
      const t = truth[exp.variant];
      t.responses++;
      t.cost_sum += cost;
      t.quality_sum += quality;
      t.latency_sum += latency;
      if (success) t.successes++;
    }
  }
  if (plan.conversionDraw < (treatment ? 0.14 : 0.1)) {
    exp.track("signup", { value: 1 });
    eventsGenerated++;
    if (plan.sees) truth[exp.variant].converted++;
  }
  await client.close();
}

// Bounded concurrency so the local Worker and Postgres aren't overwhelmed.
let next = 0;
const workers = Array.from({ length: options.concurrency }, async () => {
  while (next < plans.length) {
    const plan = plans[next++];
    await runVisitor(plan);
  }
});
await Promise.all(workers);

console.log(
  JSON.stringify({
    simulated: true,
    config,
    users: options.users,
    events_generated: eventsGenerated,
    unexposed_visitors: unexposedVisitors,
    duplicate_senders: duplicateSenders,
    lost_responses: lostResponses,
    truth,
    errors,
  }),
);
