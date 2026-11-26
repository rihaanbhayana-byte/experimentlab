import { handleRequest } from "./handler.js";
import { PgStore } from "./store.js";

export interface Env {
  /** Postgres connection string (secret). */
  DATABASE_URL: string;
  /** Comma-separated origins allowed to send events from browsers. */
  ALLOWED_ORIGINS?: string;
}

export function parseOrigins(value: string | undefined): Set<string> {
  return new Set(
    (value ?? "")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean),
  );
}

export default {
  fetch(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
    return handleRequest(request, {
      openStore: () => PgStore.connect(env.DATABASE_URL),
      allowedOrigins: parseOrigins(env.ALLOWED_ORIGINS),
      now: Date.now,
      waitUntil: (p) => ctx.waitUntil(p),
    });
  },
} satisfies ExportedHandler<Env>;
