import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { getAdminToken, setAdminToken } from '../api/client'
import type { Experiment } from '../api/types'
import experimentShip from '../test/fixtures/experiment-ship.json'
import memo from '../test/fixtures/memo.json'
import { mockApi, pagePrimaryButtons, renderAt } from '../test/render'

const shipExp = experimentShip as unknown as Experiment
const lockedNotStarted: Experiment = { ...shipExp, key: 'lk', status: 'locked', started_at: null, stopped_at: null }
const plan = { method: 'computed', total_units: 100, per_variant: { control: 50, treatment: 50 }, control_variant: 'control', daily_units: 1000, estimated_days: 1 }

describe('Studio: locked experiments', () => {
  it('records an amendment with a reason (append-only)', async () => {
    setAdminToken('t'.repeat(40))
    const calls = mockApi({
      'GET /experiments/lk': lockedNotStarted,
      'GET /experiments/lk/offline-evals': [],
      'GET /experiments/lk/analyst/latest': null,
      'POST /plan': plan,
      'POST /experiments/lk/preregistration/amendments': lockedNotStarted,
    })
    renderAt('/experiments/lk')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Amend plan' }))
    const record = screen.getByRole('button', { name: 'Record amendment' })
    expect(record).toBeDisabled() // a reason is required
    await user.type(screen.getByLabelText('Why does the plan need to change? (required)'), 'Latency budget changed')
    await user.click(record)
    await waitFor(() => expect(calls.some((c) => c.path.endsWith('/amendments'))).toBe(true))
    const call = calls.find((c) => c.path.endsWith('/amendments'))!
    expect(call.body).toMatchObject({ reason: 'Latency budget changed', preregistration: { mde: 0.02 } })
    expect(await screen.findByText('Amendment recorded.')).toBeInTheDocument()
  })

  it('adds an offline score before launch and starts the experiment after confirming', async () => {
    setAdminToken('t'.repeat(40))
    const calls = mockApi({
      'GET /experiments/lk': lockedNotStarted,
      'GET /experiments/lk/offline-evals': [],
      'GET /experiments/lk/analyst/latest': null,
      'POST /experiments/lk/offline-evals': { variant: 'treatment', metric_key: 'activated', eval_name: 'Judge', offline_delta: 0.03, offline_se: 0.01, same_scale: true, created_at: '2026-11-26T00:00:00Z' },
      'POST /experiments/lk/start': { ...lockedNotStarted, status: 'running' },
    })
    renderAt('/experiments/lk')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Eval name'), 'Judge')
    await user.type(screen.getByLabelText('Predicted change'), '0.03')
    await user.type(screen.getByLabelText('Uncertainty (SE)'), '0.01')
    await user.click(screen.getByRole('checkbox', { name: /Same scale/ }))
    await user.click(screen.getByRole('button', { name: /Add offline score/ }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path.endsWith('/offline-evals'))).toBe(true))
    expect(calls.find((c) => c.method === 'POST' && c.path.endsWith('/offline-evals'))!.body).toEqual({
      variant: 'treatment', metric_key: 'activated', eval_name: 'Judge', offline_delta: 0.03, offline_se: 0.01, same_scale: true,
    })

    const startBtn = screen.getByRole('button', { name: 'Start experiment' })
    expect(startBtn).toHaveClass('primary')
    expect(pagePrimaryButtons()).toHaveLength(1)
    await user.click(startBtn)
    const dialog = await screen.findByRole('dialog', { name: 'Start the experiment?' })
    await user.click(within(dialog).getByRole('button', { name: 'Start experiment' }))
    await waitFor(() => expect(calls.some((c) => c.path === '/experiments/lk/start')).toBe(true))
  })

  it('guides a new experiment through the steps with smart defaults, then opens it', async () => {
    setAdminToken('t'.repeat(40))
    const draft = { ...shipExp, key: 'new-one', status: 'draft' as const }
    const calls = mockApi({
      'POST /plan': plan, 'POST /experiments': [201, draft], 'GET /experiments/new-one': draft,
      'GET /experiments/new-one/offline-evals': [], 'GET /experiments/new-one/analyst/latest': null,
    })
    renderAt('/new')
    const user = userEvent.setup()
    // Step 1: name and the three hypothesis prompts.
    await user.type(screen.getByLabelText('Name'), 'AI tips')
    await user.type(screen.getByLabelText('What will change?'), 'AI-written tips')
    await user.type(screen.getByLabelText('For whom?'), 'new users')
    await user.type(screen.getByLabelText('Why do you expect it to work?'), 'they feel tailored')
    expect(pagePrimaryButtons()).toHaveLength(1)
    await user.click(screen.getByRole('button', { name: 'Next' }))
    // Step 2: versions in percent, the kind of number as plain choices.
    await user.click(screen.getByRole('button', { name: /Add version/ }))
    expect(screen.getByLabelText('Variant 3 name')).toHaveValue('treatment_2')
    expect(screen.queryByText(/Splits must add up to 100%/)).toBeNull()
    await user.clear(screen.getByLabelText('Variant 3 split (%)'))
    await user.type(screen.getByLabelText('Variant 3 split (%)'), '10')
    expect(screen.getByText('Splits must add up to 100%. Right now they add to 110%.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Remove' }))
    await user.type(screen.getByLabelText('Primary metric name'), 'activated')
    await user.click(screen.getByRole('radio', { name: /Percentile/ }))
    expect(screen.getByLabelText('Planned users')).toBeInTheDocument()
    await user.click(screen.getByRole('radio', { name: /Yes\/no per user/ }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    // Step 3: suggested guardrails, an optional secondary metric, advanced defaults.
    expect(screen.getByText(/No guardrails yet/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Response time \(p95\)/ }))
    expect(screen.getByLabelText('Guardrail 1 name')).toHaveValue('latency_p95')
    await user.type(screen.getByLabelText('Guardrail 1 limit'), '250')
    await user.click(screen.getByRole('button', { name: /Add a metric/ }))
    await user.selectOptions(screen.getByLabelText('Secondary 1 kind'), 'ratio')
    const row = screen.getByLabelText('Secondary 1 name').closest('.item-row') as HTMLElement
    await user.click(within(row).getByRole('button', { name: 'Where does this data come from?' }))
    expect(screen.getByLabelText('Secondary 1 denominator')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Save and review' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === '/experiments')).toBe(true))
    const body = calls.find((c) => c.method === 'POST' && c.path === '/experiments')!.body as Record<string, unknown>
    expect(body).toMatchObject({
      key: 'ai-tips',
      variants: [{ key: 'control', weight: 5000 }, { key: 'treatment', weight: 5000 }],
      preregistration: {
        hypothesis: 'AI-written tips for new users, because they feel tailored.',
        alpha: 0.05, power: 0.8, analysis_method: 'fixed_horizon', multiple_comparison: 'holm', mde: 0.02,
        decision_rule: 'Launch if activated rises significantly at the planned sample size and every guardrail stays within its limit. Otherwise iterate or kill.',
        guardrails: [{ metric_key: 'latency_p95', max_degradation: 250, quantile: 0.95 }],
      },
    })
    expect(await screen.findByRole('heading', { name: shipExp.name })).toBeInTheDocument()
  })
})

