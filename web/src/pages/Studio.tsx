// Experiment Studio (docs/design.md §5.2): a 4-step guided flow for new and draft
// experiments, then the plan page once the plan is locked. Only the stats engine sizes
// experiments (POST /plan); this page restates the form's own inputs in words.
import { useEffect, useRef, useState, type ReactElement, type ReactNode } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { ApiError, api } from '../api/client'
import type { EventField, Experiment, MetricType, OfflineEval, PlanOut, PreRegistration, Variant } from '../api/types'
import { AnalystPanel } from '../components/AnalystPanel'
import { canWrite, readOnlyReason, SANDBOX_NOTE, useWriteMode } from '../access'
import { SandboxBadge, SimulatedBadge, SimulatedBanner, StatusPill } from '../components/Badges'
import { ErrorBox } from '../components/ErrorBox'
import { ExperimentTabs } from '../components/ExperimentTabs'
import { Field, ScaledInput } from '../components/Field'
import { Details, Nudge, Term } from '../components/Help'
import { AlertIcon, CheckIcon, EditIcon, LockIcon, PlusIcon } from '../components/icons'
import { PageHeader } from '../components/Layout'
import { Loading } from '../components/Loading'
import { NUDGE } from '../copy/nudges'
import { fmtDate, fmtInt, fmtPct, fmtSigned, metricName } from '../format'
import { useAsync } from '../useAsync'
import {
  emptyGuardrail,
  emptyMetric,
  formFrom,
  missingFields,
  newForm,
  toMetric,
  toPreRegistration,
  toVariants,
  updateForm,
  type FormGuardrail,
  type FormMetric,
  type StudioForm,
} from './studioForm'
import { paths } from '../routes'

const FIELDS: EventField[] = ['count', 'value', 'latency_ms', 'cost_usd', 'quality_score']
const KINDS: { type: MetricType; label: string; example: string }[] = [
  { type: 'proportion', label: 'Yes/no per user', example: 'Did they purchase?' },
  { type: 'mean', label: 'Average per user', example: 'Messages sent per user' },
  { type: 'ratio', label: 'Rate per event', example: 'Cost per response' },
  { type: 'quantile', label: 'Percentile', example: 'p95 response time' },
]
const KIND_LABEL = Object.fromEntries(KINDS.map((k) => [k.type, k.label])) as Record<MetricType, string>
const STEPS = ['Hypothesis', 'Variants & metric', 'Guardrails', 'Review & lock'] as const
const DEFAULTS = { alpha: '0.05', power: '0.8', analysisMethod: 'fixed_horizon', multipleComparison: 'holm' } as const

type Setter = (patch: Partial<StudioForm>) => void

// --- confirm dialog -------------------------------------------------------------------

function useConfirm() {
  const ref = useRef<HTMLDialogElement>(null)
  const [state, setState] = useState<{ title: string; body: ReactNode; action: string; run: () => void } | null>(null)
  const ask = (title: string, body: ReactNode, action: string, run: () => void) => {
    setState({ title, body, action, run })
    requestAnimationFrame(() => ref.current?.showModal())
  }
  const node = (
    <dialog ref={ref} aria-labelledby="confirm-title">
      {state && (
        <>
          <div className="dialog-body">
            <h2 id="confirm-title">{state.title}</h2>
            <div className="muted">{state.body}</div>
          </div>
          <div className="dialog-foot">
            <button type="button" className="btn" onClick={() => ref.current?.close()}>Cancel</button>
            <button type="button" className="btn primary" onClick={() => { ref.current?.close(); state.run() }}>
              {state.action}
            </button>
          </div>
        </>
      )}
    </dialog>
  )
  return { ask, node }
}

// --- shared metric pieces -------------------------------------------------------------

function defaultField(type: MetricType): EventField {
  return type === 'quantile' ? 'latency_ms' : type === 'mean' ? 'value' : 'count'
}

/** Event, field and denominator, behind "Where does this data come from?". */
function SourceFields({ m, set, label }: {
  m: Pick<FormMetric, 'type' | 'event' | 'field' | 'denominatorEvent'>
  set: (p: Partial<FormMetric>) => void
  label: string
}): ReactElement {
  return (
    <Details label="Where does this data come from?" hideLabel="Hide data source">
      <div className="form-grid">
        <Field label="Event" hint="Defaults to an event with the same name as the metric. Change it if your app logs it differently.">
          <input aria-label={`${label} event`} value={m.event} onChange={(e) => set({ event: e.target.value })} placeholder="same as the name" />
        </Field>
        {m.type !== 'proportion' && (
          <Field label="Field" hint="Which number on the event, e.g. latency_ms.">
            <select aria-label={`${label} field`} value={m.field} onChange={(e) => set({ field: e.target.value as EventField })}>
              {FIELDS.map((f) => <option key={f}>{f}</option>)}
            </select>
          </Field>
        )}
        {m.type === 'ratio' && (
          <Field label="Per event" hint="What it's divided by, e.g. ai_response.">
            <input aria-label={`${label} denominator`} value={m.denominatorEvent} onChange={(e) => set({ denominatorEvent: e.target.value })} placeholder="ai_response" />
          </Field>
        )}
      </div>
    </Details>
  )
}

function KindSelect({ value, onChange, label }: { value: MetricType; onChange: (t: MetricType) => void; label: string }): ReactElement {
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value as MetricType)}>
      {KINDS.map((k) => <option key={k.type} value={k.type}>{k.label}</option>)}
    </select>
  )
}

// --- step 1: hypothesis -----------------------------------------------------------------

function StepHypothesis({ form, set, creating, amend = false }: { form: StudioForm; set: Setter; creating: boolean; amend?: boolean }): ReactElement {
  return (
    <div className="step-body">
      {!amend && <p className="step-lead">What will change, for whom, and why?</p>}
      {!amend && (creating ? (
        <Field label="Name" hint="Short and specific, e.g. AI-written onboarding tips.">
          <input value={form.name} onChange={(e) => set({ name: e.target.value })} placeholder="AI-written onboarding tips" />
        </Field>
      ) : (
        <div className="field"><span className="field-label">Name</span><span>{form.name}</span></div>
      ))}
      {form.hypFree ? (
        <Field label="Hypothesis" hint="What will change, for whom, and why.">
          <textarea value={form.hypothesis} onChange={(e) => set({ hypothesis: e.target.value })} />
        </Field>
      ) : (
        <>
          <Field label="What will change?" hint="The change users will see, e.g. new users get AI-written tips instead of hand-written ones.">
            <textarea rows={2} value={form.hypChange} onChange={(e) => set({ hypChange: e.target.value })} />
          </Field>
          <Field label="For whom?" hint="Which users, e.g. new users in their first week.">
            <input value={form.hypWhom} onChange={(e) => set({ hypWhom: e.target.value })} />
          </Field>
          <Field label="Why do you expect it to work?" hint="Your reasoning, e.g. tips tailored to what they've done so far feel more useful.">
            <textarea rows={2} value={form.hypWhy} onChange={(e) => set({ hypWhy: e.target.value })} />
          </Field>
        </>
      )}
      {creating && !amend && (
        <label className="check-row">
          <input type="checkbox" checked={form.isSimulated} onChange={(e) => set({ isSimulated: e.target.checked })} />
          <span>
            Simulated experiment
            <span className="hint block">Tick for demo or practice data. Everything about this experiment will be labeled Simulated.</span>
          </span>
        </label>
      )}
    </div>
  )
}

