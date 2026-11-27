import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Results as ResultsT } from '../api/types'
import experimentShip from '../test/fixtures/experiment-ship.json'
import resultsShip from '../test/fixtures/results-ship.json'
import { mockApi, renderAt } from '../test/render'

// Recorded SIMULATED results, extended with the Phase 5 follow-up fields as the API
// returns them (segments: D-038; concentration: D-039).
const base = resultsShip as unknown as ResultsT
const c0 = base.comparisons[0]!
const withSegments: ResultsT = {
  ...base,
  comparisons: [{
    ...c0,
    segment_note: 'Exploratory: segments were not pre-registered.',
    segments: [
      { segment: 'mobile', n_control: 680, n_treatment: 690, control_value: 0.2, treatment_value: 0.33, diff: 0.128,
        ci: [0.08, 0.176], p_value: 2e-7, adjusted_p_value: 4e-7, significant_adjusted: true, message: null },
      { segment: 'tablet', n_control: 1, n_treatment: 0, control_value: null, treatment_value: null, diff: null,
        ci: null, p_value: null, adjusted_p_value: null, significant_adjusted: null, message: 'Too few units in one arm.' },
    ],
    concentration: {
      name: 'concentration', status: 'warn',
      message: 'The difference is driven by a few heavy users.',
      details: { diff_all: 0.62, p_value_all: 0.0001, diff_trimmed: 0.01, p_value_trimmed: 0.81,
        top_share_treatment: 0.31, top_share_control: 0.04 },
    },
  }],
}

function render(r: ResultsT) {
  mockApi({
    'GET /experiments/ai-onboarding-tips/results': r,
    'GET /experiments/ai-onboarding-tips': experimentShip,
    'GET /experiments/ai-onboarding-tips/analyst/latest': null,
  })
  renderAt('/experiments/ai-onboarding-tips/results')
}

async function openDetails(): Promise<void> {
  await userEvent.setup().click(await screen.findByRole('button', { name: 'Show all details' }))
}

describe('Segments (exploratory)', () => {
  it('labels the breakdown exploratory with a multiple-comparisons warning', async () => {
    render(withSegments)
    await openDetails()
    const card = await screen.findByRole('region', { name: 'Segments' })
    expect(within(card).getByText('Exploratory')).toHaveAttribute('data-exploratory', 'true')
    const note = within(card).getByRole('note')
    expect(note).toHaveTextContent('Not pre-registered.')
    expect(note).toHaveTextContent('Never launch on a segment-only result.')
    const mobile = card.querySelector('[data-segment="mobile"]') as HTMLElement
    expect(within(mobile).getByText('+12.80 pts')).toBeInTheDocument()
    expect(mobile.querySelector('[data-adjusted-significant]')).toHaveAttribute('data-adjusted-significant', 'true')
    const tablet = card.querySelector('[data-segment="tablet"]') as HTMLElement
    expect(within(tablet).getByText('Too few units in one arm.')).toBeInTheDocument()
  })

  it('is absent when no exposure carried a segment', async () => {
    render(base)
    await openDetails()
    expect(screen.queryByRole('region', { name: 'Segments' })).not.toBeInTheDocument()
  })
})

describe('Heavy-user concentration', () => {
  it('shows in the trust summary and the trust panel with its numbers', async () => {
    render(withSegments)
    const verdict = await screen.findByRole('region', { name: 'Verdict' })
    const cell = verdict.querySelector('[data-trust="concentration"]') as HTMLElement
    expect(cell).toHaveAttribute('data-status', 'warn')
    expect(within(cell).getByText('A few heavy users')).toBeInTheDocument()
    await openDetails()
    const check = document.querySelector('[data-check="concentration"]') as HTMLElement
    expect(within(check).getByText('Heavy users')).toBeInTheDocument()
    expect(within(check).getByText('Top 1% share, treatment')).toBeInTheDocument()
    expect(within(check).getByText('31%')).toBeInTheDocument()
  })
})
