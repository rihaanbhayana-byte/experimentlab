// Design v2, Part 1 (docs/design.md §4, §5.1, §5.2): shell, search, redirects, landing,
// Overview and the list filters. Fixtures are recorded API responses for the SIMULATED seed
// (api/scripts/record_web_fixtures.py).
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation } from 'react-router-dom'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { render } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { ActivityItem, ExperimentSummary, Overview } from '../api/types'
import { AppRoutes } from '../App'
import { searchHits } from '../components/Layout'
import { briefing, REASON } from '../copy/overview'
import { fmtAgo } from '../format'
import { mockApi, pagePrimaryButtons, renderAt } from '../test/render'
import activityJson from '../test/fixtures/activity.json'
import listJson from '../test/fixtures/list.json'
import overviewJson from '../test/fixtures/overview.json'
import { applyFilters } from './ExperimentsList'

const list = listJson as unknown as ExperimentSummary[]
const overview = overviewJson as unknown as Overview
const activity = activityJson as unknown as ActivityItem[]

function Where(): null {
  const loc = useLocation()
  document.body.dataset.path = `${loc.pathname}${loc.search}`
  return null
}

function renderWithLocation(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AppRoutes />
      <Routes><Route path="*" element={<Where />} /></Routes>
    </MemoryRouter>,
  )
}

