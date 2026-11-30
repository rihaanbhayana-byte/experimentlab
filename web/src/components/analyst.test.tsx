import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it } from 'vitest'
import { setAdminToken } from '../api/client'
import type { AnalystRun, Experiment, Results as ResultsT } from '../api/types'
import analysisFlagged from '../test/fixtures/analysis-flagged.json'
import analysisShip from '../test/fixtures/analysis-ship.json'
import critiqueDraft from '../test/fixtures/critique-draft.json'
import experimentShip from '../test/fixtures/experiment-ship.json'
import experimentUnder from '../test/fixtures/experiment-underpowered.json'
import memo from '../test/fixtures/memo.json'
import resultsShip from '../test/fixtures/results-ship.json'
import resultsUnder from '../test/fixtures/results-underpowered.json'
import { mockApi, renderAt } from '../test/render'

// Fixtures: analyst runs produced by the real runner on recorded SIMULATED results.
const ship = resultsShip as unknown as ResultsT
const shipExp = experimentShip as unknown as Experiment
const goodRun = analysisShip as unknown as AnalystRun
const flaggedRun = analysisFlagged as unknown as AnalystRun

const RESULTS = {
  'GET /experiments/ai-onboarding-tips/results': ship,
  'GET /experiments/ai-onboarding-tips': shipExp,
}

afterEach(() => setAdminToken(null))

describe('Analyst panel on Results', () => {
  it('shows the provider, the trace status, the verdict and the cited evidence', async () => {
    mockApi({ ...RESULTS, 'GET /experiments/ai-onboarding-tips/analyst/latest': goodRun })
    renderAt('/experiments/ai-onboarding-tips/results')
    const panel = await screen.findByRole('region', { name: 'Skeptic analyst' })
    expect(await within(panel).findByText(/Reviewed by Groq/)).toBeInTheDocument()
    expect(within(panel).getByText('groq-test')).toBeInTheDocument()
    // The count comes from the API's trace of the accepted attempt.
    expect(panel.querySelector('[data-trace="passed"]')).toHaveTextContent('Verified: all 5 numbers traced')
    expect(within(panel).getByRole('heading', { name: 'Second opinion' })).toBeInTheDocument()
    expect(panel.querySelector('[data-disagree]')).toBeNull() // math and reviewer agree
    expect(panel.querySelector('[data-analyst-verdict]')).toHaveAttribute('data-analyst-verdict', 'Launch')
    expect(within(panel).getByText('Simulated')).toBeInTheDocument()
    expect(within(panel).getByText(/^Simulated data: activation rose/)).toBeInTheDocument()
    // Pre-registered and exploratory claims are separate.
    const pre = within(panel).getByRole('heading', { name: 'From the plan' }).parentElement as HTMLElement
    const exp = within(panel).getByRole('heading', { name: /^Exploratory/ }).parentElement as HTMLElement
    expect(within(pre).getByText(/Activation rose by \+4\.31 pts/)).toBeInTheDocument()
    expect(within(exp).getByText(/exposure-day cohorts/)).toBeInTheDocument()
    // Evidence chips show the values the API resolved, in the dashboard's units ("pts").
    const chips = within(pre).getAllByLabelText('Evidence')[0]!
    expect(within(chips).getAllByText('get_primary_metric')[0]).toBeInTheDocument()
    expect(within(chips).getByText('+4.31 pts')).toBeInTheDocument()
    expect(within(chips).getByText('metric.display.ci')).toBeInTheDocument()
    // Claims are numbered across both groups.
    expect(exp.querySelector('ol')).toHaveAttribute('start', String(pre.querySelectorAll('li').length + 1))
    expect(within(panel).getByRole('heading', { name: 'What would change the decision' })).toBeInTheDocument()
  })

  it('marks a flagged run as unverified and lists what failed', async () => {
    mockApi({
      'GET /experiments/support-model-upgrade/results': resultsUnder,
      'GET /experiments/support-model-upgrade': experimentUnder,
      'GET /experiments/support-model-upgrade/analyst/latest': flaggedRun,
    })
    renderAt('/experiments/support-model-upgrade/results')
    const panel = await screen.findByRole('region', { name: 'Skeptic analyst' })
    expect(await within(panel).findByText(/Failed number checks/)).toBeInTheDocument()
    const alert = within(panel).getByRole('alert')
    expect(alert).toHaveTextContent('Unverified')
    expect(alert).toHaveTextContent("The number '+4.80 pp' does not appear in any tool output.")
  })

  it('needs the admin token to run, then shows the new run', async () => {
    const calls = mockApi({
      ...RESULTS,
      'GET /experiments/ai-onboarding-tips/analyst/latest': null,
      'POST /experiments/ai-onboarding-tips/analyst/analysis': goodRun,
    })
    renderAt('/experiments/ai-onboarding-tips/results')
    const panel = await screen.findByRole('region', { name: 'Skeptic analyst' })
    expect(await within(panel).findByText(/No second opinion yet/)).toBeInTheDocument()
    expect(within(panel).getByRole('button', { name: 'Get second opinion' })).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Conclude' })).not.toBeInTheDocument()

    setAdminToken('t'.repeat(40))
    const user = userEvent.setup()
    await user.click(await within(panel).findByRole('button', { name: 'Get second opinion' }))
    expect(await within(panel).findByText(/Reviewed by Groq/)).toBeInTheDocument()
    const post = calls.find((c) => c.method === 'POST')!
    expect(post.path).toBe('/experiments/ai-onboarding-tips/analyst/analysis')
    expect(post.auth).toBe(`Bearer ${'t'.repeat(40)}`)
  })

  it('shows a provider outage as an error, not a result', async () => {
    setAdminToken('t'.repeat(40))
    mockApi({
      ...RESULTS,
      'GET /experiments/ai-onboarding-tips/analyst/latest': null,
      'POST /experiments/ai-onboarding-tips/analyst/analysis': [503, { detail: 'AI analyst unavailable: groq: rate_limited (HTTP 429); gemini: server_error (HTTP 500)' }],
    })
    renderAt('/experiments/ai-onboarding-tips/results')
    const panel = await screen.findByRole('region', { name: 'Skeptic analyst' })
    await userEvent.setup().click(await within(panel).findByRole('button', { name: 'Get second opinion' }))
    expect(await within(panel).findByText(/groq: rate_limited/)).toBeInTheDocument()
    expect(within(panel).getByText(/No second opinion yet/)).toBeInTheDocument()
  })
})

