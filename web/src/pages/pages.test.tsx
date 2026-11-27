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
import { mockApi, renderAt } from '../test/render'

// Fixtures are real API responses for the seeded SIMULATED experiments.
const ship = resultsShip as unknown as ResultsT
const under = resultsUnder as unknown as ResultsT

describe('Experiments list', () => {
  it('groups by what needs attention and puts the experiment that reached its plan first', async () => {
    mockApi({ 'GET /experiments': list })
    renderAt('/')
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
    expect(within(row('ai-product-recs')).getByText('Running 12.3 days')).toBeInTheDocument()
    expect(within(table).getAllByText('Simulated')).toHaveLength(3)
    expect(screen.getByText('Each verdict follows the rules you set before the test started.')).toBeInTheDocument()
    expect(document.querySelector('[data-summary]')?.textContent).toBe('3 ready to decide')
    // One primary action on the page.
    expect(document.querySelectorAll('.btn.primary:not(dialog .btn)')).toHaveLength(1)
  })

  it('teaches on the empty state and opens the four-step guide', async () => {
    mockApi({ 'GET /experiments': [] })
    renderAt('/')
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
    renderAt('/')
    expect(await screen.findByText('database down')).toBeInTheDocument()
  })
})

describe('Results', () => {
  it('leads with the verdict and trust status, and shows API numbers as-is', async () => {
    mockApi({
      'GET /experiments/ai-onboarding-tips/results': ship,
      'GET /experiments/ai-onboarding-tips': experimentShip,
    })
    renderAt('/experiments/ai-onboarding-tips/results')
    const verdict = await screen.findByRole('region', { name: 'Verdict' })
    expect(within(verdict).getByText('Launch')).toBeInTheDocument()
    expect(within(verdict).getByRole('heading', { name: /^Launch treatment/ })).toBeInTheDocument()
    expect(within(verdict).getByText(/13,600 of 13,020 planned users/)).toBeInTheDocument()
    const srm = verdict.querySelector('[data-trust="sample_ratio_mismatch"]') as HTMLElement
    expect(srm).toHaveAttribute('data-status', 'pass')
    expect(within(srm).getByText('Traffic split as planned')).toBeInTheDocument()
    // Verdict and trust come before the primary metric and guardrails.
    const order = ['Verdict', 'Primary metric', 'Guardrails', 'Scorecard'].map((name) => screen.getByRole('region', { name }))
    for (let i = 1; i < order.length; i++) {
      expect(order[i - 1]!.compareDocumentPosition(order[i]!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    }
    expect(screen.getByText(/This experiment uses simulated users/)).toBeInTheDocument()

    const c = ship.comparisons[0]!
    // diff 0.04307... is displayed in percentage points, no recomputation.
    expect(screen.getByTestId('primary-diff')).toHaveTextContent(`+${(c.primary.diff! * 100).toFixed(2)} pp`)
    expect(screen.getByTestId('prob-improvement')).toHaveTextContent('>99.9%')

    const guard = screen.getByRole('region', { name: 'Guardrails' })
    expect(within(guard).getAllByText('Pass')).toHaveLength(2)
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

  it('explains an under-powered result and the peeking warning', async () => {
    mockApi({
      'GET /experiments/support-model-upgrade/results': under,
      'GET /experiments/support-model-upgrade': experimentUnder,
    })
    renderAt('/experiments/support-model-upgrade/results')
    const verdict = await screen.findByRole('region', { name: 'Verdict' })
    expect(within(verdict).getByText('Iterate')).toBeInTheDocument()
    expect(within(verdict).getByText(/^Under-powered: this can't/)).toBeInTheDocument()
    expect(within(verdict).getByText('Looked early 2×')).toBeInTheDocument()
    expect(within(verdict).getByText('Under-powered (35%)')).toBeInTheDocument()
    const trust = screen.getByRole('complementary', { name: 'Can I trust this?' })
    expect(within(trust).getByText(/With low power/)).toBeInTheDocument()
    expect(within(trust).getByText('35%')).toBeInTheDocument()
  })

  it('reports results that are not available yet', async () => {
    mockApi({ 'GET /experiments/x/results': [409, { detail: 'experiment has not started yet (status: locked)' }], 'GET /experiments/x': experimentShip })
    renderAt('/experiments/x/results')
    expect(await screen.findByText(/has not started yet/)).toBeInTheDocument()
  })
})

describe('Memo', () => {
  it('renders the Markdown memo with the Simulated label and offers download', async () => {
    mockApi({ 'GET /experiments/ai-product-recs/memo': memo })
    renderAt('/experiments/ai-product-recs/memo')
    const article = await screen.findByRole('article', { name: 'Decision memo' })
    expect(within(article).getByRole('heading', { level: 1 })).toHaveTextContent('Decision memo: LLM product recommendations')
    expect(within(article).getByText(/Every number in this memo comes from simulated users/)).toBeInTheDocument()
    expect(screen.getByText(/This memo uses simulated users/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Download .md/ })).toBeInTheDocument()
  })
})

describe('Offline vs online', () => {
  it('shows calibration from the API and labels simulated data', async () => {
    mockApi({ 'GET /offline-online': calibration })
    renderAt('/offline-online')
    const cal = await screen.findByRole('complementary', { name: 'Calibration' })
    expect(within(cal).getByText('100%')).toBeInTheDocument()
    expect(within(cal).getByText(/With only 3 experiments/)).toBeInTheDocument()
    expect(screen.getByRole('img', { name: /3 experiments/ })).toBeInTheDocument()
    expect(screen.getByText(/At least one experiment in this comparison uses simulated users/)).toBeInTheDocument()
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

  it('shows the Designer from the stats engine and locks through a confirm step', async () => {
    setAdminToken('t'.repeat(40))
    const locked: Experiment = { ...(experimentShip as unknown as Experiment), status: 'locked' }
    const calls = mockApi({
      'GET /experiments/draft-exp': draft,
      'POST /plan': plan,
      'GET /experiments/draft-exp/offline-evals': [],
      'PUT /experiments/draft-exp/preregistration': draft,
      'POST /experiments/draft-exp/preregistration/lock': locked,
    })
    renderAt('/experiments/draft-exp')
    await waitFor(() => expect(screen.getByTestId('designer-total')).toHaveTextContent('12,950'))
    expect(screen.getByTestId('designer-days')).toHaveTextContent('13 days')
    const planCall = calls.find((c) => c.path === '/plan')!
    expect(planCall.body).toMatchObject({ mde: 0.02, daily_units: 1000 })

    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: /Lock pre-registration/ }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/can't be unlocked/)).toBeInTheDocument()
    // After locking, the page reloads the experiment: serve the locked version.
    mockApi({
      'GET /experiments/draft-exp': locked,
      'PUT /experiments/draft-exp/preregistration': draft,
      'POST /experiments/draft-exp/preregistration/lock': locked,
      'GET /experiments/draft-exp/offline-evals': [],
      'POST /plan': plan,
    })
    await user.click(within(dialog).getByRole('button', { name: 'Lock pre-registration' }))
    expect(await screen.findByTestId('prereg-hash')).toHaveTextContent(locked.preregistration.sha256!)
    expect(screen.getByTestId('integrity')).toHaveTextContent('hash chain verified')
  })

  it('sends writes with the admin token and surfaces validation errors', async () => {
    setAdminToken('secret-token-'.padEnd(40, 'x'))
    const calls = mockApi({
      'POST /plan': plan,
      'POST /experiments': [422, { detail: [{ loc: ['body', 'key'], msg: "String should match pattern '^[a-z0-9]'" }] }],
    })
    renderAt('/new')
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Name'), 'Hero copy')
    await user.click(screen.getByRole('button', { name: 'Create draft' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('key: String should match pattern')
    const create = calls.find((c) => c.method === 'POST' && c.path === '/experiments')!
    expect(create.auth).toBe(`Bearer ${'secret-token-'.padEnd(40, 'x')}`)
    expect(create.body).toMatchObject({ name: 'Hero copy', is_simulated: false })
    // Reads never send the token.
    await waitFor(() => expect(calls.some((c) => c.path === '/plan')).toBe(true))
    expect(calls.find((c) => c.path === '/plan')!.auth).toBeNull()
  })

  it('shows the lock record and append-only history for a locked experiment', async () => {
    mockApi({ 'GET /experiments/ai-onboarding-tips': experimentShip, 'GET /experiments/ai-onboarding-tips/offline-evals': [] })
    renderAt('/experiments/ai-onboarding-tips')
    expect(await screen.findByTestId('prereg-hash')).toHaveTextContent((experimentShip as unknown as Experiment).preregistration.sha256!)
    expect(screen.getByRole('region', { name: 'Amendment history' })).toHaveTextContent('No amendments.')
    expect(screen.getByText(/Read-only: set the admin token/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Lock pre-registration/ })).toBeNull()
    expect(screen.getAllByText('Simulated').length).toBeGreaterThan(0)
  })
})

describe('theme', () => {
  it('toggles dark mode and remembers it', async () => {
    mockApi({ 'GET /experiments': [] })
    renderAt('/')
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: /Switch to dark mode/ }))
    await waitFor(() => expect(document.documentElement.dataset.theme).toBe('dark'))
    expect(localStorage.getItem('experimentlab_theme')).toBe('dark')
  })
})