// --- step 2: variants and primary metric ------------------------------------------------------

function Variants({ form, set, creating }: { form: StudioForm; set: Setter; creating: boolean }): ReactElement {
  const sum = form.variants.reduce((a, v) => a + (Number(v.weight) || 0), 0)
  if (!creating) {
    return (
      <div className="field">
        <span className="field-label"><Term id="control_treatment">Versions and split</Term></span>
        <span>{form.variants.map((v) => `${v.key} ${fmtPct(Number(v.weight) / 10000, 0)}`).join(' · ')}</span>
        <span className="hint">Set when the draft was created.</span>
      </div>
    )
  }
  return (
    <fieldset className="plain-fieldset">
      <legend className="field-label"><Term id="control_treatment">Versions and split</Term></legend>
      <p className="hint">The first is today's version (control). Splits must add to 100%.</p>
      <div className="stack" style={{ gap: 6 }}>
        {form.variants.map((v, i) => (
          <div key={i} className="row variant-row">
            <input aria-label={`Variant ${i + 1} name`} value={v.key} style={{ width: 180 }}
              onChange={(e) => set({ variants: form.variants.map((x, j) => (j === i ? { ...x, key: e.target.value } : x)) })} />
            <ScaledInput aria-label={`Variant ${i + 1} split (%)`} value={v.weight} scale={0.01} round style={{ width: 80 }}
              onChange={(w) => set({ variants: form.variants.map((x, j) => (j === i ? { ...x, weight: w } : x)) })} />
            <span className="faint small">% · {i === 0 ? 'control' : 'treatment'}</span>
            {i > 1 && <button type="button" className="btn ghost small" onClick={() => set({ variants: form.variants.filter((_, j) => j !== i) })}>Remove</button>}
          </div>
        ))}
        <div>
          <button type="button" className="btn small"
            onClick={() => set({ variants: [...form.variants, { key: `treatment_${form.variants.length}`, weight: '0' }] })}>
            <PlusIcon width={13} />Add version
          </button>
        </div>
      </div>
      {sum !== 10000 && <Nudge id="studio.split" tone="warn" dismissible={false}>{NUDGE.studioSplit(String(sum / 100))}</Nudge>}
    </fieldset>
  )
}

function PrimaryMetric({ form, set, plan }: { form: StudioForm; set: Setter; plan: PlanOut | null }): ReactElement {
  const m = form.primary
  const setM = (p: Partial<FormMetric>) => set({ primary: { ...m, ...p } })
  const rate = m.type === 'proportion'
  return (
    <div className="stack" style={{ gap: 14 }}>
      <Field label="Primary metric name" term="primary_metric" hint="The one number that decides, e.g. purchased.">
        <input value={m.key} onChange={(e) => setM({ key: e.target.value })} placeholder="purchased" />
      </Field>
      <fieldset className="plain-fieldset">
        <legend className="field-label">What kind of number?</legend>
        <div className="kind-grid" role="radiogroup" aria-label="What kind of number?">
          {KINDS.map((k) => (
            <label key={k.type} className={`kind-card${m.type === k.type ? ' on' : ''}`}>
              <input type="radio" name="primary-kind" value={k.type} checked={m.type === k.type}
                onChange={() => setM({ type: k.type, field: defaultField(k.type) })} />
              <span><strong>{k.label}</strong><span className="hint block">{k.example}</span></span>
            </label>
          ))}
        </div>
      </fieldset>
      <div className="form-grid">
        <Field label="Should it go up or down?" hint="Up for purchases, down for complaints.">
          <select value={m.direction} onChange={(e) => setM({ direction: e.target.value as FormMetric['direction'] })}>
            <option value="increase">Up is better</option>
            <option value="decrease">Down is better</option>
          </select>
        </Field>
        {rate && (
          <Field label="Today's rate (%)" term="baseline" hint="What it is now, e.g. 10 if 1 in 10 users purchase.">
            <ScaledInput value={m.baseline} scale={100} onChange={(v) => setM({ baseline: v })} placeholder="10" />
          </Field>
        )}
        {m.type === 'mean' && (
          <Field label="Typical spread" term="sigma" hint="How much it varies per user, e.g. 3 if most users send 2 to 8.">
            <input inputMode="decimal" value={m.sigma} onChange={(e) => setM({ sigma: e.target.value })} />
          </Field>
        )}
        {m.type === 'quantile' && (
          <Field label="Percentile" term="p95" hint="e.g. 95 for p95.">
            <ScaledInput value={m.quantile} scale={100} onChange={(v) => setM({ quantile: v })} placeholder="95" />
          </Field>
        )}
        {rate ? (
          <Field label="Smallest lift worth detecting (pts)" term="mde"
            hint={plan?.baseline != null && plan.target != null
              ? `Smallest change you'd act on: ${fmtPct(plan.baseline, 0)} → ${fmtPct(plan.target, 0)}.`
              : "Smallest change you'd act on, e.g. 2 for 10% → 12%."}>
            <ScaledInput value={form.mde} scale={100} onChange={(v) => set({ mde: v })} />
          </Field>
        ) : (
          <Field label="Smallest change worth detecting" term="mde" hint="In the metric's own units, e.g. 0.5 messages per user.">
            <input inputMode="decimal" value={form.mde} onChange={(e) => set({ mde: e.target.value })} />
          </Field>
        )}
        {(m.type === 'ratio' || m.type === 'quantile') && (
          <Field label="Planned users" term="sample_size" hint="There's no formula for this kind of metric. Enter how many users you'll run.">
            <input inputMode="numeric" value={form.plannedTotalUnits} onChange={(e) => set({ plannedTotalUnits: e.target.value })} />
          </Field>
        )}
      </div>
      {m.type === 'mean' && !m.sigma.trim() && <Nudge id="designer.mean_spread" tone="info" dismissible={false}>{NUDGE.designerMeanNeedsSpread}</Nudge>}
      <SourceFields m={m} set={setM} label="Primary" />
    </div>
  )
}

