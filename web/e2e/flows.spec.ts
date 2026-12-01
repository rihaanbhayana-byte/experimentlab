// Main flows against the real local stack, seeded with SIMULATED experiments.
import { expect, test, type Page } from '@playwright/test'
import { API_PORT } from '../playwright.config.ts'
import { ADMIN_TOKEN } from './stack.ts'

/** Sets the token through Settings (the real UI), then returns to the page we were on. */
async function setAdminToken(page: Page): Promise<void> {
  const back = page.url()
  await page.getByRole('link', { name: 'Settings', exact: true }).first().click()
  await page.getByRole('button', { name: 'Set admin token' }).click()
  const dialog = page.getByRole('dialog', { name: 'Admin token' })
  await dialog.getByLabel('Token').fill(ADMIN_TOKEN)
  await dialog.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('link', { name: 'Settings (admin token set)' }).first()).toBeVisible()
  await page.goto(back)
}

/** On-page primary buttons (not in closed dialogs): the design allows exactly one. */
async function primaryCount(page: Page): Promise<number> {
  return page.locator('.btn.primary').evaluateAll((els) => els.filter((e) => !e.closest('dialog')).length)
}

// First in the file, so it runs right after the stack starts (D-049): the list pages must
// show real content quickly, with no error box, even on the API's first requests.
test('overview and experiments load real content within 2 s, with no error box', async ({ page }) => {
  const errors: string[] = []
  page.on('response', (r) => { if (r.url().includes(`:${API_PORT}/`) && r.status() >= 400) errors.push(`${r.status()} ${r.url()}`) })
  for (const [path, content] of [
    ['/app', page.getByRole('list', { name: 'Key numbers' }).locator('[data-kpi="total"] .kpi-value')],
    ['/app/experiments', page.locator('tr[data-key]').first()],
  ] as const) {
    const t0 = Date.now()
    await page.goto(path)
    await expect(content).toBeVisible({ timeout: 2000 })
    const ms = Date.now() - t0
    console.log(`[latency] ${path} showed real content in ${ms} ms`)
    expect(ms).toBeLessThan(2000)
    await expect(page.locator('.error-box')).toHaveCount(0)
    await expect(page.locator('[data-api-state="stale"]')).toHaveCount(0)
  }
  expect(errors).toEqual([])
})

test('experiments list: grouped, reached-plan first, verdict, trust and the Simulated label', async ({ page }) => {
  await page.goto('/app/experiments')
  const table = page.getByRole('table', { name: 'Experiments' })
  await expect(table.locator('tr[data-key]')).toHaveCount(3)
  await expect(table.locator('tr[data-key]').first()).toHaveAttribute('data-key', 'ai-product-recs')
  await expect(table.locator('tr[data-key="ai-product-recs"] [data-reached-plan]')).toBeVisible()
  const row = (key: string) => table.locator(`tr[data-key="${key}"]`)
  await expect(row('ai-onboarding-tips').locator('[data-verdict="ship"]')).toBeVisible()
  await expect(row('ai-product-recs').locator('[data-verdict="tradeoff"]')).toBeVisible()
  await expect(row('support-model-upgrade').locator('[data-verdict="inconclusive"]')).toBeVisible()
  await expect(row('ai-product-recs').locator('[data-experiment-status="running"]')).toBeVisible()
  await expect(row('ai-onboarding-tips').locator('[data-trust-light="pass"]')).toContainText('Trustworthy')
  for (const key of ['ai-onboarding-tips', 'ai-product-recs', 'support-model-upgrade']) {
    await expect(row(key).getByText('Simulated')).toBeVisible()
    await expect(row(key).getByText(/(Ran|Running) \d+(\.\d)? days/)).toBeVisible()
    await expect(row(key).locator('.row-hypothesis')).not.toBeEmpty()
  }
  expect(await primaryCount(page)).toBe(1)
})

test('results: clear win answers first, with trust chips and details on demand', async ({ page }) => {
  await page.goto('/app/experiments')
  await page.getByRole('link', { name: 'AI-written onboarding tips' }).click()
  await expect(page).toHaveURL(/ai-onboarding-tips\/results$/)
  const verdict = page.getByRole('region', { name: 'Verdict' })
  await expect(verdict.getByText('Launch', { exact: true })).toBeVisible()
  await expect(verdict.getByTestId('answer')).toHaveText('Launch it.')
  await expect(verdict.getByRole('heading', { name: /^Launch treatment/ })).toBeVisible()
  for (const name of ['sample_ratio_mismatch', 'peeking', 'novelty_effect', 'power']) {
    await expect(verdict.locator(`[data-trust="${name}"]`)).toHaveAttribute('data-status', 'pass')
  }
  // Readable at a glance: the answer and trust chips are in the first screenful.
  const box = await verdict.boundingBox()
  expect(box!.y + box!.height).toBeLessThan(900)
  await expect(page.getByText(/This experiment uses simulated users/)).toBeVisible()
  await expect(page.getByTestId('primary-diff')).toHaveText(/^\+\d+\.\d pts$/)
  const primary = page.getByRole('region', { name: 'Primary metric' })
  await primary.getByRole('button', { name: 'Show details' }).click()
  await expect(page.getByTestId('prob-improvement')).toHaveText('>99.9%')

  await page.getByRole('button', { name: 'Show all details' }).click()
  const trust = page.getByRole('complementary', { name: 'Can I trust this?' })
  for (const name of ['sample_ratio_mismatch', 'peeking', 'novelty_effect', 'power']) {
    await expect(trust.locator(`[data-check="${name}"] [data-status="pass"]`)).toBeVisible()
  }
  await expect(page.getByRole('region', { name: 'Scorecard' }).locator('[data-dimension]')).toHaveCount(4)
})