describe('admin token (Settings)', () => {
  it('saves to and clears from session storage', async () => {
    renderAt('/app/settings')
    const user = userEvent.setup()
    expect(document.querySelector('[data-token-state]')).toHaveAttribute('data-token-state', 'unset')
    await user.click(screen.getByRole('button', { name: 'Set admin token' }))
    await user.type(screen.getByLabelText('Token'), 'abc'.repeat(12))
    await user.click(screen.getByRole('button', { name: 'Save' }))
    expect(getAdminToken()).toBe('abc'.repeat(12))
    expect(await screen.findByRole('link', { name: 'Settings (admin token set)' })).toBeInTheDocument()
    expect(document.querySelector('[data-token-state]')).toHaveAttribute('data-token-state', 'set')
    await user.click(screen.getByRole('button', { name: 'Clear token (use the sandbox)' }))
    expect(getAdminToken()).toBeNull()
  })
})

describe('memo actions', () => {
  it('downloads the Markdown with the API filename and copies it', async () => {
    mockApi({ 'GET /experiments/ai-product-recs/memo': memo })
    const user = userEvent.setup() // installs its own clipboard stub; replace it after
    const createUrl = vi.fn(() => 'blob:memo')
    Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: vi.fn() })
    const writeText = vi.fn(() => Promise.resolve())
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    const clicks: string[] = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      clicks.push(this.download)
    })
    renderAt('/experiments/ai-product-recs/memo')
    await user.click(await screen.findByRole('button', { name: /Download .md/ }))
    expect(clicks).toEqual([(memo as { filename: string }).filename])
    await user.click(screen.getByRole('button', { name: /Copy Markdown/ }))
    expect(writeText).toHaveBeenCalledWith((memo as { markdown: string }).markdown)
    expect(await screen.findByRole('button', { name: /Copied/ })).toBeInTheDocument()
  })
})
