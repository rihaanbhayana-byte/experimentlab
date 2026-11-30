// Form state for the Studio, and conversion to/from the API's pre-registration document.
// Inputs are kept as strings while editing; converting them to numbers is parsing, not
// statistics. Validation is the API's job (it returns 422 with field-level messages).
import type { EventField, Guardrail, Metric, MetricType, PreRegistration, Variant } from '../api/types'

export interface FormMetric {
  key: string
  type: MetricType
  direction: 'increase' | 'decrease'
  baseline: string
  sigma: string
  quantile: string
  event: string
  field: EventField
  denominatorEvent: string
}

export interface FormGuardrail extends Omit<FormMetric, 'direction' | 'baseline' | 'sigma'> {
  worseDirection: 'increase' | 'decrease'
  maxDegradation: string
}

export interface StudioForm {
  key: string
  name: string
  isSimulated: boolean
  variants: { key: string; weight: string }[]
  hypothesis: string
  primary: FormMetric
  secondaries: FormMetric[]
  guardrails: FormGuardrail[]
  mde: string
  alpha: string
  power: string
  analysisMethod: 'fixed_horizon' | 'sequential'
  multipleComparison: 'holm' | 'benjamini_hochberg'
  decisionRule: string
  plannedTotalUnits: string
  // UI-only state for the guided Studio (never sent to the API).
  /** The hypothesis as three prompts, joined into `hypothesis` (docs/design.md §5.2). */
  hypChange: string
  hypWhom: string
  hypWhy: string
  /** An existing hypothesis that doesn't split into the three prompts: edit it as one text. */
  hypFree: boolean
  /** Once the user edits the key or the decision rule, it stops following the form. */
  keyEdited: boolean
  ruleEdited: boolean
}

export const emptyMetric = (over: Partial<FormMetric> = {}): FormMetric => ({
  key: '',
  type: 'proportion',
  direction: 'increase',
  baseline: '',
  sigma: '',
  quantile: '',
  event: '',
  field: 'count',
  denominatorEvent: '',
  ...over,
})

export const emptyGuardrail = (over: Partial<FormGuardrail> = {}): FormGuardrail => ({
  key: '',
  type: 'quantile',
  worseDirection: 'increase',
  maxDegradation: '',
  quantile: '0.95',
  event: 'ai_response',
  field: 'latency_ms',
  denominatorEvent: '',
  ...over,
})

export function newForm(): StudioForm {
  return {
    key: '',
    name: '',
    isSimulated: false,
    variants: [
      { key: 'control', weight: '5000' },
      { key: 'treatment', weight: '5000' },
    ],
    hypothesis: '',
    primary: emptyMetric({ baseline: '0.10' }),
    secondaries: [],
    guardrails: [],
    mde: '0.02',
    alpha: '0.05',
    power: '0.8',
    analysisMethod: 'fixed_horizon',
    multipleComparison: 'holm',
    decisionRule: '',
    plannedTotalUnits: '',
    hypChange: '',
    hypWhom: '',
    hypWhy: '',
    hypFree: false,
    keyEdited: false,
    ruleEdited: false,
  }
}

const trimEnd = (s: string) => s.trim().replace(/[.\s]+$/, '')

/** "{change} for {whom}, because {why}." Empty parts are left out. */
export function composeHypothesis(change: string, whom: string, why: string): string {
  const c = trimEnd(change)
  const w = trimEnd(whom)
  const y = trimEnd(why)
  if (!c && !w && !y) return ''
  let out = c || 'The change'
  if (w) out += ` for ${w}`
  if (y) out += `, because ${y}`
  return `${out}.`
}

/** The inverse of composeHypothesis, or null when the text doesn't have that shape. */
export function splitHypothesis(text: string): { change: string; whom: string; why: string } | null {
  if (!text.trim()) return { change: '', whom: '', why: '' }
  const m = /^(.+?) for (.+?), because (.+)\.$/s.exec(text.trim())
  return m ? { change: m[1]!, whom: m[2]!, why: m[3]! } : null
}

/** "AI onboarding tips" → "ai-onboarding-tips" (the API's key pattern). */
export function slugify(name: string): string {
  return name.toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60)
}

/** The default decision rule, written from the form. */
export function generateRule(f: StudioForm): string {
  const metric = f.primary.key.trim() || 'the primary metric'
  const moves = f.primary.direction === 'increase' ? 'rises' : 'falls'
  const guard = f.guardrails.length > 0 ? ' and every guardrail stays within its limit' : ''
  return `Launch if ${metric} ${moves} significantly at the planned sample size${guard}. Otherwise iterate or kill.`
}

/** Apply a patch, keeping derived fields (hypothesis, key, decision rule) in step. */
export function updateForm(f: StudioForm, patch: Partial<StudioForm>): StudioForm {
  const next = { ...f, ...patch }
  if (!next.hypFree && ('hypChange' in patch || 'hypWhom' in patch || 'hypWhy' in patch)) {
    next.hypothesis = composeHypothesis(next.hypChange, next.hypWhom, next.hypWhy)
  }
  if ('key' in patch) next.keyEdited = true
  else if (!next.keyEdited && 'name' in patch) next.key = slugify(next.name)
  if ('decisionRule' in patch) next.ruleEdited = true
  else if (!next.ruleEdited) next.decisionRule = generateRule(next)
  return next
}

const num = (s: string): number | null => (s.trim() === '' ? null : Number(s))