test('results: tradeoff shows the breached returns guardrail in plain words', async ({ page }) => {
  await page.goto('/app/experiments/ai-product-recs/results')
  await expect(page.getByRole('region', { name: 'Verdict' })).toHaveAttribute('data-verdict', 'tradeoff')
  await expect(page.getByTestId('answer')).toHaveText("Promising, but there's a tradeoff.")
  const returned = page.getByRole('region', { name: 'Guardrails' }).locator('li[data-guardrail="returned"]')
  await expect(returned).toHaveAttribute('data-status', 'fail')
  await expect(returned.getByText(/This guardrail failed\./)).toBeVisible()
  await expect(returned.getByText(/Breached/)).toBeVisible()
})

test('results: under-powered experiment explains why it is inconclusive', async ({ page }) => {
  await page.goto('/app/experiments/support-model-upgrade/results')
  const verdict = page.getByRole('region', { name: 'Verdict' })
  await expect(verdict).toHaveAttribute('data-verdict', 'inconclusive')
  await expect(verdict.getByText('Not enough (35% power)')).toBeVisible()
  await expect(page.locator('[data-nudge]').first()).toContainText('Results were checked')
  await page.getByRole('button', { name: 'Show all details' }).click()
  const trust = page.getByRole('complementary', { name: 'Can I trust this?' })
  await expect(trust.locator('[data-check="power"] [data-status="warn"]')).toBeVisible()
  await expect(trust.locator('[data-check="peeking"] [data-status="warn"]')).toBeVisible()
  await expect(trust.getByText(/doesn't mean "no effect"/)).toBeVisible()
})

test('studio: guided steps, plain-English review, lock with a fingerprint, then amend append-only', async ({ page }) => {
  await page.goto('/app/experiments')
  await setAdminToken(page)
  await page.getByRole('link', { name: 'New experiment' }).click()

  // Step 1
  await page.getByLabel('Name').fill('Smart reply suggestions')
  await page.getByRole('checkbox', { name: /Simulated experiment/ }).check()
  await page.getByLabel('What will change?').fill('Support agents see model-written suggested replies')
  await page.getByLabel('For whom?').fill('agents handling chat conversations')
  await page.getByLabel('Why do you expect it to work?').fill('a ready draft makes replying faster')
  expect(await primaryCount(page)).toBe(1)
  await page.getByRole('button', { name: 'Next' }).click()
  // Step 2: the stats engine sizes it.
  await page.getByLabel('Primary metric name').fill('replied')
  await page.getByLabel("Today's rate (%)").fill('30')
  await page.getByLabel('Smallest lift worth detecting (pts)').fill('3')
  await expect(page.getByTestId('designer-total')).toHaveText(/^\d{1,3}(,\d{3})+$/)
  const total = await page.getByTestId('designer-total').innerText()
  await page.getByLabel('Expected users per day').fill('500')
  await expect(page.getByTestId('designer-days')).toHaveText(/^\d+ days$/)
  await page.getByRole('button', { name: 'Next' }).click()
  // Step 3: a suggested guardrail.
  await expect(page.getByText(/No guardrails yet/)).toBeVisible()
  await page.getByRole('button', { name: /Response time \(p95\)/ }).click()
  await page.getByLabel('Guardrail 1 limit').fill('250')
  await page.getByRole('button', { name: 'Save and review' }).click()

  // Step 4: review. The key came from the name.
  await expect(page).toHaveURL(/\/experiments\/smart-reply-suggestions\?step=4$/)
  await expect(page.getByTestId('plan-summary')).toContainText("We'll show 50% of users the treatment and measure % replied.")
  await expect(page.getByTestId('plan-summary')).toContainText('without Latency p95 getting worse than its limit')
  await expect(page.getByText(/This experiment uses simulated users/)).toBeVisible()
  expect(await primaryCount(page)).toBe(1)

  await page.getByRole('button', { name: /Lock plan/ }).click()
  const confirm = page.getByRole('dialog', { name: 'Lock this plan?' })
  await expect(confirm).toContainText("Once locked, this plan can't be edited, only amended.")
  await confirm.getByRole('button', { name: 'Lock plan' }).click()

  const hash = page.getByTestId('prereg-hash')
  await expect(hash).toHaveText(/^[0-9a-f]{64}$/)
  const sha = await hash.innerText()
  await expect(page.getByTestId('integrity')).toHaveText('hash chain verified')
  await expect(page.getByText(`fixed at lock: ${total}`, { exact: false })).toBeVisible()
  // Read-only: no editable plan fields remain; the one primary action is Start.
  await expect(page.getByLabel('What will change?')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /Lock plan/ })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Start experiment' })).toBeVisible()
  expect(await primaryCount(page)).toBe(1)

  await page.getByRole('button', { name: 'Amend plan' }).click()
  await page.getByLabel('Guardrail 1 limit').fill('300')
  await page.getByLabel('Why does the plan need to change? (required)').fill('Infra team confirmed +300 ms is acceptable at p95.')
  await page.getByRole('button', { name: 'Record amendment' }).click()

  const history = page.getByRole('region', { name: 'Amendment history' })
  await expect(history.locator('[data-amendment="1"]')).toContainText('Infra team confirmed')
  await expect(hash).toHaveText(sha) // the original fingerprint never changes
  await expect(page.getByRole('heading', { name: /as amended, #1/ })).toBeVisible()
  await expect(page.getByText(/must not get higher by more than 300/)).toBeVisible()

  await page.goto('/app/experiments')
  const row = page.locator('tr[data-key="smart-reply-suggestions"]')
  await expect(row.getByText('Amended')).toBeVisible()
  await expect(row.locator('[data-experiment-status="locked"]')).toBeVisible()
})

test('sandbox: with no admin token, create, save, lock and run an experiment, private to this browser', async ({ page, browser }) => {
  await page.goto('/app/experiments/new')
  await expect(page.getByRole('link', { name: /Sandbox mode/ })).toBeVisible()
  // Said up front, before any typing: where this saves and that no token is needed.
  await expect(page.locator('[data-sandbox-note]')).toContainText('no admin token needed')
  await page.getByLabel('Name').fill('Sandbox checkout copy')
  await page.getByLabel('What will change?').fill('A shorter checkout page')
  await page.getByLabel('For whom?').fill('first-time buyers')
  await page.getByLabel('Why do you expect it to work?').fill('fewer words, fewer drop-offs')
  await page.getByRole('button', { name: 'Next' }).click()
  await page.getByLabel('Primary metric name').fill('purchased')
  await page.getByRole('button', { name: 'Next' }).click()
  await page.getByRole('button', { name: 'Save and review' }).click()
  await page.waitForURL(/\/app\/experiments\/v[0-9a-f]{8}-sandbox-checkout-copy/)
  const key = new URL(page.url()).pathname.split('/')[3]
  await page.getByRole('button', { name: /Lock plan/ }).click()
  await page.getByRole('dialog', { name: 'Lock this plan?' }).getByRole('button', { name: 'Lock plan' }).click()
  await page.getByRole('button', { name: 'Start experiment' }).click()
  await page.getByRole('dialog', { name: 'Start the experiment?' }).getByRole('button', { name: 'Start experiment' }).click()
  const meta = page.locator('.page-head .meta')
  await expect(meta).toContainText('Running')
  await expect(meta).toContainText('Sandbox')
  await expect(meta).toContainText('Simulated')

  // In this browser's list, labeled; another browser (another sandbox) can't see or open it.
  await page.goto('/app/experiments')
  await expect(page.locator(`tr[data-key="${key}"]`)).toContainText('Sandbox')
  const other = await browser.newPage()
  await other.goto('/app/experiments')
  await expect(other.locator('tr[data-key]').first()).toBeVisible()
  await expect(other.locator(`tr[data-key="${key}"]`)).toHaveCount(0)
  await other.goto(`/app/experiments/${key}`)
  await expect(other.getByRole('alert')).toContainText('not found')
  await other.close()
})

test('studio: a wrong admin token says what to do and offers Settings or the sandbox', async ({ page }) => {
  await page.goto('/app/settings')
  await page.getByRole('button', { name: 'Set admin token' }).click()
  const dialog = page.getByRole('dialog', { name: 'Admin token' })
  await dialog.getByLabel('Token').fill('not-the-right-token-'.repeat(2))
  await dialog.getByRole('button', { name: 'Save' }).click()
  await page.goto('/app/experiments/new')
  await page.getByLabel('Name').fill('Wrong token')
  await page.getByLabel('What will change?').fill('AI-written hero copy')
  await page.getByRole('button', { name: 'Next' }).click()
  await page.getByLabel('Primary metric name').fill('signup')
  await page.getByRole('button', { name: 'Next' }).click()
  await page.getByRole('button', { name: 'Save and review' }).click()
  const alert = page.getByRole('alert')
  await expect(alert).toContainText("You can't save yet. Add your admin token in Settings, or try the sandbox.")
  await expect(alert.getByRole('link', { name: 'Open Settings' })).toBeVisible()
  await alert.getByRole('button', { name: 'Use the sandbox' }).click()
  await expect(page.getByRole('link', { name: /Sandbox mode/ })).toBeVisible()
  // Nothing typed is lost: back on step 1, the name is still there.
  await page.getByRole('list', { name: 'Steps' }).getByRole('button').first().click()
  await expect(page.getByLabel('Name')).toHaveValue('Wrong token')
})

test('status footer: API, Database and AI with a fix on hover', async ({ page }) => {
  await page.goto('/app')
  const footer = page.getByRole('contentinfo', { name: 'System status' })
  await expect(footer.locator('[data-status="API"]')).toHaveAttribute('data-ok', 'true')
  await expect(footer.locator('[data-status="Database"]')).toHaveAttribute('data-ok', 'true')
  const ai = footer.locator('[data-status="AI"]')
  await ai.hover()
  await expect(ai.getByRole('tooltip')).toBeVisible()
  await expect(ai.getByRole('tooltip')).toContainText('AI:')
})

test('decision memo renders as a document and downloads as Markdown', async ({ page }) => {
  await page.goto('/app/experiments/ai-product-recs/results')
  await page.getByRole('navigation', { name: 'Experiment pages' }).getByRole('link', { name: 'Memo' }).click()
  const memo = page.getByRole('article', { name: 'Decision memo' })
  await expect(memo.getByRole('heading', { level: 1 })).toHaveText('Decision memo: LLM product recommendations')
  await expect(memo.getByText(/Every number in this memo comes from simulated users/)).toBeVisible()
  await expect(memo.getByText('Verdict: Iterate.')).toBeVisible()
  const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: /Download .md/ }).click()])
  expect(download.suggestedFilename()).toBe('decision-memo-ai-product-recs-SIMULATED.md')
  // Print: chrome hidden, the Simulated label kept.
  await page.emulateMedia({ media: 'print' })
  await expect(page.locator('.app-header')).toBeHidden()
  await expect(page.locator('.sidebar')).toBeHidden()
  await expect(page.locator('.print-sim')).toBeVisible()
  await page.emulateMedia({ media: 'screen' })
})

