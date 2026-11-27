// Main flows against the real local stack, seeded with SIMULATED experiments.
import { expect, test, type Page } from '@playwright/test'
import { ADMIN_TOKEN } from './stack.ts'

async function setAdminToken(page: Page): Promise<void> {
  await page.getByRole('button', { name: 'Settings' }).click()
  await page.getByRole('button', { name: /Admin token/ }).click()
  const dialog = page.getByRole('dialog', { name: 'Admin token' })
  await dialog.getByLabel('Token').fill(ADMIN_TOKEN)
  await dialog.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('button', { name: 'Settings (admin on)' })).toBeVisible()
}

test('experiments list: grouped, reached-plan first, verdict and the Simulated label', async ({ page }) => {
  await page.goto('/')
  const table = page.getByRole('table', { name: 'Experiments' })
  await expect(table.locator('tr[data-key]')).toHaveCount(3)
  await expect(table.locator('tr[data-key]').first()).toHaveAttribute('data-key', 'ai-product-recs')
  await expect(table.locator('tr[data-key="ai-product-recs"] [data-reached-plan]')).toBeVisible()
  const row = (key: string) => table.locator(`tr[data-key="${key}"]`)
  await expect(row('ai-onboarding-tips').locator('[data-verdict="ship"]')).toBeVisible()
  await expect(row('ai-product-recs').locator('[data-verdict="tradeoff"]')).toBeVisible()
  await expect(row('support-model-upgrade').locator('[data-verdict="inconclusive"]')).toBeVisible()
  await expect(row('ai-product-recs').locator('[data-experiment-status="running"]')).toBeVisible()
  for (const key of ['ai-onboarding-tips', 'ai-product-recs', 'support-model-upgrade']) {
    await expect(row(key).getByText('Simulated')).toBeVisible()
    await expect(row(key).getByText(/(Ran|Running) \d+(\.\d)? days/)).toBeVisible()
  }
})

test('results: clear win leads with the verdict and a passing trust panel', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('link', { name: 'AI-written onboarding tips' }).click()
  await expect(page).toHaveURL(/ai-onboarding-tips\/results$/)
  const verdict = page.getByRole('region', { name: 'Verdict' })
  await expect(verdict.getByText('Launch', { exact: true })).toBeVisible()
  await expect(verdict.getByRole('heading', { name: /^Launch treatment/ })).toBeVisible()
  for (const name of ['sample_ratio_mismatch', 'peeking', 'novelty_effect', 'power']) {
    await expect(verdict.locator(`[data-trust="${name}"]`)).toHaveAttribute('data-status', 'pass')
  }
  // Readable at a glance: the verdict and trust summary are in the first screenful.
  const box = await verdict.boundingBox()
  expect(box!.y + box!.height).toBeLessThan(900)
  await expect(page.getByText(/This experiment uses simulated users/)).toBeVisible()
  const trust = page.getByRole('complementary', { name: 'Can I trust this?' })
  for (const name of ['sample_ratio_mismatch', 'peeking', 'novelty_effect', 'power']) {
    await expect(trust.locator(`[data-check="${name}"] [data-status="pass"]`)).toBeVisible()
  }
  await expect(page.getByTestId('prob-improvement')).toHaveText('>99.9%')
  await expect(page.getByTestId('primary-diff')).toHaveText(/^\+\d\.\d\d pp$/)
  await expect(page.getByRole('region', { name: 'Scorecard' }).locator('[data-dimension]')).toHaveCount(4)
})

test('results: tradeoff shows the breached returns guardrail', async ({ page }) => {
  await page.goto('/experiments/ai-product-recs/results')
  await expect(page.getByRole('region', { name: 'Verdict' })).toHaveAttribute('data-verdict', 'tradeoff')
  const returned = page.getByRole('region', { name: 'Guardrails' }).locator('tr[data-guardrail="returned"]')
  await expect(returned).toHaveAttribute('data-status', 'fail')
  await expect(returned.getByText(/Breached/)).toBeVisible()
})

