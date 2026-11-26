import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    include: ["test/**/*.test.ts"],
    coverage: {
      provider: "v8",
      // store.ts (PgStore) and the fetch entrypoint run inside workerd against real
      // Postgres; they are covered by the end-to-end test (api/tests/test_e2e_pipeline.py).
      include: ["src/handler.ts", "src/bots.ts"],
      reporter: ["text"],
      thresholds: { lines: 95, branches: 95, functions: 95, statements: 95 },
    },
  },
});
