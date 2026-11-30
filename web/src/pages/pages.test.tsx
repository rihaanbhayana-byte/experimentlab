import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { setAdminToken } from '../api/client'
import type { Experiment, Results as ResultsT } from '../api/types'
import calibration from '../test/fixtures/calibration.json'
import experimentShip from '../test/fixtures/experiment-ship.json'
import experimentUnder from '../test/fixtures/experiment-underpowered.json'
import list from '../test/fixtures/list.json'
import memo from '../test/fixtures/memo.json'
import resultsShip from '../test/fixtures/results-ship.json'
import resultsUnder from '../test/fixtures/results-underpowered.json'
import { mockApi, pagePrimaryButtons, renderAt } from '../test/render'

// Fixtures are real API responses for the seeded SIMULATED experiments.
const ship = resultsShip as unknown as ResultsT
const under = resultsUnder as unknown as ResultsT

describe('Experiments list', () => {
  it('groups by what needs attention and puts the experiment that reached its plan first', async () => {
    mockApi({ 'GET /experiments': list })
    renderAt('/app/experiments')
    const table = await screen.findByRole('table', { name: 'Experiments' })
    const rows = Array.from(table.querySelectorAll<HTMLTableRowElement>('tr[data-key]'))
    expect(rows.map((r) => r.dataset.key)).toEqual(['ai-product-recs', 'ai-onboarding-tips', 'support-model-upgrade'])
    const row = (key: string) => rows.find((r) => r.dataset.key === key) as HTMLTableRowElement
    const verdict = (key: string) => row(key).querySelector('[data-verdict]')?.getAttribute('data-verdict')
    expect(verdict('ai-onboarding-tips')).toBe('ship')
    expect(verdict('ai-product-recs')).toBe('tradeoff')
    expect(verdict('support-model-upgrade')).toBe('inconclusive')
    // Reached the planned sample: highlighted with a call to decide.
    expect(within(row('ai-product-recs')).getByText('Reached planned sample, time to decide')).toBeInTheDocument()
    expect(row('ai-product-recs').querySelector('[data-progress-state]')).toHaveAttribute('data-progress-state', 'reached')
    expect(row('support-model-upgrade').querySelector('[data-progress-state]')).toHaveAttribute('data-progress-state', 'short')
    expect(within(row('support-model-upgrade')).queryByText(/Reached planned sample/)).not.toBeInTheDocument()
    // Human metric names, not keys; the key is only a tooltip.
    expect(within(row('ai-onboarding-tips')).getByText(/% activated/)).toBeInTheDocument()
    expect(within(row('ai-product-recs')).getByText(/Purchase rate/)).toBeInTheDocument()
    expect(within(row('ai-onboarding-tips')).queryByText('ai-onboarding-tips')).not.toBeInTheDocument()
    // The reason sits under the name; the verdict column is the badge only.
    expect(within(row('ai-onboarding-tips').cells[0]!).getByText(/^Launch treatment/)).toBeInTheDocument()
    expect(row('ai-onboarding-tips').cells[4]!.textContent).toBe('Launch')
    expect(within(row('support-model-upgrade')).getByText('Ran 5.2 days')).toBeInTheDocument()
    expect(within(row('ai-product-recs')).getByText('Running 12.2 days')).toBeInTheDocument()
    expect(within(table).getAllByText('Simulated')).toHaveLength(3)
    // Trust light and hypothesis come from the API's list fields (D-045).
    expect(row('ai-onboarding-tips').querySelector('[data-trust-light]')).toHaveAttribute('data-trust-light', 'pass')
    expect(within(row('ai-onboarding-tips')).getByText('Trustworthy')).toBeInTheDocument()
    expect(within(row('support-model-upgrade')).getByText('Check')).toBeInTheDocument()
    expect(within(row('ai-product-recs')).getByText(/^Recommendations written by an LLM/)).toBeInTheDocument()
    expect(screen.getByText('Each verdict follows the rules you set before the test started.')).toBeInTheDocument()
    expect(document.querySelector('[data-summary]')?.textContent).toBe('3 ready to decide')
    // One primary action on the page.
    expect(pagePrimaryButtons()).toHaveLength(1)
  })

  it('teaches on the empty state and opens the four-step guide', async () => {
    mockApi({ 'GET /experiments': [] })
    renderAt('/app/experiments')
    expect(await screen.findByText(/No experiments yet/)).toBeInTheDocument()
    const user = userEvent.setup()
    await user.click(within(document.querySelector('.empty') as HTMLElement).getByRole('button', { name: 'How this works' }))
    const guide = await screen.findByRole('dialog', { name: "What's an experiment?" })
    await user.click(within(guide).getByRole('button', { name: 'Next' }))
    expect(within(guide).getByRole('heading', { name: 'Plan and lock' })).toBeInTheDocument()
    expect(within(guide).getByText('Step 2 of 4')).toBeInTheDocument()
  })

  it('shows API errors', async () => {
    mockApi({ 'GET /experiments': [500, { detail: 'database down' }] })
    renderAt('/app/experiments')
    expect(await screen.findByText('database down')).toBeInTheDocument()
  })
})

