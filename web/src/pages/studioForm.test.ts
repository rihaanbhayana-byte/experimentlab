import { describe, expect, it } from 'vitest'
import type { PreRegistration } from '../api/types'
import { emptyGuardrail, formFrom, newForm, toPreRegistration, toVariants } from './studioForm'

describe('studio form', () => {
  it('converts the form to a pre-registration with sources only where set', () => {
    const f = newForm()
    f.hypothesis = 'h'
    f.decisionRule = 'r'
    f.primary.key = 'signup'
    f.guardrails = [emptyGuardrail({ key: 'latency_p95', maxDegradation: '200' })]
    const doc = toPreRegistration(f)
    expect(doc.primary_metric).toEqual({ key: 'signup', type: 'proportion', direction: 'increase', baseline: 0.1, sigma: null, quantile: null })
    expect(doc.guardrails[0]).toEqual({
      metric_key: 'latency_p95', type: 'quantile', worse_direction: 'increase', max_degradation: 200, quantile: 0.95,
      source: { event: 'ai_response', field: 'latency_ms' },
    })
    expect(doc.mde).toBe(0.02)
    expect(doc.planned_total_units).toBeNull()
    expect(toVariants(f)).toEqual([{ key: 'control', weight: 5000 }, { key: 'treatment', weight: 5000 }])
  })

  it('round-trips an API document', () => {
    const doc: PreRegistration = {
      hypothesis: 'h',
      primary_metric: { key: 'cost', type: 'ratio', direction: 'decrease', baseline: null, sigma: null, quantile: null,
        source: { event: 'ai_response', field: 'cost_usd', denominator: { event: 'ai_success' } } },
      secondary_metrics: [{ key: 'clicks', type: 'mean', direction: 'increase', baseline: null, sigma: null, quantile: null, source: { event: 'click', field: 'count' } }],
      guardrails: [],
      mde: -0.001, alpha: 0.05, power: 0.8, analysis_method: 'sequential', multiple_comparison: 'benjamini_hochberg',
      decision_rule: 'r', planned_total_units: 5000,
    }
    const form = formFrom({ key: 'k', name: 'n', is_simulated: true, variants: [{ key: 'a', weight: 10000 }] }, doc)
    expect(form.isSimulated).toBe(true)
    expect(toPreRegistration(form)).toEqual(doc)
  })
})