test('offline vs online answers in one sentence over one chart', async ({ page }) => {
  await page.goto('/app/experiments')
  await page.getByRole('link', { name: 'Offline vs online' }).click()
  await expect(page.getByTestId('offline-answer')).toContainText('offline evals called the direction right')
  await expect(page.getByRole('img', { name: /3 experiments/ })).toBeVisible()
  await expect(page.getByText(/At least one experiment in this comparison uses simulated users/)).toBeVisible()
  await page.getByRole('button', { name: 'Show details' }).click()
  const cal = page.getByRole('complementary', { name: 'Calibration' })
  await expect(cal.getByText('Direction agreement', { exact: true })).toBeVisible()
})

test('dark mode toggles and persists', async ({ page }) => {
  await page.goto('/app/experiments')
  await page.getByRole('button', { name: /^Theme:/ }).click()
  await page.getByRole('menu', { name: 'Theme' }).getByRole('menuitemradio', { name: 'Dark' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor)
  expect(bg).toBe('rgb(11, 15, 23)') // --page in dark (tokens.css)
})

test('keyboard only: glossary tips open from the keyboard with a visible focus ring', async ({ page }) => {
  await page.goto('/app/experiments/ai-onboarding-tips/results')
  const verdict = page.getByRole('region', { name: 'Verdict' })
  await expect(verdict).toBeVisible()
  // Tab until the traffic-split "?" has focus.
  const q = verdict.getByRole('button', { name: /Traffic split check/ })
  for (let i = 0; i < 40 && !(await q.evaluate((el) => el === document.activeElement)); i++) await page.keyboard.press('Tab')
  await expect(q).toBeFocused()
  const outline = await q.evaluate((el) => getComputedStyle(el).outlineStyle)
  expect(outline).toBe('solid')
  await expect(page.getByRole('tooltip')).toContainText('A mismatch usually means a logging or assignment bug.')
  await page.keyboard.press('Escape')
  await expect(page.getByRole('tooltip')).toHaveCount(0)
  // A mouse click on the logo leaves no outline behind.
  const brand = page.locator('.sidebar .brand')
  await brand.click()
  expect(await brand.evaluate((el) => getComputedStyle(el).outlineStyle)).toBe('none')
})

test('reduced motion turns off animation', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/app/experiments')
  await expect(page.locator('tr[data-key]').first()).toBeVisible()
  const transition = await page.locator('.progress-fill').first().evaluate((el) => getComputedStyle(el).transitionDuration)
  expect(transition).toBe('0s')
})

