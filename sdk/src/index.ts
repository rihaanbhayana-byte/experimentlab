export {
  BUCKETS,
  MAX_UNIT_ID_BYTES,
  MAX_VARIANTS,
  assignVariant,
  bucketFor,
  encodeUnitId,
  hashInput,
  validateSalt,
  validateVariants,
  type Variant,
} from "./assign.js";
export {
  assign,
  fetchExperimentConfig,
  parseExperimentConfig,
  type ExperimentConfig,
  type FetchConfigOptions,
} from "./config.js";
export { ExperimentLabError, type ErrorCode } from "./errors.js";
export { sha256, toHex } from "./sha256.js";
