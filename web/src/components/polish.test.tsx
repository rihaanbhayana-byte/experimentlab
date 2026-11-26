import { screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { mockApi, renderAt } from '../test/render'
import { startCommand } from './ErrorBox'

describe('API unreachable', () => {
  it('shows the command to start the API locally', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
    renderAt('/')
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent("The API isn't responding at http://localhost:8000")
    expect(alert).toHaveTextContent('cd api && uv run --env-file ../.env uvicorn app.main:create_app --factory --reload')
  })

  it('builds the command from the API URL and skips it for remote APIs', () => {
    expect(startCommand('http://localhost:8000')).toBe('cd api && uv run --env-file ../.env uvicorn app.main:create_app --factory --reload')
    expect(startCommand('http://127.0.0.1:9001')).toMatch(/--reload --port 9001$/)
    expect(startCommand('https://api.example.com')).toBeNull()
    expect(startCommand('not a url')).toBeNull()
  })
})

describe('Studio plain-English helpers', () => {
  it('explains MDE, alpha, power, analysis and correction, and answers in a sentence', async () => {
    mockApi({
      'POST /plan': { method: 'computed', total_units: 7526, per_variant: { control: 3763, treatment: 3763 }, control_variant: 'control',
        daily_units: 1000, estimated_days: 8, baseline: 0.1, target: 0.12 },
    })
    renderAt('/new')
    // Hypothesis comes first, before name/key/variants.
    const hypothesis = screen.getByLabelText('Hypothesis')
    expect(hypothesis.compareDocumentPosition(screen.getByLabelText('Name')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(hypothesis).toHaveAttribute('placeholder', 'What will change, for whom, and why?')

    await waitFor(() => expect(screen.getByText('0.02: smallest lift worth detecting, 10% → 12%')).toBeInTheDocument())
    expect(screen.getByText('5% chance of calling a win when there is no real effect')).toBeInTheDocument()
    expect(screen.getByText("80% chance of detecting the MDE if it's real")).toBeInTheDocument()
    expect(screen.getByText('read results once, at the planned sample size')).toBeInTheDocument()
    expect(screen.getByText('guards against any false positive among secondaries')).toBeInTheDocument()
    expect(screen.getByTestId('designer-answer')).toHaveTextContent('You need ~7,526 users, about 8 days at 1,000/day.')
    // Hints sit below their inputs.
    const key = screen.getByLabelText('Experiment key')
    const hint = screen.getByText('lowercase letters, digits and dashes')
    expect(key.compareDocumentPosition(hint) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })
})
