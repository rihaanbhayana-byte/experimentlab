import { assignVariant, validateSalt, validateVariants, type Variant } from "./assign.js";
import { ExperimentLabError } from "./errors.js";

/** Experiment config served by `GET /experiments/{key}/config` (only once locked). */
export interface ExperimentConfig {
  readonly experiment_key: string;
  readonly salt: string;
  readonly variants: readonly Variant[];
  /** SHA-256 of the locked pre-registration; ties every assignment to the locked plan. */
  readonly preregistration_sha256: string;
}

const EXPERIMENT_KEY_PATTERN = /^[a-z0-9][a-z0-9-]{0,62}$/;
const SHA256_PATTERN = /^[0-9a-f]{64}$/;

/** Validate untrusted JSON (e.g. an API response) into an ExperimentConfig. */
export function parseExperimentConfig(value: unknown): ExperimentConfig {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new ExperimentLabError("invalid_config", "config must be an object");
  }
  const raw = value as Record<string, unknown>;
  const key = raw["experiment_key"];
  if (typeof key !== "string" || !EXPERIMENT_KEY_PATTERN.test(key)) {
    throw new ExperimentLabError("invalid_config", "config.experiment_key is invalid");
  }
  const hash = raw["preregistration_sha256"];
  if (typeof hash !== "string" || !SHA256_PATTERN.test(hash)) {
    throw new ExperimentLabError("invalid_config", "config.preregistration_sha256 is invalid");
  }
  return {
    experiment_key: key,
    salt: validateSalt(raw["salt"]),
    variants: validateVariants(raw["variants"]),
    preregistration_sha256: hash,
  };
}

/** Assign a unit using a parsed config. */
export function assign(config: ExperimentConfig, unitId: string): string {
  return assignVariant(config.salt, config.variants, unitId);
}

export interface FetchConfigOptions {
  /** Defaults to globalThis.fetch. */
  readonly fetch?: typeof fetch;
  readonly signal?: AbortSignal;
}

/** Fetch and validate a locked experiment's config from the ExperimentLab API. */
export async function fetchExperimentConfig(
  apiUrl: string,
  experimentKey: string,
  options: FetchConfigOptions = {},
): Promise<ExperimentConfig> {
  const doFetch = options.fetch ?? globalThis.fetch;
  const url = `${apiUrl.replace(/\/+$/, "")}/experiments/${encodeURIComponent(experimentKey)}/config`;
  let response: Response;
  try {
    response = await doFetch(url, {
      method: "GET",
      headers: { Accept: "application/json" },
      ...(options.signal ? { signal: options.signal } : {}),
    });
  } catch (err) {
    throw new ExperimentLabError("fetch_failed", `could not reach ExperimentLab API: ${String(err)}`);
  }
  if (response.status === 404) {
    throw new ExperimentLabError("not_found", `experiment "${experimentKey}" not found`, 404);
  }
  if (response.status === 409) {
    throw new ExperimentLabError(
      "not_locked",
      `experiment "${experimentKey}" has no locked pre-registration yet`,
      409,
    );
  }
  if (!response.ok) {
    throw new ExperimentLabError(
      "fetch_failed",
      `config request failed with HTTP ${response.status}`,
      response.status,
    );
  }
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    throw new ExperimentLabError("invalid_config", "config response was not valid JSON");
  }
  const config = parseExperimentConfig(body);
  if (config.experiment_key !== experimentKey) {
    throw new ExperimentLabError("invalid_config", "config is for a different experiment");
  }
  return config;
}
