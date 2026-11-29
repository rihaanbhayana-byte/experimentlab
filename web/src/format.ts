// Display formatting only: units, rounding and signs for numbers the API returned.
// Nothing here estimates, tests or combines values (CLAUDE.md rule 1).
import type { EventField, Interval, MetricResult, MetricType, Verdict } from './api/types'

export const DASH = '–'

const int = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 })

export function fmtInt(x: number | null | undefined): string {
  return x == null ? DASH : int.format(x)
}

function sig(x: number, digits = 4): string {
  if (x === 0) return '0'
  const abs = Math.abs(x)
  if (abs >= 1000) return int.format(x)
  return Number(x.toPrecision(digits)).toString()
}

function signed(text: string, x: number): string {
  return x > 0 ? `+${text}` : x < 0 ? `−${text.replace('-', '')}` : text
}

export function fmtPct(x: number | null | undefined, digits = 1): string {
  return x == null ? DASH : `${(x * 100).toFixed(digits)}%`
}

export function fmtProgress(x: number | null | undefined): string {
  return x == null ? DASH : `${Math.round(x * 100)}%`
}

export function fmtProb(x: number | null | undefined): string {
  if (x == null) return DASH
  if (x > 0.999) return '>99.9%'
  if (x < 0.001) return '<0.1%'
  return `${(x * 100).toFixed(1)}%`
}

/** "p = 0.03" or "p < 0.001". */
export function pEq(p: number | null | undefined): string {
  const s = fmtP(p)
  return s.startsWith('<') ? `p ${s.replace('<', '< ')}` : `p = ${s}`
}

export function fmtP(p: number | null | undefined): string {
  if (p == null) return DASH
  if (p < 0.001) return '<0.001'
  return Number(p.toPrecision(2)).toString()
}

export function fmtDays(d: number | null | undefined): string {
  if (d == null) return DASH
  return d < 1 ? '<1 day' : `${d.toFixed(1)} days`
}

export function shortHash(h: string | null | undefined, n = 12): string {
  return h ? `${h.slice(0, n)}…` : DASH
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return DASH
  return new Date(iso).toLocaleString('en-US', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    timeZone: 'UTC',
    timeZoneName: 'short',
  })
}

type Unit = 'pct' | 'ms' | 'usd' | 'plain'

function unitFor(type: MetricType, field: EventField | undefined | null): Unit {
  if (type === 'proportion') return 'pct'
  if (field === 'latency_ms') return 'ms'
  if (field === 'cost_usd') return 'usd'
  return 'plain'
}

export function metricUnit(m: Pick<MetricResult, 'type' | 'source'>): Unit {
  return unitFor(m.type, m.source?.field)
}

function withUnit(x: number, unit: Unit): string {
  switch (unit) {
    case 'pct':
      return `${(x * 100).toFixed(2)}%`
    case 'ms':
      return `${sig(x, 4)} ms`
    case 'usd':
      return `$${sig(x, 3)}`
    default:
      return sig(x, 4)
  }
}

/** An arm's value (rate, mean, ratio or quantile) in the metric's unit. */
export function fmtValue(m: Pick<MetricResult, 'type' | 'source'>, x: number | null | undefined): string {
  return x == null ? DASH : withUnit(x, metricUnit(m))
}

/** A treatment − control difference: percentage points ("pts") for rates, signed otherwise. */
export function fmtDiff(m: Pick<MetricResult, 'type' | 'source'>, x: number | null | undefined): string {
  if (x == null) return DASH
  const unit = metricUnit(m)
  if (unit === 'pct') return signed(`${(x * 100).toFixed(2)} pts`, x)
  return signed(withUnit(Math.abs(x), unit), x)
}

export function fmtInterval(
  m: Pick<MetricResult, 'type' | 'source'>,
  ci: Interval | null | undefined,
): string {
  if (!ci || ci[0] == null || ci[1] == null) return DASH
  return `${fmtDiff(m, ci[0])} to ${fmtDiff(m, ci[1])}`
}

/** Compact axis labels: as few decimals as the tick needs ("+0.5 pp", "+2 pp", "+40 ms"). */
export function fmtTick(m: Pick<MetricResult, 'type' | 'source'>, x: number): string {
  const unit = metricUnit(m)
  const v = unit === 'pct' ? x * 100 : x
  const text = Number(Math.abs(v).toPrecision(3)).toString()
  const sign = v > 0 ? '+' : v < 0 ? '−' : ''
  switch (unit) {
    case 'pct':
      return `${sign}${text} pts`
    case 'ms':
      return `${sign}${text} ms`
    case 'usd':
      return `${sign}$${text}`
    default:
      return `${sign}${text}`
  }
}

export function fmtRelative(x: number | null | undefined): string {
  return x == null ? DASH : signed(`${(Math.abs(x) * 100).toFixed(1)}%`, x)
}

export function fmtSigned(x: number | null | undefined): string {
  return x == null ? DASH : signed(sig(Math.abs(x), 3), x)
}

export function metricLabel(m: Pick<MetricResult, 'key' | 'quantile'>): string {
  return m.quantile != null ? `${m.key} (p${Math.round(m.quantile * 100)})` : m.key
}