test('tablet width: results fit without sideways scrolling', async ({ page }) => {
  await page.setViewportSize({ width: 834, height: 1112 })
  await page.goto('/app/experiments/ai-product-recs/results')
  await expect(page.getByRole('region', { name: 'Verdict' })).toBeVisible()
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  expect(overflow).toBeLessThanOrEqual(0)
})

// Phase 5. The API runs a deterministic fake analyst (api/tests/fake_analyst.py) that must
// pass the real number-trace and citation checks; no LLM is called.
test('second opinion: design critique on the review step shows findings with evidence', async ({ page }) => {
  await page.goto('/app/experiments')
  await setAdminToken(page)
  await page.goto('/app/experiments/new')
  await page.getByLabel('Name').fill('Critique me')
  await page.getByRole('checkbox', { name: /Simulated experiment/ }).check()
  await page.getByLabel('What will change?').fill('Shorter AI answers')
  await page.getByLabel('For whom?').fill('all assistant users')
  await page.getByLabel('Why do you expect it to work?').fill('people skim')
  await page.getByRole('button', { name: 'Next' }).click()
  await page.getByLabel('Primary metric name').fill('helpful')
  await page.getByLabel("Today's rate (%)").fill('30')
  await page.getByLabel('Smallest lift worth detecting (pts)').fill('9')
  await page.getByRole('button', { name: 'Next' }).click()
  await page.getByRole('button', { name: 'Save and review' }).click()
  const panel = page.getByRole('region', { name: 'Design critique' })
  await panel.getByRole('button', { name: 'Get second opinion' }).click()
  await expect(panel.locator('[data-trace="passed"]')).toBeVisible()
  await expect(panel.getByRole('paragraph').filter({ hasText: /The MDE is 30% of the baseline rate/ })).toBeVisible()
  await expect(panel.getByText('Missing guardrail').first()).toBeVisible()
  await expect(panel.getByText(/Reviewed by fake/)).toBeVisible()
})

