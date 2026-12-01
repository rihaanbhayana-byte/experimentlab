// Stale-API detection, page-fitting errors, request timeouts and delayed skeletons (D-049).
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { api, REQUEST_TIMEOUT_MS, requestTimeout, WAKE_GRACE_MS, WAKE_TIMEOUT_MS } from '../api/client'
import { classify, isLocalApi, REQUIRED_API_REVISION } from '../api/compat'
import { mockApi, renderAt } from '../test/render'
import { startCommand } from './ApiStatus'
import { Loading, SKELETON_DELAY_MS } from './Loading'

const CURRENT = { status: 'ok', version: '0.6.0', api_revision: REQUIRED_API_REVISION }

describe('API compatibility', () => {
  it('treats a missing or lower revision as stale', () => {
    expect(classify({ status: 'ok' })).toBe('stale') // APIs from before the check
    expect(classify({ status: 'ok', api_revision: REQUIRED_API_REVISION - 1 })).toBe('stale')
    expect(classify(CURRENT)).toBe('ok')
    expect(classify({ ...CURRENT, api_revision: REQUIRED_API_REVISION + 1 })).toBe('ok')
  })

  it('shows restart help only for a local API, always with auto-reload', () => {
    expect(isLocalApi('http://localhost:8000')).toBe(true)
    expect(isLocalApi('http://127.0.0.1:9001')).toBe(true)
    expect(isLocalApi('https://api.example.com')).toBe(false)
    expect(startCommand('http://localhost:8000')).toBe('cd api && uv run --env-file ../.env uvicorn app.main:create_app --factory --reload')
    expect(startCommand('http://127.0.0.1:9001')).toMatch(/--reload --port 9001$/)
    expect(startCommand('https://api.example.com')).toBeNull()
  })
})

