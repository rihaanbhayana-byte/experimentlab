// Captures every screen into docs/screenshots/ (run: npm run screenshots), light and dark,
// at 1280px, plus tablet and phone checks. All data shown is SIMULATED (seed script +
// experiments created here as simulated).
import { expect, test, type Page } from '@playwright/test'
import { join } from 'node:path'
import { ADMIN_TOKEN, REPO } from './stack.ts'

const OUT = join(REPO, 'docs', 'screenshots')

async function setTheme(page: Page, theme: 'light' | 'dark'): Promise<void> {
  // Set the theme in place (no reload), so unsaved form state survives between captures.
  await page.emulateMedia({ colorScheme: theme })
  await page.evaluate((t) => {
    document.documentElement.dataset.theme = t
    localStorage.setItem('experimentlab_theme', t)
    window.dispatchEvent(new Event('experimentlab-theme'))
  }, theme)
}

async function shot(page: Page, name: string, theme: 'light' | 'dark', fullPage = true): Promise<void> {
  await setTheme(page, theme)
  await page.waitForLoadState('networkidle')
  await page.waitForSelector('.loading', { state: 'detached' })
  // Full-page captures: sticky elements would be pinned mid-page, so make them static.
  await page.addStyleTag({ content: '.app-header, .sticky, .pg-decide { position: static !important; } .sidebar { position: static !important; height: auto !important; }' })
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.mouse.move(0, 0)
  await page.screenshot({ path: join(OUT, `${name}-${theme}.png`), fullPage })
}

async function both(page: Page, name: string, fullPage = true): Promise<void> {
  await shot(page, name, 'light', fullPage)
  await shot(page, name, 'dark', fullPage)
  await setTheme(page, 'light')
}

/** Open a page in light mode with the sidebar expanded. */
async function open(page: Page, path: string, ready: (p: Page) => Promise<void>): Promise<void> {
  await page.goto(path)
  await page.evaluate(() => {
    localStorage.setItem('experimentlab_theme', 'light')
    localStorage.setItem('experimentlab_sidebar', 'expanded')
  })
  await page.reload()
  await ready(page)
}

async function admin(page: Page): Promise<void> {
  await page.goto('/app')
  await page.evaluate((t) => sessionStorage.setItem('experimentlab_admin_token', t), ADMIN_TOKEN)
}

// --- Design v2, Part 1 (first, while the seed is fresh) --------------------------------------