function StepMetric({ form, set, creating, plan, daily, setDaily }: {
  form: StudioForm; set: Setter; creating: boolean; plan: PlanOut | null; daily: string; setDaily: (d: string) => void
}): ReactElement {
  return (
    <div className="step-body">
      <Variants form={form} set={set} creating={creating} />
      <PrimaryMetric form={form} set={set} plan={plan} />
      <Field label="Expected users per day" hint="Your traffic estimate, used only to estimate how long this takes.">
        <input inputMode="numeric" value={daily} onChange={(e) => setDaily(e.target.value)} />
      </Field>
    </div>
  )
}

// --- step 3: guardrails, secondaries, advanced -------------------------------------------------

const SUGGESTED: { label: string; g: FormGuardrail }[] = [
  { label: 'Response time (p95)', g: emptyGuardrail({ key: 'latency_p95', type: 'quantile', quantile: '0.95', event: 'ai_response', field: 'latency_ms' }) },
  { label: 'Cost per response', g: emptyGuardrail({ key: 'cost_per_response', type: 'ratio', quantile: '', event: 'ai_response', field: 'cost_usd', denominatorEvent: 'ai_response' }) },
  { label: 'Answer quality', g: emptyGuardrail({ key: 'answer_quality', type: 'ratio', quantile: '', event: 'ai_response', field: 'quality_score', denominatorEvent: 'ai_response', worseDirection: 'decrease' }) },
]

function limitUnit(g: FormGuardrail): string {
  if (g.type === 'proportion') return 'as a fraction (0.01 = 1 pt)'
  return g.field === 'latency_ms' ? 'ms' : g.field === 'cost_usd' ? 'dollars' : 'in its own units'
}

function GuardrailRow({ g, i, onChange, onRemove }: { g: FormGuardrail; i: number; onChange: (g: FormGuardrail) => void; onRemove: () => void }): ReactElement {
  const label = `Guardrail ${i + 1}`
  const set = (p: Partial<FormGuardrail>) => onChange({ ...g, ...p })
  return (
    <div className="item-row" data-guardrail-row={i}>
      <p className="sentence">
        <input aria-label={`${label} name`} value={g.key} onChange={(e) => set({ key: e.target.value })} placeholder="e.g. latency_p95" />
        <span>must not get</span>
        <select aria-label={`${label} worse direction`} value={g.worseDirection} onChange={(e) => set({ worseDirection: e.target.value as FormGuardrail['worseDirection'] })}>
          <option value="increase">higher</option>
          <option value="decrease">lower</option>
        </select>
        <span>by more than</span>
        <input aria-label={`${label} limit`} inputMode="decimal" value={g.maxDegradation} style={{ width: 100 }}
          onChange={(e) => set({ maxDegradation: e.target.value })} placeholder={g.field === 'latency_ms' ? 'e.g. 250' : g.field === 'cost_usd' ? 'e.g. 0.002' : 'e.g. 0.02'} />
        <span className="faint small">{limitUnit(g)}</span>
      </p>
      <button type="button" className="btn ghost small remove" onClick={onRemove}>Remove</button>
      <Details label="Where does this data come from?" hideLabel="Hide data source">
        <div className="form-grid">
          <Field label="What kind of number?">
            <KindSelect label={`${label} kind`} value={g.type} onChange={(type) => set({ type, field: defaultField(type), quantile: type === 'quantile' ? '0.95' : '' })} />
          </Field>
          {g.type === 'quantile' && (
            <Field label="Percentile" hint="e.g. 95 for p95.">
              <ScaledInput aria-label={`${label} percentile`} value={g.quantile} scale={100} onChange={(v) => set({ quantile: v })} />
            </Field>
          )}
          <Field label="Event" hint="Which events feed it.">
            <input aria-label={`${label} event`} value={g.event} onChange={(e) => set({ event: e.target.value })} />
          </Field>
          {g.type !== 'proportion' && (
            <Field label="Field">
              <select aria-label={`${label} field`} value={g.field} onChange={(e) => set({ field: e.target.value as EventField })}>
                {FIELDS.map((f) => <option key={f}>{f}</option>)}
              </select>
            </Field>
          )}
          {g.type === 'ratio' && (
            <Field label="Per event" hint="What it's divided by.">
              <input aria-label={`${label} denominator`} value={g.denominatorEvent} onChange={(e) => set({ denominatorEvent: e.target.value })} />
            </Field>
          )}
        </div>
      </Details>
    </div>
  )
}

function SecondaryRow({ m, i, onChange, onRemove }: { m: FormMetric; i: number; onChange: (m: FormMetric) => void; onRemove: () => void }): ReactElement {
  const label = `Secondary ${i + 1}`
  const set = (p: Partial<FormMetric>) => onChange({ ...m, ...p })
  return (
    <div className="item-row">
      <div className="form-grid">
        <Field label="Name"><input aria-label={`${label} name`} value={m.key} onChange={(e) => set({ key: e.target.value })} placeholder="e.g. tip_clicks" /></Field>
        <Field label="What kind of number?">
          <KindSelect label={`${label} kind`} value={m.type} onChange={(type) => set({ type, field: defaultField(type) })} />
        </Field>
        <Field label="Should it go up or down?">
          <select aria-label={`${label} direction`} value={m.direction} onChange={(e) => set({ direction: e.target.value as FormMetric['direction'] })}>
            <option value="increase">Up is better</option>
            <option value="decrease">Down is better</option>
          </select>
        </Field>
      </div>
      <button type="button" className="btn ghost small remove" onClick={onRemove}>Remove</button>
      <SourceFields m={m} set={set} label={label} />
    </div>
  )
}

function Recommended({ changed, onReset }: { changed: boolean; onReset: () => void }): ReactElement {
  return changed
    ? <span className="tag-changed">Changed from recommended · <button type="button" className="link-btn" onClick={onReset}>Reset</button></span>
    : <span className="badge info">Recommended</span>
}

