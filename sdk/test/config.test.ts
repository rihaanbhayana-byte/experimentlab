import { describe, expect, it, vi } from "vitest";

import {
  ExperimentLabError,
  assign,
  assignVariant,
  fetchExperimentConfig,
  parseExperimentConfig,
} from "../src/index.js";

const HASH = "a".repeat(64);
const CONFIG = {
  experiment_key: "landing-hero",
  salt: "3f9a1c0d7e2b4a65",
  variants: [
    { key: "control", weight: 5000 },
    { key: "treatment", weight: 5000 },
  ],
  preregistration_sha256: HASH,
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function codeOf(fn: () => unknown): string | undefined {
  try {
    fn();
  } catch (err) {
    return err instanceof ExperimentLabError ? err.code : "not-an-ExperimentLabError";
  }
  return undefined;
}

async function asyncCodeOf(p: Promise<unknown>): Promise<string | undefined> {
  try {
    await p;
  } catch (err) {
    return err instanceof ExperimentLabError ? err.code : "not-an-ExperimentLabError";
  }
  return undefined;
}

describe("parseExperimentConfig", () => {
  it("accepts a valid config and drops unknown fields", () => {
    const parsed = parseExperimentConfig({ ...CONFIG, extra: "ignored" });
    expect(parsed).toEqual(CONFIG);
  });

  it.each([
    ["not an object", null],
    ["array", []],
    ["bad key", { ...CONFIG, experiment_key: "Bad Key" }],
    ["missing hash", { ...CONFIG, preregistration_sha256: undefined }],
    ["short hash", { ...CONFIG, preregistration_sha256: "abc" }],
  ])("rejects %s as invalid_config", (_, value) => {
    expect(codeOf(() => parseExperimentConfig(value))).toBe("invalid_config");
  });

  it("rejects bad salt and variants with their own codes", () => {
    expect(codeOf(() => parseExperimentConfig({ ...CONFIG, salt: "a:b" }))).toBe("invalid_salt");
    expect(codeOf(() => parseExperimentConfig({ ...CONFIG, variants: [] }))).toBe(
      "invalid_variants",
    );
  });

  it("assign() with a parsed config equals assignVariant()", () => {
    const parsed = parseExperimentConfig(CONFIG);
    for (let i = 0; i < 100; i++) {
      expect(assign(parsed, `u${i}`)).toBe(assignVariant(CONFIG.salt, CONFIG.variants, `u${i}`));
    }
  });
});

describe("fetchExperimentConfig", () => {
  it("fetches, validates and returns the config", async () => {
    const fetchMock = vi.fn(async () => jsonResponse(CONFIG));
    const config = await fetchExperimentConfig("https://api.example.test/", "landing-hero", {
      fetch: fetchMock as unknown as typeof fetch,
    });
    expect(config).toEqual(CONFIG);
    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("https://api.example.test/experiments/landing-hero/config");
    expect(init.method).toBe("GET");
  });

  it("passes the abort signal through", async () => {
    const controller = new AbortController();
    const fetchMock = vi.fn(async () => jsonResponse(CONFIG));
    await fetchExperimentConfig("https://x.test", "landing-hero", {
      fetch: fetchMock as unknown as typeof fetch,
      signal: controller.signal,
    });
    const init = (fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1];
    expect(init.signal).toBe(controller.signal);
  });

  it("URL-encodes the experiment key", async () => {
    const fetchMock = vi.fn(async () => jsonResponse(CONFIG, 404));
    await asyncCodeOf(
      fetchExperimentConfig("https://x.test", "a/b?c", { fetch: fetchMock as unknown as typeof fetch }),
    );
    expect((fetchMock.mock.calls[0] as unknown as [string])[0]).toBe(
      "https://x.test/experiments/a%2Fb%3Fc/config",
    );
  });

  it.each([
    [404, "not_found"],
    [409, "not_locked"],
    [500, "fetch_failed"],
    [401, "fetch_failed"],
  ])("maps HTTP %i to %s", async (status, code) => {
    const fetchMock = vi.fn(async () => jsonResponse({ detail: "x" }, status));
    const err = await fetchExperimentConfig("https://x.test", "landing-hero", {
      fetch: fetchMock as unknown as typeof fetch,
    }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ExperimentLabError);
    expect((err as ExperimentLabError).code).toBe(code);
    expect((err as ExperimentLabError).status).toBe(status);
  });

  it("maps network errors to fetch_failed", async () => {
    const fetchMock = vi.fn(async () => {
      throw new TypeError("network down");
    });
    expect(
      await asyncCodeOf(
        fetchExperimentConfig("https://x.test", "landing-hero", {
          fetch: fetchMock as unknown as typeof fetch,
        }),
      ),
    ).toBe("fetch_failed");
  });

  it("rejects non-JSON, malformed and mismatched responses", async () => {
    const notJson = vi.fn(async () => new Response("<html>", { status: 200 }));
    const malformed = vi.fn(async () => jsonResponse({ ...CONFIG, variants: "nope" }));
    const otherKey = vi.fn(async () => jsonResponse({ ...CONFIG, experiment_key: "other" }));
    const run = (f: unknown) =>
      asyncCodeOf(
        fetchExperimentConfig("https://x.test", "landing-hero", { fetch: f as typeof fetch }),
      );
    expect(await run(notJson)).toBe("invalid_config");
    expect(await run(malformed)).toBe("invalid_variants");
    expect(await run(otherKey)).toBe("invalid_config");
  });

  it("defaults to globalThis.fetch", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse(CONFIG));
    try {
      await expect(fetchExperimentConfig("https://x.test", "landing-hero")).resolves.toEqual(CONFIG);
      expect(spy).toHaveBeenCalledOnce();
    } finally {
      spy.mockRestore();
    }
  });
});

describe("assignment validation", () => {
  it("rejects a lone surrogate instead of letting TextEncoder replace it", () => {
    expect(codeOf(() => assignVariant(CONFIG.salt, CONFIG.variants, "a\uD800"))).toBe(
      "invalid_unit_id",
    );
    // a valid surrogate pair is fine
    expect(codeOf(() => assignVariant(CONFIG.salt, CONFIG.variants, "🙂"))).toBe(
      undefined,
    );
  });
});