function source(m: Pick<FormMetric, 'type' | 'event' | 'field' | 'denominatorEvent'>): Metric['source'] {
  const event = m.event.trim()
  if (!event) return undefined
  if (m.type === 'proportion') return { event }
  if (m.type === 'ratio') {
    const den = m.denominatorEvent.trim()
    return den ? { event, field: m.field, denominator: { event: den } } : { event, field: m.field }
  }
  return { event, field: m.field }
}

export function toMetric(m: FormMetric): Metric {
  const out: Metric = {
    key: m.key.trim(),
    type: m.type,
    direction: m.direction,
    baseline: m.type === 'proportion' ? num(m.baseline) : null,
    sigma: m.type === 'mean' ? num(m.sigma) : null,
    quantile: m.type === 'quantile' ? num(m.quantile) : null,
  }
  const src = source(m)
  if (src) out.source = src
  return out
}

export function toGuardrail(g: FormGuardrail): Guardrail {
  const out: Guardrail = {
    metric_key: g.key.trim(),
    type: g.type,
    worse_direction: g.worseDirection,
    max_degradation: num(g.maxDegradation) ?? 0,
    quantile: g.type === 'quantile' ? num(g.quantile) : null,
  }
  const src = source(g)
  if (src) out.source = src
  return out
}

export function toPreRegistration(f: StudioForm): PreRegistration {
  const ratioOrQuantile = f.primary.type === 'ratio' || f.primary.type === 'quantile'
  return {
    hypothesis: f.hypothesis,
    primary_metric: toMetric(f.primary),
    secondary_metrics: f.secondaries.map(toMetric),
    guardrails: f.guardrails.map(toGuardrail),
    mde: num(f.mde) ?? 0,
    alpha: num(f.alpha) ?? 0.05,
    power: num(f.power) ?? 0.8,
    analysis_method: f.analysisMethod,
    multiple_comparison: f.multipleComparison,
    decision_rule: f.decisionRule,
    planned_total_units: ratioOrQuantile ? num(f.plannedTotalUnits) : null,
  }
}

export function toVariants(f: StudioForm): Variant[] {
  return f.variants.map((v) => ({ key: v.key.trim(), weight: Number(v.weight) }))
}

const str = (x: number | null | undefined): string => (x == null ? '' : String(x))

function fromSource(m: Metric | Guardrail): Pick<FormMetric, 'event' | 'field' | 'denominatorEvent'> {
  return {
    event: m.source?.event ?? '',
    field: m.source?.field ?? 'count',
    denominatorEvent: m.source?.denominator?.event ?? '',
  }
}

export function fromMetric(m: Metric): FormMetric {
  return {
    key: m.key,
    type: m.type,
    direction: m.direction,
    baseline: str(m.baseline),
    sigma: str(m.sigma),
    quantile: str(m.quantile),
    ...fromSource(m),
  }
}

export function fromGuardrail(g: Guardrail): FormGuardrail {
  return {
    key: g.metric_key,
    type: g.type,
    worseDirection: g.worse_direction,
    maxDegradation: str(g.max_degradation),
    quantile: str(g.quantile),
    ...fromSource(g),
  }
}

export function formFrom(
  exp: { key: string; name: string; is_simulated: boolean; variants: Variant[] },
  doc: PreRegistration,
): StudioForm {
  return {
    key: exp.key,
    name: exp.name,
    isSimulated: exp.is_simulated,
    variants: exp.variants.map((v) => ({ key: v.key, weight: String(v.weight) })),
    hypothesis: doc.hypothesis,
    primary: fromMetric(doc.primary_metric),
    secondaries: doc.secondary_metrics.map(fromMetric),
    guardrails: doc.guardrails.map(fromGuardrail),
    mde: String(doc.mde),
    alpha: String(doc.alpha),
    power: String(doc.power),
    analysisMethod: doc.analysis_method,
    multipleComparison: doc.multiple_comparison,
    decisionRule: doc.decision_rule,
    plannedTotalUnits: str(doc.planned_total_units),
    ...(() => {
      const parts = splitHypothesis(doc.hypothesis)
      return parts
        ? { hypChange: parts.change, hypWhom: parts.whom, hypWhy: parts.why, hypFree: false }
        : { hypChange: '', hypWhom: '', hypWhy: '', hypFree: true }
    })(),
    keyEdited: true,
    ruleEdited: doc.decision_rule.trim() !== '',
  }
}

/** Required fields checked before saving, as "path: message" lines in the API's 422 shape,
 *  so the wizard marks the right step without sending an incomplete form (which would
 *  only come back as a 422). The API still validates everything. */
export function missingFields(f: StudioForm): string[] {
  const out: string[] = []
  if (!f.name.trim()) out.push('name: Give the experiment a name.')
  if (!/^[a-z0-9][a-z0-9-]{0,62}$/.test(f.key.trim())) out.push('key: Use lowercase letters, numbers and dashes (filled in from the name).')
  if (!f.hypothesis.trim()) out.push('preregistration.hypothesis: Say what you are changing and why it should help.')
  if (!/^[a-z][a-z0-9_]{0,63}$/.test(f.primary.key.trim())) out.push('preregistration.primary_metric.key: Name the primary metric (lowercase, e.g. signup).')
  if (num(f.mde) == null || num(f.mde) === 0) out.push('preregistration.mde: Set the smallest lift worth detecting.')
  if (!f.decisionRule.trim()) out.push('preregistration.decision_rule: Write the decision rule (or keep the suggested one).')
  return out
}
