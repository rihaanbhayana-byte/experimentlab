import { describe, expect, it } from 'vitest'
import { domainOf, ticks } from './Charts'

describe('chart scales', () => {
  it('produces round ticks inside the domain', () => {
    expect(ticks(0, 1, 5)).toEqual([0, 0.2, 0.4, 0.6, 0.8, 1])
    expect(ticks(-0.031, 0.044, 6)).toEqual([-0.03, -0.02, -0.01, 0, 0.01, 0.02, 0.03, 0.04])
    expect(ticks(2, 2)).toEqual([2])
  })
  it('always includes zero and pads the range', () => {
    const [lo, hi] = domainOf([0.03, 0.05])
    expect(lo).toBeLessThan(0)
    expect(hi).toBeGreaterThan(0.05)
    expect(domainOf([null, undefined])).toEqual([-1.24, 1.24])
  })
})
