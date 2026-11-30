// Sandbox mode (D-050): no admin token needed to create and run experiments; the status
// footer; and "can't save" errors that say what to do.
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { getAdminToken, getSandbox, SANDBOX_GONE, setAdminToken } from '../api/client'
import { REQUIRED_API_REVISION } from '../api/compat'
import type { Experiment } from '../api/types'
import experimentShip from '../test/fixtures/experiment-ship.json'
import { mockApi, renderAt } from '../test/render'
import { CANT_SAVE } from './ErrorBox'

const PLAN = { method: 'computed', total_units: 12950, per_variant: { control: 6475, treatment: 6475 }, control_variant: 'control', daily_units: 1000, estimated_days: 13 }
const SANDBOX = { token: 's'.repeat(43), expires_at: '2026-11-30T12:00:00Z', max_experiments: 5 }
const HEALTH = { status: 'ok', version: '0.6.0', api_revision: REQUIRED_API_REVISION, database: 'ok', ai: { configured: false, providers: [] } }
const base = experimentShip as unknown as Experiment
const sandboxExp: Experiment = {
  ...base, key: 'v1a2b3c4d-hero-copy', name: 'Hero copy', is_sandbox: true, is_simulated: true, status: 'locked',
  started_at: null, stopped_at: null,
}

async function walkToSave(): Promise<void> {
  const user = userEvent.setup()
  await user.type(screen.getByLabelText('Name'), 'Hero copy')
  await user.type(screen.getByLabelText('What will change?'), 'AI-written hero copy')
  await user.click(screen.getByRole('button', { name: 'Next' }))
  await user.type(screen.getByLabelText('Primary metric name'), 'signup')
  await user.click(screen.getByRole('button', { name: 'Next' }))
  await user.click(screen.getByRole('button', { name: 'Save and review' }))
}

describe('sandbox mode (no admin token)', () => {
  it('says up front where the experiment saves, then saves to a new sandbox with no token', async () => {
    const calls = mockApi({
      'GET /health': HEALTH, 'POST /plan': PLAN, 'POST /visitor': [201, SANDBOX],
      'POST /experiments': [201, sandboxExp],
      [`GET /experiments/${sandboxExp.key}`]: sandboxExp,
      [`GET /experiments/${sandboxExp.key}/offline-evals`]: [],
      [`GET /experiments/${sandboxExp.key}/analyst/latest`]: null,
    })
    renderAt('/app/experiments/new')
    // Before step 1 is filled in, the page says this saves to the sandbox.
    expect(document.querySelector('[data-sandbox-note]')).toHaveTextContent('no admin token needed')
    expect(screen.getAllByText('Sandbox').length).toBeGreaterThan(0)
    expect(screen.getByRole('link', { name: /Sandbox mode/ })).toBeInTheDocument()
    await walkToSave()
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === '/experiments')).toBe(true))
    const visitor = calls.find((c) => c.path === '/visitor')!
    expect(visitor.auth).toBeNull()
    const create = calls.find((c) => c.method === 'POST' && c.path === '/experiments')!
    expect(create.auth).toBe(`Visitor ${SANDBOX.token}`)
    expect(getSandbox()?.token).toBe(SANDBOX.token)
    expect(getAdminToken()).toBeNull()
    expect(calls.filter((c) => c.path === '/visitor')).toHaveLength(1)
  })

  it('can start its own locked experiment, labeled Sandbox and Simulated', async () => {
    localStorage.setItem('experimentlab_sandbox', JSON.stringify(SANDBOX))
    const calls = mockApi({
      'GET /health': HEALTH,
      [`GET /experiments/${sandboxExp.key}`]: sandboxExp,
      [`GET /experiments/${sandboxExp.key}/offline-evals`]: [],
      [`GET /experiments/${sandboxExp.key}/analyst/latest`]: null,
      [`POST /experiments/${sandboxExp.key}/start`]: { ...sandboxExp, status: 'running' },
    })
    renderAt(`/app/experiments/${sandboxExp.key}`)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Start experiment' }))
    await user.click(within(await screen.findByRole('dialog', { name: 'Start the experiment?' })).getByRole('button', { name: 'Start experiment' }))
    await waitFor(() => expect(calls.some((c) => c.path.endsWith('/start'))).toBe(true))
    expect(calls.find((c) => c.path.endsWith('/start'))!.auth).toBe(`Visitor ${SANDBOX.token}`)
    expect(calls.find((c) => c.path === `/experiments/${sandboxExp.key}`)!.auth).toBe(`Visitor ${SANDBOX.token}`)
    expect(screen.getAllByText('Sandbox').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Simulated').length).toBeGreaterThan(0)
    expect(screen.queryByText(/Read-only/)).toBeNull()
  })

  it('shows shared examples read-only, with how to make your own', async () => {
    mockApi({ 'GET /health': HEALTH, 'GET /experiments/ai-onboarding-tips': experimentShip,
      'GET /experiments/ai-onboarding-tips/offline-evals': [], 'GET /experiments/ai-onboarding-tips/analyst/latest': null })
    renderAt('/app/experiments/ai-onboarding-tips')
    expect(await screen.findByText(/Read-only: this is a shared example\. Create your own experiment/)).toBeInTheDocument()
  })

  it('starts a new sandbox when the old one has expired, and retries the save once', async () => {
    localStorage.setItem('experimentlab_sandbox', JSON.stringify({ ...SANDBOX, token: 'old'.repeat(14) }))
    const auths: (string | null)[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const path = new URL(String(input)).pathname
      const auth = ((init?.headers ?? {}) as Record<string, string>).Authorization ?? null
      const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status })
      if (path === '/health') return json(200, HEALTH)
      if (path === '/plan') return json(200, PLAN)
      if (path === '/visitor') return json(201, SANDBOX)
      if (path === '/experiments' && init?.method === 'POST') {
        auths.push(auth)
        return auth === `Visitor ${SANDBOX.token}` ? json(201, sandboxExp) : json(401, { detail: SANDBOX_GONE })
      }
      return json(404, { detail: 'not mocked' })
    })
    renderAt('/app/experiments/new')
    await walkToSave()
    await waitFor(() => expect(auths).toEqual([`Visitor ${'old'.repeat(14)}`, `Visitor ${SANDBOX.token}`]))
    expect(getSandbox()?.token).toBe(SANDBOX.token)
  })
})