function Advanced({ form, set, creating }: { form: StudioForm; set: Setter; creating: boolean }): ReactElement {
  return (
    <Details label="Advanced settings" hideLabel="Hide advanced settings">
      <div className="form-grid wide">
        <Field label="False-win rate (%)" term="alpha" hint="5% is standard."
          tag={<Recommended changed={form.alpha !== DEFAULTS.alpha} onReset={() => set({ alpha: DEFAULTS.alpha })} />}>
          <ScaledInput value={form.alpha} scale={100} onChange={(v) => set({ alpha: v })} />
        </Field>
        <Field label="Power (%)" term="power" hint="80% is standard: 1 in 5 real wins of your target size would be missed."
          tag={<Recommended changed={form.power !== DEFAULTS.power} onReset={() => set({ power: DEFAULTS.power })} />}>
          <ScaledInput value={form.power} scale={100} onChange={(v) => set({ power: v })} />
        </Field>
        <Field label="How you'll read results" term={form.analysisMethod === 'sequential' ? 'sequential' : 'fixed_horizon'}
          hint={form.analysisMethod === 'sequential' ? 'Safe to check as data arrives; needs a little more data.' : 'Look once, at the end.'}
          tag={<Recommended changed={form.analysisMethod !== DEFAULTS.analysisMethod} onReset={() => set({ analysisMethod: DEFAULTS.analysisMethod })} />}>
          <select value={form.analysisMethod} onChange={(e) => set({ analysisMethod: e.target.value as StudioForm['analysisMethod'] })}>
            <option value="fixed_horizon">Fixed horizon</option>
            <option value="sequential">Sequential</option>
          </select>
        </Field>
        <Field label="Correction for extra metrics" term={form.multipleComparison === 'holm' ? 'holm' : 'bh'}
          hint={form.multipleComparison === 'holm' ? 'Strict: guards against any lucky fluke among secondary metrics.' : 'Gentler: limits the share of lucky flukes.'}
          tag={<Recommended changed={form.multipleComparison !== DEFAULTS.multipleComparison} onReset={() => set({ multipleComparison: DEFAULTS.multipleComparison })} />}>
          <select value={form.multipleComparison} onChange={(e) => set({ multipleComparison: e.target.value as StudioForm['multipleComparison'] })}>
            <option value="holm">Holm</option>
            <option value="benjamini_hochberg">Benjamini–Hochberg</option>
          </select>
        </Field>
        {creating && (
          <Field label="Experiment key" hint="Made from the name. Lowercase letters, digits and dashes.">
            <input value={form.key} onChange={(e) => set({ key: e.target.value })} placeholder="ai-onboarding-tips" />
          </Field>
        )}
      </div>
      <Field label="Decision rule" hint={form.ruleEdited ? 'Your words. They go in the locked plan.' : 'Written from your choices; edit it to make it yours.'}>
        <textarea value={form.decisionRule} onChange={(e) => set({ decisionRule: e.target.value })} />
      </Field>
    </Details>
  )
}

function StepGuardrails({ form, set, creating, amend = false }: { form: StudioForm; set: Setter; creating: boolean; amend?: boolean }): ReactElement {
  const have = new Set(form.guardrails.map((g) => g.key))
  return (
    <div className="step-body">
      {!amend && <p className="step-lead">What must not get worse?</p>}
      <div className="suggest">
        <span className="small muted">Suggested:</span>
        {SUGGESTED.map((s) => (
          <button key={s.label} type="button" className="chip-btn" disabled={have.has(s.g.key)}
            onClick={() => set({ guardrails: [...form.guardrails, { ...s.g }] })}>
            <PlusIcon width={12} />{s.label}
          </button>
        ))}
        <button type="button" className="chip-btn" onClick={() => set({ guardrails: [...form.guardrails, emptyGuardrail({ key: '' })] })}>
          <PlusIcon width={12} />Other guardrail
        </button>
      </div>
      {form.guardrails.length === 0 && (
        <Nudge id="studio.no_guardrails" tone="info"
          action={<button type="button" className="link-btn" onClick={() => set({ guardrails: [{ ...SUGGESTED[0]!.g }, { ...SUGGESTED[1]!.g }] })}>Add suggested guardrails</button>}>
          {NUDGE.studioNoGuardrails}
        </Nudge>
      )}
      {form.guardrails.map((g, i) => (
        <GuardrailRow key={i} g={g} i={i}
          onChange={(next) => set({ guardrails: form.guardrails.map((x, j) => (j === i ? next : x)) })}
          onRemove={() => set({ guardrails: form.guardrails.filter((_, j) => j !== i) })} />
      ))}
      <div className="sub-section">
        <h3><Term id="secondary_metric">Also watch (optional)</Term></h3>
        {form.secondaries.length === 0 && (
          <p className="hint">Optional. Extra metrics you'd like to watch, like clicks or answer quality. They don't decide the result.</p>
        )}
        {form.secondaries.map((m, i) => (
          <SecondaryRow key={i} m={m} i={i}
            onChange={(next) => set({ secondaries: form.secondaries.map((x, j) => (j === i ? next : x)) })}
            onRemove={() => set({ secondaries: form.secondaries.filter((_, j) => j !== i) })} />
        ))}
        <div>
          <button type="button" className="btn small" onClick={() => set({ secondaries: [...form.secondaries, emptyMetric({ type: 'mean', field: 'value' })] })}>
            <PlusIcon width={13} />Add a metric
          </button>
        </div>
      </div>
      <Advanced form={form} set={set} creating={creating} />
    </div>
  )
}

// --- plan size (the stats engine) ----------------------------------------------------------

interface PlanState {
  plan: PlanOut | null
  error: unknown
  daily: string
  setDaily: (d: string) => void
}

/** Ask the stats engine (POST /plan) for the sample size whenever the plan inputs change. */
function usePlan(form: StudioForm | null): PlanState {
  const [daily, setDaily] = useState('1000')
  const [plan, setPlan] = useState<PlanOut | null>(null)
  const [error, setError] = useState<unknown>(null)
  const payload = form
    ? JSON.stringify({
        variants: toVariants(form),
        // The key doesn't affect sample size; a placeholder keeps the estimate live while it's empty.
        primary_metric: { ...toMetric(form.primary), key: form.primary.key.trim() || 'primary' },
        mde: Number(form.mde),
        alpha: Number(form.alpha),
        power: Number(form.power),
        planned_total_units: toPreRegistration(form).planned_total_units,
        daily_units: daily.trim() ? Number(daily) : null,
      })
    : null
  useEffect(() => {
    if (!payload) return
    let live = true
    const t = setTimeout(() => {
      api.plan(JSON.parse(payload)).then(
        (p) => { if (live) { setPlan(p); setError(null) } },
        (e: unknown) => { if (live) { setPlan(null); setError(e) } },
      )
    }, 250)
    return () => { live = false; clearTimeout(t) }
  }, [payload])
  return { plan, error, daily, setDaily }
}

