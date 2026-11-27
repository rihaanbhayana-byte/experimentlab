// Captures every screen into docs/screenshots/ (run: npm run screenshots).
// All data shown is SIMULATED (seed script + an experiment created here as simulated).
import { expect, test, type Page } from '@playwright/test'
import { join } from 'node:path'
import { ADMIN_TOKEN, REPO } from './stack.ts'

const OUT = join(REPO, 'docs', 'screenshots')

async function shot(page: Page, name: string, theme: 'light' | 'dark'): Promise<void> {
  await page.emulateMedia({ colorScheme: theme })
  const current = await page.evaluate(() => localStorage.getItem('experimentlab_theme') ?? 'light')
  if (current !== theme) {
    // Save the preference and reload, so the page (and its theme toggle) start in this theme.
    await page.evaluate((t) => localStorage.setItem('experimentlab_theme', t), theme)
    await page.reload()
  }
  await page.waitForLoadState('networkidle')
  await page.waitForSelector('.loading', { state: 'detached' })
  // Full-page captures: sticky elements would be pinned mid-page, so make them static.
  await page.addStyleTag({ content: '.topbar, .sticky { position: static !important; }' })
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.mouse.move(0, 0)
  await page.screenshot({ path: join(OUT, `${name}-${theme}.png`), fullPage: true })
}

async function open(page: Page, path: string, ready: (p: Page) => Promise<void>): Promise<void> {
  await page.goto(path)
  await page.evaluate(() => localStorage.setItem('experimentlab_theme', 'light'))
  await page.reload()
  await ready(page)
}

test('experiments list', async ({ page }) => {
  await open(page, '/', (p) => expect(p.locator('tr[data-key]')).toHaveCount(3))
  await shot(page, '01-experiments-list', 'light')
  await shot(page, '01-experiments-list', 'dark')
})

test('results', async ({ page }) => {
  const verdict = (p: Page) => expect(p.getByRole('region', { name: 'Verdict' })).toBeVisible()
  await open(page, '/experiments/ai-onboarding-tips/results', verdict)
  await shot(page, '04-results-clear-win', 'light')
  await shot(page, '04-results-clear-win', 'dark')
  await open(page, '/experiments/ai-product-recs/results', verdict)
  await shot(page, '05-results-guardrail-tradeoff', 'light')
  await open(page, '/experiments/support-model-upgrade/results', verdict)
  await shot(page, '06-results-underpowered', 'light')
  await shot(page, '06-results-underpowered', 'dark')
})

test('memo and offline vs online', async ({ page }) => {
  await open(page, '/experiments/ai-product-recs/memo', (p) => expect(p.getByRole('article', { name: 'Decision memo' })).toBeVisible())
  await shot(page, '07-decision-memo', 'light')
  await open(page, '/offline-online', (p) => expect(p.getByRole('img', { name: /experiments/ }).first()).toBeVisible())
  await shot(page, '08-offline-vs-online', 'light')
  await shot(page, '08-offline-vs-online', 'dark')
})