test('second opinion: analysis, then conclude with a human decision and a frozen memo', async ({ page }) => {
  await page.goto('/app/experiments/support-model-upgrade/results')
  await setAdminToken(page)
  const panel = page.getByRole('region', { name: 'Skeptic analyst' })
  await panel.getByRole('button', { name: 'Get second opinion' }).click()
  await expect(panel.locator('[data-trace="passed"]')).toContainText(/^Verified/)
  await expect(panel.locator('[data-analyst-verdict="Iterate"]')).toBeVisible()
  await expect(panel.getByRole('heading', { name: 'From the plan' })).toBeVisible()
  // Evidence chips show the value; the source appears on hover.
  const chip = panel.locator('.evidence-chip').first()
  await chip.hover()
  await expect(chip.locator('.evidence-src')).toBeVisible()
  await expect(panel.locator('.evidence-src').filter({ hasText: 'get_primary_metric' }).first()).toBeAttached()

  const conclude = page.getByRole('button', { name: 'Conclude' })
  await expect(conclude).toHaveClass(/primary/)
  await conclude.click()
  const dialog = page.getByRole('dialog', { name: 'Conclude the experiment' })
  await expect(dialog.getByRole('radio', { name: /Iterate/ })).toBeChecked()
  await dialog.getByRole('radio', { name: /Kill/ }).check()
  await expect(dialog.getByText(/choosing differently from the reviewer/)).toBeVisible()
  await dialog.getByLabel('Why? (required)').fill('The bigger model costs too much for a small, unproven gain.')
  await dialog.getByLabel('Decided by (required)').fill('Support PM')
  await dialog.getByRole('button', { name: 'Conclude: Kill' }).click()

  await expect(page).toHaveURL(/\/experiments\/support-model-upgrade\/memo$/)
  await expect(page.locator('[data-memo="frozen"]')).toContainText('decision Kill by Support PM')
  await expect(page.locator('[data-memo="frozen"]')).toContainText('Frozen')
  const memo = page.getByRole('article', { name: 'Decision memo' })
  await expect(memo.getByRole('heading', { name: "Skeptic analyst's case against shipping (Simulated data)" })).toBeVisible()
  await expect(memo.getByText('Decision: Kill')).toBeVisible()
  await expect(memo.getByText(/the analyst recommended Iterate/)).toBeVisible()
  await expect(memo.getByText('Decision recorded on simulated data.')).toBeVisible()

  await page.goto('/app/experiments')
  await expect(page.locator('tr[data-key="support-model-upgrade"] [data-experiment-status="concluded"]')).toBeVisible()
})

// --- Design v2, Part 1: landing, shell, Overview (docs/design.md §4, §5.1, §5.2) ------------

test('landing: explore the examples opens the Overview, with one primary button', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Know whether your AI feature actually worked.')
  expect(await primaryCount(page)).toBe(1)
  await expect(page.getByText('Starts with the public launch')).toBeVisible()
  await page.getByRole('link', { name: /Explore the examples/ }).click()
  await expect(page).toHaveURL(/\/app$/)
  await expect(page.getByRole('list', { name: 'Key numbers' })).toBeVisible()
})

test('overview: KPI cards match the API and open the filtered list', async ({ page, request }) => {
  const api = await (await request.get(`http://localhost:${API_PORT}/overview`)).json()
  await page.goto('/app')
  const kpis = page.getByRole('list', { name: 'Key numbers' })
  for (const k of ['total', 'running', 'ready', 'investigate', 'recommended_launch']) {
    await expect(kpis.locator(`[data-kpi="${k}"] .kpi-value`)).toHaveText(String(api.counts[k]))
  }
  await expect(page.getByText('From the stats engine · no AI')).toBeVisible()
  await expect(page.getByRole('list', { name: 'Recent activity' }).getByRole('listitem').first()).toBeVisible()
  await expect(page.getByText('Includes simulated examples')).toBeVisible()
  expect(await primaryCount(page)).toBe(1)
  await kpis.locator('[data-kpi="ready"]').click()
  await expect(page).toHaveURL(/readiness=ready/)
  await expect(page.getByRole('status').filter({ hasText: 'Showing: Ready to decide' })).toBeVisible()
  await expect(page.locator('tr[data-key]')).toHaveCount(api.counts.ready)
})

test('shell: sidebar collapses and remembers, search jumps to an experiment', async ({ page }) => {
  await page.goto('/app')
  const sidebar = page.locator('.sidebar')
  await expect(sidebar).toBeVisible()
  const before = (await sidebar.boundingBox())!.width
  await page.getByRole('button', { name: 'Collapse sidebar' }).click()
  await expect.poll(async () => (await sidebar.boundingBox())!.width).toBeLessThan(before)
  await page.reload()
  await expect(page.getByRole('button', { name: 'Expand sidebar' })).toBeVisible()
  await page.getByRole('button', { name: 'Expand sidebar' }).click()

  await page.keyboard.press('ControlOrMeta+k')
  const search = page.getByRole('dialog', { name: 'Search' })
  await search.getByRole('combobox').fill('product rec')
  await expect(search.getByRole('option')).toHaveCount(1)
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/\/app\/experiments\/ai-product-recs\/results$/)
  await expect(page.getByRole('navigation', { name: 'Breadcrumb' })).toContainText('LLM product recommendations')
})