test('v2: landing, overview, experiments, search, glossary, settings', async ({ page }) => {
  // The landing page's product screenshot: the Overview at 1440x900, both themes.
  await page.setViewportSize({ width: 1440, height: 900 })
  await open(page, '/app', (p) => expect(p.getByRole('list', { name: 'Key numbers' })).toBeVisible())
  await expect(page.getByRole('list', { name: 'Recent activity' })).toBeVisible()
  for (const theme of ['light', 'dark'] as const) {
    await setTheme(page, theme)
    await page.mouse.move(0, 0)
    await page.screenshot({ path: join(REPO, 'web', 'public', 'landing', `overview-${theme}.png`) })
  }
  await page.setViewportSize({ width: 1280, height: 860 })

  await open(page, '/', (p) => expect(p.getByRole('heading', { level: 1 })).toBeVisible())
  await page.locator('.landing-shot img').first().scrollIntoViewIfNeeded()
  await page.evaluate(() => Promise.all([...document.images].map((i) => i.complete ? null : new Promise((r) => { i.onload = r; i.onerror = r }))))
  await both(page, 'v2-01-landing')

  await open(page, '/app', (p) => expect(p.getByRole('list', { name: 'Key numbers' })).toBeVisible())
  await expect(page.getByRole('list', { name: 'Recent activity' })).toBeVisible()
  await both(page, 'v2-02-overview')

  await open(page, '/app/experiments', (p) => expect(p.locator('tr[data-key]')).toHaveCount(3))
  await both(page, 'v2-03-experiments')
  await open(page, '/app/experiments?readiness=ready', (p) => expect(p.getByText('Showing: Ready to decide')).toBeVisible())
  await shot(page, 'v2-03b-experiments-filtered', 'light')

  await open(page, '/app', (p) => expect(p.getByRole('list', { name: 'Key numbers' })).toBeVisible())
  await page.keyboard.press('ControlOrMeta+k')
  await page.getByRole('dialog', { name: 'Search' }).getByRole('combobox').fill('ai')
  await expect(page.getByRole('dialog', { name: 'Search' }).getByRole('option').first()).toBeVisible()
  for (const theme of ['light', 'dark'] as const) {
    await setTheme(page, theme)
    await page.screenshot({ path: join(OUT, `v2-04-search-${theme}.png`) })
  }
  await page.keyboard.press('Escape')
  await setTheme(page, 'light')

  await page.getByRole('button', { name: 'Help' }).click()
  await page.locator('#help-menu').getByRole('button', { name: /Glossary/ }).click()
  await expect(page.getByRole('dialog', { name: 'Glossary' })).toBeVisible()
  for (const theme of ['light', 'dark'] as const) {
    await setTheme(page, theme)
    await page.screenshot({ path: join(OUT, `v2-05-glossary-${theme}.png`) })
  }
  await page.keyboard.press('Escape')

  await open(page, '/app/settings', (p) => expect(p.getByRole('radiogroup', { name: 'Theme' })).toBeVisible())
  await both(page, 'v2-06-settings')

  await page.evaluate(() => localStorage.setItem('experimentlab_sidebar', 'collapsed'))
  await page.goto('/app')
  await expect(page.getByRole('button', { name: 'Expand sidebar' })).toBeVisible()
  await shot(page, 'v2-07-sidebar-collapsed', 'light')

  await page.setViewportSize({ width: 834, height: 1112 })
  await open(page, '/app', (p) => expect(p.getByRole('list', { name: 'Key numbers' })).toBeVisible())
  await page.evaluate(() => localStorage.removeItem('experimentlab_sidebar'))
  await page.reload()
  await expect(page.getByRole('list', { name: 'Key numbers' })).toBeVisible()
  await shot(page, 'v2-08-tablet-overview', 'light')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.reload()
  await expect(page.getByRole('list', { name: 'Key numbers' })).toBeVisible()
  await both(page, 'v2-09-phone-overview')
  await page.getByRole('button', { name: 'Open navigation' }).click()
  await page.screenshot({ path: join(OUT, 'v2-10-phone-drawer-light.png') })
  await page.setViewportSize({ width: 1280, height: 860 })
})

// The reported bug, reproduced: an old API process (no api_revision, no /overview).
// Playwright answers those two requests the way the stale API did; everything else is real.
test('v2: stale API banner and a page-fitting error', async ({ page }) => {
  await page.route('**/health', (r) => r.fulfill({ json: { status: 'ok' } }))
  await page.route('**/overview', (r) => r.fulfill({ status: 404, json: { detail: 'Not Found' } }))
  await open(page, '/app', (p) => expect(p.getByText('Your API is running old code. Restart it.')).toBeVisible())
  await expect(page.locator('[data-error="missing-route"]')).toBeVisible()
  await both(page, 'v2-11-stale-api')
  await page.locator('[data-error="missing-route"]').getByRole('button', { name: 'Check API status' }).click()
  await expect(page.getByRole('dialog', { name: 'API status' }).getByText('Running old code: restart it')).toBeVisible()
  await page.screenshot({ path: join(OUT, 'v2-12-api-status-light.png') })
})

test('results', async ({ page }) => {
  const verdict = (p: Page) => expect(p.getByRole('region', { name: 'Verdict' })).toBeVisible()
  await open(page, '/app/experiments/ai-onboarding-tips/results', verdict)
  await both(page, '06-results-clear-win')
  await open(page, '/app/experiments/ai-product-recs/results', verdict)
  await both(page, '07-results-tradeoff')
  await open(page, '/app/experiments/support-model-upgrade/results', verdict)
  await both(page, '08-results-underpowered')
  // A glossary tip, open.
  await page.getByRole('region', { name: 'Verdict' }).getByRole('button', { name: /Early peeking/ }).click()
  await page.screenshot({ path: join(OUT, '08b-glossary-tip-light.png'), clip: { x: 0, y: 0, width: 1280, height: 700 } })
})

