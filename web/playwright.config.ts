import { defineConfig, devices } from '@playwright/test'

// The whole stack runs locally (e2e/global-setup.ts): a throwaway Postgres container,
// migrations + the SIMULATED seed, the API under uvicorn and the Vite dev server. The
// dashboard and the API are on different ports, so every call goes through CORS.
export const WEB_PORT = Number(process.env.E2E_WEB_PORT ?? 18766)
export const API_PORT = Number(process.env.E2E_API_PORT ?? 18765)

export default defineConfig({
  testDir: './e2e',
  globalSetup: './e2e/global-setup.ts',
  globalTeardown: './e2e/global-teardown.ts',
  fullyParallel: false,
  workers: 1,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: [['list']],
  use: {
    baseURL: `http://localhost:${WEB_PORT}`,
    viewport: { width: 1440, height: 900 },
    trace: 'retain-on-failure',
  },
  projects: [
    { name: 'e2e', testMatch: /flows\.spec\.ts/, use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } } },
    // Needs a freshly seeded stack of its own, so it only runs via `npm run screenshots`.
    ...(process.env.SCREENSHOTS === '1'
      ? [{ name: 'screenshots', testMatch: /screenshots\.spec\.ts/, use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } } }]
      : []),
  ],
})