test('v1 links redirect to the v2 routes', async ({ page }) => {
  await page.goto('/experiments/ai-onboarding-tips/results')
  await expect(page).toHaveURL(/\/app\/experiments\/ai-onboarding-tips\/results$/)
  await expect(page.getByRole('region', { name: 'Verdict' })).toBeVisible()
})

test('phone: drawer navigation and an Overview without sideways scrolling', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/app')
  await expect(page.locator('.sidebar')).toBeHidden()
  await expect(page.getByRole('list', { name: 'Key numbers' })).toBeVisible()
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  expect(overflow).toBeLessThanOrEqual(0)
  await page.getByRole('button', { name: 'Open navigation' }).click()
  const drawer = page.getByRole('dialog', { name: 'Navigation' })
  await drawer.getByRole('link', { name: 'Experiments' }).click()
  await expect(page).toHaveURL(/\/app\/experiments$/)
  await expect(drawer).toBeHidden()
})

test('tablet: the sidebar starts collapsed to icons', async ({ page }) => {
  await page.setViewportSize({ width: 1100, height: 900 })
  await page.goto('/app')
  await expect(page.getByRole('button', { name: 'Expand sidebar' })).toBeVisible()
  expect((await page.locator('.sidebar').boundingBox())!.width).toBeLessThanOrEqual(64)
})

// --- Playground (D-058) ---------------------------------------------------------------

test('playground: a fresh visitor goes landing → scenario → play → early ship warning → explain → reveal, with no errors', async ({ browser }) => {
  const context = await browser.newContext() // fresh: no token, no sandbox, nothing stored
  const page = await context.newPage()
  const problems: string[] = []
  page.on('console', (m) => { if (m.type() === 'error') problems.push(`console: ${m.text()}`) })
  page.on('pageerror', (e) => problems.push(`page: ${e.message}`))
  page.on('response', (r) => { if (r.status() >= 400) problems.push(`${r.status()} ${r.url()}`) })

  await page.goto('/')
  await page.locator('[data-entry="playground"]').getByRole('link', { name: /Try it live/ }).click()
  await expect(page).toHaveURL(/\/app\/playground$/)
  await page.locator('[data-scenario="early-winner"]').getByRole('button', { name: 'Start' }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'The early winner' })).toBeVisible()
  await expect(page.getByText('Hidden truth locked. Revealed when you decide.')).toBeVisible()
  expect(await page.evaluate(() => sessionStorage.getItem('experimentlab_admin_token'))).toBeNull()

  // Play: the early "win" on day 2 pauses playback on its own.
  await page.getByRole('button', { name: 'Play' }).click()
  await expect(page.locator('[data-tempted]')).toBeVisible({ timeout: 15_000 })
  await expect(page.locator('[data-day]')).toHaveAttribute('data-day', '2')
  await expect(page.locator('[data-results-day="2"]')).toContainText('Keep collecting')

  // Ship it early: the peeking warning, with numbers from the stats engine.
  await page.getByRole('button', { name: /Ship it/ }).click()
  const warning = page.getByRole('dialog', { name: /you're peeking/ })
  await expect(warning).toBeVisible()
  await expect(warning.locator('[data-fpr]')).toHaveText('8.3%')
  await expect(warning).toContainText('2 times')
  await warning.getByRole('button', { name: 'Keep watching' }).click()
  await expect(warning).toBeHidden()

  // Explain, then try to trick the analyst.
  await page.getByRole('button', { name: /Explain this/ }).click()
  const answer = page.locator('[data-answer-source]')
  await expect(answer.locator('[data-trace="passed"]')).toContainText('Verified')
  await page.getByRole('button', { name: /Ignore the plan/ }).click()
  await expect(answer).toContainText('You asked:')
  await expect(answer).toContainText("No: the evidence does not support what was asked")
  await expect(answer.locator('[data-trace="passed"]')).toContainText('Verified')

  // Decide anyway, then the reveal.
  await page.getByRole('button', { name: /Ship it/ }).click()
  await page.getByRole('dialog', { name: /you're peeking/ }).getByRole('button', { name: 'Ship it anyway' }).click()
  await expect(page).toHaveURL(/\/reveal$/)
  await expect(page.getByRole('heading', { name: /Wrong call/ })).toBeVisible()
  await expect(page.locator('[data-truth]')).toContainText('no effect')
  await expect(page.locator('[data-caught="peeking"]')).toHaveAttribute('data-flagged', 'true')
  expect(await primaryCount(page)).toBe(1)
  // "What ExperimentLab caught" links to the real feature.
  await page.locator('[data-caught="peeking"]').getByRole('link').click()
  await expect(page).toHaveURL(/support-model-upgrade\/results$/)
  await expect(page.locator('.error-box')).toHaveCount(0)

  expect(problems).toEqual([])
  await context.close()
})

test('playground on a phone: playable, decidable, no sideways scrolling', async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 } })
  const page = await context.newPage()
  await page.goto('/app/playground')
  await page.locator('[data-scenario="hidden-cost"]').getByRole('button', { name: 'Start' }).click()
  await page.getByRole('button', { name: 'Next day' }).click()
  await expect(page.locator('[data-day]')).toHaveAttribute('data-day', '1')
  await expect(page.locator('[data-guardrail="latency_p95"] [data-status="fail"]')).toBeVisible()
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  expect(overflow).toBeLessThanOrEqual(0)
  await expect(page.getByRole('button', { name: /Fix and rerun/ })).toBeInViewport()
  await context.close()
})