test('studio: designer, then locked with an amendment', async ({ page }) => {
  await page.goto('/')
  await page.evaluate((t) => sessionStorage.setItem('experimentlab_admin_token', t), ADMIN_TOKEN)
  await page.goto('/new')
  await page.getByLabel('Name').fill('Smart reply suggestions')
  await page.getByLabel('Experiment key').fill('smart-replies')
  await page.getByRole('checkbox', { name: /Simulated experiment/ }).check()
  await page.getByLabel('Hypothesis').fill('Suggested replies written by the model raise the share of support conversations that get a customer reply within an hour.')
  await page.getByLabel('Primary key').fill('replied')
  await page.getByLabel('Primary baseline').fill('0.30')
  await page.getByLabel('MDE').fill('0.03')
  await page.getByRole('button', { name: 'Secondary', exact: true }).click()
  await page.getByLabel('Secondary 1 key').fill('reply_quality')
  await page.getByLabel('Secondary 1 type').selectOption('ratio')
  await page.getByLabel('Secondary 1 event').fill('ai_response')
  await page.getByLabel('Secondary 1 field').selectOption('quality_score')
  await page.getByLabel('Secondary 1 denominator').fill('ai_response')
  await page.getByRole('button', { name: 'Guardrail', exact: true }).click()
  await page.getByLabel('Guardrail 1 key').fill('latency_p95')
  await page.getByLabel('Guardrail 1 max degradation').fill('250')
  await page.getByRole('button', { name: 'Guardrail', exact: true }).click()
  await page.getByLabel('Guardrail 2 key').fill('cost_per_reply')
  await page.getByLabel('Guardrail 2 type').selectOption('ratio')
  await page.getByLabel('Guardrail 2 max degradation').fill('0.002')
  await page.getByLabel('Guardrail 2 field').selectOption('cost_usd')
  await page.getByLabel('Guardrail 2 denominator').fill('ai_response')
  await page.getByLabel('Decision rule').fill('Ship if the reply rate rises significantly at the planned sample size, with p95 latency within +250 ms and cost per reply within +$0.002.')
  await page.getByLabel('Expected units per day').fill('800')
  await expect(page.getByTestId('designer-days')).toHaveText(/days$/)
  await shot(page, '02-studio-designer', 'light')

  await page.getByRole('button', { name: 'Create draft' }).click()
  await expect(page).toHaveURL(/smart-replies$/)
  await page.getByLabel('Eval name').fill('Reply judge set (400 threads)')
  await page.getByLabel('Predicted delta').fill('0.04')
  await page.getByLabel('Predicted SE').fill('0.012')
  await page.getByRole('button', { name: 'Add offline eval' }).click()
  await expect(page.getByText('Reply judge set (400 threads)')).toBeVisible()
  await page.getByRole('button', { name: /Lock pre-registration/ }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Lock pre-registration' }).click()
  await expect(page.getByTestId('prereg-hash')).toHaveText(/^[0-9a-f]{64}$/)
  await page.getByRole('button', { name: 'Propose amendment' }).click()
  await page.getByLabel('Guardrail 1 max degradation').fill('300')
  await page.getByLabel('Amendment reason').fill('Infra team confirmed +300 ms at p95 is acceptable for this surface.')
  await page.getByRole('button', { name: 'Record amendment' }).click()
  await expect(page.locator('[data-amendment="1"]')).toBeVisible()
  await shot(page, '03-studio-locked', 'light')
  await shot(page, '03-studio-locked', 'dark')
})

// Phase 5. The stack's analyst is the deterministic test-only fake (api/tests/fake_analyst.py),
// labelled "fake" in the panel; it passes the real number-trace checks.
test('analyst: critique, analysis, conclude and the frozen memo', async ({ page }) => {
  await page.goto('/')
  await page.evaluate((t) => sessionStorage.setItem('experimentlab_admin_token', t), ADMIN_TOKEN)

  await open(page, '/new', (p) => expect(p.getByLabel('Name')).toBeVisible())
  await page.getByLabel('Name').fill('Shorter AI answers')
  await page.getByLabel('Experiment key').fill('shorter-answers')
  await page.getByRole('checkbox', { name: /Simulated experiment/ }).check()
  await page.getByLabel('Hypothesis').fill('Shorter answers from the assistant raise the share of users who rate an answer helpful.')
  await page.getByLabel('Primary key').fill('helpful')
  await page.getByLabel('Primary baseline').fill('0.30')
  await page.getByLabel('MDE').fill('0.09')
  await page.getByLabel('Decision rule').fill('Ship if the helpful rate rises significantly.')
  await page.getByRole('button', { name: 'Create draft' }).click()
  const critique = page.getByRole('region', { name: 'Design critique' })
  await critique.getByRole('button', { name: 'Critique design' }).click()
  await expect(critique.locator('[data-trace="passed"]')).toBeVisible()
  await shot(page, '09-design-critique', 'light')
  await shot(page, '09-design-critique', 'dark')

  await open(page, '/experiments/ai-product-recs/results', (p) => expect(p.getByRole('region', { name: 'Verdict' })).toBeVisible())
  const panel = page.getByRole('region', { name: 'Skeptic analyst' })
  await panel.getByRole('button', { name: 'Run analysis' }).click()
  await expect(panel.locator('[data-trace="passed"]')).toBeVisible()
  await shot(page, '10-results-analyst', 'light')
  await shot(page, '10-results-analyst', 'dark')

  await page.getByRole('button', { name: 'Conclude' }).click()
  const dialog = page.getByRole('dialog', { name: 'Conclude the experiment' })
  await dialog.getByLabel('Rationale').fill('Returns rose beyond the guardrail; rework ranking to avoid low-fit items, then rerun.')
  await dialog.getByLabel('Decided by').fill('Growth PM')
  await page.screenshot({ path: join(OUT, '11-conclude-dialog-light.png') })
  await dialog.getByRole('button', { name: 'Conclude: Iterate' }).click()
  await expect(page.locator('[data-memo="frozen"]')).toBeVisible()
  await shot(page, '12-decision-memo-concluded', 'light')
})
