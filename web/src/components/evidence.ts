// Evidence chips (analyst citations) in the same units and style as the results card
// (D-060). The API sends each cited value and, for raw numbers, the tool output's
// Python-formatted twin (`display`, e.g. "+4.31 pp"); this only formats and labels.
import type { ResolvedEvidence } from '../api/types'
import { fmtInt, pEq } from '../format'

/** "pp" → "pts" (the dashboard's word), and "+949.0 ms" → "+949 ms". Display only. */
export function tidyUnits(text: string): string {
  return text
    .replace(/(\d)\s?pp\b/g, '$1 pts')
    .replace(/(\d)\.0 ms\b/g, '$1 ms')
}

const LABELS: Record<string, string> = {
  achieved_power: 'power',
  target_power: 'target power',
  mde: 'planned effect (MDE)',
  mde_at_current_n: 'smallest detectable now',
  current_se: 'standard error',
  progress: 'of planned sample',
  planned_units: 'planned visitors',
  n_units: 'visitors',
  n_current: 'visitors',
  n_planned: 'planned visitors',
  diff: 'difference',
  relative_lift: 'relative lift',
  probability: 'chance it’s better',
  alpha: 'false-win rate',
  days_running: 'days running',
}

/** The last field of a path, without list indexes: "guardrails[1].guardrail.harm" → "harm". */
function field(path: string): string {
  return (path.split('.').pop() ?? path).replace(/\[\d+\]$/, '')
}

function human(name: string): string {
  return LABELS[name] ?? name.replace(/_/g, ' ')
}

const pct = (x: number) => `${Math.round(x * 100)}%`

/** What a chip shows, and its full text for the tooltip. */
export function evidenceText(e: ResolvedEvidence): { text: string; full: string } {
  if (!e.found) return { text: 'not found', full: 'not found' }
  const v = e.value
  if (v === null) return { text: 'none', full: 'none' }
  const name = field(e.path)
  let text: string
  if (typeof v === 'number') {
    if (e.display) text = name === 'achieved_power' || name === 'target_power' ? `${tidyUnits(e.display)} ${human(name)}` : tidyUnits(e.display)
    else if (/p_value$/.test(name)) text = pEq(v)
    else if (/power$/.test(name) && v >= 0 && v <= 1) text = `${pct(v)} ${human(name)}`
    else if (/(progress|fraction|probability|share|rate|alpha)$/.test(name) && v >= 0 && v <= 1) text = `${pct(v)} ${name === 'progress' ? human(name) : `(${human(name)})`}`
    else if (/(_ms|latency)/.test(name)) text = `${Math.round(v).toLocaleString('en-US')} ms`
    else if (Number.isInteger(v)) text = `${fmtInt(v)} ${human(name)}`
    else {
      const signed = /(diff|delta|effect|harm|lift|mde)/.test(name) && v > 0 ? '+' : ''
      text = `${human(name)}: ${signed}${Number(v.toPrecision(3))}`
    }
  } else {
    text = tidyUnits(String(v))
  }
  return { text, full: text }
}