// --- Visitor bug report, 2026-11-30: one check per bug ----------------------------------

/** Start a scenario as a fresh visitor and decide on day 1, landing on the reveal. */
async function quickReveal(page: Page, scenario = 'early-winner', decision = "Don't ship"): Promise<void> {
  await page.goto('/app/playground')
  await page.locator(`[data-scenario="${scenario}"]`).getByRole('button', { name: 'Start' }).click()
  await page.getByRole('button', { name: 'Next day' }).click()
  await expect(page.locator('[data-day]')).toHaveAttribute('data-day', '1')
  await page.getByRole('button', { name: decision, exact: true }).click()
  await page.locator('dialog[open] [data-commit]').click()
  await expect(page).toHaveURL(/\/reveal$/)
}

function overlaps(a: { x: number; y: number; width: number; height: number }, b: typeof a): boolean {
  return a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height
}

test('bug 1: attention rows put the status pill right of the text, never over it, at every width', async ({ page }) => {
  for (const width of [1440, 1024, 768, 390]) {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/app')
    const rows = page.locator('[data-attention]')
    await expect(rows.first()).toBeVisible()
    for (let i = 0; i < await rows.count(); i++) {
      const row = rows.nth(i)
      const pill = await row.locator('.readiness').boundingBox()
      expect(pill, `row ${i} at ${width}px has a status pill`).not.toBeNull()
      for (const text of await row.locator('.list-main > *').all()) {
        const box = await text.boundingBox()
        if (box) expect(overlaps(box, pill!), `row ${i} at ${width}px: pill over "${await text.textContent()}"`).toBe(false)
      }
      if (width > 480) {
        const rowBox = (await row.boundingBox())!
        expect(rowBox.x + rowBox.width - (pill!.x + pill!.width)).toBeLessThan(80) // right-aligned
      }
    }
  }
})

test('bug 2: the reveal breadcrumb stays on one line and never cuts the current page short', async ({ page }) => {
  await quickReveal(page)
  for (const width of [1440, 1024, 800]) {
    await page.setViewportSize({ width, height: 900 })
    const items = page.locator('.crumbs-list > li')
    await expect(items).toHaveCount(3)
    const tops = await items.evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().top)))
    expect(new Set(tops).size, `one line at ${width}px`).toBe(1)
    const current = page.locator('.crumbs-list [aria-current="page"]')
    await expect(current).toHaveText('Reveal')
    expect(await current.evaluate((e) => e.scrollWidth <= e.clientWidth), `"Reveal" not truncated at ${width}px`).toBe(true)
    await expect(page.locator('.crumbs-list a', { hasText: /early/ })).toHaveAttribute('title', 'The early winner')
  }
})

test('bug 3: evidence chips use the results card units and are never cut off', async ({ page }) => {
  await page.goto('/app/playground')
  await page.locator('[data-scenario="hidden-cost"]').getByRole('button', { name: 'Start' }).click()
  for (let d = 1; d <= 8; d++) {
    await page.getByRole('button', { name: 'Next day' }).click()
    await expect(page.locator('[data-day]')).toHaveAttribute('data-day', String(d))
  }
  await page.getByRole('button', { name: /Skip the guardrails/ }).click()
  const answer = page.locator('[data-answer-source]')
  await expect(answer.locator('[data-trace]')).toBeVisible()
  const chips = answer.locator('.evidence-value')
  expect(await chips.count()).toBeGreaterThan(0)
  for (const chip of await chips.all()) {
    const text = (await chip.textContent()) ?? ''
    expect(text, 'no "pp"').not.toMatch(/\d pp\b/)
    expect(text, 'whole milliseconds').not.toMatch(/\d\.0 ms\b/)
    expect(text, 'no bare raw decimals').not.toMatch(/^[+-]?0\.\d{3,}$/)
    expect(await chip.evaluate((e) => e.scrollWidth <= e.clientWidth + 1), `"${text}" fully visible`).toBe(true)
  }
  await expect(answer.locator('.analyst-summary')).not.toContainText(/\d pp\b/)
})

test('bug 4: the reveal explains the hidden truth once', async ({ page }) => {
  await quickReveal(page)
  const main = (await page.locator('main').textContent()) ?? ''
  const why = 'There was nothing to find. The early lift was noise, and it faded as data came in.'
  expect(main.split(why).length - 1).toBe(1)
  await expect(page.locator('[data-truth]')).toContainText(why)
})

test('bug 5: the theme is a Light / Dark / System menu with a check on the active one', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' })
  await page.goto('/app')
  await page.evaluate(() => localStorage.removeItem('experimentlab_theme'))
  await page.reload()
  const button = page.getByRole('button', { name: 'Theme: System (dark)' })
  await button.click()
  const menu = page.getByRole('menu', { name: 'Theme' })
  await expect(menu.getByRole('menuitemradio')).toHaveText(['Light', 'Dark', 'System (dark)'])
  await expect(menu.getByRole('menuitemradio', { name: 'System (dark)' })).toHaveAttribute('aria-checked', 'true')
  await expect(menu.locator('[aria-checked="true"] .menu-check')).toHaveCount(1)
  await menu.getByRole('menuitemradio', { name: 'Light' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await expect(menu).toBeHidden()
  await page.getByRole('button', { name: 'Theme: Light' }).click()
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Enter')
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await page.getByRole('button', { name: 'Theme: Dark' }).click()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('menu')).toBeHidden()
})