describe("can't-save errors", () => {
  it('a wrong admin token says what to do, opens Settings, or switches to the sandbox', async () => {
    setAdminToken('wrong'.repeat(8))
    mockApi({ 'GET /health': HEALTH, 'POST /plan': PLAN, 'POST /experiments': [401, { detail: 'missing or invalid admin token' }] })
    renderAt('/app/experiments/new')
    expect(screen.queryByRole('link', { name: /Sandbox mode/ })).toBeNull()
    await walkToSave()
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(CANT_SAVE)
    expect(alert).not.toHaveTextContent('missing or invalid')
    expect(within(alert).getByRole('link', { name: 'Open Settings' })).toHaveAttribute('href', '/app/settings')
    // The typed form is still there (nothing lost), and the sandbox is one click away.
    await userEvent.setup().click(within(alert).getByRole('button', { name: 'Use the sandbox' }))
    expect(getAdminToken()).toBeNull()
    expect(await screen.findByRole('link', { name: /Sandbox mode/ })).toBeInTheDocument()
  })

  it('an API with writes switched off gets the same copy, not "write access is not configured"', async () => {
    setAdminToken('t'.repeat(40))
    mockApi({ 'GET /health': HEALTH, 'POST /plan': PLAN, 'POST /experiments': [503, { detail: 'write access is not configured' }] })
    renderAt('/app/experiments/new')
    await walkToSave()
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(CANT_SAVE)
    expect(alert).not.toHaveTextContent('write access is not configured')
  })
})

describe('status footer', () => {
  it('shows API, Database and AI with a one-line fix for what fails', async () => {
    mockApi({ 'GET /health': HEALTH, 'GET /overview': { counts: { total: 0, running: 0, ready: 0, investigate: 0, recommended_launch: 0 }, attention: [], has_simulated: false } })
    renderAt('/app')
    const footer = screen.getByRole('contentinfo', { name: 'System status' })
    await waitFor(() => expect(footer.querySelector('[data-status="API"]')).toHaveAttribute('data-ok', 'true'))
    expect(footer.querySelector('[data-status="Database"]')).toHaveAttribute('data-ok', 'true')
    const ai = footer.querySelector('[data-status="AI"]') as HTMLElement
    expect(ai).toHaveAttribute('data-ok', 'false')
    expect(ai).toHaveTextContent('AI ✗')
    expect(within(ai).getByRole('tooltip', { hidden: true })).toHaveTextContent('Add GROQ_API_KEY or GEMINI_API_KEY to .env, then restart the API.')
    expect(ai).toHaveAccessibleDescription(/GROQ_API_KEY/)
    expect(footer.querySelector('.status-dot')).toHaveClass('warn')
  })

  it('says how to start things when the API or database is down', async () => {
    mockApi({ 'GET /health': { ...HEALTH, database: 'unreachable' } })
    renderAt('/app/settings')
    const footer = screen.getByRole('contentinfo', { name: 'System status' })
    await waitFor(() => expect(footer.querySelector('[data-status="Database"]')).toHaveAttribute('data-ok', 'false'))
    expect(footer).toHaveTextContent('Open Docker Desktop, then run make dev')
    expect(footer.querySelector('.status-dot')).toHaveClass('bad')
  })

  it('marks the API down, with the start command, when it is unreachable', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
    renderAt('/app/settings')
    const footer = screen.getByRole('contentinfo', { name: 'System status' })
    await waitFor(() => expect(footer.querySelector('[data-status="API"]')).toHaveAttribute('data-ok', 'false'))
    expect(footer).toHaveTextContent('Run make dev from the repository root')
  })
})