describe('Conclude', () => {
  it('defaults to the analyst verdict, notes an override, and records the human decision', async () => {
    setAdminToken('t'.repeat(40))
    const calls = mockApi({
      ...RESULTS,
      'GET /experiments/ai-onboarding-tips/analyst/latest': goodRun,
      'POST /experiments/ai-onboarding-tips/conclude': { ...shipExp, status: 'concluded' },
      'GET /experiments/ai-onboarding-tips/memo': {
        ...memo,
        decision: { human_decision: 'Iterate', analyst_verdict: 'Launch', analyst_run_id: 41, rationale: 'r', decided_by: 'PM', sha256: 'a'.repeat(64), created_at: '2026-11-26T19:00:00Z' },
      },
    })
    renderAt('/experiments/ai-onboarding-tips/results')
    const user = userEvent.setup()
    await screen.findByText(/Reviewed by Groq/)
    const conclude = screen.getByRole('button', { name: 'Conclude' })
    expect(conclude).toHaveClass('primary') // stopped: ready to decide
    await user.click(conclude)
    const dialog = await screen.findByRole('dialog', { name: 'Conclude the experiment' })
    expect(within(dialog).getByRole('radio', { name: /Launch/ })).toBeChecked()
    expect(within(dialog).getByText(/simulated/)).toBeInTheDocument()
    const submit = within(dialog).getByRole('button', { name: 'Conclude: Launch' })
    expect(submit).toBeDisabled() // rationale and name are required
    await user.click(within(dialog).getByRole('radio', { name: /Iterate/ }))
    expect(within(dialog).getByText(/choosing differently from the reviewer \(Launch\)/)).toBeInTheDocument()
    await user.type(within(dialog).getByLabelText('Why? (required)'), 'Cost per response is close to its limit.')
    await user.type(within(dialog).getByLabelText('Decided by (required)'), 'PM')
    await user.click(within(dialog).getByRole('button', { name: 'Conclude: Iterate' }))
    await waitFor(() => expect(calls.some((c) => c.path.endsWith('/conclude'))).toBe(true))
    expect(calls.find((c) => c.path.endsWith('/conclude'))!.body).toEqual({
      decision: 'Iterate', rationale: 'Cost per response is close to its limit.', decided_by: 'PM', analysis_run_id: 41,
    })
    // Lands on the frozen memo.
    expect(await screen.findByText(/Frozen on/)).toBeInTheDocument()
    expect(document.querySelector('[data-memo="frozen"]')).toHaveTextContent('decision Iterate by PM')
  })

  it('shows a concluded experiment as final', async () => {
    setAdminToken('t'.repeat(40))
    mockApi({
      'GET /experiments/ai-onboarding-tips/results': { ...ship, status: 'concluded' },
      'GET /experiments/ai-onboarding-tips': { ...shipExp, status: 'concluded' },
      'GET /experiments/ai-onboarding-tips/analyst/latest': goodRun,
    })
    renderAt('/experiments/ai-onboarding-tips/results')
    expect(await screen.findByText('Concluded.')).toBeInTheDocument()
    expect(screen.getByText('Concluded', { selector: '[data-experiment-status]' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Conclude' })).not.toBeInTheDocument()
    const panel = screen.getByRole('region', { name: 'Skeptic analyst' })
    expect(within(panel).queryByRole('button', { name: /Run again|Get second opinion/ })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: /View memo/ })).toHaveClass('primary')
  })
})

describe('Design critique on the Studio', () => {
  const draft: Experiment = {
    ...shipExp, key: 'dr', status: 'draft', started_at: null, stopped_at: null,
    preregistration: { ...shipExp.preregistration, status: 'draft', locked_at: null, sha256: null, current_sha256: null, integrity: 'draft', amendments: [] },
  }
  const plan = { method: 'computed', total_units: 13020, per_variant: { control: 6510, treatment: 6510 }, control_variant: 'control', daily_units: 1000, estimated_days: 14 }

  it('runs a critique with the Designer traffic and shows findings with evidence', async () => {
    setAdminToken('t'.repeat(40))
    const calls = mockApi({
      'GET /experiments/dr': draft,
      'GET /experiments/dr/offline-evals': [],
      'POST /plan': plan,
      'GET /experiments/dr/analyst/latest': null,
      'POST /experiments/dr/analyst/critique': critiqueDraft,
    })
    renderAt('/experiments/dr?step=4')
    const panel = await screen.findByRole('region', { name: 'Design critique' })
    await userEvent.setup().click(await within(panel).findByRole('button', { name: 'Get second opinion' }))
    expect(await within(panel).findByText('No guardrail covers quality.')).toBeInTheDocument()
    expect(calls.find((c) => c.path.endsWith('/critique'))!.body).toEqual({ daily_units: 1000 })
    const findings = panel.querySelectorAll('[data-severity]')
    expect([...findings].map((f) => f.getAttribute('data-severity'))).toEqual(['high', 'medium', 'low'])
    expect(within(panel).getByText('Missing guardrail')).toBeInTheDocument()
    expect(within(panel).getByText('Gameable metric')).toBeInTheDocument()
    expect(within(panel).getByText('["quality"]')).toBeInTheDocument()
  })

  it('keeps the last critique visible, read-only, once the experiment has started', async () => {
    mockApi({
      'GET /experiments/ai-onboarding-tips': shipExp,
      'GET /experiments/ai-onboarding-tips/offline-evals': [],
      'GET /experiments/ai-onboarding-tips/analyst/latest': critiqueDraft,
    })
    renderAt('/experiments/ai-onboarding-tips')
    const panel = await screen.findByRole('region', { name: 'Design critique' })
    expect(await within(panel).findByText('No guardrail covers quality.')).toBeInTheDocument()
    expect(within(panel).queryByRole('button', { name: /Run again|Get second opinion/ })).not.toBeInTheDocument()
  })
})

describe('Deterministic Keep collecting', () => {
  it('says the verdict came from a rule, not the AI', async () => {
    const rule: AnalystRun = { ...goodRun, provider: 'deterministic', model: 'keep-collecting-rule', verdict: 'Keep collecting',
      output: { ...goodRun.output!, verdict: 'Keep collecting' } }
    mockApi({ ...RESULTS, 'GET /experiments/ai-onboarding-tips/analyst/latest': rule })
    renderAt('/experiments/ai-onboarding-tips/results')
    const panel = await screen.findByRole('region', { name: 'Skeptic analyst' })
    expect(await within(panel).findByText(/Decided by a rule \(no AI\)/)).toBeInTheDocument()
    expect(panel.querySelector('[data-analyst-verdict]')).toHaveAttribute('data-analyst-verdict', 'Keep collecting')
  })
})

describe('Disagreement between the math and the reviewer', () => {
  it("highlights it, quoting the reviewer's own verified first sentence", async () => {
    const disagree: AnalystRun = {
      ...goodRun, verdict: 'Iterate',
      output: { ...goodRun.output!, verdict: 'Iterate', summary: 'Results were checked 8 times early. Wait for the planned sample.' },
    }
    mockApi({ ...RESULTS, 'GET /experiments/ai-onboarding-tips/analyst/latest': disagree })
    renderAt('/experiments/ai-onboarding-tips/results')
    const panel = await screen.findByRole('region', { name: 'Skeptic analyst' })
    await waitFor(() => expect(panel.querySelector('[data-disagree]')).not.toBeNull())
    const note = panel.querySelector('[data-disagree]') as HTMLElement
    expect(note).toHaveTextContent('The math says Launch, but the reviewer says Iterate: Results were checked 8 times early.')
    expect(note).not.toHaveTextContent('Wait for the planned sample')
  })

  it('is not shown for a flagged review', async () => {
    mockApi({
      'GET /experiments/support-model-upgrade/results': resultsUnder,
      'GET /experiments/support-model-upgrade': experimentUnder,
      'GET /experiments/support-model-upgrade/analyst/latest': { ...flaggedRun, stats_verdict: 'ship' },
    })
    renderAt('/experiments/support-model-upgrade/results')
    const panel = await screen.findByRole('region', { name: 'Skeptic analyst' })
    await within(panel).findByText(/Failed number checks/)
    expect(panel.querySelector('[data-disagree]')).toBeNull()
  })
})