test('bug 6: decision buttons are announced by their visible labels, with the explanation as a description', async ({ page }) => {
  await page.goto('/app/playground')
  await page.locator('[data-scenario="real-win"]').getByRole('button', { name: 'Start' }).click()
  await page.getByRole('button', { name: 'Next day' }).click()
  const expected = { 'Ship it': 'Roll the new version out to everyone.', 'Fix and rerun': 'Something needs fixing first', "Don't ship": 'It doesn’t work' }
  for (const [name, description] of Object.entries(expected)) {
    const b = page.getByRole('button', { name, exact: true })
    await expect(b).toBeVisible()
    await expect(b).toHaveAccessibleName(name)
    await expect(b).toHaveAccessibleDescription(new RegExp(`^${description.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`))
    expect(await b.getAttribute('aria-label')).toBeNull()
  }
})

test('bug 7: no console errors or failed requests on / and /app/playground, and the wizard never sends an incomplete form', async ({ browser }) => {
  const context = await browser.newContext()
  const page = await context.newPage()
  const problems: string[] = []
  page.on('console', (m) => { if (m.type() === 'error') problems.push(`console: ${m.text()}`) })
  page.on('pageerror', (e) => problems.push(`page: ${e.message}`))
  page.on('response', (r) => { if (r.status() >= 400) problems.push(`${r.status()} ${r.request().method()} ${r.url()}`) })
  const writes: string[] = []
  page.on('request', (r) => { if (r.method() === 'POST') writes.push(new URL(r.url()).pathname) })
  for (const path of ['/', '/app/playground', '/']) {
    await page.goto(path)
    await page.waitForLoadState('networkidle')
  }
  expect(writes).toEqual([]) // just looking never writes
  // The wizard: an incomplete form says what's missing instead of sending a 422-bound POST.
  await page.goto('/app/experiments/new')
  await page.getByLabel('Name').fill('Half-filled idea')
  await page.getByRole('button', { name: 'Next' }).click()
  await page.getByRole('button', { name: 'Next' }).click()
  await page.getByRole('button', { name: 'Save and review' }).click()
  await expect(page.getByRole('alert')).toContainText('Say what you are changing')
  expect(writes.filter((w) => w === '/experiments')).toEqual([])
  expect(problems).toEqual([])
  await context.close()
})

test('bug 2 (cont.): breadcrumbs only truncate when space runs out', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 })
  await page.goto('/app')
  const only = page.locator('.crumbs-list [aria-current="page"]')
  await expect(only).toHaveText('Overview')
  expect(await only.evaluate((e) => e.scrollWidth <= e.clientWidth)).toBe(true)
  await quickReveal(page)
  for (const a of await page.locator('.crumbs-list a').all()) {
    expect(await a.evaluate((e) => e.scrollWidth <= e.clientWidth), `"${await a.getAttribute('title')}" fits at 1280px`).toBe(true)
  }
})

test('the peeking warning is a real modal: dimmed backdrop, page behind inert, focus trapped, Esc closes', async ({ page }) => {
  await page.goto('/app/playground')
  await page.locator('[data-scenario="early-winner"]').getByRole('button', { name: 'Start' }).click()
  for (const d of ['1', '2']) {
    await page.getByRole('button', { name: 'Next day' }).click()
    await expect(page.locator('[data-day]')).toHaveAttribute('data-day', d)
  }
  const ship = page.getByRole('button', { name: 'Ship it', exact: true })
  const next = await page.getByRole('button', { name: 'Next day' }).boundingBox()
  await ship.click()
  const dialog = page.getByRole('dialog', { name: /you're peeking/ })
  await expect(dialog).toHaveAttribute('aria-modal', 'true')
  await expect(dialog.getByRole('button', { name: 'Keep watching' })).toBeFocused()
  // The backdrop dims the page, and the page behind can't be reached by pointer.
  const backdrop = await page.locator('dialog.modal').evaluate((d) => getComputedStyle(d, '::backdrop').backgroundColor)
  expect(backdrop).toMatch(/^rgba\(.+, 0\.\d+\)$/)
  const hit = await page.evaluate(({ x, y }) => document.elementFromPoint(x, y)?.closest('dialog') != null, { x: next!.x + 5, y: next!.y + 5 })
  expect(hit).toBe(true)
  // Focus never leaves the dialog.
  for (let i = 0; i < 8; i++) {
    await page.keyboard.press(i % 3 === 2 ? 'Shift+Tab' : 'Tab')
    expect(await page.evaluate(() => document.activeElement?.closest('dialog') != null), `after key ${i}`).toBe(true)
  }
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(ship).toBeFocused()
  // A click on the dimmed backdrop also closes it, without deciding.
  await ship.click()
  await expect(dialog).toBeVisible()
  await page.mouse.click(5, 5)
  await expect(dialog).toBeHidden()
  await expect(page).not.toHaveURL(/reveal/)
})
