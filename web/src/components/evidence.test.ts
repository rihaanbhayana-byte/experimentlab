// Evidence chips use the results card's units (user report, bug 3).
import { describe, expect, it } from 'vitest'
import type { ResolvedEvidence } from '../api/types'
import { evidenceText, tidyUnits } from './evidence'

const ev = (path: string, value: ResolvedEvidence['value'], display: string | null = null): ResolvedEvidence =>
  ({ call_id: 'c1', tool: 'get_trust_checks', path, found: true, value, display, untrusted: false })

describe('evidence chips', () => {
  it('formats raw numbers like the results card, with a label and unit', () => {
    expect(evidenceText(ev('power.details.achieved_power', 0.1817)).text).toBe('18% power')
    expect(evidenceText(ev('power.details.achieved_power', 0.1817, '18%')).text).toBe('18% power')
    expect(evidenceText(ev('power.details.mde_at_current_n', 0.0601, '+6.01 pp')).text).toBe('+6.01 pts')
    expect(evidenceText(ev('power.details.mde_at_current_n', 0.0601)).text).toBe('smallest detectable now: +0.0601')
    expect(evidenceText(ev('metric.p_value', 0.0407)).text).toBe('p = 0.041')
    expect(evidenceText(ev('planned_units', 7682)).text).toBe('7,682 planned visitors')
  })

  it('keeps formatted strings, with "pts" for "pp" and whole milliseconds', () => {
    expect(evidenceText(ev('progress_display', '13%')).text).toBe('13%')
    expect(evidenceText(ev('metric.display.diff', '+4.31 pp')).text).toBe('+4.31 pts')
    expect(evidenceText(ev('guardrails[0].display.diff', '+949.0 ms')).text).toBe('+949 ms')
    expect(evidenceText(ev('metric.display.ci', '+0.14 pp to +5.97 pp')).text).toBe('+0.14 pts to +5.97 pts')
    expect(tidyUnits('rose 2.13 pp; 949.5 ms')).toBe('rose 2.13 pts; 949.5 ms')
  })

  it('says when a citation is missing or empty', () => {
    expect(evidenceText({ ...ev('x', null), found: false }).text).toBe('not found')
    expect(evidenceText(ev('x', null)).text).toBe('none')
  })
})
