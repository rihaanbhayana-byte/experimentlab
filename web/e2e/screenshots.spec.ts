// Captures every screen into docs/screenshots/ (run: npm run screenshots), light and dark,
// at 1280px, plus tablet and phone checks. All data shown is SIMULATED (seed script +
// experiments created here as simulated).
import { expect, test, type Page } from '@playwright/test'
import { join } from 'node:path'
import { ADMIN_TOKEN, REPO } from './stack.ts'

const OUT = join(REPO, 'docs', 'screenshots')

async function shot(page: Page, name: string, theme: 'light' | 'dark', fullPage = true): Promise<void> {
  await page.emulateMedia({ colorScheme: theme })
  const current = await page.evaluate(() => document.documentElement.dataset.theme ?? 'light')
  if (current !== theme) {
    // Use the real toggle: no reload, so unsaved form state survives between captures.
    await page.getByRole('button', { name: `Switch to ${theme} mode` }).click()
  }
  await page.waitForLoadState('networkidle')
  await page.waitForSelector('.loading', { state: 'detached' })
  // Full-page captures: sticky elements would be pinned mid-page, so make them static.
  await page.addStyleTag({ content: '.topbar, .sticky { position: static !important; }' })
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.mouse.move(0, 0)
  await page.screenshot({ path: join(OUT, `${name}-${theme}.png`), fullPage })
}

async function both(page: Page, name: string, fullPage = true): Promise<void> {
  await shot(page, name, 'light', fullPage)
  await shot(page, name, 'dark', fullPage)
  await page.getByRole('button', { name: 'Switch to light mode' }).click()
}

/** Open a page in light mode; `guide` keeps the first-run guide on Home (dismissed otherwise). */
async function open(page: Page, path: string, ready: (p: Page) => Promise<void>, guide = false): Promise<void> {
  await page.goto(path)
  await page.evaluate((g) => {
    localStorage.setItem('experimentlab_theme', 'light')
    if (g) localStorage.removeItem('experimentlab_guide_dismissed')
    else localStorage.setItem('experimentlab_guide_dismissed', '1')
  }, guide)
  await page.reload()
  await ready(page)
}

async function admin(page: Page): Promise<void> {
  await page.goto('/')
  await page.evaluate((t) => sessionStorage.setItem('experimentlab_admin_token', t), ADMIN_TOKEN)
}

test('home and the first-run guide', async ({ page }) => {
  await open(page, '/', (p) => expect(p.locator('tr[data-key]')).toHaveCount(3))
  await both(page, '01-home')
  await open(page, '/', (p) => expect(p.getByRole('region', { name: 'How ExperimentLab works' })).toBeVisible(), true)
  await page.getByRole('region', { name: 'How ExperimentLab works' }).getByRole('button', { name: 'Next' }).click()
  await both(page, '02-first-run-guide', false)
})

test('results', async ({ page }) => {
  const verdict = (p: Page) => expect(p.getByRole('region', { name: 'Verdict' })).toBeVisible()
  await open(page, '/experiments/ai-onboarding-tips/results', verdict)
  await both(page, '06-results-clear-win')
  await open(page, '/experiments/ai-product-recs/results', verdict)
  await both(page, '07-results-tradeoff')
  await open(page, '/experiments/support-model-upgrade/results', verdict)
  await both(page, '08-results-underpowered')
  // A glossary tip, open.
  await page.getByRole('region', { name: 'Verdict' }).getByRole('button', { name: /Early peeking/ }).click()
  await page.screenshot({ path: join(OUT, '08b-glossary-tip-light.png'), clip: { x: 0, y: 0, width: 1280, height: 700 } })
})

test('memo and offline vs online', async ({ page }) => {
  await open(page, '/experiments/ai-product-recs/memo', (p) => expect(p.getByRole('article', { name: 'Decision memo' })).toBeVisible())
  await both(page, '11-decision-memo-draft')
  await open(page, '/offline-online', (p) => expect(p.getByRole('img', { name: /experiments/ }).first()).toBeVisible())
  await both(page, '12-offline-vs-online')
})

test('studio: guided steps, review, then the locked plan with an amendment', async ({ page }) => {
  await admin(page)
  await open(page, '/new', (p) => expect(p.getByLabel('Name')).toBeVisible())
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
  await open(page, '/experiments/ai-product-recs/results', (p) => expect(p.getByRole('region', { name: 'Verdict' })).toBeVisible())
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
  await open(page, '/experiments/ai-onboarding-tips/results', (p) => expect(p.getByRole('region', { name: 'Verdict' })).toBeVisible())
  await shot(page, '13-tablet-results', 'light')
  await page.setViewportSize({ width: 390, height: 844 })
  await open(page, '/experiments/ai-onboarding-tips/memo', (p) => expect(p.getByRole('article', { name: 'Decision memo' })).toBeVisible())
  await shot(page, '14-phone-memo', 'light')
})
