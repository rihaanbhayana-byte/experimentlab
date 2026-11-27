import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { getAdminToken, setAdminToken } from '../api/client'
import type { Experiment } from '../api/types'
import experimentShip from '../test/fixtures/experiment-ship.json'
import memo from '../test/fixtures/memo.json'
import { mockApi, renderAt } from '../test/render'

const shipExp = experimentShip as unknown as Experiment
const lockedNotStarted: Experiment = { ...shipExp, key: 'lk', status: 'locked', started_at: null, stopped_at: null }
const plan = { method: 'computed', total_units: 100, per_variant: { control: 50, treatment: 50 }, control_variant: 'control', daily_units: 1000, estimated_days: 1 }

describe('Studio: locked experiments', () => {
  it('records an amendment with a reason (append-only)', async () => {
    setAdminToken('t'.repeat(40))
    const calls = mockApi({
      'GET /experiments/lk': lockedNotStarted,
      'GET /experiments/lk/offline-evals': [],
      'POST /plan': plan,
      'POST /experiments/lk/preregistration/amendments': lockedNotStarted,
    })
    renderAt('/experiments/lk')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Propose amendment' }))
    const record = screen.getByRole('button', { name: 'Record amendment' })
    expect(record).toBeDisabled() // a reason is required
    await user.type(screen.getByLabelText('Amendment reason'), 'Latency budget changed')
    await user.click(record)
    await waitFor(() => expect(calls.some((c) => c.path.endsWith('/amendments'))).toBe(true))
    const call = calls.find((c) => c.path.endsWith('/amendments'))!
    expect(call.body).toMatchObject({ reason: 'Latency budget changed', preregistration: { mde: 0.02 } })
    expect(await screen.findByText('Amendment recorded.')).toBeInTheDocument()
  })

  it('adds an offline eval before launch and starts the experiment after confirming', async () => {
    setAdminToken('t'.repeat(40))
    const calls = mockApi({
      'GET /experiments/lk': lockedNotStarted,
      'GET /experiments/lk/offline-evals': [],
      'POST /experiments/lk/offline-evals': { variant: 'treatment', metric_key: 'activated', eval_name: 'Judge', offline_delta: 0.03, offline_se: 0.01, same_scale: true, created_at: '2026-11-26T00:00:00Z' },
      'POST /experiments/lk/start': { ...lockedNotStarted, status: 'running' },
    })
    renderAt('/experiments/lk')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Eval name'), 'Judge')
    await user.type(screen.getByLabelText('Predicted delta'), '0.03')
    await user.type(screen.getByLabelText('Predicted SE'), '0.01')
    await user.click(screen.getByRole('checkbox', { name: /Same scale/ }))
    await user.click(screen.getByRole('button', { name: 'Add offline eval' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path.endsWith('/offline-evals'))).toBe(true))
    expect(calls.find((c) => c.method === 'POST' && c.path.endsWith('/offline-evals'))!.body).toEqual({
      variant: 'treatment', metric_key: 'activated', eval_name: 'Judge', offline_delta: 0.03, offline_se: 0.01, same_scale: true,
    })

    await user.click(screen.getByRole('button', { name: 'Start' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Start' }))
    await waitFor(() => expect(calls.some((c) => c.path === '/experiments/lk/start')).toBe(true))
  })

  it('creates a new experiment and opens it', async () => {
    setAdminToken('t'.repeat(40))
    const draft = { ...shipExp, key: 'new-one', status: 'draft' as const }
    mockApi({ 'POST /plan': plan, 'POST /experiments': [201, draft], 'GET /experiments/new-one': draft, 'GET /experiments/new-one/offline-evals': [] })
    renderAt('/new')
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Secondary' }))
    await user.selectOptions(screen.getByLabelText('Secondary 1 type'), 'ratio')
    expect(screen.getByLabelText('Secondary 1 denominator')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Guardrail' }))
    await user.click(screen.getByRole('button', { name: 'Variant' }))
    expect(screen.getByLabelText('Variant 3 key')).toHaveValue('treatment_2')
    await user.selectOptions(screen.getByLabelText('Primary type'), 'quantile')
    expect(screen.getByLabelText('Planned total units')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Create draft' }))
    expect(await screen.findByRole('heading', { name: shipExp.name })).toBeInTheDocument()
  })
})

describe('admin token dialog', () => {
  it('saves to and clears from session storage', async () => {
    mockApi({ 'GET /experiments': [] })
    renderAt('/')
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Settings' }))
    await user.click(screen.getByRole('button', { name: /Admin token/ }))
    await user.type(screen.getByLabelText('Token'), 'abc'.repeat(12))
    await user.click(screen.getByRole('button', { name: 'Save' }))
    expect(getAdminToken()).toBe('abc'.repeat(12))
    await user.click(await screen.findByRole('button', { name: 'Settings (admin on)' }))
    await user.click(screen.getByRole('button', { name: /Admin token: on/ }))
    await user.click(screen.getByRole('button', { name: 'Clear' }))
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
