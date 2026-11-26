import { describe, expect, it } from 'vitest'
import { fmtDiff, fmtInterval, fmtP, fmtProb, fmtProgress, fmtRelative, fmtValue, metricLabel, pEq } from './format'

const prop = { type: 'proportion' as const, source: null }
const lat = { type: 'quantile' as const, source: { event: 'ai_response', field: 'latency_ms' as const, denominator_event: null, denominator_field: null } }
const cost = { type: 'ratio' as const, source: { event: 'ai_response', field: 'cost_usd' as const, denominator_event: 'ai_response', denominator_field: 'count' } }

describe('format (display only)', () => {
  it('formats rates and percentage-point differences', () => {
    expect(fmtValue(prop, 0.19369)).toBe('19.37%')
    expect(fmtDiff(prop, 0.0430765)).toBe('+4.31 pp')
    expect(fmtDiff(prop, -0.0308)).toBe('−3.08 pp')
    expect(fmtInterval(prop, [0.0293, 0.0569])).toBe('+2.93 pp to +5.69 pp')
    expect(fmtInterval(prop, [null, 0.1])).toBe('–')
  })
  it('keeps units for latency and cost', () => {
    expect(fmtValue(lat, 1381.2)).toBe('1,381 ms')
    expect(fmtDiff(lat, 44.7)).toBe('+44.7 ms')
    expect(fmtValue(cost, 0.0021620553)).toBe('$0.00216')
    expect(fmtDiff(cost, 0.000315847)).toBe('+$0.000316')
  })
  it('formats p-values, probabilities and progress', () => {
    expect(fmtP(9.9e-10)).toBe('<0.001')
    expect(fmtP(0.742)).toBe('0.74')
    expect(pEq(0.0001)).toBe('p < 0.001')
    expect(pEq(0.04)).toBe('p = 0.04')
    expect(fmtProb(0.99999)).toBe('>99.9%')
    expect(fmtProb(0.0001)).toBe('<0.1%')
    expect(fmtProb(0.6289)).toBe('62.9%')
    expect(fmtProgress(1.0446)).toBe('104%')
    expect(fmtRelative(0.222)).toBe('+22.2%')
    expect(fmtValue(prop, null)).toBe('–')
  })
  it('labels quantile metrics', () => {
    expect(metricLabel({ key: 'latency', quantile: 0.95 })).toBe('latency (p95)')
    expect(metricLabel({ key: 'signup', quantile: null })).toBe('signup')
  })
})

describe('axis ticks', () => {
  it('uses as few decimals as each tick needs', async () => {
    const { fmtTick } = await import('./format')
    expect(fmtTick(prop, 0.005)).toBe('+0.5 pp')
    expect(fmtTick(prop, 0.02)).toBe('+2 pp')
    expect(fmtTick(prop, 0)).toBe('0 pp')
    expect(fmtTick(lat, -40)).toBe('−40 ms')
    expect(fmtTick(cost, 0.0003)).toBe('+$0.0003')
    expect(fmtTick({ type: 'mean', source: null }, 1.5)).toBe('+1.5')
  })
})
