import { useEffect, useRef, useState, type ReactElement, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api/client'
import type { EventField, Experiment, MetricType, OfflineEval, PlanOut, PreRegistration } from '../api/types'
import { SimulatedBadge, SimulatedBanner, StatusPill } from '../components/Badges'
import { LockIcon, PlusIcon } from '../components/icons'
import { useAdminToken } from '../components/Layout'
import { ErrorBox } from '../components/ErrorBox'
import { Field } from '../components/Field'
import { fmtDate, fmtInt, fmtPct, fmtSigned } from '../format'
import { useAsync } from '../useAsync'
import { AnalystPanel } from '../components/AnalystPanel'
import {
  emptyGuardrail,
  emptyMetric,
  formFrom,
  newForm,
  toMetric,
  toPreRegistration,
  toVariants,
  type FormGuardrail,
  type FormMetric,
  type StudioForm,
} from './studioForm'

const TYPES: MetricType[] = ['proportion', 'mean', 'ratio', 'quantile']
const FIELDS: EventField[] = ['count', 'value', 'latency_ms', 'cost_usd', 'quality_score']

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

// --- metric editors -------------------------------------------------------------------

function MetricFields({
  m,
  onChange,
  disabled,
  kind,
  label,
}: {
  m: FormMetric
  onChange: (m: FormMetric) => void
  disabled?: boolean
  kind: 'primary' | 'secondary'
  label: string
}): ReactElement {
  const set = (patch: Partial<FormMetric>) => onChange({ ...m, ...patch })
  return (
    <>
      <Field label="Key"><input aria-label={`${label} key`} value={m.key} disabled={disabled} onChange={(e) => set({ key: e.target.value })} placeholder="e.g. signup" /></Field>
      <Field label="Type">
        <select aria-label={`${label} type`} value={m.type} disabled={disabled}
          onChange={(e) => {
            const type = e.target.value as MetricType
            set({ type, field: type === 'quantile' ? 'latency_ms' : type === 'mean' ? 'value' : 'count' })
          }}>
          {TYPES.map((t) => <option key={t}>{t}</option>)}
        </select>
      </Field>
      <Field label="Expected direction">
        <select aria-label={`${label} direction`} value={m.direction} disabled={disabled} onChange={(e) => set({ direction: e.target.value as FormMetric['direction'] })}>
          <option>increase</option><option>decrease</option>
        </select>
      </Field>
      {m.type === 'proportion' && kind === 'primary' && (
        <Field label="Baseline rate" hint="today's rate, e.g. 0.10 = 10%">
          <input aria-label={`${label} baseline`} inputMode="decimal" value={m.baseline} disabled={disabled} onChange={(e) => set({ baseline: e.target.value })} placeholder="0.10" />
        </Field>
      )}
      {m.type === 'mean' && kind === 'primary' && (
        <Field label="Std. deviation" hint="spread per user, from past data">
          <input aria-label={`${label} sigma`} inputMode="decimal" value={m.sigma} disabled={disabled} onChange={(e) => set({ sigma: e.target.value })} />
        </Field>
      )}
      {m.type === 'quantile' && (
        <Field label="Quantile" hint="0.95 = p95">
          <input aria-label={`${label} quantile`} inputMode="decimal" value={m.quantile} disabled={disabled} onChange={(e) => set({ quantile: e.target.value })} placeholder="0.95" />
        </Field>
      )}
      <SourceFields m={m} set={set} disabled={disabled} label={label} />
    </>
  )
}

function SourceFields({
  m,
  set,
  disabled,
  label,
}: {
  m: Pick<FormMetric, 'type' | 'event' | 'field' | 'denominatorEvent'>
  set: (p: Partial<FormMetric>) => void
  disabled?: boolean
  label: string
}): ReactElement {
  return (
    <>
      <Field label="Event" hint="which events feed it">
        <input aria-label={`${label} event`} value={m.event} disabled={disabled} onChange={(e) => set({ event: e.target.value })} placeholder="defaults to key" />
      </Field>
      {m.type !== 'proportion' && (
        <Field label="Field">
          <select aria-label={`${label} field`} value={m.field} disabled={disabled} onChange={(e) => set({ field: e.target.value as EventField })}>
            {FIELDS.map((f) => <option key={f}>{f}</option>)}
          </select>
        </Field>
      )}
      {m.type === 'ratio' && (
        <Field label="Per event" hint="the denominator">
          <input aria-label={`${label} denominator`} value={m.denominatorEvent} disabled={disabled} onChange={(e) => set({ denominatorEvent: e.target.value })} placeholder="ai_response" />
        </Field>
      )}
    </>
  )
}

function GuardrailFields({
  g,
  onChange,
  disabled,
  label,
}: {
  g: FormGuardrail
  onChange: (g: FormGuardrail) => void
  disabled?: boolean
  label: string
}): ReactElement {
  const set = (patch: Partial<FormGuardrail>) => onChange({ ...g, ...patch })
  return (
    <>
      <Field label="Key"><input aria-label={`${label} key`} value={g.key} disabled={disabled} onChange={(e) => set({ key: e.target.value })} placeholder="latency_p95" /></Field>
      <Field label="Type">
        <select aria-label={`${label} type`} value={g.type} disabled={disabled} onChange={(e) => set({ type: e.target.value as MetricType })}>
          {TYPES.map((t) => <option key={t}>{t}</option>)}
        </select>
      </Field>
      <Field label="Worse if it">
        <select aria-label={`${label} worse direction`} value={g.worseDirection} disabled={disabled} onChange={(e) => set({ worseDirection: e.target.value as FormGuardrail['worseDirection'] })}>
          <option>increase</option><option>decrease</option>
        </select>
      </Field>
      <Field label="Max degradation" hint="in the metric's own units">
        <input aria-label={`${label} max degradation`} inputMode="decimal" value={g.maxDegradation} disabled={disabled} onChange={(e) => set({ maxDegradation: e.target.value })} placeholder="e.g. 200" />
      </Field>
      {g.type === 'quantile' && (
        <Field label="Quantile" hint="0.95 = p95">
          <input aria-label={`${label} quantile`} inputMode="decimal" value={g.quantile} disabled={disabled} onChange={(e) => set({ quantile: e.target.value })} />
        </Field>
      )}
      <SourceFields m={g} set={set as (p: Partial<FormMetric>) => void} disabled={disabled} label={label} />
    </>
  )
}

// --- plain-English helpers --------------------------------------------------------------
// They restate the form's own inputs; the one derived number (baseline → target rate)
// comes from the API's plan.

function pctOf(s: string): string | null {
  const x = Number(s)
  return s.trim() && Number.isFinite(x) ? fmtPct(x, x * 100 < 1 ? 1 : 0) : null
}

function mdeHint(form: StudioForm, plan: PlanOut | null): string {
  const mde = form.mde.trim() || '–'
  const what = form.primary.direction === 'increase' ? 'lift' : 'drop'
  if (plan?.baseline != null && plan.target != null) {
    return `${mde}: smallest ${what} worth detecting, ${fmtPct(plan.baseline, 0)} → ${fmtPct(plan.target, 0)}`
  }
  return `${mde}: smallest ${what} worth detecting, in the metric's units`
}

function alphaHint(alpha: string): string {
  const p = pctOf(alpha)
  return p ? `${p} chance of calling a win when there is no real effect` : 'false-positive rate'
}

function powerHint(power: string): string {
  const p = pctOf(power)
  return p ? `${p} chance of detecting the MDE if it's real` : 'chance of detecting a real effect'
}

const ANALYSIS_HINT = {
  fixed_horizon: 'read results once, at the planned sample size',
  sequential: 'valid whenever you look (mSPRT), at some cost in power',
} as const

const CORRECTION_HINT = {
  holm: 'guards against any false positive among secondaries',
  benjamini_hochberg: 'caps the share of false positives among secondaries; less strict',
} as const

// --- the pre-registration form --------------------------------------------------------

function PreRegForm({
  form,
  setForm,
  creating,
  plan,
}: {
  form: StudioForm
  setForm: (f: StudioForm) => void
  creating: boolean
  plan: PlanOut | null
}): ReactElement {
  const set = (patch: Partial<StudioForm>) => setForm({ ...form, ...patch })
  const ratioOrQuantile = form.primary.type === 'ratio' || form.primary.type === 'quantile'
  return (
    <div className="card" aria-label="Pre-registration form">
      <section className="form-section">
        <h3>Hypothesis</h3>
        <textarea aria-label="Hypothesis" value={form.hypothesis} onChange={(e) => set({ hypothesis: e.target.value })}
          placeholder="What will change, for whom, and why?" />
      </section>
      {creating && (
        <section className="form-section">
          <h3>Experiment</h3>
          <div className="form-grid wide">
            <Field label="Name"><input aria-label="Name" value={form.name} onChange={(e) => set({ name: e.target.value })} placeholder="AI-written hero copy" /></Field>
            <Field label="Key" hint="lowercase letters, digits and dashes">
              <input aria-label="Experiment key" value={form.key} onChange={(e) => set({ key: e.target.value })} placeholder="hero-copy-v2" />
            </Field>
          </div>
          <label className="check-row">
            <input type="checkbox" checked={form.isSimulated} onChange={(e) => set({ isSimulated: e.target.checked })} />
            Simulated experiment (its data and results will be labeled "Simulated")
          </label>
          <div>
            <div className="small muted" style={{ marginBottom: 6 }}>Variants: the first is the control. Weights are out of 10,000.</div>
            <div className="stack" style={{ gap: 6 }}>
              {form.variants.map((v, i) => (
                <div key={i} className="row">
                  <input aria-label={`Variant ${i + 1} key`} value={v.key} style={{ width: 160 }}
                    onChange={(e) => set({ variants: form.variants.map((x, j) => (j === i ? { ...x, key: e.target.value } : x)) })} />
                  <input aria-label={`Variant ${i + 1} weight`} value={v.weight} inputMode="numeric" style={{ width: 90 }}
                    onChange={(e) => set({ variants: form.variants.map((x, j) => (j === i ? { ...x, weight: e.target.value } : x)) })} />
                  <span className="faint small">{i === 0 ? 'control' : 'treatment'}</span>
                  {i > 1 && <button type="button" className="btn ghost small" onClick={() => set({ variants: form.variants.filter((_, j) => j !== i) })}>Remove</button>}
                </div>
              ))}
              <div><button type="button" className="btn small" onClick={() => set({ variants: [...form.variants, { key: `treatment_${form.variants.length}`, weight: '0' }] })}><PlusIcon width={13} />Variant</button></div>
            </div>
          </div>
        </section>
      )}
      <section className="form-section">
        <h3>Primary metric (exactly one)</h3>
        <div className="metric-row">
          <MetricFields m={form.primary} kind="primary" label="Primary" onChange={(primary) => set({ primary })} />
        </div>
        <div className="form-grid wide">
          <Field label="MDE" hint={mdeHint(form, plan)}>
            <input aria-label="MDE" inputMode="decimal" value={form.mde} onChange={(e) => set({ mde: e.target.value })} />
          </Field>
          <Field label="Alpha" hint={alphaHint(form.alpha)}>
            <input aria-label="Alpha" inputMode="decimal" value={form.alpha} onChange={(e) => set({ alpha: e.target.value })} />
          </Field>
          <Field label="Power" hint={powerHint(form.power)}>
            <input aria-label="Power" inputMode="decimal" value={form.power} onChange={(e) => set({ power: e.target.value })} />
          </Field>
          <Field label="Analysis" hint={ANALYSIS_HINT[form.analysisMethod]}>
            <select aria-label="Analysis method" value={form.analysisMethod} onChange={(e) => set({ analysisMethod: e.target.value as StudioForm['analysisMethod'] })}>
              <option value="fixed_horizon">Fixed horizon</option>
              <option value="sequential">Sequential (mSPRT)</option>
            </select>
          </Field>
          {ratioOrQuantile && (
            <Field label="Planned total units" hint={`no closed-form sample size for ${form.primary.type} metrics`}>
              <input aria-label="Planned total units" inputMode="numeric" value={form.plannedTotalUnits} onChange={(e) => set({ plannedTotalUnits: e.target.value })} />
            </Field>
          )}
        </div>
      </section>
      <section className="form-section">
        <div className="spread">
          <h3>Secondary metrics</h3>
          <button type="button" className="btn small" onClick={() => set({ secondaries: [...form.secondaries, emptyMetric({ type: 'mean', field: 'value' })] })}><PlusIcon width={13} />Secondary</button>
        </div>
        <div className="form-grid wide">
          <Field label="Correction" hint={CORRECTION_HINT[form.multipleComparison]}>
            <select aria-label="Multiple comparison correction" value={form.multipleComparison} onChange={(e) => set({ multipleComparison: e.target.value as StudioForm['multipleComparison'] })}>
              <option value="holm">Holm</option>
              <option value="benjamini_hochberg">Benjamini–Hochberg</option>
            </select>
          </Field>
        </div>
        {form.secondaries.length === 0 && <p className="faint small">None.</p>}
        {form.secondaries.map((m, i) => (
          <div className="metric-row" key={i}>
            <MetricFields m={m} kind="secondary" label={`Secondary ${i + 1}`}
              onChange={(next) => set({ secondaries: form.secondaries.map((x, j) => (j === i ? next : x)) })} />
            <button type="button" className="btn ghost small remove" onClick={() => set({ secondaries: form.secondaries.filter((_, j) => j !== i) })}>Remove</button>
          </div>
        ))}
      </section>
      <section className="form-section">
        <div className="spread">
          <h3>Guardrails</h3>
          <button type="button" className="btn small" onClick={() => set({ guardrails: [...form.guardrails, emptyGuardrail()] })}><PlusIcon width={13} />Guardrail</button>
        </div>
        {form.guardrails.length === 0 && <p className="faint small">None. Add latency, cost or quality guardrails that must not get worse.</p>}
        {form.guardrails.map((g, i) => (
          <div className="metric-row" key={i}>
            <GuardrailFields g={g} label={`Guardrail ${i + 1}`}
              onChange={(next) => set({ guardrails: form.guardrails.map((x, j) => (j === i ? next : x)) })} />
            <button type="button" className="btn ghost small remove" onClick={() => set({ guardrails: form.guardrails.filter((_, j) => j !== i) })}>Remove</button>
          </div>
        ))}
      </section>
      <section className="form-section">
        <h3>Decision rule</h3>
        <textarea aria-label="Decision rule" value={form.decisionRule} onChange={(e) => set({ decisionRule: e.target.value })}
          placeholder="What result means launch, iterate or kill?" />
      </section>
    </div>
  )
}

// --- Designer -------------------------------------------------------------------------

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
        // The key doesn't affect sample size; a placeholder keeps the Designer live while it's empty.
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

function Designer({ state }: { state: PlanState }): ReactElement {
  const { plan, error, daily, setDaily } = state
  const perDay = daily.trim() ? Number(daily) : null
  return (
    <aside className="card sticky" aria-label="Designer">
      <div className="card-head">
        <h2>Designer</h2>
        <span className="sub">from the stats engine</span>
      </div>
      <div className="card-body stack" style={{ gap: 14 }}>
        <p className="designer-answer" data-testid="designer-answer">
          {plan ? (
            <>
              You need {plan.method === 'computed' ? '~' : ''}<strong data-testid="designer-total">{fmtInt(plan.total_units)}</strong> users
              {plan.estimated_days != null && perDay != null ? (
                <>, about <strong data-testid="designer-days">{fmtInt(plan.estimated_days)} {plan.estimated_days === 1 ? 'day' : 'days'}</strong> at {fmtInt(perDay)}/day.</>
              ) : '.'}
            </>
          ) : (
            <span className="faint">Fill in the primary metric to size the experiment.</span>
          )}
        </p>
        {plan?.method === 'provided' && <p className="small muted">Stated in the plan: there is no closed-form sample size for this metric type.</p>}
        {plan && (
          <table aria-label="Per-variant sample size" className="compact">
            <tbody>
              {Object.entries(plan.per_variant).map(([k, n]) => (
                <tr key={k}><td className="mono">{k}{k === plan.control_variant && k !== 'control' && <span className="role"> (control)</span>}</td><td className="num">{fmtInt(n)}</td></tr>
              ))}
            </tbody>
          </table>
        )}
        <Field label="Expected users per day" hint="your traffic estimate, for the duration">
          <input aria-label="Expected units per day" inputMode="numeric" value={daily} onChange={(e) => setDaily(e.target.value)} />
        </Field>
        <ErrorBox error={error} />
        <p className="faint small">Normal-approximation power analysis for the primary metric (D-007, D-012). The planned size is fixed into the document when you lock it.</p>
      </div>
    </aside>
  )
}

// --- locked view ----------------------------------------------------------------------

function MetricLine({ label, children }: { label: string; children: ReactNode }): ReactElement {
  return (<><dt>{label}</dt><dd>{children}</dd></>)
}

function describeSource(src: PreRegistration['primary_metric']['source']): string {
  if (!src) return 'default source'
  const base = `${src.field && src.field !== 'count' ? `${src.field} of ` : ''}${src.event}${src.field === 'count' || !src.field ? ' events' : ''}`
  return src.denominator ? `${base} per ${src.denominator.event}` : base
}

function DocumentView({ doc }: { doc: PreRegistration }): ReactElement {
  const pm = doc.primary_metric
  return (
    <dl className="doc-view">
      <MetricLine label="Hypothesis">{doc.hypothesis}</MetricLine>
      <MetricLine label="Primary metric">
        <span className="mono">{pm.key}</span> · {pm.type} · expected to {pm.direction} · MDE {fmtSigned(doc.mde)}
        {pm.baseline != null && <> · baseline {pm.baseline}</>}
        <div className="faint small">{describeSource(pm.source)}</div>
      </MetricLine>
      <MetricLine label="Secondary metrics">
        {doc.secondary_metrics.length === 0 ? 'None' : doc.secondary_metrics.map((m) => (
          <div key={m.key}><span className="mono">{m.key}</span> · {m.type} · {m.direction} <span className="faint small">({describeSource(m.source)})</span></div>
        ))}
        {doc.secondary_metrics.length > 0 && <div className="faint small">Corrected with {doc.multiple_comparison.replace('_', '-')}</div>}
      </MetricLine>
      <MetricLine label="Guardrails">
        {doc.guardrails.length === 0 ? 'None' : doc.guardrails.map((g) => (
          <div key={g.metric_key}>
            <span className="mono">{g.metric_key}</span>{g.quantile != null && ` (p${Math.round(g.quantile * 100)})`} · must not {g.worse_direction} by more than {g.max_degradation}
            <span className="faint small"> ({describeSource(g.source)})</span>
          </div>
        ))}
      </MetricLine>
      <MetricLine label="Analysis">
        {doc.analysis_method === 'sequential' ? 'Sequential (mSPRT, always valid)' : 'Fixed horizon'} · alpha {doc.alpha} · power {doc.power}
      </MetricLine>
      <MetricLine label="Decision rule">{doc.decision_rule}</MetricLine>
    </dl>
  )
}

function LockedPanel({ exp }: { exp: Experiment }): ReactElement {
  const pre = exp.preregistration
  return (
    <section className="card" aria-label="Lock record">
      <div className="card-body stack" style={{ paddingTop: 16, gap: 12 }}>
        <div className="lock-banner">
          <LockIcon />
          <div>
            <strong>Pre-registration locked.</strong>{' '}
            <span className="muted">Read-only since {fmtDate(pre.locked_at)}. Changes are append-only amendments, each chained to the previous hash.</span>
            <div className="small" style={{ marginTop: 4 }}>
              Integrity: <strong data-testid="integrity">{pre.integrity === 'verified' ? 'hash chain verified' : pre.integrity}</strong>
            </div>
          </div>
        </div>
        <div>
          <div className="tile-label" style={{ marginBottom: 4 }}>SHA-256 of the locked document</div>
          <div className="hash" data-testid="prereg-hash">{pre.sha256}</div>
        </div>
        {pre.amendments.length > 0 && (
          <div>
            <div className="tile-label" style={{ marginBottom: 4 }}>Current hash (after {pre.amendments.length} amendment{pre.amendments.length > 1 ? 's' : ''})</div>
            <div className="hash">{pre.current_sha256}</div>
          </div>
        )}
        {pre.planned_sample_size && (
          <div className="small muted">
            Planned sample size fixed at lock: <strong className="num">{fmtInt(pre.planned_sample_size.total_units)}</strong> units
            ({Object.entries(pre.planned_sample_size.per_variant).map(([k, n]) => `${k} ${fmtInt(n)}`).join(', ')}).
          </div>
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
        <span className="sub">append-only</span>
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

function OfflineEvals({ exp, writable }: { exp: Experiment; writable: boolean }): ReactElement {
  const { data, reload } = useAsync(() => api.offlineEvals(exp.key), [exp.key])
  const treatments = exp.variants.slice(1).map((v) => v.key)
  const [f, setF] = useState({ variant: treatments[0] ?? '', metric_key: exp.preregistration.document.primary_metric.key, eval_name: '', offline_delta: '', offline_se: '', same_scale: false })
  const [errors, setErrors] = useState<unknown>(null)
  const open = exp.status === 'draft' || exp.status === 'locked'
  return (
    <section className="card" aria-label="Offline evals">
      <div className="card-head">
        <h2>Offline evals</h2>
        <span className="sub">{open ? 'recorded before launch' : 'closed: the experiment has started'}</span>
      </div>
      {data && data.length > 0 && (
        <div className="table-wrap"><table className="small">
          <thead><tr><th>Eval</th><th>Metric</th><th className="num">Predicted Δ</th><th className="num">SE</th></tr></thead>
          <tbody>
            {data.map((e: OfflineEval, i) => (
              <tr key={i}><td>{e.eval_name}<div className="faint small">{e.variant} · {e.same_scale ? 'same scale as online' : 'different scale'}</div></td><td className="mono">{e.metric_key}</td>
                <td className="num">{fmtSigned(e.offline_delta)}</td><td className="num">{e.offline_se}</td></tr>
            ))}
          </tbody>
        </table></div>
      )}
      {data && data.length === 0 && <div className="card-body"><p className="faint small">None recorded.</p></div>}
      {open && writable && (
        <form className="card-body stack" style={{ gap: 8, paddingTop: 12, borderTop: '1px solid var(--line)' }}
          onSubmit={(e) => {
            e.preventDefault()
            api.addOfflineEval(exp.key, { ...f, offline_delta: Number(f.offline_delta), offline_se: Number(f.offline_se) })
              .then(() => { setErrors(null); setF({ ...f, eval_name: '', offline_delta: '', offline_se: '' }); reload() }, (err: unknown) => setErrors(err))
          }}>
          <div className="form-grid">
            <label className="field">Eval name<input aria-label="Eval name" value={f.eval_name} onChange={(e) => setF({ ...f, eval_name: e.target.value })} /></label>
            <label className="field">Metric<input aria-label="Eval metric" value={f.metric_key} onChange={(e) => setF({ ...f, metric_key: e.target.value })} /></label>
            {treatments.length > 1 && (
              <label className="field">Variant<select value={f.variant} onChange={(e) => setF({ ...f, variant: e.target.value })}>{treatments.map((t) => <option key={t}>{t}</option>)}</select></label>
            )}
            <label className="field">Predicted Δ<input aria-label="Predicted delta" inputMode="decimal" value={f.offline_delta} onChange={(e) => setF({ ...f, offline_delta: e.target.value })} /></label>
            <label className="field">SE<input aria-label="Predicted SE" inputMode="decimal" value={f.offline_se} onChange={(e) => setF({ ...f, offline_se: e.target.value })} /></label>
          </div>
          <label className="check-row"><input type="checkbox" checked={f.same_scale} onChange={(e) => setF({ ...f, same_scale: e.target.checked })} />Same scale as the online metric</label>
          <ErrorBox error={errors} />
          <div><button type="submit" className="btn small">Add offline eval</button></div>
        </form>
      )}
    </section>
  )
}

// --- page -----------------------------------------------------------------------------

export function Studio(): ReactElement {
  const { key } = useParams()
  return key ? <ExistingStudio key={key} expKey={key} /> : <NewStudio />
}

function NewStudio(): ReactElement {
  const [form, setForm] = useState<StudioForm>(newForm)
  const planState = usePlan(form)
  const [errors, setErrors] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const navigate = useNavigate()
  return (
    <>
      <div className="page-head">
        <div>
          <div className="crumbs"><Link to="/">Experiments</Link> / new</div>
          <h1>Experiment Studio</h1>
          <div className="meta">Write the plan before any data exists. You can edit the draft until you lock it.</div>
        </div>
        <button type="button" className="btn primary" disabled={busy}
          onClick={() => {
            setBusy(true)
            api.createExperiment({ key: form.key.trim(), name: form.name.trim(), variants: toVariants(form), preregistration: toPreRegistration(form), is_simulated: form.isSimulated })
              .then((exp) => navigate(`/experiments/${exp.key}`), (e: unknown) => setErrors(e))
              .finally(() => setBusy(false))
          }}>
          Create draft
        </button>
      </div>
      {form.isSimulated && <SimulatedBanner />}
      <div className="stack" style={{ marginBottom: 16 }}><ErrorBox error={errors} /></div>
      <div className="grid-studio">
        <PreRegForm form={form} setForm={setForm} creating plan={planState.plan} />
        <Designer state={planState} />
      </div>
    </>
  )
}

function ExistingStudio({ expKey }: { expKey: string }): ReactElement {
  const { data: exp, error, loading, reload } = useAsync(() => api.getExperiment(expKey), [expKey])
  const [form, setForm] = useState<StudioForm | null>(null)
  const planState = usePlan(form)
  const [amending, setAmending] = useState(false)
  const [reason, setReason] = useState('')
  const [errors, setErrors] = useState<unknown>(null)
  const [notice, setNotice] = useState('')
  const token = useAdminToken()
  const confirm = useConfirm()

  useEffect(() => {
    if (exp) setForm(formFrom(exp, exp.preregistration.document))
  }, [exp])

  if (loading && !exp) return <div className="loading">Loading…</div>
  if (error || !exp || !form) return <ErrorBox error={error ?? new Error('Not found')} />

  const run = (p: Promise<unknown>, done: string) => {
    setErrors(null)
    p.then(() => { setNotice(done); setAmending(false); setReason(''); reload() }, (e: unknown) => setErrors(e))
  }
  const locked = exp.preregistration.status === 'locked'
  const started = exp.status === 'running' || exp.status === 'stopped' || exp.status === 'concluded'
  const daily = planState.daily.trim() ? Number(planState.daily) : null
  const critique = (
    <AnalystPanel expKey={exp.key} job="critique" simulated={exp.is_simulated} canRun={!started}
      dailyUnits={Number.isFinite(daily) ? daily : null} />
  )

  return (
    <>
      <div className="page-head">
        <div>
          <div className="crumbs"><Link to="/">Experiments</Link> / {exp.key}</div>
          <h1>{exp.name}</h1>
          <div className="meta">
            <StatusPill status={exp.status} />
            {exp.is_simulated && <SimulatedBadge />}
            <span className="mono">{exp.variants.map((v) => `${v.key} ${v.weight}`).join(' · ')}</span>
          </div>
        </div>
        <div className="row">
          {started && <Link to={`/experiments/${exp.key}/results`} className="btn">Results</Link>}
          {!locked && (
            <>
              <button type="button" className="btn" onClick={() => run(api.updateDraft(exp.key, toPreRegistration(form)), 'Draft saved.')}>Save draft</button>
              <button type="button" className="btn primary"
                onClick={() => confirm.ask(
                  'Lock the pre-registration?',
                  <>Locking hashes the plan (SHA-256) and makes it read-only. It can't be unlocked: later changes become append-only amendments that stay visible on every result and memo. Unsaved edits are saved first.</>,
                  'Lock pre-registration',
                  () => run(api.updateDraft(exp.key, toPreRegistration(form)).then(() => api.lock(exp.key)), 'Pre-registration locked.'),
                )}>
                <LockIcon width={14} />Lock pre-registration
              </button>
            </>
          )}
          {locked && !amending && <button type="button" className="btn" onClick={() => setAmending(true)}>Propose amendment</button>}
          {exp.status === 'locked' && (
            <button type="button" className="btn primary" onClick={() => confirm.ask('Start the experiment?', 'Ingest starts accepting events for this experiment. Offline evals can no longer be added.', 'Start', () => run(api.start(exp.key), 'Experiment started.'))}>Start</button>
          )}
          {exp.status === 'running' && (
            <button type="button" className="btn danger" onClick={() => confirm.ask('Stop the experiment?', 'Stopping is final: a stopped experiment cannot restart.', 'Stop', () => run(api.stop(exp.key), 'Experiment stopped.'))}>Stop</button>
          )}
        </div>
      </div>
      {exp.is_simulated && <SimulatedBanner />}
      {!token && <div className="note-box" style={{ marginBottom: 16 }}>Read-only: set the admin token (top right) to edit, lock or amend.</div>}
      <div className="stack" style={{ marginBottom: errors != null || notice ? 16 : 0 }}>
        <ErrorBox error={errors} />
        {notice && errors == null && <div className="note-box" role="status">{notice}</div>}
      </div>

      {!locked && (
        <div className="grid-studio">
          <PreRegForm form={form} setForm={setForm} creating={false} plan={planState.plan} />
          <div className="stack">
            <Designer state={planState} />
            {critique}
            <OfflineEvals exp={exp} writable={!!token} />
          </div>
        </div>
      )}

      {locked && (
        <div className="grid-studio">
          <div className="stack">
            <LockedPanel exp={exp} />
            {amending ? (
              <>
                <section className="card" aria-label="Amendment">
                  <div className="card-head"><h2>Amendment</h2><span className="sub">appended to the history, never edited in place</span></div>
                  <div className="card-body stack" style={{ gap: 10 }}>
                    <label className="field">Reason (required)
                      <textarea aria-label="Amendment reason" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why does the plan need to change?" />
                    </label>
                    <div className="row">
                      <button type="button" className="btn primary" disabled={!reason.trim()}
                        onClick={() => run(api.amend(exp.key, reason.trim(), toPreRegistration(form)), 'Amendment recorded.')}>Record amendment</button>
                      <button type="button" className="btn" onClick={() => { setAmending(false); setForm(formFrom(exp, exp.preregistration.document)) }}>Cancel</button>
                    </div>
                  </div>
                </section>
                <PreRegForm form={form} setForm={setForm} creating={false} plan={planState.plan} />
              </>
            ) : (
              <section className="card" aria-label="Pre-registration document">
                <div className="card-head">
                  <h2>Pre-registration{exp.preregistration.amendments.length > 0 && ` (as amended, #${exp.preregistration.amendments.length})`}</h2>
                  <span className="sub">read-only</span>
                </div>
                <div className="card-body"><DocumentView doc={exp.preregistration.document} /></div>
              </section>
            )}
          </div>
          <div className="stack">
            <AmendmentHistory exp={exp} />
            {amending && <Designer state={planState} />}
            {critique}
            <OfflineEvals exp={exp} writable={!!token} />
          </div>
        </div>
      )}
      {confirm.node}
    </>
  )
}