function PlanBox({ state }: { state: PlanState }): ReactElement {
  const { plan, error, daily } = state
  const perDay = daily.trim() ? Number(daily) : null
  const days = plan?.estimated_days
  return (
    <aside className="card sticky plan-box" aria-label="Plan size">
      <div className="card-body stack" style={{ gap: 12, paddingTop: 16 }}>
        <h2 className="eyebrow"><Term id="sample_size">How big, how long</Term></h2>
        <p className="designer-answer" data-testid="designer-answer">
          {plan ? (
            <>
              You need {plan.method === 'computed' ? '~' : ''}<strong data-testid="designer-total">{fmtInt(plan.total_units)}</strong> users
              {days != null && perDay != null ? (
                <>, about <strong data-testid="designer-days">{fmtInt(days)} {days === 1 ? 'day' : 'days'}</strong> at {fmtInt(perDay)}/day.</>
              ) : '.'}
            </>
          ) : (
            <span className="faint">Fill in the primary metric to size the experiment.</span>
          )}
        </p>
        {plan && days != null && days > 28 && <Nudge id="designer.long" tone="warn" dismissible={false}>{NUDGE.designerLong(fmtInt(days))}</Nudge>}
        {plan && days != null && days < 7 && <Nudge id="designer.short" tone="info" dismissible={false}>{NUDGE.designerShort(fmtInt(days))}</Nudge>}
        {plan && perDay == null && <Nudge id="designer.no_traffic" tone="info" dismissible={false}>{NUDGE.designerNoTraffic}</Nudge>}
        {plan?.method === 'provided' && <p className="small muted">You entered this number: there is no formula for this kind of metric.</p>}
        {plan && (
          <Details label="Per version">
            <table aria-label="Per-variant sample size" className="compact">
              <tbody>
                {Object.entries(plan.per_variant).map(([k, n]) => (
                  <tr key={k}><td className="mono">{k}</td><td className="num">{fmtInt(n)}</td></tr>
                ))}
              </tbody>
            </table>
          </Details>
        )}
        <ErrorBox error={error} />
        <p className="faint small">From the stats engine. Fixed into the plan when you lock it.</p>
      </div>
    </aside>
  )
}

// --- step 4: review -----------------------------------------------------------------------

function pct(weight: string | number): string {
  return fmtPct(Number(weight) / 10000, 0)
}

/** "We'll show 50% of users the treatment and measure purchased. We need ~7,700 users, …" */
export function PlanSummary({ doc, variants, plan, daily }: { doc: PreRegistration; variants: Variant[]; plan: PlanOut | null; daily: number | null }): ReactElement {
  const m = doc.primary_metric
  const name = metricName({ key: m.key || 'the primary metric', type: m.type, quantile: m.quantile })
  const treatments = variants.slice(1)
  const who = treatments.length === 1
    ? <>We'll show <strong>{pct(treatments[0]!.weight)}</strong> of users the <strong>{treatments[0]!.key}</strong></>
    : <>We'll split users across {variants.length} versions ({variants.map((v) => `${v.key} ${pct(v.weight)}`).join(', ')})</>
  const mde = m.type === 'proportion' ? `${Number((doc.mde * 100).toFixed(2))} pts` : String(doc.mde)
  const guards = doc.guardrails.map((g) => metricName({ key: g.metric_key, type: g.type, quantile: g.quantile }))
  return (
    <p className="plan-summary" data-testid="plan-summary">
      {who} and measure <strong>{name}</strong>.{' '}
      {plan && (
        <>We need <strong>{plan.method === 'computed' ? '~' : ''}{fmtInt(plan.total_units)} users</strong>
          {plan.estimated_days != null && daily != null ? <>, about <strong>{fmtInt(plan.estimated_days)} days</strong> at {fmtInt(daily)} a day</> : null}.{' '}</>
      )}
      We'll call it a win if {name} {m.direction === 'increase' ? 'rises' : 'falls'} by at least <strong>{mde}</strong>
      {guards.length > 0 ? <> without <strong>{guards.join(', ')}</strong> getting worse than {guards.length === 1 ? 'its limit' : 'their limits'}</> : null}.
    </p>
  )
}

function describeSource(src: PreRegistration['primary_metric']['source'], key = ''): string {
  if (!src) return key ? `data: ${key} events` : 'data: events with the same name'
  const base = `${src.field && src.field !== 'count' ? `${src.field} of ` : ''}${src.event}${src.field === 'count' || !src.field ? ' events' : ''}`
  return src.denominator ? `${base} per ${src.denominator.event}` : base
}

/** The plan as a readable sheet. With `onEdit`, each section links back to its step. */
function PlanSheet({ doc, variants, onEdit }: { doc: PreRegistration; variants: Variant[]; onEdit?: (step: number) => void }): ReactElement {
  const pm = doc.primary_metric
  const edit = (step: number) => onEdit && (
    <button type="button" className="link-btn edit" onClick={() => onEdit(step)}><EditIcon width={12} />Edit</button>
  )
  const row = (label: ReactNode, body: ReactNode, step: number) => (
    <div className="sheet-row">
      <dt>{label}{edit(step)}</dt>
      <dd>{body}</dd>
    </div>
  )
  return (
    <dl className="plan-sheet">
      {row('Hypothesis', doc.hypothesis || <span className="faint">Not written yet</span>, 0)}
      {row('Versions', variants.map((v) => `${v.key} ${pct(v.weight)}`).join(' · '), 1)}
      {row(<Term id="primary_metric">Primary metric</Term>, (
        <>
          {metricName({ key: pm.key, type: pm.type, quantile: pm.quantile })} ({KIND_LABEL[pm.type].toLowerCase()}) · {pm.direction === 'increase' ? 'up is better' : 'down is better'}
          {' · '}target {pm.type === 'proportion' ? `${fmtSigned(doc.mde * 100)} pts` : fmtSigned(doc.mde)}
          {pm.baseline != null && <> · today {fmtPct(pm.baseline, 1)}</>}
          <div className="faint small">{describeSource(pm.source, pm.key)}</div>
        </>
      ), 1)}
      {row(<Term id="guardrail">Guardrails</Term>, doc.guardrails.length === 0 ? 'None' : doc.guardrails.map((g) => (
        <div key={g.metric_key}>
          {metricName({ key: g.metric_key, type: g.type, quantile: g.quantile })} must not get {g.worse_direction === 'increase' ? 'higher' : 'lower'} by more than {g.max_degradation}
          <span className="faint small"> ({describeSource(g.source, g.metric_key)})</span>
        </div>
      )), 2)}
      {row(<Term id="secondary_metric">Also watching</Term>, doc.secondary_metrics.length === 0 ? 'None' : doc.secondary_metrics.map((m) => (
        <div key={m.key}>{metricName({ key: m.key, type: m.type, quantile: m.quantile })} <span className="faint small">({describeSource(m.source, m.key)})</span></div>
      )), 2)}
      {row('Settings', (
        <>
          {doc.analysis_method === 'sequential' ? 'Sequential' : 'Fixed horizon'} · false-win rate {fmtPct(doc.alpha, 0)} · power {fmtPct(doc.power, 0)}
          {doc.secondary_metrics.length > 0 && <> · {doc.multiple_comparison === 'holm' ? 'Holm' : 'Benjamini–Hochberg'} correction</>}
        </>
      ), 2)}
      {row('Decision rule', doc.decision_rule || <span className="faint">Not written yet</span>, 2)}
    </dl>
  )
}

