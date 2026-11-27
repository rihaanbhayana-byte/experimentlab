import { describe, expect, it } from 'vitest'
import { firstSentence, fmtAmount, fmtDiff, fmtDiffShort, fmtInterval, fmtP, fmtProb, fmtProgress, fmtRangeWords, fmtRelative, fmtRelativeShort, fmtShares, fmtValue, fmtValueShort, metricLabel, pEq } from './format'

const prop = { type: 'proportion' as const, source: null }
const lat = { type: 'quantile' as const, source: { event: 'ai_response', field: 'latency_ms' as const, denominator_event: null, denominator_field: null } }
const cost = { type: 'ratio' as const, source: { event: 'ai_response', field: 'cost_usd' as const, denominator_event: 'ai_response', denominator_field: 'count' } }

describe('format (display only)', () => {
  it('formats rates and percentage-point differences', () => {
    expect(fmtValue(prop, 0.19369)).toBe('19.37%')
    expect(fmtDiff(prop, 0.0430765)).toBe('+4.31 pts')
    expect(fmtDiff(prop, -0.0308)).toBe('−3.08 pts')
    expect(fmtInterval(prop, [0.0293, 0.0569])).toBe('+2.93 pts to +5.69 pts')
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
    expect(fmtTick(prop, 0.005)).toBe('+0.5 pts')
    expect(fmtTick(prop, 0.02)).toBe('+2 pts')
    expect(fmtTick(prop, 0)).toBe('0 pts')
    expect(fmtTick(lat, -40)).toBe('−40 ms')
    expect(fmtTick(cost, 0.0003)).toBe('+$0.0003')
    expect(fmtTick({ type: 'mean', source: null }, 1.5)).toBe('+1.5')
  })
})

describe('headline formats', () => {
  const rate = { type: 'proportion' as const, source: null }
  const ms = { type: 'quantile' as const, source: { event: 'e', field: 'latency_ms' as const, denominator_event: null, denominator_field: null } }
  it('formats rates in points with one decimal', () => {
    expect(fmtDiffShort(rate, 0.0431)).toBe('+4.3 pts')
    expect(fmtDiffShort(rate, -0.002)).toBe('−0.2 pts')
    expect(fmtRangeWords(rate, [0.0293, 0.0569])).toBe('likely between +2.9 and +5.7 pts')
    expect(fmtRangeWords(rate, [-0.01, 0.02])).toBe('likely between −1.0 and +2.0 pts')
    expect(fmtValueShort(rate, 0.1937)).toBe('19.4%')
    expect(fmtAmount(rate, -0.012)).toBe('1.2 pts')
  })
  it('keeps other units', () => {
    expect(fmtDiffShort(ms, 44.7)).toBe('+44.7 ms')
    expect(fmtRangeWords(ms, [24.35, 64.28])).toBe('likely between +24.35 ms and +64.28 ms')
    expect(fmtAmount(ms, -44.7)).toBe('44.7 ms')
    expect(fmtRangeWords(ms, null)).toBe('–')
  })
  it('formats relative lift, shares and sentences', () => {
    expect(fmtRelativeShort(0.222)).toBe('+22%')
    expect(fmtRelativeShort(0.042)).toBe('+4.2%')
    expect(fmtRelativeShort(null)).toBe('–')
    expect(fmtShares([0.497, 0.503])).toBe('49.7/50.3')
    expect(fmtShares([0.5, 0.5])).toBe('50/50')
    expect(firstSentence('The math holds. But peeking happened.')).toBe('The math holds.')
    expect(firstSentence('No period')).toBe('No period')
  })
})
