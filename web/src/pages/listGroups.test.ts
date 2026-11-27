import { describe, expect, it } from 'vitest'
import type { ExperimentSummary } from '../api/types'
import { directionHint, fmtElapsed, metricName } from '../format'
import { groupExperiments, groupOf, progressState, reachedPlan } from './listGroups'

const base: ExperimentSummary = {
  key: 'k', name: 'K', is_simulated: true, created_at: '2026-01-01T00:00:00Z', status: 'running',
  primary_metric: { key: 'purchase', type: 'proportion', direction: 'increase' }, amended: false,
  n_units: 100, planned_units: 200, progress: 0.5, days_running: 3, verdict: 'keep_running',
  verdict_variant: null, headline: '',
}
const s = (over: Partial<ExperimentSummary>): ExperimentSummary => ({ ...base, ...over })

describe('list grouping', () => {
  it('puts each status in the group that matches what it needs', () => {
    expect(groupOf(s({ status: 'draft', progress: null }))).toBe('planned')
    expect(groupOf(s({ status: 'locked', progress: null }))).toBe('planned')
    expect(groupOf(s({ status: 'running', progress: 0.4 }))).toBe('collecting')
    expect(groupOf(s({ status: 'running', progress: 1.06 }))).toBe('ready')
    expect(groupOf(s({ status: 'stopped', progress: 0.3 }))).toBe('ready')
    expect(groupOf(s({ status: 'concluded', progress: 1.1 }))).toBe('decided')
  })

  it('treats exactly 100% as reached, but never for drafts or decided experiments', () => {
    expect(reachedPlan(s({ progress: 1 }))).toBe(true)
    expect(reachedPlan(s({ progress: 0.999 }))).toBe(false)
    expect(reachedPlan(s({ progress: null }))).toBe(false)
    expect(reachedPlan(s({ status: 'concluded', progress: 1.2 }))).toBe(false)
  })

  it('orders groups and lists reached-plan experiments first in Ready to decide', () => {
    const out = groupExperiments([
      s({ key: 'short', status: 'stopped', progress: 0.3 }),
      s({ key: 'done', status: 'concluded', progress: 1.0 }),
      s({ key: 'reached', status: 'running', progress: 1.06 }),
      s({ key: 'draft', status: 'draft', progress: null }),
      s({ key: 'live', status: 'running', progress: 0.2 }),
    ])
    expect(out.map((g) => g.group)).toEqual(['ready', 'collecting', 'planned', 'decided'])
    expect(out[0]!.items.map((x) => x.key)).toEqual(['reached', 'short'])
    expect(groupExperiments([s({})]).map((g) => g.group)).toEqual(['collecting'])
  })

  it('colors progress by state', () => {
    expect(progressState(s({ progress: null }))).toBe('none')
    expect(progressState(s({ progress: 0.5 }))).toBe('collecting')
    expect(progressState(s({ progress: 1.02 }))).toBe('reached')
    expect(progressState(s({ status: 'stopped', progress: 0.3 }))).toBe('short')
    expect(progressState(s({ status: 'concluded', progress: 1.1 }))).toBe('decided')
  })
})

describe('human labels', () => {
  it('names metrics in plain words', () => {
    expect(metricName({ key: 'resolved', type: 'proportion' })).toBe('% resolved')
    expect(metricName({ key: 'purchase', type: 'proportion' })).toBe('Purchase rate')
    expect(metricName({ key: 'cost_per_response', type: 'ratio' })).toBe('Cost per response')
    expect(metricName({ key: 'tip-clicks', type: 'mean' })).toBe('Tip clicks')
    expect(metricName({ key: 'latency', type: 'quantile', quantile: 0.95 })).toBe('Latency (p95)')
    expect(metricName({ key: 'latency_p95', type: 'quantile', quantile: 0.95 })).toBe('Latency p95')
    expect(metricName({ key: '__', type: 'mean' })).toBe('__')
  })

  it('explains direction arrows', () => {
    expect(directionHint('increase')).toEqual({ arrow: '↑', text: 'higher is better' })
    expect(directionHint('decrease')).toEqual({ arrow: '↓', text: 'lower is better' })
  })

  it('says how long an experiment ran', () => {
    expect(fmtElapsed('stopped', 5.2486)).toBe('Ran 5.2 days')
    expect(fmtElapsed('concluded', 14.24)).toBe('Ran 14.2 days')
    expect(fmtElapsed('running', 0.4)).toBe('Running <1 day')
    expect(fmtElapsed('running', null)).toBe('–')
    expect(fmtElapsed('draft', null)).toBe('Not started')
    expect(fmtElapsed('locked', null)).toBe('Ready to start')
  })
})