describe('Results', () => {
  it('answers first, with trust chips, then the primary metric and guardrails; stats behind details', async () => {
    mockApi({
      'GET /experiments/ai-onboarding-tips/results': ship,
      'GET /experiments/ai-onboarding-tips': experimentShip,
    })
    renderAt('/experiments/ai-onboarding-tips/results')
    const verdict = await screen.findByRole('region', { name: 'Verdict' })
    expect(within(verdict).getByText('Launch')).toBeInTheDocument()
    expect(within(verdict).getByTestId('answer')).toHaveTextContent('Launch it.')
    expect(within(verdict).getByRole('heading', { name: /^Launch treatment/ })).toBeInTheDocument()
    expect(within(verdict).getByText(/13,600 of 13,020 planned users/)).toBeInTheDocument()
    const srm = verdict.querySelector('[data-trust="sample_ratio_mismatch"]') as HTMLElement
    expect(srm).toHaveAttribute('data-status', 'pass')
    expect(within(srm).getByText('Traffic split')).toBeInTheDocument()
    expect(within(srm).getByText('As planned')).toBeInTheDocument()
    for (const name of ['peeking', 'novelty_effect', 'power']) {
      expect(verdict.querySelector(`[data-trust="${name}"]`)).toHaveAttribute('data-status', 'pass')
    }
    // Every trust chip explains its term.
    expect(verdict.querySelectorAll('.trust-chip [data-term]')).toHaveLength(4)
    // Answer, then primary metric, guardrails, second opinion.
    const order = ['Verdict', 'Primary metric', 'Guardrails', 'Skeptic analyst'].map((name) => screen.getByRole('region', { name }))
    for (let i = 1; i < order.length; i++) {
      expect(order[i - 1]!.compareDocumentPosition(order[i]!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    }
    expect(screen.getByText(/This experiment uses simulated users/)).toBeInTheDocument()

    const c = ship.comparisons[0]!
    // Human formats of API numbers: points with one decimal, relative lift, a range in words.
    expect(screen.getByTestId('primary-diff')).toHaveTextContent(`+${(c.primary.diff! * 100).toFixed(1)} pts`)
    expect(screen.getByText(`likely between +${(c.primary.ci![0]! * 100).toFixed(1)} and +${(c.primary.ci![1]! * 100).toFixed(1)} pts`)).toBeInTheDocument()
    // p-values and Bayesian probability wait behind "Show details".
    expect(screen.queryByTestId('prob-improvement')).toBeNull()
    const user = userEvent.setup()
    const primary = screen.getByRole('region', { name: 'Primary metric' })
    await user.click(within(primary).getByRole('button', { name: 'Show details' }))
    expect(screen.getByTestId('prob-improvement')).toHaveTextContent('>99.9%')
    expect(within(primary).getByText(/p < 0.001/)).toBeInTheDocument()

    const guard = screen.getByRole('region', { name: 'Guardrails' })
    expect(guard.querySelectorAll('li[data-status="pass"]')).toHaveLength(2)
    expect(within(guard).getAllByText(/still within the limit/)).toHaveLength(2)

    // Everything else is one disclosure away.
    expect(screen.queryByRole('region', { name: 'Scorecard' })).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Show all details' }))
    const scorecard = screen.getByRole('region', { name: 'Scorecard' })
    for (const dim of ['Behavior', 'Quality', 'Latency', 'Cost']) {
      expect(within(scorecard).getByText(dim)).toBeInTheDocument()
    }
    const trust = screen.getByRole('complementary', { name: 'Can I trust this?' })
    for (const name of ['sample_ratio_mismatch', 'peeking', 'novelty_effect', 'power']) {
      expect(trust.querySelector(`[data-check="${name}"]`)).not.toBeNull()
    }
    expect(within(trust).getByText(c.power!.message)).toBeInTheDocument()
    expect(within(trust).getByRole('img', { name: /Effect by day of first exposure/ })).toBeInTheDocument()
  })

  it('explains an under-powered result and the peeking warning with nudges', async () => {
    mockApi({
      'GET /experiments/support-model-upgrade/results': under,
      'GET /experiments/support-model-upgrade': experimentUnder,
    })
    renderAt('/experiments/support-model-upgrade/results')
    const verdict = await screen.findByRole('region', { name: 'Verdict' })
    expect(within(verdict).getByText('Iterate')).toBeInTheDocument()
    expect(within(verdict).getByTestId('answer')).toHaveTextContent('No clear winner. Rework and retest.')
    expect(within(verdict).getByText(/^Under-powered: this can't/)).toBeInTheDocument()
    expect(within(verdict).getByText('Looked early 2×')).toBeInTheDocument()
    expect(within(verdict).getByText('Not enough (35% power)')).toBeInTheDocument()
    // At most two nudges, the most important first; the peeking count comes from the API.
    const nudges = document.querySelectorAll('[data-nudge]')
    expect(nudges.length).toBeLessThanOrEqual(2)
    expect(nudges[0]).toHaveTextContent('Results were checked 2 times before the planned sample.')
    expect(screen.getByText(/'No difference' here means 'not enough data'/)).toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Show all details' }))
    const trust = screen.getByRole('complementary', { name: 'Can I trust this?' })
    expect(within(trust).getByText(/With low power/)).toBeInTheDocument()
    expect(within(trust).getByText('35%')).toBeInTheDocument()
  })

  it('reports results that are not available yet', async () => {
    mockApi({ 'GET /experiments/x/results': [409, { detail: 'experiment has not started yet (status: locked)' }], 'GET /experiments/x': experimentShip })
    renderAt('/experiments/x/results')
    expect(await screen.findByText(/has not started yet/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })
})

describe('Memo', () => {
  it('renders the Markdown memo as a document with the Simulated label and offers download', async () => {
    mockApi({ 'GET /experiments/ai-product-recs/memo': memo })
    renderAt('/experiments/ai-product-recs/memo')
    const article = await screen.findByRole('article', { name: 'Decision memo' })
    expect(within(article).getByRole('heading', { level: 1 })).toHaveTextContent('Decision memo: LLM product recommendations')
    expect(within(article).getByText(/Every number in this memo comes from simulated users/)).toBeInTheDocument()
    expect(within(article).getByText('Simulated')).toBeInTheDocument()
    expect(screen.getByText(/This memo uses simulated users/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Download .md/ })).toHaveClass('primary')
    expect(screen.getByRole('button', { name: /Print/ })).not.toHaveClass('primary')
    expect(pagePrimaryButtons()).toHaveLength(1)
  })
})

describe('Offline vs online', () => {
  it('answers in one sentence from the API, with calibration behind details', async () => {
    mockApi({ 'GET /offline-online': calibration })
    renderAt('/offline-online')
    expect(await screen.findByTestId('offline-answer')).toHaveTextContent('Across 3 comparisons, offline evals called the direction right 100% of the time.')
    expect(screen.getByRole('img', { name: /3 experiments/ })).toBeInTheDocument()
    expect(screen.getByText(/At least one experiment in this comparison uses simulated users/)).toBeInTheDocument()
    expect(screen.getByText(/Only 3 comparisons so far/)).toBeInTheDocument()
    // n < 5: no correlation sentence or number up front.
    expect(screen.queryByText(/offline gains went with/)).toBeNull()
    expect(screen.queryByRole('button', { name: /Correlation/ })).toBeNull()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Show details' }))
    const cal = screen.getByRole('complementary', { name: 'Calibration' })
    expect(within(cal).getByText('100%')).toBeInTheDocument()
    expect(within(cal).getByText(/With only 3 experiments/)).toBeInTheDocument()
    expect(pagePrimaryButtons()).toHaveLength(0)
  })
})

describe('Offline vs online with enough comparisons', () => {
  it('adds the correlation sentence from the API at 5 or more', async () => {
    const many = { ...calibration, calibration: { ...calibration.calibration, status: 'ok', n: 6, sign_agreement_rate: 0.8333, pearson_r: 0.71 } }
    mockApi({ 'GET /offline-online': many })
    renderAt('/offline-online')
    expect(await screen.findByTestId('offline-answer')).toHaveTextContent('Across 6 comparisons, offline evals called the direction right 83% of the time.')
    expect(screen.getByText(/Bigger offline gains went with bigger real gains/)).toHaveTextContent('0.71')
    expect(screen.queryByText(/comparisons so far/)).toBeNull()
  })
})

describe('Studio', () => {
  const draft: Experiment = {
    ...(experimentShip as unknown as Experiment),
    key: 'draft-exp',
    name: 'Draft experiment',
    is_simulated: false,
    status: 'draft',
    preregistration: {
      ...(experimentShip as unknown as Experiment).preregistration,
      status: 'draft', locked_at: null, sha256: null, current_sha256: null, integrity: 'draft', amendments: [], planned_sample_size: null,
    },
  }
  const plan = { method: 'computed', total_units: 12950, per_variant: { control: 6475, treatment: 6475 }, control_variant: 'control', daily_units: 1000, estimated_days: 13 }

  it('reviews the plan in plain English and locks through a confirm step', async () => {
    setAdminToken('t'.repeat(40))
    const locked: Experiment = { ...(experimentShip as unknown as Experiment), status: 'locked' }
    const calls = mockApi({
      'GET /experiments/draft-exp': draft,
      'POST /plan': plan,
      'GET /experiments/draft-exp/offline-evals': [],
      'GET /experiments/draft-exp/analyst/latest': null,
      'PUT /experiments/draft-exp/preregistration': draft,
      'POST /experiments/draft-exp/preregistration/lock': locked,
    })
    renderAt('/experiments/draft-exp?step=4')
    await waitFor(() => expect(screen.getByTestId('designer-total')).toHaveTextContent('12,950'))
    expect(screen.getByTestId('designer-days')).toHaveTextContent('13 days')
    expect(screen.getByTestId('plan-summary')).toHaveTextContent(
      "We'll show 50% of users the treatment and measure % activated. We need ~12,950 users, about 13 days at 1,000 a day.")
    const planCall = calls.find((c) => c.path === '/plan')!
    expect(planCall.body).toMatchObject({ mde: 0.02, daily_units: 1000 })
    // One primary button on the review step.
    expect(pagePrimaryButtons()).toHaveLength(1)

    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: /Lock plan/ }))
    const dialog = await screen.findByRole('dialog', { name: 'Lock this plan?' })
    expect(within(dialog).getByText(/Once locked, this plan can't be edited, only amended. That keeps results honest./)).toBeInTheDocument()
    mockApi({
      'GET /experiments/draft-exp': locked,
      'PUT /experiments/draft-exp/preregistration': draft,
      'POST /experiments/draft-exp/preregistration/lock': locked,
      'GET /experiments/draft-exp/offline-evals': [],
      'GET /experiments/draft-exp/analyst/latest': null,
      'POST /plan': plan,
    })
    await user.click(within(dialog).getByRole('button', { name: 'Lock plan' }))
    expect(await screen.findByTestId('prereg-hash')).toHaveTextContent(locked.preregistration.sha256!)
    expect(screen.getByTestId('integrity')).toHaveTextContent('hash chain verified')
  })

  it('walks the steps, sends writes with the admin token and returns to the step with the error', async () => {
    setAdminToken('secret-token-'.padEnd(40, 'x'))
    const calls = mockApi({
      'POST /plan': plan,
      'POST /experiments': [422, { detail: [{ loc: ['body', 'key'], msg: "String should match pattern '^[a-z0-9]'" }] }],
    })
    renderAt('/new')
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Name'), 'Hero copy')
    await user.type(screen.getByLabelText('What will change?'), 'AI-written hero copy')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.getByRole('region', { name: 'Variants & metric' })).toBeInTheDocument()
    await user.type(screen.getByLabelText('Primary metric name'), 'signup')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.getByRole('region', { name: 'Guardrails' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Save and review' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('key: String should match pattern')
    // Back on step 1, flagged in the stepper.
    expect(screen.getByRole('region', { name: 'Hypothesis' })).toBeInTheDocument()
    expect(screen.getByText('(needs attention)')).toBeInTheDocument()
    const create = calls.find((c) => c.method === 'POST' && c.path === '/experiments')!
    expect(create.auth).toBe(`Bearer ${'secret-token-'.padEnd(40, 'x')}`)
    expect(create.body).toMatchObject({ key: 'hero-copy', name: 'Hero copy', is_simulated: false })
    // In admin mode reads send the token too, so lists are the owner's (D-050).
    await waitFor(() => expect(calls.some((c) => c.path === '/plan')).toBe(true))
    expect(calls.find((c) => c.path === '/plan')!.auth).toBe(`Bearer ${'secret-token-'.padEnd(40, 'x')}`)
  })

  it('an incomplete form is never sent: it says what is missing and goes to that step', async () => {
    const calls = mockApi({ 'POST /plan': plan })
    renderAt('/new')
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Name'), 'Hero copy')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('button', { name: 'Save and review' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Say what you are changing and why it should help.')
    expect(alert).toHaveTextContent('Name the primary metric')
    expect(screen.getByRole('region', { name: 'Hypothesis' })).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST' && c.path === '/experiments')).toBe(false)
    expect(calls.some((c) => c.path === '/visitor')).toBe(false)
  })

  it('shows the lock record and append-only history for a locked experiment', async () => {
    mockApi({ 'GET /experiments/ai-onboarding-tips': experimentShip, 'GET /experiments/ai-onboarding-tips/offline-evals': [], 'GET /experiments/ai-onboarding-tips/analyst/latest': null })
    renderAt('/experiments/ai-onboarding-tips')
    expect(await screen.findByTestId('prereg-hash')).toHaveTextContent((experimentShip as unknown as Experiment).preregistration.sha256!)
    expect(screen.getByRole('region', { name: 'Amendment history' })).toHaveTextContent('No amendments.')
    expect(screen.getByText(/Read-only: this is a shared example/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Lock plan/ })).toBeNull()
    expect(screen.getAllByText('Simulated').length).toBeGreaterThan(0)
    expect(screen.getByRole('link', { name: 'View results' })).toHaveClass('primary')
    expect(pagePrimaryButtons()).toHaveLength(1)
  })
})

describe('theme', () => {
  it('a Light / Dark / System menu, with a check on the active one and what System is now', async () => {
    mockApi({ 'GET /experiments': [] })
    renderAt('/app/experiments')
    const user = userEvent.setup()
    const pick = async (name: RegExp) => {
      await user.click(screen.getByRole('button', { name: /^Theme:/ }))
      const menu = screen.getByRole('menu', { name: 'Theme' })
      await user.click(within(menu).getByRole('menuitemradio', { name }))
    }
    await user.click(screen.getByRole('button', { name: /^Theme: System \((light|dark)\)$/ }))
    const menu = screen.getByRole('menu', { name: 'Theme' })
    expect(within(menu).getAllByRole('menuitemradio').map((i) => i.textContent)).toEqual(['Light', 'Dark', expect.stringMatching(/^System \((light|dark)\)$/)])
    expect(within(menu).getByRole('menuitemradio', { name: /^System/ })).toHaveAttribute('aria-checked', 'true')
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('menu')).toBeNull()
    await pick(/^Light$/)
    expect(document.documentElement.dataset.theme).toBe('light')
    await pick(/^Dark$/)
    await waitFor(() => expect(document.documentElement.dataset.theme).toBe('dark'))
    expect(localStorage.getItem('experimentlab_theme')).toBe('dark')
    await user.click(screen.getByRole('button', { name: 'Theme: Dark' }))
    expect(within(screen.getByRole('menu')).getByRole('menuitemradio', { name: 'Dark' })).toHaveAttribute('aria-checked', 'true')
    await user.keyboard('{Escape}')
    await pick(/^System/)
    expect(document.documentElement.dataset.theme).toBeUndefined()
    expect(localStorage.getItem('experimentlab_theme')).toBeNull()
  })
})
