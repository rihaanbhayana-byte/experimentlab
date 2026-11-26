import { describe, expect, it } from "vitest";

import { ExperimentLabError, assertTrackInput, validateWireEvent } from "../src/index.js";

const ID = "3b241101-e2bb-4255-8caf-4136c566a962";
const EXPOSURE = {
  event_id: ID,
  type: "exposure",
  experiment_key: "landing-hero",
  unit_id: "9f0c4f51-2e0a-4f0b-9b1e-2f1d5c3a7b80",
  variant: "treatment",
  client_ts: 1_764_115_200_000,
};
const TRACK = {
  event_id: ID,
  type: "track",
  experiment_key: "landing-hero",
  unit_id: "visitor-1",
  name: "ai_response",
  value: 1,
  latency_ms: 812.5,
  cost_usd: 0.0021,
  quality_score: -0.25,
  client_ts: 1_764_115_200_000,
};

describe("validateWireEvent", () => {
  it("accepts valid exposure and track events", () => {
    expect(validateWireEvent(EXPOSURE)).toEqual({ ok: true, event: EXPOSURE });
    expect(validateWireEvent(TRACK)).toEqual({ ok: true, event: TRACK });
    expect(validateWireEvent({ ...TRACK, value: undefined, latency_ms: undefined }).ok).toBe(true);
  });

  it.each([
    ["not an object", "x"],
    ["array", []],
    ["null", null],
    ["uppercase uuid", { ...EXPOSURE, event_id: ID.toUpperCase() }],
    ["uuid v1", { ...EXPOSURE, event_id: "3b241101-e2bb-1255-8caf-4136c566a962" }],
    ["missing event_id", { ...EXPOSURE, event_id: undefined }],
    ["bad experiment key", { ...EXPOSURE, experiment_key: "Landing Hero" }],
    ["empty unit id", { ...EXPOSURE, unit_id: "" }],
    ["lone surrogate unit id", { ...EXPOSURE, unit_id: "a\uD800" }],
    ["unit id too long", { ...EXPOSURE, unit_id: "z".repeat(1025) }],
    ["fractional client_ts", { ...EXPOSURE, client_ts: 1.5 }],
    ["string client_ts", { ...EXPOSURE, client_ts: "2026-01-01" }],
    ["zero client_ts", { ...EXPOSURE, client_ts: 0 }],
    ["unknown type", { ...EXPOSURE, type: "click" }],
    ["exposure without variant", { ...EXPOSURE, variant: undefined }],
    ["exposure with bad variant", { ...EXPOSURE, variant: "Treatment" }],
    ["exposure with track field", { ...EXPOSURE, latency_ms: 5 }],
    ["track without name", { ...TRACK, name: undefined }],
    ["track with bad name", { ...TRACK, name: "Signup" }],
    ["track with variant", { ...TRACK, variant: "treatment" }],
    ["NaN value", { ...TRACK, value: Number.NaN }],
    ["infinite cost", { ...TRACK, cost_usd: Number.POSITIVE_INFINITY }],
    ["negative latency", { ...TRACK, latency_ms: -1 }],
    ["negative cost", { ...TRACK, cost_usd: -0.01 }],
    ["string value", { ...TRACK, value: "1" }],
    ["unknown field", { ...TRACK, email: "a@b.c" }],
  ])("rejects %s", (_, raw) => {
    const result = validateWireEvent(raw);
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.reason).toBe("invalid_event");
      expect(result.message.length).toBeGreaterThan(0);
    }
  });
});

describe("assertTrackInput", () => {
  it("accepts valid input", () => {
    expect(() => assertTrackInput("signup", {})).not.toThrow();
    expect(() => assertTrackInput("ai_response", { latency_ms: 0, cost_usd: 0, value: -3 })).not.toThrow();
    expect(() => assertTrackInput("signup", { value: undefined })).not.toThrow();
  });

  it.each([
    ["bad name", "Sign Up", {}],
    ["non-string name", 42, {}],
    ["unknown property", "signup", { email: "x" }],
    ["NaN", "signup", { value: Number.NaN }],
    ["negative latency", "signup", { latency_ms: -5 }],
  ])("throws invalid_event for %s", (_, name, props) => {
    let caught: unknown;
    try {
      assertTrackInput(name, props as never);
    } catch (e) {
      caught = e;
    }
    expect(caught).toBeInstanceOf(ExperimentLabError);
    expect((caught as ExperimentLabError).code).toBe("invalid_event");
  });
});