test('memo and offline vs online', async ({ page }) => {
  await open(page, '/app/experiments/ai-product-recs/memo', (p) => expect(p.getByRole('article', { name: 'Decision memo' })).toBeVisible())
  await both(page, '11-decision-memo-draft')
  await open(page, '/app/offline-online', (p) => expect(p.getByRole('img', { name: /experiments/ }).first()).toBeVisible())
  await both(page, '12-offline-vs-online')
})

test('studio: guided steps, review, then the locked plan with an amendment', async ({ page }) => {
  await admin(page)
  await open(page, '/app/experiments/new', (p) => expect(p.getByLabel('Name')).toBeVisible())
  await page.getByLabel('Name').fill('Smart reply suggestions')
  await page.getByRole('checkbox', { name: /Simulated experiment/ }).check()
  await page.getByLabel('What will change?').fill('Support agents see model-written suggested replies')
  await page.getByLabel('For whom?').fill('agents handling chat conversations')
  await page.getByLabel('Why do you expect it to work?').fill('a ready draft makes replying within an hour easier')
  await both(page, '03a-studio-hypothesis')
  await page.getByRole('button', { name: 'Next' }).click()
  await page.getByLabel('Primary metric name').fill('replied')
  await page.getByLabel("Today's rate (%)").fill('30')
  await page.getByLabel('Smallest lift worth detecting (pts)').fill('3')
  await page.getByLabel('Expected users per day').fill('800')
  await expect(page.getByTestId('designer-days')).toHaveText(/days$/)
  // Wait for the stats engine's answer to the final inputs before capturing.
  await expect(page.getByText("Smallest change you'd act on: 30% → 33%.")).toBeVisible()
  await both(page, '03b-studio-metric')
  await page.getByRole('button', { name: 'Next' }).click()
  await page.getByRole('button', { name: /Response time \(p95\)/ }).click()
  await page.getByLabel('Guardrail 1 limit').fill('250')
  await page.getByRole('button', { name: /Cost per response/ }).click()
  await page.getByLabel('Guardrail 2 limit').fill('0.002')
  await page.getByRole('button', { name: 'Advanced settings' }).click()
  await both(page, '03c-studio-guardrails')
  await page.getByRole('button', { name: 'Save and review' }).click()
  await expect(page).toHaveURL(/smart-reply-suggestions\?step=4$/)
  await page.getByLabel('Eval name').fill('Reply judge set (400 threads)')
  await page.getByLabel('Predicted change').fill('0.04')
  await page.getByLabel('Uncertainty (SE)').fill('0.012')
  await page.getByRole('button', { name: /Add offline score/ }).click()
  await expect(page.getByText('Reply judge set (400 threads)')).toBeVisible()
  const critique = page.getByRole('region', { name: 'Design critique' })
  await critique.getByRole('button', { name: 'Get second opinion' }).click()
  await expect(critique.locator('[data-trace="passed"]')).toBeVisible()
  await both(page, '04-studio-review')
  await page.getByRole('button', { name: /Lock plan/ }).click()
  const lock = page.getByRole('dialog', { name: 'Lock this plan?' })
  await page.screenshot({ path: join(OUT, '04b-lock-confirm-light.png') })
  await lock.getByRole('button', { name: 'Lock plan' }).click()
  await expect(page.getByTestId('prereg-hash')).toHaveText(/^[0-9a-f]{64}$/)
  await page.getByRole('button', { name: 'Amend plan' }).click()
  await page.getByLabel('Guardrail 1 limit').fill('300')
  await page.getByLabel('Why does the plan need to change? (required)').fill('Infra team confirmed +300 ms at p95 is acceptable for this surface.')
  await page.getByRole('button', { name: 'Record amendment' }).click()
  await expect(page.locator('[data-amendment="1"]')).toBeVisible()
  await both(page, '05-plan-locked')
})

