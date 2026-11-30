// Smoke test of the deployed site (playwright.prod.config.ts). Read-mostly: one visitor
// sandbox and one Playground run, both deleted after 24 h. No admin token, no AI quota
// (the Explain answer on day 2 comes from the keep-collecting rule, not a model).
import { expect, test } from '@playwright/test'

const WEB = new URL(process.env.PROD_WEB_URL!).origin
const API = process.env.PROD_API_URL!.replace(/\/$/, '')

test('the API is up, migrated, and allows only the dashboard origin', async ({ request }) => {
  const health = await request.get(`${API}/health`, { timeout: 120_000 })
  expect(health.ok()).toBe(true)
  const body = await health.json()
  expect(body).toMatchObject({ status: 'ok', database: 'ok', api_revision: 4 })
  const ok = await request.get(`${API}/health`, { headers: { Origin: WEB } })
  expect(ok.headers()['access-control-allow-origin']).toBe(WEB)
  const other = await request.get(`${API}/health`, { headers: { Origin: 'https://example.com' } })
  expect(other.headers()['access-control-allow-origin']).toBeUndefined()
  // Errors carry no stack traces or internals.
  const missing = await request.get(`${API}/playground/runs/not-a-uuid`)
  expect(missing.status()).toBe(422)
  expect(await missing.text()).not.toMatch(/Traceback|File "/)
})

test('deep links load the app (Pages _redirects)', async ({ page }) => {
  for (const path of ['/app/playground', '/app/experiments', '/app/settings']) {
    const r = await page.goto(path)
    expect(r?.status(), path).toBe(200)
    await expect(page.locator('#main')).toBeVisible()
  }
})

test('a fresh visitor plays a scenario to the reveal with no errors', async ({ page }) => {
  const problems: string[] = []
  page.on('console', (m) => { if (m.type() === 'error') problems.push(`console: ${m.text()}`) })
  page.on('pageerror', (e) => problems.push(`page: ${e.message}`))
  page.on('response', (r) => { if (r.status() >= 400) problems.push(`${r.status()} ${r.url()}`) })
  await page.goto('/')
  await page.locator('[data-entry="playground"]').getByRole('link', { name: /Try it live/ }).click()
  await page.locator('[data-scenario="early-winner"]').getByRole('button', { name: 'Start' }).click()
  await expect(page.getByText('Hidden truth locked. Revealed when you decide.')).toBeVisible()
  await page.getByRole('button', { name: 'Play' }).click()
  await expect(page.locator('[data-tempted]')).toBeVisible()
  await page.getByRole('button', { name: 'Ship it', exact: true }).click()
  const warning = page.getByRole('dialog', { name: /you're peeking/ })
  await expect(warning.locator('[data-fpr]')).toHaveText('8.3%')
  await warning.getByRole('button', { name: 'Keep watching' }).click()
  await page.getByRole('button', { name: /Explain this/ }).click()
  await expect(page.locator('[data-answer-source="rule"] [data-trace="passed"]')).toContainText('Verified')
  await page.getByRole('button', { name: 'Ship it', exact: true }).click()
  await page.getByRole('dialog', { name: /you're peeking/ }).getByRole('button', { name: 'Ship it anyway' }).click()
  await expect(page.getByRole('heading', { name: /Wrong call/ })).toBeVisible()
  await expect(page.locator('[data-truth]')).toContainText('no effect')
  expect(problems).toEqual([])
})

test('the landing page fits a phone', async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 } })
  const page = await context.newPage()
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0)
  await context.close()
})