function OfflineEvals({ exp, writable }: { exp: Experiment; writable: boolean }): ReactElement {
  const { data, reload } = useAsync(() => api.offlineEvals(exp.key), [exp.key])
  const treatments = exp.variants.slice(1).map((v) => v.key)
  const [f, setF] = useState({ variant: treatments[0] ?? '', metric_key: exp.preregistration.document.primary_metric.key, eval_name: '', offline_delta: '', offline_se: '', same_scale: false })
  const [errors, setErrors] = useState<unknown>(null)
  const open = exp.status === 'draft' || exp.status === 'locked'
  return (
    <section className="card" aria-label="Offline evals">
      <div className="card-head">
        <h2><Term id="offline_eval">Offline scores</Term></h2>
        <span className="sub">{open ? 'recorded before launch' : 'closed: the experiment has started'}</span>
      </div>
      {data && data.length > 0 && (
        <div className="table-wrap"><table className="small">
          <thead><tr><th>Eval</th><th>Metric</th><th className="num">Predicted change</th><th className="num">± (SE)</th></tr></thead>
          <tbody>
            {data.map((e: OfflineEval, i) => (
              <tr key={i}><td>{e.eval_name}<div className="faint small">{e.variant} · {e.same_scale ? 'same scale as online' : 'different scale'}</div></td><td className="mono">{e.metric_key}</td>
                <td className="num">{fmtSigned(e.offline_delta)}</td><td className="num">{e.offline_se}</td></tr>
            ))}
          </tbody>
        </table></div>
      )}
      {data && data.length === 0 && (
        <div className="card-body">
          <p className="muted small">No offline scores recorded. Add the eval scores you had before launch to see later whether they predicted real results.</p>
        </div>
      )}
      {open && writable && (
        <form className="card-body stack" style={{ gap: 8, paddingTop: 12, borderTop: '1px solid var(--line)' }}
          onSubmit={(e) => {
            e.preventDefault()
            api.addOfflineEval(exp.key, { ...f, offline_delta: Number(f.offline_delta), offline_se: Number(f.offline_se) })
              .then(() => { setErrors(null); setF({ ...f, eval_name: '', offline_delta: '', offline_se: '' }); reload() }, (err: unknown) => setErrors(err))
          }}>
          <div className="form-grid">
            <Field label="Eval name" hint="e.g. LLM-judge helpfulness set v3"><input value={f.eval_name} onChange={(e) => setF({ ...f, eval_name: e.target.value })} /></Field>
            <Field label="Metric"><input value={f.metric_key} onChange={(e) => setF({ ...f, metric_key: e.target.value })} /></Field>
            {treatments.length > 1 && (
              <Field label="Version"><select value={f.variant} onChange={(e) => setF({ ...f, variant: e.target.value })}>{treatments.map((t) => <option key={t}>{t}</option>)}</select></Field>
            )}
            <Field label="Predicted change" hint="e.g. 0.03"><input inputMode="decimal" value={f.offline_delta} onChange={(e) => setF({ ...f, offline_delta: e.target.value })} /></Field>
            <Field label="Uncertainty (SE)" hint="e.g. 0.01"><input inputMode="decimal" value={f.offline_se} onChange={(e) => setF({ ...f, offline_se: e.target.value })} /></Field>
          </div>
          <label className="check-row"><input type="checkbox" checked={f.same_scale} onChange={(e) => setF({ ...f, same_scale: e.target.checked })} />Same scale as the online metric</label>
          <ErrorBox error={errors} />
          <div><button type="submit" className="btn small"><PlusIcon width={13} />Add offline score</button></div>
        </form>
      )}
    </section>
  )
}

// --- the guided flow --------------------------------------------------------------------------

/** Which steps an API validation error belongs to, from its field path. */
function errorSteps(e: unknown): Set<number> {
  const out = new Set<number>()
  if (!(e instanceof ApiError) || e.status !== 422) return out
  for (const d of e.details) {
    const path = d.split(':')[0] ?? ''
    if (/^(key|name|is_simulated)\b/.test(path) || path.includes('hypothesis')) out.add(0)
    else if (path.startsWith('variants') || /primary_metric|mde|planned_total_units/.test(path)) out.add(1)
    else out.add(2)
  }
  return out
}

function Stepper({ step, setStep, maxStep, errors }: { step: number; setStep: (s: number) => void; maxStep: number; errors: Set<number> }): ReactElement {
  return (
    <ol className="stepper" aria-label="Steps">
      {STEPS.map((label, i) => (
        <li key={label} className={i === step ? 'on' : i < step ? 'done' : ''}>
          <button type="button" aria-current={i === step ? 'step' : undefined} disabled={i > maxStep} onClick={() => setStep(i)}>
            <span className="step-num" aria-hidden="true">{errors.has(i) ? <AlertIcon width={13} /> : i < step ? <CheckIcon width={13} /> : i + 1}</span>
            <span>{label}</span>
            {errors.has(i) && <span className="sr-only"> (needs attention)</span>}
          </button>
        </li>
      ))}
    </ol>
  )
}