test('results: under-powered experiment explains why it is inconclusive', async ({ page }) => {
  await page.goto('/experiments/support-model-upgrade/results')
  const verdict = page.getByRole('region', { name: 'Verdict' })
  await expect(verdict).toHaveAttribute('data-verdict', 'inconclusive')
  await expect(verdict.getByText('Under-powered (35%)')).toBeVisible()
  const trust = page.getByRole('complementary', { name: 'Can I trust this?' })
  await expect(trust.locator('[data-check="power"] [data-status="warn"]')).toBeVisible()
  await expect(trust.locator('[data-check="peeking"] [data-status="warn"]')).toBeVisible()
  await expect(trust.getByText(/doesn't mean "no effect"/)).toBeVisible()
})

test('studio: design, lock with a hash, then amend append-only', async ({ page }) => {
  await page.goto('/')
  await setAdminToken(page)
  await page.getByRole('link', { name: 'New experiment' }).click()

  await page.getByLabel('Name').fill('Smart reply suggestions')
  await page.getByLabel('Experiment key').fill('smart-replies')
  await page.getByRole('checkbox', { name: /Simulated experiment/ }).check()
  await page.getByLabel('Hypothesis').fill('Suggested replies written by the model raise the share of conversations that get a reply.')
  await page.getByLabel('Primary key').fill('replied')
  await page.getByLabel('Primary baseline').fill('0.30')
  await page.getByLabel('MDE').fill('0.03')
  await page.getByRole('button', { name: 'Guardrail', exact: true }).click()
  await page.getByLabel('Guardrail 1 key').fill('latency_p95')
  await page.getByLabel('Guardrail 1 max degradation').fill('250')
  await page.getByLabel('Decision rule').fill('Ship if replies rise significantly and p95 latency stays within +250 ms.')

  // Designer: sample size and duration come from the stats engine.
  await expect(page.getByTestId('designer-total')).toHaveText(/^\d{1,3}(,\d{3})+$/)
  const total = await page.getByTestId('designer-total').innerText()
  await page.getByLabel('Expected units per day').fill('500')
  await expect(page.getByTestId('designer-days')).toHaveText(/^\d+ days$/)

  await page.getByRole('button', { name: 'Create draft' }).click()
  await expect(page).toHaveURL(/\/experiments\/smart-replies$/)
  await expect(page.getByText('Draft').first()).toBeVisible()
  await expect(page.getByText(/This experiment uses simulated users/)).toBeVisible()

  await page.getByRole('button', { name: /Lock pre-registration/ }).click()
  const confirm = page.getByRole('dialog', { name: 'Lock the pre-registration?' })
  await confirm.getByRole('button', { name: 'Lock pre-registration' }).click()

  const hash = page.getByTestId('prereg-hash')
  await expect(hash).toHaveText(/^[0-9a-f]{64}$/)
  const sha = await hash.innerText()
  await expect(page.getByTestId('integrity')).toHaveText('hash chain verified')
  await expect(page.getByText(`fixed at lock: ${total}`, { exact: false })).toBeVisible()
  // Read-only: no editable plan fields remain.
  await expect(page.getByLabel('Hypothesis')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /Lock pre-registration/ })).toHaveCount(0)

  await page.getByRole('button', { name: 'Propose amendment' }).click()
  await page.getByLabel('Guardrail 1 max degradation').fill('300')
  await page.getByLabel('Amendment reason').fill('Infra team confirmed +300 ms is acceptable at p95.')
  await page.getByRole('button', { name: 'Record amendment' }).click()

  const history = page.getByRole('region', { name: 'Amendment history' })
  await expect(history.locator('[data-amendment="1"]')).toContainText('Infra team confirmed')
  await expect(hash).toHaveText(sha) // the original hash never changes
  await expect(page.getByText('Pre-registration (as amended, #1)')).toBeVisible()
  await expect(page.getByText(/must not increase by more than 300/)).toBeVisible()

  await page.goto('/')
  const row = page.locator('tr[data-key="smart-replies"]')
  await expect(row.getByText('Amended')).toBeVisible()
  await expect(row.locator('[data-experiment-status="locked"]')).toBeVisible()
})

test('studio: writes without the admin token are refused with a clear message', async ({ page }) => {
  await page.goto('/new')
  await page.getByLabel('Name').fill('No token')
  await page.getByLabel('Experiment key').fill('no-token')
  await page.getByRole('button', { name: 'Create draft' }).click()
  await expect(page.getByRole('alert')).toContainText('Set the admin token')
})

test('decision memo renders and downloads as Markdown', async ({ page }) => {
  await page.goto('/experiments/ai-product-recs/results')
  await page.getByRole('link', { name: 'Decision memo' }).click()
  const memo = page.getByRole('article', { name: 'Decision memo' })
  await expect(memo.getByRole('heading', { level: 1 })).toHaveText('Decision memo: LLM product recommendations')
  await expect(memo.getByText(/Every number in this memo comes from simulated users/)).toBeVisible()
  await expect(memo.getByText('Verdict: Iterate.')).toBeVisible()
  const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: /Download .md/ }).click()])
  expect(download.suggestedFilename()).toBe('decision-memo-ai-product-recs-SIMULATED.md')
})