// Display names; the API's verdict codes are unchanged (D-030).
export const VERDICT_LABEL: Record<Verdict, string> = {
  ship: 'Launch',
  tradeoff: 'Iterate',
  inconclusive: 'Iterate',
  dont_ship: 'Kill',
  keep_running: 'Keep collecting',
  invalid: 'Invalid',
  not_started: 'Not started',
  error: 'Error',
}

export const CHECK_TITLE: Record<string, string> = {
  sample_ratio_mismatch: 'Sample ratio mismatch',
  peeking: 'Peeking',
  novelty_effect: 'Novelty effect',
  power: 'Power',
  concentration: 'Heavy users',
}

export const DIMENSION_LABEL = {
  behavior: 'Behavior',
  quality: 'Quality',
  latency: 'Latency',
  cost: 'Cost',
} as const

/**
 * A readable name for a metric key, for people who don't know the key:
 * "resolved" (yes/no) → "% resolved", "purchase" (yes/no) → "Purchase rate",
 * "cost_per_response" → "Cost per response". The key stays available as a tooltip.
 */
export function metricName(m: { key: string; type: MetricType; quantile?: number | null }): string {
  const words = m.key.split(/[_\-\s]+/).filter(Boolean).map((w) => w.toLowerCase())
  if (words.length === 0) return m.key
  const text = words.join(' ')
  const cap = text[0]!.toUpperCase() + text.slice(1)
  if (m.type === 'proportion') return /ed$/.test(words[words.length - 1]!) ? `% ${text}` : `${cap} rate`
  if (m.type === 'quantile' && m.quantile != null && !/\bp\d+\b/.test(text)) return `${cap} (p${Math.round(m.quantile * 100)})`
  return cap
}

/** Direction arrow plus its meaning, for screen readers and tooltips. */
export function directionHint(direction: 'increase' | 'decrease'): { arrow: string; text: string } {
  return direction === 'increase' ? { arrow: '↑', text: 'higher is better' } : { arrow: '↓', text: 'lower is better' }
}

/** "Ran 5.2 days" once stopped; "Running 12.3 days" while running. Drafts have no time yet. */
export function fmtElapsed(status: string, days: number | null | undefined): string {
  if (status === 'draft') return 'Not started'
  if (status === 'locked') return 'Ready to start'
  if (days == null) return DASH
  const d = days < 1 ? '<1 day' : `${days.toFixed(1)} days`
  return status === 'running' ? `Running ${d}` : `Ran ${d}`
}

// --- Headline formats for people (docs/design.md §2.3). Details keep the precise forms. ---

/** "+1.8 pts" for rates; the metric's own unit otherwise. */
export function fmtDiffShort(m: Pick<MetricResult, 'type' | 'source'>, x: number | null | undefined): string {
  if (x == null) return DASH
  if (metricUnit(m) === 'pct') return signed(`${(Math.abs(x) * 100).toFixed(1)} pts`, x)
  return fmtDiff(m, x)
}

/** "likely between +0.6 and +3.0 pts". */
export function fmtRangeWords(m: Pick<MetricResult, 'type' | 'source'>, ci: Interval | null | undefined): string {
  if (!ci || ci[0] == null || ci[1] == null) return DASH
  if (metricUnit(m) === 'pct') {
    const bare = (x: number) => signed(`${(Math.abs(x) * 100).toFixed(1)}`, x)
    return `likely between ${bare(ci[0])} and ${bare(ci[1])} pts`
  }
  return `likely between ${fmtDiff(m, ci[0])} and ${fmtDiff(m, ci[1])}`
}

/** "+21%" (whole percent at 10% and up), "+4.2%" below. */
export function fmtRelativeShort(x: number | null | undefined): string {
  if (x == null) return DASH
  const pct = Math.abs(x) * 100
  return signed(`${pct >= 10 ? pct.toFixed(0) : pct.toFixed(1)}%`, x)
}

/** An arm's value with one decimal for rates: "4.2%". */
export function fmtValueShort(m: Pick<MetricResult, 'type' | 'source'>, x: number | null | undefined): string {
  if (x == null) return DASH
  return metricUnit(m) === 'pct' ? `${(x * 100).toFixed(1)}%` : fmtValue(m, x)
}

/** An unsigned amount in the metric's unit: "45 ms", "$0.0003", "1.2 pts". */
export function fmtAmount(m: Pick<MetricResult, 'type' | 'source'>, x: number | null | undefined): string {
  if (x == null) return DASH
  return fmtDiffShort(m, Math.abs(x)).replace(/^\+/, '')
}

/** Shares like [0.497, 0.503] → "49.7/50.3". */
export function fmtShares(shares: number[]): string {
  return shares.map((s) => Number((s * 100).toFixed(1)).toString()).join('/')
}

/** The first sentence of a paragraph. */
export function firstSentence(text: string): string {
  const m = /^(.+?[.!?])(\s|$)/s.exec(text.trim())
  return (m ? m[1]! : text).trim()
}

/** "just now", "5 min ago", "3 h ago", "2 d ago", then the date. Formatting only. */
export function fmtAgo(iso: string, now: number = Date.now()): string {
  const s = Math.max(0, (now - new Date(iso).getTime()) / 1000)
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  if (s < 7 * 86400) return `${Math.floor(s / 86400)} d ago`
  return fmtDate(iso)
}