function GuidedStudio({ exp, initialStep = 0, onSaved }: { exp: Experiment | null; initialStep?: number; onSaved?: () => void }): ReactElement {
  const creating = exp == null
  const [form, setFormState] = useState<StudioForm>(() => (exp ? formFrom(exp, exp.preregistration.document) : updateForm(newForm(), {})))
  const set: Setter = (patch) => setFormState((f) => updateForm(f, patch))
  const planState = usePlan(form)
  const [step, setStep] = useState(creating ? 0 : Math.min(initialStep, 3))
  const [errors, setErrors] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const mode = useWriteMode()
  const writable = canWrite(mode, exp)
  const sandbox = creating ? mode === 'sandbox' : !!exp.is_sandbox
  const navigate = useNavigate()
  const confirm = useConfirm()
  const badSteps = errorSteps(errors)
  const daily = planState.daily.trim() ? Number(planState.daily) : null

  const fail = (e: unknown) => {
    setErrors(e)
    const steps = errorSteps(e)
    if (steps.size > 0) setStep(Math.min(...steps))
  }
  const save = (): Promise<unknown> => {
    setErrors(null)
    setBusy(true)
    const p: Promise<unknown> = creating
      ? api.createExperiment({ key: form.key.trim(), name: form.name.trim(), variants: toVariants(form), preregistration: toPreRegistration(form), is_simulated: form.isSimulated })
      : api.updateDraft(exp.key, toPreRegistration(form))
    return p.finally(() => setBusy(false))
  }
  const next = () => {
    if (step < 2) { setStep(step + 1); return }
    const missing = missingFields(form)
    if (missing.length > 0) { fail(new ApiError(422, missing[0]!, missing)); return }
    // Leaving step 3 saves the draft, so Review can ask for a design critique.
    save().then(
      (saved) => {
        if (creating) navigate(`${paths.plan((saved as Experiment).key)}?step=4`)
        else { setStep(3); onSaved?.() }
      },
      fail,
    )
  }
  const lock = () => confirm.ask(
    'Lock this plan?',
    <>Once locked, this plan can't be edited, only amended. That keeps results honest. ExperimentLab will record a fingerprint of exactly what you locked.</>,
    'Lock plan',
    () => { save().then(() => api.lock(exp!.key)).then(() => onSaved?.(), fail) },
  )

  return (
    <>
      <div className="page-head">
        <div>
          <PageHeader crumbs={[{ label: 'Experiments', to: paths.experiments }, { label: creating ? 'New experiment' : exp.name }]} simulated={!creating && exp.is_simulated} />
          <h1>{creating ? 'New experiment' : exp.name}</h1>
          <div className="meta">
            {!creating && <StatusPill status={exp.status} />}
            {sandbox && <SandboxBadge />}
            {(form.isSimulated || sandbox) && <SimulatedBadge />}
            <span>Write the plan before any data exists. You can edit it until you lock it.</span>
          </div>
        </div>
      </div>
      {!creating && <ExperimentTabs expKey={exp.key} status={exp.status} />}
      {form.isSimulated && <SimulatedBanner />}
      {creating && mode === 'sandbox' && <div className="note-box sandbox-note" data-sandbox-note style={{ marginBottom: 16 }}>{SANDBOX_NOTE}</div>}
      {!writable && <div className="note-box" style={{ marginBottom: 16 }}>{readOnlyReason(mode)}</div>}
      <Stepper step={step} setStep={setStep} maxStep={creating ? 2 : 3} errors={badSteps} />
      <div className={step === 0 ? 'studio-one' : 'grid-studio'}>
        <section className="card step-card" aria-label={STEPS[step]}>
          <div className="card-body stack" style={{ paddingTop: 18 }}>
            <h2 className="step-title"><span className="faint">Step {step + 1} of 4 · </span>{STEPS[step]}</h2>
            <ErrorBox error={errors} />
            {step === 0 && <StepHypothesis form={form} set={set} creating={creating} />}
            {step === 1 && <StepMetric form={form} set={set} creating={creating} plan={planState.plan} daily={planState.daily} setDaily={planState.setDaily} />}
            {step === 2 && <StepGuardrails form={form} set={set} creating={creating} />}
            {step === 3 && exp && (
              <div className="step-body">
                <PlanSummary doc={toPreRegistration(form)} variants={toVariants(form)} plan={planState.plan} daily={daily} />
                <PlanSheet doc={toPreRegistration(form)} variants={toVariants(form)} onEdit={setStep} />
              </div>
            )}
            <div className="step-foot">
              {step > 0 && <button type="button" className="btn" onClick={() => setStep(step - 1)}>Back</button>}
              <span className="grow" />
              {!creating && step < 3 && (
                <button type="button" className="btn" disabled={busy} onClick={() => { save().then(() => onSaved?.(), fail) }}>Save draft</button>
              )}
              {step < 2 && <button type="button" className="btn primary" onClick={next}>Next</button>}
              {step === 2 && <button type="button" className="btn primary" disabled={busy} onClick={next}>{creating ? 'Save and review' : 'Next: review'}</button>}
              {step === 3 && <button type="button" className="btn primary" disabled={busy} onClick={lock}><LockIcon width={14} />Lock plan</button>}
            </div>
          </div>
        </section>
        {step > 0 && <PlanBox state={planState} />}
      </div>
      {step === 3 && exp && (
        <div className="stack" style={{ marginTop: 16 }}>
          <AnalystPanel expKey={exp.key} job="critique" simulated={exp.is_simulated} canRun
            dailyUnits={Number.isFinite(daily) ? daily : null} />
          <OfflineEvals exp={exp} writable={writable} />
        </div>
      )}
      {confirm.node}
    </>
  )
}

// --- plan page (locked and later) ---------------------------------------------------------

function LockedPanel({ exp }: { exp: Experiment }): ReactElement {
  const pre = exp.preregistration
  return (
    <section className="card" aria-label="Lock record">
      <div className="card-body stack" style={{ paddingTop: 16, gap: 12 }}>
        <div className="lock-banner">
          <LockIcon />
          <div>
            <p className="answer-sm">Plan locked {fmtDate(pre.locked_at)}.</p>
            <p className="muted small">It can't be edited. Changes are dated amendments with a reason, and the original stays visible.</p>
            <p className="small" style={{ marginTop: 4 }}>
              Integrity: <strong data-testid="integrity">{pre.integrity === 'verified' ? 'hash chain verified' : pre.integrity}</strong>
            </p>
          </div>
        </div>
        <div>
          <div className="eyebrow" style={{ marginBottom: 4 }}><Term id="lock_hash">Fingerprint of the locked plan</Term></div>
          <div className="hash" data-testid="prereg-hash">{pre.sha256}</div>
        </div>
        {pre.amendments.length > 0 && (
          <div>
            <div className="eyebrow" style={{ marginBottom: 4 }}>Current fingerprint (after {pre.amendments.length} amendment{pre.amendments.length > 1 ? 's' : ''})</div>
            <div className="hash">{pre.current_sha256}</div>
          </div>
        )}
        {pre.planned_sample_size && (
          <p className="small muted">
            Planned users fixed at lock: <strong className="num">{fmtInt(pre.planned_sample_size.total_units)}</strong>
            {' '}({Object.entries(pre.planned_sample_size.per_variant).map(([k, n]) => `${k} ${fmtInt(n)}`).join(', ')}).
          </p>
        )}
      </div>
    </section>
  )
}