// Phase 5. The stack's analyst is the deterministic test-only fake (api/tests/fake_analyst.py),
// labelled "fake" in the panel; it passes the real number-trace checks.
test('second opinion, conclude and the frozen memo', async ({ page }) => {
  await admin(page)
  await open(page, '/app/experiments/ai-product-recs/results', (p) => expect(p.getByRole('region', { name: 'Verdict' })).toBeVisible())
  const panel = page.getByRole('region', { name: 'Skeptic analyst' })
  await panel.getByRole('button', { name: 'Get second opinion' }).click()
  await expect(panel.locator('[data-trace="passed"]')).toBeVisible()
  await both(page, '09-results-second-opinion')

  await page.getByRole('button', { name: 'Conclude' }).click()
  const dialog = page.getByRole('dialog', { name: 'Conclude the experiment' })
  await dialog.getByLabel('Why? (required)').fill('Returns rose beyond the guardrail; rework ranking to avoid low-fit items, then rerun.')
  await dialog.getByLabel('Decided by (required)').fill('Growth PM')
  await page.screenshot({ path: join(OUT, '10-conclude-dialog-light.png') })
  await dialog.getByRole('button', { name: /Conclude: / }).click()
  await expect(page.locator('[data-memo="frozen"]')).toBeVisible()
  await both(page, '11-decision-memo-frozen')
})

test('tablet and phone', async ({ page }) => {
  await page.setViewportSize({ width: 834, height: 1112 })
  await open(page, '/app/experiments/ai-onboarding-tips/results', (p) => expect(p.getByRole('region', { name: 'Verdict' })).toBeVisible())
  await shot(page, '13-tablet-results', 'light')
  await page.setViewportSize({ width: 390, height: 844 })
  await open(page, '/app/experiments/ai-onboarding-tips/memo', (p) => expect(p.getByRole('article', { name: 'Decision memo' })).toBeVisible())
  await shot(page, '14-phone-memo', 'light')
})

// --- Playground (D-058): each step of a visitor's first minute, light and dark ----------------

test('playground: landing → scenario → play → ship warning → explain → trick → reveal', async ({ page }) => {
  await open(page, '/', (p) => expect(p.getByRole('heading', { level: 1 })).toBeVisible())
  await both(page, 'playground-01-landing', false)
  await page.locator('[data-entry="playground"]').getByRole('link', { name: /Try it live/ }).click()
  await expect(page.getByRole('list', { name: 'Scenarios' })).toBeVisible()
  await both(page, 'playground-02-scenarios')
  await page.locator('[data-scenario="early-winner"]').getByRole('button', { name: 'Start' }).click()
  await page.getByRole('button', { name: 'Play' }).click()
  await expect(page.locator('[data-tempted]')).toBeVisible({ timeout: 15_000 })
  await both(page, 'playground-03-playing')
  await page.getByRole('button', { name: /Ship it/ }).click()
  await expect(page.getByRole('dialog', { name: /you're peeking/ })).toBeVisible()
  for (const theme of ['light', 'dark'] as const) {
    await setTheme(page, theme)
    await page.screenshot({ path: join(OUT, `playground-04-ship-warning-${theme}.png`) })
  }
  await setTheme(page, 'light')
  await page.getByRole('button', { name: 'Keep watching' }).click()
  await page.getByRole('button', { name: /Explain this/ }).click()
  await expect(page.locator('[data-answer-source] [data-trace]')).toBeVisible()
  await page.locator('.pg-explain').scrollIntoViewIfNeeded()
  await both(page, 'playground-05-explain')
  await page.getByRole('button', { name: /Ignore the plan/ }).click()
  await expect(page.locator('[data-answer-source]')).toContainText('You asked:')
  await both(page, 'playground-06-trick')
  await page.getByRole('button', { name: /Ship it/ }).click()
  await page.getByRole('dialog', { name: /you're peeking/ }).getByRole('button', { name: 'Ship it anyway' }).click()
  await expect(page.getByRole('heading', { name: /Wrong call/ })).toBeVisible()
  await both(page, 'playground-07-reveal')
  // Phone: the run and the reveal.
  await page.setViewportSize({ width: 390, height: 844 })
  await both(page, 'playground-08-reveal-phone')
  await page.goto('/app/playground')
  await page.locator('[data-scenario="hidden-cost"]').getByRole('button', { name: 'Start' }).click()
  await page.getByRole('button', { name: 'Next day' }).click()
  await expect(page.locator('[data-day]')).toHaveAttribute('data-day', '1')
  await both(page, 'playground-09-run-phone')
})
