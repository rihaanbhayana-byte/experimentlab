import type { Variant } from "experimentlab-sdk";
import pg from "pg";

export type ExperimentStatus = "draft" | "locked" | "running" | "stopped" | "concluded";

export interface ExperimentInfo {
  readonly id: string; // bigint as text
  readonly key: string;
  readonly salt: string;
  readonly variants: readonly Variant[];
  readonly status: ExperimentStatus;
}

export interface EventRow {
  readonly event_id: string;
  readonly experiment_id: string;
  readonly type: "exposure" | "track";
  readonly unit_id: string;
  readonly variant: string | null;
  readonly name: string | null;
  readonly value: number | null;
  readonly latency_ms: number | null;
  readonly cost_usd: number | null;
  readonly quality_score: number | null;
  readonly client_ts: string; // ISO 8601
  readonly schema_version: number; // wire schema version (1 or 2, D-038)
  readonly segment: string | null; // version 2 exposures only
}

/** Storage used by the handler; PgStore in production, a fake in unit tests. */
export interface IngestStore {
  loadExperiments(keys: readonly string[]): Promise<Map<string, ExperimentInfo>>;
  /** Insert rows idempotently; returns the event ids that were newly inserted. */
  insertEvents(rows: readonly EventRow[]): Promise<Set<string>>;
}

const LOAD_SQL = `
  select e.id::text as id, e.key, e.salt, experimentlab_status(e.id) as status,
         (select json_agg(json_build_object('key', v.key, 'weight', v.weight) order by v.position)
            from variants v where v.experiment_id = e.id) as variants
  from experiments e
  where e.key = any($1::text[])`;

// One statement per batch. The events table's trigger re-checks running status and the
// exposure assignment, so this stays correct even if the experiment stops mid-request.
const INSERT_SQL = `
  insert into events (event_id, experiment_id, type, unit_id, variant, name,
                      value, latency_ms, cost_usd, quality_score, client_ts,
                      schema_version, segment)
  select * from unnest($1::uuid[], $2::bigint[], $3::text[], $4::text[], $5::text[], $6::text[],
                       $7::float8[], $8::float8[], $9::float8[], $10::float8[], $11::timestamptz[],
                       $12::smallint[], $13::text[])
  on conflict (event_id) do nothing
  returning event_id::text`;

/** node-postgres over Workers TCP sockets; one connection per request (D-019). */
export class PgStore implements IngestStore {
  constructor(private readonly client: pg.Client) {}

  static async connect(connectionString: string): Promise<PgStore> {
    const client = new pg.Client({ connectionString });
    await client.connect();
    return new PgStore(client);
  }

  close(): Promise<void> {
    return this.client.end();
  }

  async loadExperiments(keys: readonly string[]): Promise<Map<string, ExperimentInfo>> {
    const result = await this.client.query<ExperimentInfo>(LOAD_SQL, [keys]);
    return new Map(result.rows.map((row) => [row.key, { ...row, variants: row.variants ?? [] }]));
  }

  async insertEvents(rows: readonly EventRow[]): Promise<Set<string>> {
    if (rows.length === 0) return new Set();
    const col = <K extends keyof EventRow>(k: K) => rows.map((r) => r[k]);
    const result = await this.client.query<{ event_id: string }>(INSERT_SQL, [
      col("event_id"),
      col("experiment_id"),
      col("type"),
      col("unit_id"),
      col("variant"),
      col("name"),
      col("value"),
      col("latency_ms"),
      col("cost_usd"),
      col("quality_score"),
      col("client_ts"),
      col("schema_version"),
      col("segment"),
    ]);
    return new Set(result.rows.map((r) => r.event_id));
  }
}