test('offline vs online compares predictions across experiments', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('link', { name: 'Offline vs online' }).click()
  await expect(page.getByRole('img', { name: /3 experiments/ })).toBeVisible()
  const cal = page.getByRole('complementary', { name: 'Calibration' })
  await expect(cal.getByText('Direction agreement', { exact: true })).toBeVisible()
  await expect(page.getByText(/At least one experiment in this comparison uses simulated users/)).toBeVisible()
})

test('dark mode toggles and persists', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: /Switch to dark mode/ }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor)
  expect(bg).toBe('rgb(15, 15, 15)')
})

// Phase 5. The API runs a deterministic fake analyst (api/tests/fake_analyst.py) that must
// pass the real number-trace and citation checks; no LLM is called.
test('analyst: design critique on a draft shows findings with evidence', async ({ page }) => {
  await page.goto('/')
  await setAdminToken(page)
  await page.goto('/new')
  await page.getByLabel('Name').fill('Critique me')
  await page.getByLabel('Experiment key').fill('critique-me')
  await page.getByRole('checkbox', { name: /Simulated experiment/ }).check()
  await page.getByLabel('Hypothesis').fill('Shorter AI answers raise the share of users who rate an answer helpful.')
  await page.getByLabel('Primary key').fill('helpful')
  await page.getByLabel('Primary baseline').fill('0.30')
  await page.getByLabel('MDE').fill('0.09')
  await page.getByLabel('Decision rule').fill('Ship if helpful rises significantly.')
  await page.getByRole('button', { name: 'Create draft' }).click()
  const panel = page.getByRole('region', { name: 'Design critique' })
  await panel.getByRole('button', { name: 'Critique design' }).click()
  await expect(panel.locator('[data-trace="passed"]')).toBeVisible()
  await expect(panel.getByRole('paragraph').filter({ hasText: /The MDE is 30% of the baseline rate/ })).toBeVisible()
  await expect(panel.getByText('Missing guardrail').first()).toBeVisible()
  await expect(panel.getByText(/Answered by fake/)).toBeVisible()
})

test('analyst: analysis, then conclude with a human decision and a frozen memo', async ({ page }) => {
  await page.goto('/experiments/support-model-upgrade/results')
  await setAdminToken(page)
  const panel = page.getByRole('region', { name: 'Skeptic analyst' })
  await panel.getByRole('button', { name: 'Run analysis' }).click()
  await expect(panel.locator('[data-trace="passed"]')).toBeVisible()
  await expect(panel.locator('[data-analyst-verdict="Iterate"]')).toBeVisible()
  await expect(panel.getByRole('heading', { name: 'Pre-registered conclusions' })).toBeVisible()
  await expect(panel.getByText('get_primary_metric').first()).toBeVisible()

  await page.getByRole('button', { name: 'Conclude' }).click()
  const dialog = page.getByRole('dialog', { name: 'Conclude the experiment' })
  await expect(dialog.getByRole('radio', { name: /Iterate/ })).toBeChecked()
  await dialog.getByRole('radio', { name: /Kill/ }).check()
  await dialog.getByLabel('Rationale').fill('The bigger model costs too much for a small, unproven gain.')
  await dialog.getByLabel('Decided by').fill('Support PM')
  await dialog.getByRole('button', { name: 'Conclude: Kill' }).click()

  await expect(page).toHaveURL(/\/experiments\/support-model-upgrade\/memo$/)
  await expect(page.locator('[data-memo="frozen"]')).toContainText('decision Kill by Support PM')
  const memo = page.getByRole('article', { name: 'Decision memo' })
  await expect(memo.getByRole('heading', { name: "Skeptic analyst's case against shipping (Simulated data)" })).toBeVisible()
  await expect(memo.getByText('Decision: Kill')).toBeVisible()
  await expect(memo.getByText(/the analyst recommended Iterate/)).toBeVisible()
  await expect(memo.getByText('Decision recorded on simulated data.')).toBeVisible()

  await page.goto('/')
  await expect(page.locator('tr[data-key="support-model-upgrade"] [data-experiment-status="concluded"]')).toBeVisible()
})
