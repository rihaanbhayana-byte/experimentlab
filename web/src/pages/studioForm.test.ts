import { describe, expect, it } from 'vitest'
import type { PreRegistration } from '../api/types'
import { composeHypothesis, emptyGuardrail, formFrom, generateRule, newForm, slugify, splitHypothesis, toPreRegistration, toVariants, updateForm } from './studioForm'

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

describe('guided studio helpers', () => {
  it('joins the three hypothesis prompts and splits them back', () => {
    const h = composeHypothesis('New users get AI-written tips.', 'new users in their first week', 'tailored tips feel more useful')
    expect(h).toBe('New users get AI-written tips for new users in their first week, because tailored tips feel more useful.')
    expect(splitHypothesis(h)).toEqual({ change: 'New users get AI-written tips', whom: 'new users in their first week', why: 'tailored tips feel more useful' })
    expect(composeHypothesis('', '', '')).toBe('')
    expect(composeHypothesis('AI tips', '', '')).toBe('AI tips.')
    expect(splitHypothesis('A free-form hypothesis')).toBeNull()
    expect(splitHypothesis('')).toEqual({ change: '', whom: '', why: '' })
  })

  it('derives the key and decision rule until the user edits them', () => {
    let f = newForm()
    f = updateForm(f, { name: 'AI Onboarding Tips!' })
    expect(f.key).toBe('ai-onboarding-tips')
    f = updateForm(f, { primary: { ...f.primary, key: 'activated' } })
    expect(f.decisionRule).toBe(generateRule(f))
    expect(f.decisionRule).toMatch(/^Launch if activated rises significantly/)
    f = updateForm(f, { guardrails: [emptyGuardrail({ key: 'latency_p95' })] })
    expect(f.decisionRule).toMatch(/every guardrail stays within its limit/)
    f = updateForm(f, { key: 'custom-key' })
    f = updateForm(f, { name: 'Renamed' })
    expect(f.key).toBe('custom-key')
    f = updateForm(f, { decisionRule: 'My rule' })
    f = updateForm(f, { primary: { ...f.primary, key: 'other' } })
    expect(f.decisionRule).toBe('My rule')
    f = updateForm(f, { hypChange: 'AI tips', hypWhom: 'new users', hypWhy: 'they help' })
    expect(toPreRegistration(f).hypothesis).toBe('AI tips for new users, because they help.')
    expect(slugify('  --Hello, World--  ')).toBe('hello-world')
  })

  it('opens an existing free-form hypothesis as one text', () => {
    const f = formFrom({ key: 'k', name: 'n', is_simulated: false, variants: [] }, { ...toPreRegistration(newForm()), hypothesis: 'Free text' })
    expect(f.hypFree).toBe(true)
    expect(f.ruleEdited).toBe(false)
    const g = updateForm(f, { hypChange: 'ignored' })
    expect(g.hypothesis).toBe('Free text')
  })
})
