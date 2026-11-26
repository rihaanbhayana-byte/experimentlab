/**
 * Error codes. The first three match the Python implementation (api/assignment) and the
 * `code` field of testdata/assignment_vectors.json invalid cases.
 */
export type ErrorCode =
  | "invalid_salt"
  | "invalid_unit_id"
  | "invalid_variants"
  | "invalid_config"
  | "invalid_event"
  | "delivery_failed"
  | "events_rejected"
  | "queue_overflow"
  | "not_found"
  | "not_locked"
  | "fetch_failed";

export class ExperimentLabError extends Error {
  readonly code: ErrorCode;
  readonly status: number | undefined;

  constructor(code: ErrorCode, message: string, status?: number) {
    super(message);
    this.name = "ExperimentLabError";
    this.code = code;
    this.status = status;
  }
}
