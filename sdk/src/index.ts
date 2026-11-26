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
  ExperimentLabClient,
  Experiment,
  browserPageHidden,
  createClient,
  uuidv4,
  type ClientOptions,
  type ExposeOptions,
  type IngestResponse,
  type PageHiddenSubscriber,
  type RejectedEvent,
  type Scheduler,
} from "./client.js";
export {
  assign,
  fetchExperimentConfig,
  parseExperimentConfig,
  type ExperimentConfig,
  type FetchConfigOptions,
} from "./config.js";
export { ExperimentLabError, type ErrorCode } from "./errors.js";
export {
  EVENT_ID_PATTERN,
  EVENT_NAME_PATTERN,
  EXPERIMENT_KEY_PATTERN,
  MAX_BATCH_BYTES,
  MAX_BATCH_EVENTS,
  SCHEMA_VERSIONS,
  SEGMENT_PATTERN,
  VARIANT_KEY_PATTERN,
  assertTrackInput,
  segmentError,
  validateWireEvent,
  type EventBatch,
  type EventRejection,
  type ExposureEvent,
  type SchemaVersion,
  type TrackEvent,
  type TrackProperties,
  type ValidationResult,
  type WireEvent,
} from "./events.js";
export { sha256, toHex } from "./sha256.js";
export {
  VISITOR_ID_STORAGE_KEY,
  defaultStorage,
  getOrCreateVisitorId,
  memoryStorage,
  type KeyValueStorage,
} from "./visitor.js";