describe('sidebar shell', () => {
  it('shows only modules that work, marks the current one, and collapses (remembered)', async () => {
    mockApi({ 'GET /overview': overview, 'GET /activity': activity })
    renderAt('/app')
    const nav = screen.getByRole('navigation', { name: 'Main' })
    const links = within(nav).getAllByRole('link').map((a) => a.textContent)
    expect(links).toEqual(['Overview', 'Experiments', 'Playground', 'Offline vs online'])
    expect(within(nav).getByRole('link', { name: 'Overview' })).toHaveAttribute('aria-current', 'page')
    const user = userEvent.setup()
    // jsdom is 1024px wide: collapsed by default below 1280.
    const toggle = screen.getByRole('button', { name: 'Expand sidebar' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await user.click(toggle)
    expect(screen.getByRole('button', { name: 'Collapse sidebar' })).toHaveAttribute('aria-expanded', 'true')
    expect(localStorage.getItem('experimentlab_sidebar')).toBe('expanded')
    // Labels stay available to screen readers when collapsed.
    await user.click(screen.getByRole('button', { name: 'Collapse sidebar' }))
    expect(within(nav).getByRole('link', { name: 'Experiments' })).toBeInTheDocument()
    expect(localStorage.getItem('experimentlab_sidebar')).toBe('collapsed')
  })

  it('has a skip link and header breadcrumbs with the Simulated tag on experiment pages', async () => {
    mockApi({ 'GET /experiments/ai-product-recs/memo': (await import('../test/fixtures/memo.json')).default })
    renderAt('/app/experiments/ai-product-recs/memo')
    expect(screen.getByRole('link', { name: 'Skip to content' })).toHaveAttribute('href', '#main')
    const crumbs = await screen.findByRole('navigation', { name: 'Breadcrumb' })
    await waitFor(() => expect(within(crumbs).getByText('Memo')).toHaveAttribute('aria-current', 'page'))
    expect(within(crumbs).getByRole('link', { name: 'Experiments' })).toHaveAttribute('href', '/app/experiments')
    expect(within(crumbs).getByText('Simulated')).toBeInTheDocument()
  })

  it('opens the mobile navigation drawer from the header', async () => {
    mockApi({ 'GET /overview': overview, 'GET /activity': activity })
    renderAt('/app')
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Open navigation' }))
    const drawer = screen.getByRole('dialog', { name: 'Navigation' })
    expect(within(drawer).getByRole('link', { name: 'Experiments' })).toBeInTheDocument()
    await user.click(within(drawer).getByRole('button', { name: 'Close navigation' }))
    expect(drawer).not.toHaveAttribute('open')
  })
})

describe('search (⌘K)', () => {
  it('matches modules and experiments by name, hypothesis or key', () => {
    expect(searchHits('', list).map((h) => h.label).slice(0, 2)).toEqual(['Overview', 'Experiments'])
    expect(searchHits('support', list).map((h) => h.label)).toEqual(['Larger model for support chat'])
    expect(searchHits('ai-product', list).map((h) => h.to)).toEqual(['/app/experiments/ai-product-recs/results'])
    expect(searchHits('offline', list).map((h) => h.label)).toEqual(['Offline vs online'])
    expect(searchHits('zzz', list)).toEqual([])
  })

  it('opens with Ctrl+K, filters as you type, and Enter navigates', async () => {
    mockApi({ 'GET /overview': overview, 'GET /activity': activity, 'GET /experiments': list })
    renderWithLocation('/app')
    const user = userEvent.setup()
    await user.keyboard('{Control>}k{/Control}')
    const dialog = screen.getByRole('dialog', { name: 'Search' })
    const box = within(dialog).getByRole('combobox', { name: 'Search experiments and pages' })
    await user.type(box, 'onboarding')
    const options = await within(dialog).findAllByRole('option')
    expect(options.map((o) => o.querySelector('.search-label')?.textContent)).toEqual(['AI-written onboarding tips'])
    expect(options[0]).toHaveAttribute('aria-selected', 'true')
    expect(box.getAttribute('aria-activedescendant')).toBe(options[0]!.id)
    expect(within(options[0]!).getByText('Simulated')).toBeInTheDocument()
    await user.keyboard('{Enter}')
    await waitFor(() => expect(document.body.dataset.path).toBe('/app/experiments/ai-onboarding-tips/results'))
  })
})

describe('v1 routes redirect to v2, keeping the query', () => {
  it.each([
    ['/new', '/app/experiments/new'],
    ['/experiments/dr?step=4', '/app/experiments/dr?step=4'],
    ['/experiments/x/results', '/app/experiments/x/results'],
    ['/experiments/x/memo', '/app/experiments/x/memo'],
    ['/offline-online', '/app/offline-online'],
  ])('%s → %s', async (from, to) => {
    mockApi({})
    renderWithLocation(from)
    await waitFor(() => expect(document.body.dataset.path).toBe(to))
  })

  it('shows a not-found page for unknown paths', () => {
    mockApi({})
    renderAt('/nope/nothing')
    expect(screen.getByText('Page not found.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Go to the overview' })).toHaveAttribute('href', '/app')
  })
})

describe('landing', () => {
  it('offers only entries that work, an honest live placeholder, and one primary button', () => {
    const calls = mockApi({})
    renderAt('/')
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Know whether your AI feature actually worked.')
    const entries = screen.getByRole('list', { name: 'Ways to start' })
    expect(within(entries).getByRole('link', { name: /Explore the examples/ })).toHaveAttribute('href', '/app')
    const live = within(entries).getByText("You're in an experiment right now").closest('li')!
    expect(live).toHaveAttribute('aria-disabled', 'true')
    expect(within(live).queryByRole('link')).toBeNull()
    expect(within(live).getByText('Starts with the public launch')).toBeInTheDocument()
    // The product screenshot is labeled Simulated.
    expect(screen.getByRole('figure')).toHaveTextContent('Simulated')
    expect(pagePrimaryButtons()).toHaveLength(1)
    // The only call: a credential-free /health ping that starts waking a sleeping API.
    expect(calls.map((c) => `${c.method} ${c.path}`)).toEqual(['GET /health'])
    expect(calls[0]!.auth).toBeNull()
  })
})

describe('Overview', () => {
  it('shows API counts, a deterministic briefing, attention reasons and activity', async () => {
    mockApi({ 'GET /overview': overview, 'GET /activity': activity })
    renderAt('/app')
    const kpis = await screen.findByRole('list', { name: 'Key numbers' })
    const value = (k: string) => kpis.querySelector(`[data-kpi="${k}"] .kpi-value`)?.textContent
    expect(value('total')).toBe('3')
    expect(value('running')).toBe('1')
    expect(value('ready')).toBe('2')
    expect(value('investigate')).toBe('1')
    expect(value('recommended_launch')).toBe('1')
    expect(kpis.querySelector('[data-kpi="ready"]')).toHaveAttribute('href', '/app/experiments?readiness=ready')
    expect(kpis.querySelector('[data-kpi="recommended_launch"]')).toHaveAttribute('href', '/app/experiments?verdict=ship&status=running,stopped')

    expect(screen.getByText('From the stats engine · no AI')).toBeInTheDocument()
    expect(document.querySelector('[data-briefing]')?.textContent).toBe(briefing(overview).join(' '))
    expect(document.querySelector('[data-briefing]')?.textContent).toContain('starting with “Larger model for support chat”')

    const attention = screen.getByRole('list', { name: 'Needs your attention' })
    const items = within(attention).getAllByRole('listitem')
    expect(items.map((li) => li.dataset.attention)).toEqual(['trust_warn', 'reached_plan', 'reached_plan'])
    expect(within(items[0]!).getByText(REASON.trust_warn)).toBeInTheDocument()
    expect(within(items[0]!).getByRole('link')).toHaveAttribute('href', '/app/experiments/support-model-upgrade/results')
    expect(within(attention).getAllByText('Simulated')).toHaveLength(3)

    const feed = await screen.findByRole('list', { name: 'Recent activity' })
    expect(within(feed).getAllByRole('listitem')).toHaveLength(activity.length)
    expect(within(feed).getAllByText('Plan locked').length).toBeGreaterThan(0)
    expect(document.querySelector('[data-includes-simulated]')).toHaveTextContent('Includes simulated examples')
    expect(screen.getByRole('link', { name: 'New experiment' })).toHaveClass('primary')
    expect(pagePrimaryButtons()).toHaveLength(1)
    expect(screen.queryByRole('region', { name: 'How ExperimentLab works' })).toBeNull() // no onboarding card
  })

  it('teaches on an empty install and explains errors', async () => {
    mockApi({ 'GET /overview': { counts: { total: 0, running: 0, ready: 0, investigate: 0, recommended_launch: 0 }, attention: [], has_simulated: false } })
    const { unmount } = renderAt('/app')
    expect(await screen.findByText(/No experiments yet/)).toBeInTheDocument()
    expect(screen.queryByRole('list', { name: 'Key numbers' })).toBeNull()
    unmount()
    mockApi({ 'GET /overview': [500, { detail: 'database down' }] })
    renderAt('/app')
    expect(await screen.findByText('database down')).toBeInTheDocument()
  })

  it('briefing copy covers singular, plural and all-clear cases from API fields only', () => {
    const base: Overview = { counts: { total: 1, running: 1, ready: 0, investigate: 0, recommended_launch: 0 }, attention: [], has_simulated: false }
    expect(briefing({ ...base, counts: { ...base.counts, total: 0 } })).toEqual([])
    expect(briefing(base)).toEqual(['1 experiment in total: 1 experiment running, 0 ready to decide.', 'Nothing needs your attention right now.'])
    const two = briefing({ ...base, counts: { total: 4, running: 2, ready: 2, investigate: 2, recommended_launch: 2 },
      attention: [overview.attention[0]!, { ...overview.attention[0]!, key: 'b', reason: 'error' }] })
    expect(two[1]).toBe('2 are recommended for launch under their own plan.')
    expect(two[2]).toMatch(/^2 need investigation, starting with “Larger model for support chat”: a trust check needs a closer look \(and 1 more\)\.$/)
  })
})

describe('Experiments list filters (from the Overview cards)', () => {
  it('filters on status, readiness and verdict, with comma lists', () => {
    const p = (q: string) => applyFilters(list, new URLSearchParams(q)).map((s) => s.key).sort()
    expect(p('')).toHaveLength(3)
    expect(p('readiness=investigate')).toEqual(['support-model-upgrade'])
    expect(p('status=running')).toEqual(['ai-product-recs'])
    expect(p('verdict=ship&status=running,stopped')).toEqual(['ai-onboarding-tips'])
    expect(p('readiness=ready,investigate')).toHaveLength(3)
  })

  it('shows what is filtered, and clearing restores the list', async () => {
    mockApi({ 'GET /experiments': list })
    renderAt('/app/experiments?readiness=investigate')
    const table = await screen.findByRole('table', { name: 'Experiments' })
    expect(table.querySelectorAll('tr[data-key]')).toHaveLength(1)
    expect(screen.getByRole('status')).toHaveTextContent('Showing: Investigate')
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(table.querySelectorAll('tr[data-key]')).toHaveLength(3)
  })

  it('teaches when nothing matches', async () => {
    mockApi({ 'GET /experiments': list })
    renderAt('/app/experiments?status=draft')
    expect(await screen.findByText('No experiments match these filters.')).toBeInTheDocument()
  })
})

describe('settings', () => {
  it('picks a theme with radio buttons', async () => {
    renderAt('/app/settings')
    const user = userEvent.setup()
    const group = screen.getByRole('radiogroup', { name: 'Theme' })
    expect(within(group).getByRole('radio', { name: 'System' })).toBeChecked()
    await user.click(within(group).getByRole('radio', { name: 'Dark' }))
    expect(document.documentElement.dataset.theme).toBe('dark')
    expect(within(group).getByRole('radio', { name: 'Dark' })).toBeChecked()
    await act(async () => { await user.click(within(group).getByRole('radio', { name: 'System' })) })
    expect(document.documentElement.dataset.theme).toBeUndefined()
  })
})

describe('fmtAgo', () => {
  it('formats relative times', () => {
    const now = Date.parse('2026-11-29T12:00:00Z')
    vi.useFakeTimers()
    try {
      expect(fmtAgo('2026-11-29T11:59:30Z', now)).toBe('just now')
      expect(fmtAgo('2026-11-29T11:55:00Z', now)).toBe('5 min ago')
      expect(fmtAgo('2026-11-29T09:00:00Z', now)).toBe('3 h ago')
      expect(fmtAgo('2026-11-27T12:00:00Z', now)).toBe('2 d ago')
      expect(fmtAgo('2026-11-01T12:00:00Z', now)).toMatch(/Nov 1, 2026/)
    } finally {
      vi.useRealTimers()
    }
  })
})