function AmendmentHistory({ exp }: { exp: Experiment }): ReactElement {
  const pre = exp.preregistration
  return (
    <section className="card" aria-label="Amendment history">
      <div className="card-head">
        <h2>History</h2>
        <span className="sub"><Term id="amendment">append-only</Term></span>
      </div>
      <div className="card-body">
        <ol className="timeline">
          <li className="origin">
            <div className="small"><strong>Locked</strong> <span className="faint">{fmtDate(pre.locked_at)}</span></div>
            <div className="mono faint">{pre.sha256?.slice(0, 24)}…</div>
          </li>
          {pre.amendments.map((a) => (
            <li key={a.seq} data-amendment={a.seq}>
              <div className="small"><strong>Amendment #{a.seq}</strong> <span className="faint">{fmtDate(a.created_at)}</span></div>
              <div style={{ margin: '2px 0' }}>{a.reason}</div>
              <div className="mono faint">{a.sha256.slice(0, 24)}… ← {a.previous_sha256.slice(0, 10)}…</div>
            </li>
          ))}
        </ol>
        {pre.amendments.length === 0 && <p className="faint small" style={{ marginTop: 10 }}>No amendments.</p>}
      </div>
    </section>
  )
}

function PlanPage({ exp, reload }: { exp: Experiment; reload: () => void }): ReactElement {
  const [form, setFormState] = useState<StudioForm>(() => formFrom(exp, exp.preregistration.document))
  const set: Setter = (patch) => setFormState((f) => updateForm(f, patch))
  const [amending, setAmending] = useState(false)
  const [reason, setReason] = useState('')
  const [errors, setErrors] = useState<unknown>(null)
  const [notice, setNotice] = useState('')
  const mode = useWriteMode()
  const writable = canWrite(mode, exp)
  const confirm = useConfirm()
  const started = exp.status === 'running' || exp.status === 'stopped' || exp.status === 'concluded'

  const run = (p: Promise<unknown>, done: string) => {
    setErrors(null)
    p.then(() => { setNotice(done); setAmending(false); setReason(''); reload() }, (e: unknown) => setErrors(e))
  }

  return (
    <>
      <div className="page-head">
        <div>
          <PageHeader crumbs={[{ label: 'Experiments', to: paths.experiments }, { label: exp.name }]} simulated={exp.is_simulated} />
          <h1>{exp.name}</h1>
          <div className="meta">
            <StatusPill status={exp.status} />
            {exp.is_sandbox && <SandboxBadge />}
            {exp.is_simulated && <SimulatedBadge />}
            {exp.preregistration.amendments.length > 0 && <span className="badge outline">Amended</span>}
          </div>
        </div>
        <div className="row">
          {writable && !amending && (exp.status === 'locked' || exp.status === 'running') && (
            <button type="button" className="btn" onClick={() => { setFormState(formFrom(exp, exp.preregistration.document)); setAmending(true) }}>Amend plan</button>
          )}
          {writable && exp.status === 'running' && (
            <button type="button" className="btn danger" onClick={() => confirm.ask('Stop the experiment?', 'Stopping is final; no new events are accepted.', 'Stop', () => run(api.stop(exp.key), 'Experiment stopped.'))}>Stop</button>
          )}
          {writable && exp.status === 'locked' && (
            <button type="button" className="btn primary"
              onClick={() => confirm.ask('Start the experiment?', "Users start being assigned and events are accepted. You can't add offline scores after this.", 'Start experiment', () => run(api.start(exp.key), 'Experiment started.'))}>
              Start experiment
            </button>
          )}
          {started && <Link to={paths.results(exp.key)} className="btn primary">View results</Link>}
        </div>
      </div>
      <ExperimentTabs expKey={exp.key} status={exp.status} />
      {exp.is_simulated && <SimulatedBanner />}
      {!writable && <div className="note-box" style={{ marginBottom: 16 }}>{readOnlyReason(mode)}</div>}
      <div className="stack" style={{ marginBottom: errors != null || notice ? 16 : 0 }}>
        <ErrorBox error={errors} />
        {notice && errors == null && <div className="note-box" role="status">{notice}</div>}
      </div>
      <div className="grid-studio">
        <div className="stack">
          <LockedPanel exp={exp} />
          {amending ? (
            <section className="card" aria-label="Amendment">
              <div className="card-head"><h2><Term id="amendment">Amend the plan</Term></h2><span className="sub">added to the history, never edited in place</span></div>
              <div className="card-body stack" style={{ gap: 14 }}>
                <StepHypothesis form={form} set={set} creating={false} amend />
                <PrimaryMetric form={form} set={set} plan={null} />
                <StepGuardrails form={form} set={set} creating={false} amend />
                <Field label="Why does the plan need to change? (required)" hint="e.g. Infra confirmed +300 ms at p95 is acceptable.">
                  <textarea value={reason} onChange={(e) => setReason(e.target.value)} />
                </Field>
                <div className="row">
                  <button type="button" className="btn" onClick={() => { setAmending(false); setFormState(formFrom(exp, exp.preregistration.document)) }}>Cancel</button>
                  <button type="button" className="btn primary" disabled={!reason.trim()}
                    onClick={() => run(api.amend(exp.key, reason.trim(), toPreRegistration(form)), 'Amendment recorded.')}>Record amendment</button>
                </div>
              </div>
            </section>
          ) : (
            <section className="card" aria-label="Pre-registration document">
              <div className="card-head">
                <h2><Term id="preregistration">The plan</Term>{exp.preregistration.amendments.length > 0 && ` (as amended, #${exp.preregistration.amendments.length})`}</h2>
                <span className="sub">read-only</span>
              </div>
              <div className="card-body"><PlanSheet doc={exp.preregistration.document} variants={exp.variants} /></div>
            </section>
          )}
        </div>
        <div className="stack">
          <AmendmentHistory exp={exp} />
        </div>
      </div>
      <div className="stack" style={{ marginTop: 16 }}>
        <AnalystPanel expKey={exp.key} job="critique" simulated={exp.is_simulated} canRun={!started} />
        <OfflineEvals exp={exp} writable={writable} />
      </div>
      {confirm.node}
    </>
  )
}

// --- routes ---------------------------------------------------------------------------------

export function Studio(): ReactElement {
  const { key } = useParams()
  return key ? <ExistingStudio key={key} expKey={key} /> : <GuidedStudio exp={null} />
}

function ExistingStudio({ expKey }: { expKey: string }): ReactElement {
  const { data: exp, error, loading, slow, reload } = useAsync(() => api.getExperiment(expKey), [expKey])
  const [params] = useSearchParams()
  if (loading && !exp) return <Loading label="Loading the plan…" slow={slow} />
  if (error || !exp) return <ErrorBox error={error ?? new Error('Not found')} onRetry={reload} what="this experiment" scope="experiment" />
  return exp.preregistration.status === 'draft'
    ? <GuidedStudio exp={exp} initialStep={Math.max(0, Number(params.get('step') ?? 1) - 1)} onSaved={reload} />
    : <PlanPage exp={exp} reload={reload} />
}
