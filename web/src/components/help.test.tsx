/// <reference types="node" />
// The help system (docs/design.md §3): glossary tips, nudges, the first-run guide and the
// slow-server message.
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, describe, expect, it, vi } from 'vitest'
import list from '../test/fixtures/list.json'
import { GLOSSARY } from '../copy/glossary'
import { ANSWER } from '../copy/verdicts'
import { VERDICT_LABEL } from '../format'
import { mockApi, renderAt } from '../test/render'
import { Nudge, Term } from './Help'

afterEach(() => localStorage.clear())

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f)
    if (statSync(p).isDirectory()) return f === 'test' ? [] : sources(p)
    return /\.tsx?$/.test(f) && !/\.test\.tsx?$/.test(f) ? [p] : []
  })
}

describe('glossary', () => {
  it('has a term, a one-line explanation and an example for every entry', () => {
    for (const [id, g] of Object.entries(GLOSSARY)) {
      expect(g.term, id).not.toBe('')
      expect(g.short, id).toMatch(/\.$/)
      expect(g.short.length, id).toBeLessThan(160)
      expect(g.example, id).not.toBe('')
    }
  })

  it('covers every term the UI refers to, and the ones the design names', () => {
    const used = new Set<string>()
    for (const file of sources(join(process.cwd(), 'src')).filter((f) => !f.endsWith('glossary.ts'))) {
      const text = readFileSync(file, 'utf8')
      for (const m of text.matchAll(/<Term id="(\w+)"|term="(\w+)"|term: '(\w+)'/g)) used.add(m[1] ?? m[2] ?? m[3]!)
    }
    expect(used.size).toBeGreaterThan(20)
    for (const id of used) expect(GLOSSARY, `missing glossary entry "${id}"`).toHaveProperty(id)
    for (const id of ['mde', 'power', 'ci', 'srm', 'peeking', 'guardrail', 'novelty', 'holm']) expect(used).toContain(id)
  })
})

describe('Term', () => {
  it('opens on click with the explanation and example, and closes with Escape', async () => {
    render(<p><Term id="mde">MDE</Term></p>)
    const q = screen.getByRole('button', { name: 'What does "Smallest lift worth detecting (MDE)" mean?' })
    expect(screen.queryByRole('tooltip')).toBeNull()
    const user = userEvent.setup()
    await user.click(q)
    const tip = screen.getByRole('tooltip')
    expect(q).toHaveAttribute('aria-describedby', tip.id)
    expect(tip).toHaveTextContent("The smallest change you'd act on.")
    expect(tip).toHaveTextContent('e.g. Purchases 10% → 12% is an MDE of 2 pts.')
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('tooltip')).toBeNull()
  })

  it('opens on keyboard focus', async () => {
    render(<p><Term id="power">Power</Term></p>)
    await userEvent.setup().tab()
    expect(screen.getByRole('tooltip')).toHaveTextContent('80% power')
  })
})

describe('Nudge', () => {
  it('remembers a dismissal', async () => {
    const { unmount } = render(<Nudge id="tip-1">Add a guardrail.</Nudge>)
    await userEvent.setup().click(screen.getByRole('button', { name: 'Dismiss tip' }))
    expect(screen.queryByText('Add a guardrail.')).toBeNull()
    unmount()
    render(<Nudge id="tip-1">Add a guardrail.</Nudge>)
    expect(screen.queryByText('Add a guardrail.')).toBeNull()
  })

  it("can't dismiss a failure", () => {
    render(<Nudge id="srm" tone="fail">Traffic split is off.</Nudge>)
    expect(screen.getByRole('note')).toHaveTextContent('Traffic split is off.')
    expect(screen.queryByRole('button', { name: 'Dismiss tip' })).toBeNull()
  })
})

describe('"How this works" (Help menu)', () => {
  it('no longer takes space on the list, and opens from Help as a four-step dialog', async () => {
    mockApi({ 'GET /experiments': list })
    renderAt('/app/experiments')
    await screen.findByRole('table', { name: 'Experiments' })
    expect(screen.queryByRole('region', { name: 'How ExperimentLab works' })).toBeNull()
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Help' }))
    await user.click(within(document.getElementById('help-menu')!).getByRole('button', { name: /How this works/ }))
    const guide = await screen.findByRole('dialog', { name: "What's an experiment?" })
    for (const title of ['Plan and lock', 'Read results', 'Decide']) {
      await user.click(within(guide).getByRole('button', { name: 'Next' }))
      expect(within(guide).getByRole('heading', { name: title })).toBeInTheDocument()
    }
    expect(within(guide).getByRole('button', { name: 'Got it' })).toBeInTheDocument()
  })

  it('opens the searchable glossary from Help', async () => {
    mockApi({ 'GET /experiments': list })
    renderAt('/app/experiments')
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Help' }))
    await user.click(within(document.getElementById('help-menu')!).getByRole('button', { name: /Glossary/ }))
    const drawer = await screen.findByRole('dialog', { name: 'Glossary' })
    expect(within(drawer).getByText('Power')).toBeInTheDocument()
    await user.type(within(drawer).getByLabelText('Search the glossary'), 'traffic split')
    expect(within(drawer).getByText('Traffic split check (SRM)')).toBeInTheDocument()
    expect(within(drawer).queryByText('Power')).toBeNull()
    await user.clear(within(drawer).getByLabelText('Search the glossary'))
    await user.type(within(drawer).getByLabelText('Search the glossary'), 'zzzz')
    expect(within(drawer).getByText(/No terms match/)).toBeInTheDocument()
  })
})

describe('slow first load', () => {
  it('explains a sleeping free-tier server after a few seconds', async () => {
    vi.useFakeTimers()
    try {
      vi.spyOn(globalThis, 'fetch').mockImplementation(() => new Promise(() => {}))
      renderAt('/app/experiments')
      expect(screen.getByRole('status')).toHaveTextContent('Loading experiments…')
      expect(screen.queryByText(/Waking up the server/)).toBeNull()
      await act(async () => { vi.advanceTimersByTime(4100) })
      expect(screen.getByText('Waking up the server (~30s). Free-tier servers sleep when idle.')).toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('verdict copy', () => {
  it('answers in plain English for every verdict', () => {
    for (const v of Object.keys(VERDICT_LABEL) as (keyof typeof ANSWER)[]) expect(ANSWER[v]).toMatch(/\.$/)
    expect(ANSWER.ship).toBe('Launch it.')
    expect(ANSWER.keep_running).toBe('Wait for more data.')
    expect(ANSWER.invalid).toBe("Don't trust this yet.")
  })
})
