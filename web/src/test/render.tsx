import { render } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import { AppRoutes } from '../App'

export interface Call {
  method: string
  path: string
  body: unknown
  auth: string | null
}

/** Mock the API: `routes` maps "METHOD /path" to a JSON body (or [status, body]). */
export function mockApi(routes: Record<string, unknown>): Call[] {
  const calls: Call[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = new URL(String(input))
    const method = init?.method ?? 'GET'
    const headers = (init?.headers ?? {}) as Record<string, string>
    calls.push({
      method,
      path: url.pathname,
      body: init?.body ? JSON.parse(String(init.body)) : undefined,
      auth: headers.Authorization ?? null,
    })
    const hit = routes[`${method} ${url.pathname}`]
    if (hit === undefined) return new Response(JSON.stringify({ detail: 'not mocked' }), { status: 404 })
    const [status, body] = Array.isArray(hit) && typeof hit[0] === 'number' ? (hit as [number, unknown]) : [200, hit]
    return new Response(JSON.stringify(body), { status })
  })
  return calls
}

export function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AppRoutes />
    </MemoryRouter>,
  )
}

/** Primary (filled accent) buttons on the page itself, not inside dialogs: the design allows one. */
export function pagePrimaryButtons(): Element[] {
  return [...document.querySelectorAll('.btn.primary')].filter((b) => !b.closest('dialog'))
}
