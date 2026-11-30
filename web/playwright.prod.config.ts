import { defineConfig, devices } from '@playwright/test'

// Checks the DEPLOYED site (docs/deploy-plan.md, D-061): no local stack is started.
//   PROD_WEB_URL=https://<project>.pages.dev PROD_API_URL=https://<api>.onrender.com make e2e:prod
// It creates one visitor sandbox with one Playground run (deleted after 24 h) and never
// uses an admin token or live AI quota.
const web = process.env.PROD_WEB_URL
const apiUrl = process.env.PROD_API_URL
if (!web || !apiUrl) {
  throw new Error('Set PROD_WEB_URL (the Pages URL) and PROD_API_URL (the Render URL), e.g. PROD_WEB_URL=https://experimentlab.pages.dev PROD_API_URL=https://experimentlab-api.onrender.com make e2e:prod')
}

export default defineConfig({
  testDir: './e2e',
  testMatch: /prod\.spec\.ts/,
  workers: 1,
  timeout: 180_000, // a sleeping free-tier API can take a minute to wake
  expect: { timeout: 90_000 },
  reporter: [['list']],
  use: { baseURL: web, trace: 'retain-on-failure' },
  projects: [{ name: 'prod', use: { ...devices['Desktop Chrome'] } }],
})
