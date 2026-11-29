import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { mockApi, renderAt } from '../test/render'
import { startCommand } from './ErrorBox'

describe('API unreachable', () => {
  it('shows the command to start the API locally', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
    renderAt('/app/experiments')
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent("Can't reach the ExperimentLab server.")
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
  it('gives every field a helper with an example, and answers in a sentence', async () => {
    mockApi({
      'POST /plan': { method: 'computed', total_units: 7526, per_variant: { control: 3763, treatment: 3763 }, control_variant: 'control',
        daily_units: 1000, estimated_days: 8, baseline: 0.1, target: 0.12 },
    })
    renderAt('/new')
    // Helper text is tied to its input (aria-describedby) and sits below it.
    const name = screen.getByLabelText('Name')
    expect(name).toHaveAccessibleDescription('Short and specific, e.g. AI-written onboarding tips.')
    expect(screen.getByLabelText('For whom?')).toHaveAccessibleDescription('Which users, e.g. new users in their first week.')
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await waitFor(() => expect(screen.getByLabelText('Smallest lift worth detecting (pts)'))
      .toHaveAccessibleDescription("Smallest change you'd act on: 10% → 12%."))
    expect(screen.getByLabelText('Smallest lift worth detecting (pts)')).toHaveValue('2')
    expect(screen.getByLabelText("Today's rate (%)")).toHaveValue('10')
    expect(screen.getByTestId('designer-answer')).toHaveTextContent('You need ~7,526 users, about 8 days at 1,000/day.')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    // Advanced settings: collapsed, each with a Recommended default and a plain hint.
    expect(screen.queryByLabelText('False-win rate (%)')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Advanced settings' }))
    expect(screen.getByLabelText('False-win rate (%)')).toHaveValue('5')
    expect(screen.getByLabelText('Power (%)')).toHaveValue('80')
    expect(screen.getAllByText('Recommended')).toHaveLength(4)
    expect(screen.getByText('Look once, at the end.')).toBeInTheDocument()
    await user.clear(screen.getByLabelText('Power (%)'))
    await user.type(screen.getByLabelText('Power (%)'), '90')
    expect(screen.getByText(/Changed from recommended/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Reset' }))
    expect(screen.getByLabelText('Power (%)')).toHaveValue('80')
  })

  it('nudges about very long experiments, with the days from the stats engine', async () => {
    mockApi({
      'POST /plan': { method: 'computed', total_units: 41000, per_variant: { control: 20500, treatment: 20500 }, control_variant: 'control',
        daily_units: 1000, estimated_days: 41, baseline: 0.1, target: 0.11 },
    })
    renderAt('/new')
    await userEvent.setup().click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('At your traffic this takes ~41 days. Consider a bigger lift to detect, or more traffic.')).toBeInTheDocument()
  })
})