describe('a stale API (the reported bug: /overview 404 from an old API process)', () => {
  it('shows a restart banner and an Overview error that fits the page', async () => {
    mockApi({ 'GET /health': { status: 'ok' }, 'GET /overview': [404, { detail: 'Not Found' }], 'GET /activity': [404, { detail: 'Not Found' }] })
    renderAt('/app')
    const banner = await screen.findByText('Your API is running old code. Restart it.')
    const box = banner.closest('[data-api-state]') as HTMLElement
    expect(box).toHaveAttribute('data-api-state', 'stale')
    expect(within(box).getByText(/--reload/)).toBeInTheDocument()
    expect(within(box).getByText(/reports no revision/)).toBeInTheDocument()

    const alert = (await screen.findAllByRole('alert')).find((a) => a.dataset.error === 'missing-route')!
    expect(alert).toHaveTextContent("Couldn't load the overview.")
    expect(alert).toHaveTextContent('GET /overview')
    expect(alert).toHaveTextContent('Your API is running old code')
    expect(within(alert).getByRole('button', { name: 'Retry' })).toBeInTheDocument()
    expect(within(alert).getByRole('button', { name: 'Check API status' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Back to experiments' })).toBeNull()
    expect(screen.queryByText('Not Found')).toBeNull() // the raw FastAPI message isn't the message
  })

  it('opens API status from the error with version and revision, and rechecks', async () => {
    mockApi({ 'GET /health': { status: 'ok' }, 'GET /overview': [404, { detail: 'Not Found' }] })
    renderAt('/app')
    const user = userEvent.setup()
    const alert = (await screen.findAllByRole('alert')).find((a) => a.dataset.error === 'missing-route')!
    await user.click(within(alert).getByRole('button', { name: 'Check API status' }))
    const dialog = screen.getByRole('dialog', { name: 'API status' })
    expect(await within(dialog).findByText('Running old code: restart it')).toBeInTheDocument()
    expect(within(dialog).getByText(/none reported/)).toBeInTheDocument()
    // The API is restarted: checking again clears the banner.
    mockApi({ 'GET /health': CURRENT })
    await user.click(within(dialog).getByRole('button', { name: 'Check again' }))
    expect(await within(dialog).findByText('Up to date')).toBeInTheDocument()
    expect(screen.queryByText('Your API is running old code. Restart it.')).toBeNull()
  })

  it('shows no banner when the API is current', async () => {
    const calls = mockApi({ 'GET /health': CURRENT, 'GET /overview': { counts: { total: 0, running: 0, ready: 0, investigate: 0, recommended_launch: 0 }, attention: [], has_simulated: false } })
    renderAt('/app')
    expect(await screen.findByText(/No experiments yet/)).toBeInTheDocument()
    expect(calls.filter((c) => c.path === '/health')).toHaveLength(1) // checked once
    expect(screen.queryByText(/running old code/)).toBeNull()
  })
})

describe('errors fit their page', () => {
  it('a list page 404 never offers "Back to experiments"', async () => {
    mockApi({ 'GET /health': CURRENT, 'GET /experiments': [404, { detail: 'Not Found' }] })
    renderAt('/app/experiments')
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent("Couldn't load the experiments list.")
    expect(alert).toHaveTextContent('may be running an older version')
    expect(within(alert).queryByRole('link', { name: 'Back to experiments' })).toBeNull()
  })

  it('a missing experiment does offer the list', async () => {
    mockApi({ 'GET /health': CURRENT, 'GET /experiments/nope/memo': [404, { detail: "experiment 'nope' not found" }] })
    renderAt('/app/experiments/nope/memo')
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent("Couldn't load the decision memo.")
    expect(alert).toHaveTextContent("experiment 'nope' not found")
    expect(within(alert).getByRole('link', { name: 'Back to experiments' })).toBeInTheDocument()
  })

  it('a server error offers Retry and Check API status', async () => {
    mockApi({ 'GET /health': CURRENT, 'GET /overview': [500, { detail: 'database down' }] })
    renderAt('/app')
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent("Couldn't load the overview.database down")
    expect(within(alert).getByRole('button', { name: 'Retry' })).toBeInTheDocument()
    expect(within(alert).getByRole('button', { name: 'Check API status' })).toBeInTheDocument()
  })
})

describe('timeouts and loading', () => {
  it('waits up to 70 s for a sleeping API, then gives up with a waking-up message, Retry and Check API status', async () => {
    vi.useFakeTimers()
    try {
      vi.spyOn(globalThis, 'fetch').mockImplementation((_input, init) => new Promise((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
      }))
      renderAt('/app/experiments')
      await act(async () => { vi.advanceTimersByTime(4100) })
      expect(screen.getByText(/Waking up the server\. This can take up to a minute/)).toBeInTheDocument()
      // The API hasn't answered yet: 10 s is not enough to give up on a waking server.
      await act(async () => { vi.advanceTimersByTime(REQUEST_TIMEOUT_MS) })
      expect(screen.queryAllByRole('alert').find((a) => a.dataset.error === 'timeout')).toBeUndefined()
      await act(async () => { vi.advanceTimersByTime(WAKE_TIMEOUT_MS) })
      const alert = screen.getAllByRole('alert').find((a) => a.dataset.error === 'timeout')!
      expect(alert).toHaveTextContent("Couldn't load the experiments list.")
      expect(alert).toHaveTextContent("didn't answer within 70 seconds")
      expect(within(alert).getByRole('button', { name: 'Retry' })).toBeInTheDocument()
      expect(within(alert).getByRole('button', { name: 'Check API status' })).toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  it('keeps the wake-up timeout for 2 minutes after the API first answers, then 10 s', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    try {
      expect(requestTimeout()).toBe(WAKE_TIMEOUT_MS)
      mockApi({ 'GET /health': { status: 'ok' } })
      await api.health()
      expect(requestTimeout()).toBe(WAKE_TIMEOUT_MS) // just woke: still warming up
      vi.setSystemTime(Date.now() + WAKE_GRACE_MS + 1)
      expect(requestTimeout()).toBe(REQUEST_TIMEOUT_MS)
      expect(requestTimeout(90_000)).toBe(90_000) // the AI's own longer timeout is kept
    } finally {
      vi.useRealTimers()
    }
  })

  it('a slow first /overview right after /health answered shows "Waking up the server…", not an error', async () => {
    vi.useFakeTimers()
    try {
      const SLOW_MS = 15_000 // what Render's 0.1 CPU took before D-063
      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
        const path = new URL(String(input)).pathname
        const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 })
        if (path === '/health') return json({ status: 'ok', version: '0.6.0', api_revision: 4, database: 'ok', ai: { configured: false, providers: [] } })
        if (path === '/overview') {
          return new Promise<Response>((resolve, reject) => {
            const t = setTimeout(() => resolve(json({ counts: { total: 0, running: 0, ready: 0, investigate: 0, recommended_launch: 0 }, attention: [], has_simulated: false })), SLOW_MS)
            init?.signal?.addEventListener('abort', () => { clearTimeout(t); reject(new DOMException('Aborted', 'AbortError')) })
          })
        }
        return json([])
      })
      await api.health() // the API has woken and answered
      renderAt('/app')
      await act(async () => { await vi.advanceTimersByTimeAsync(4100) })
      expect(screen.getAllByText(/Waking up the server/).length).toBeGreaterThan(0)
      await act(async () => { await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS) }) // past the old 10 s limit
      expect(screen.queryAllByRole('alert').filter((a) => a.dataset.error === 'timeout')).toHaveLength(0)
      await act(async () => { await vi.advanceTimersByTimeAsync(SLOW_MS) })
      expect(screen.getByText(/No experiments yet/)).toBeInTheDocument() // the overview loaded
      expect(screen.queryAllByRole('alert').filter((a) => a.dataset.error === 'timeout')).toHaveLength(0)
    } finally {
      vi.useRealTimers()
    }
  })

  it('shows skeletons only after 250 ms', () => {
    vi.useFakeTimers()
    try {
      const { container } = render(<Loading label="Loading…" />)
      expect(screen.getByRole('status')).toHaveTextContent('Loading…') // announced at once
      expect(container.querySelector('.skeleton')).toBeNull()
      act(() => { vi.advanceTimersByTime(SKELETON_DELAY_MS - 1) })
      expect(container.querySelector('.skeleton')).toBeNull()
      act(() => { vi.advanceTimersByTime(1) })
      expect(container.querySelector('.skeleton')).not.toBeNull()
    } finally {
      vi.useRealTimers()
    }
  })
})
