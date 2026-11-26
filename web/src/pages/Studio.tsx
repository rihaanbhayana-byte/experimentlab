import { useEffect, useRef, useState, type ReactElement, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, ApiError } from '../api/client'
import type { EventField, Experiment, MetricType, OfflineEval, PlanOut, PreRegistration } from '../api/types'
import { SimulatedBadge, SimulatedBanner, StatusPill } from '../components/Badges'
import { LockIcon, PlusIcon } from '../components/icons'
import { useAdminToken } from '../components/Layout'
import { fmtDate, fmtInt, fmtSigned } from '../format'
import { useAsync } from '../useAsync'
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

function errorText(e: unknown): string[] {
  if (e instanceof ApiError) {
    if (e.status === 401 || e.status === 503) return [`${e.message}. Set the admin token (top right) to make changes.`]
    return e.details.length ? e.details : [e.message]
  }
  return [e instanceof Error ? e.message : String(e)]
}

function Errors({ errors }: { errors: string[] }): ReactElement | null {
  if (!errors.length) return null
  return (
    <div className="error-box" role="alert">
      {errors.length === 1 ? errors[0] : <ul style={{ margin: 0, paddingLeft: 18 }}>{errors.map((e) => <li key={e}>{e}</li>)}</ul>}
    </div>
  )
}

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
      <label className="field">Key<input aria-label={`${label} key`} value={m.key} disabled={disabled} onChange={(e) => set({ key: e.target.value })} placeholder="e.g. signup" /></label>
      <label className="field">Type
        <select aria-label={`${label} type`} value={m.type} disabled={disabled}
          onChange={(e) => {
            const type = e.target.value as MetricType
            set({ type, field: type === 'quantile' ? 'latency_ms' : type === 'mean' ? 'value' : 'count' })
          }}>
          {TYPES.map((t) => <option key={t}>{t}</option>)}
        </select>
      </label>
      <label className="field">Expected direction
        <select aria-label={`${label} direction`} value={m.direction} disabled={disabled} onChange={(e) => set({ direction: e.target.value as FormMetric['direction'] })}>
          <option>increase</option><option>decrease</option>
        </select>
      </label>
      {m.type === 'proportion' && kind === 'primary' && (
        <label className="field">Baseline rate<input aria-label={`${label} baseline`} inputMode="decimal" value={m.baseline} disabled={disabled} onChange={(e) => set({ baseline: e.target.value })} placeholder="0.10" /></label>
      )}
      {m.type === 'mean' && kind === 'primary' && (
        <label className="field">Std. deviation<input aria-label={`${label} sigma`} inputMode="decimal" value={m.sigma} disabled={disabled} onChange={(e) => set({ sigma: e.target.value })} /></label>
      )}
      {m.type === 'quantile' && (
        <label className="field">Quantile<input aria-label={`${label} quantile`} inputMode="decimal" value={m.quantile} disabled={disabled} onChange={(e) => set({ quantile: e.target.value })} placeholder="0.95" /></label>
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
      <label className="field">Event<span className="hint">which events feed it</span>
        <input aria-label={`${label} event`} value={m.event} disabled={disabled} onChange={(e) => set({ event: e.target.value })} placeholder="defaults to key" />
      </label>
      {m.type !== 'proportion' && (
        <label className="field">Field
          <select aria-label={`${label} field`} value={m.field} disabled={disabled} onChange={(e) => set({ field: e.target.value as EventField })}>
            {FIELDS.map((f) => <option key={f}>{f}</option>)}
          </select>
        </label>
      )}
      {m.type === 'ratio' && (
        <label className="field">Per (denominator event)
          <input aria-label={`${label} denominator`} value={m.denominatorEvent} disabled={disabled} onChange={(e) => set({ denominatorEvent: e.target.value })} placeholder="ai_response" />
        </label>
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
      <label className="field">Key<input aria-label={`${label} key`} value={g.key} disabled={disabled} onChange={(e) => set({ key: e.target.value })} placeholder="latency_p95" /></label>
      <label className="field">Type
        <select aria-label={`${label} type`} value={g.type} disabled={disabled} onChange={(e) => set({ type: e.target.value as MetricType })}>
          {TYPES.map((t) => <option key={t}>{t}</option>)}
        </select>
      </label>
      <label className="field">Worse if it
        <select aria-label={`${label} worse direction`} value={g.worseDirection} disabled={disabled} onChange={(e) => set({ worseDirection: e.target.value as FormGuardrail['worseDirection'] })}>
          <option>increase</option><option>decrease</option>
        </select>
      </label>
      <label className="field">Max degradation<input aria-label={`${label} max degradation`} inputMode="decimal" value={g.maxDegradation} disabled={disabled} onChange={(e) => set({ maxDegradation: e.target.value })} placeholder="absolute" /></label>
      {g.type === 'quantile' && (
        <label className="field">Quantile<input aria-label={`${label} quantile`} inputMode="decimal" value={g.quantile} disabled={disabled} onChange={(e) => set({ quantile: e.target.value })} /></label>
      )}
      <SourceFields m={g} set={set as (p: Partial<FormMetric>) => void} disabled={disabled} label={label} />
    </>
  )
}

// --- the pre-registration form --------------------------------------------------------

function PreRegForm({
  form,
  setForm,
  creating,
}: {
  form: StudioForm
  setForm: (f: StudioForm) => void
  creating: boolean
}): ReactElement {
  const set = (patch: Partial<StudioForm>) => setForm({ ...form, ...patch })
  const ratioOrQuantile = form.primary.type === 'ratio' || form.primary.type === 'quantile'
  return (
    <div className="card" aria-label="Pre-registration form">
      {creating && (
        <section className="form-section">
          <h3>Experiment</h3>
          <div className="form-grid wide">
            <label className="field">Name<input aria-label="Name" value={form.name} onChange={(e) => set({ name: e.target.value })} placeholder="AI-written hero copy" /></label>
            <label className="field">Key<span className="hint">lowercase, digits, dashes</span>
              <input aria-label="Experiment key" value={form.key} onChange={(e) => set({ key: e.target.value })} placeholder="hero-copy-v2" />
            </label>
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
        <h3>Hypothesis</h3>
        <textarea aria-label="Hypothesis" value={form.hypothesis} onChange={(e) => set({ hypothesis: e.target.value })}
          placeholder="What will change, for whom, and why?" />
      </section>
      <section className="form-section">
        <h3>Primary metric (exactly one)</h3>
        <div className="metric-row">
          <MetricFields m={form.primary} kind="primary" label="Primary" onChange={(primary) => set({ primary })} />
        </div>
        <div className="form-grid">
          <label className="field">MDE<span className="hint">absolute, signed</span>
            <input aria-label="MDE" inputMode="decimal" value={form.mde} onChange={(e) => set({ mde: e.target.value })} />
          </label>
          <label className="field">Alpha<input aria-label="Alpha" inputMode="decimal" value={form.alpha} onChange={(e) => set({ alpha: e.target.value })} /></label>
          <label className="field">Power<input aria-label="Power" inputMode="decimal" value={form.power} onChange={(e) => set({ power: e.target.value })} /></label>
          {ratioOrQuantile && (
            <label className="field">Planned total units<span className="hint">no closed form for {form.primary.type}</span>
              <input aria-label="Planned total units" inputMode="numeric" value={form.plannedTotalUnits} onChange={(e) => set({ plannedTotalUnits: e.target.value })} />
            </label>
          )}
          <label className="field">Analysis
            <select aria-label="Analysis method" value={form.analysisMethod} onChange={(e) => set({ analysisMethod: e.target.value as StudioForm['analysisMethod'] })}>
              <option value="fixed_horizon">Fixed horizon</option>
              <option value="sequential">Sequential (mSPRT)</option>
            </select>
          </label>
        </div>
      </section>
      <section className="form-section">
        <div className="spread">
          <h3>Secondary metrics</h3>
          <div className="row">
            <label className="field" style={{ gridTemplateColumns: 'auto auto', alignItems: 'center' }}>
              Correction
              <select aria-label="Multiple comparison correction" value={form.multipleComparison} onChange={(e) => set({ multipleComparison: e.target.value as StudioForm['multipleComparison'] })}>
                <option value="holm">Holm</option>
                <option value="benjamini_hochberg">Benjamini–Hochberg</option>
              </select>
            </label>
            <button type="button" className="btn small" onClick={() => set({ secondaries: [...form.secondaries, emptyMetric({ type: 'mean', field: 'value' })] })}><PlusIcon width={13} />Secondary</button>
          </div>
        </div>
        {form.secondaries.length === 0 && <p className="faint small">None.</p>}
        {form.secondaries.map((m, i) => (
          <div className="metric-row" key={i}>
            <MetricFields m={m} kind="secondary" label={`Secondary ${i + 1}`}
              onChange={(next) => set({ secondaries: form.secondaries.map((x, j) => (j === i ? next : x)) })} />
            <button type="button" className="btn ghost small" onClick={() => set({ secondaries: form.secondaries.filter((_, j) => j !== i) })}>Remove</button>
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
            <button type="button" className="btn ghost small" onClick={() => set({ guardrails: form.guardrails.filter((_, j) => j !== i) })}>Remove</button>
          </div>
        ))}
      </section>
      <section className="form-section">
        <h3>Decision rule</h3>
        <textarea aria-label="Decision rule" value={form.decisionRule} onChange={(e) => set({ decisionRule: e.target.value })}
          placeholder="What result means ship, don't ship, or iterate?" />
      </section>
    </div>
  )
}

// --- Designer -------------------------------------------------------------------------

function Designer({ form }: { form: StudioForm }): ReactElement {
  const [daily, setDaily] = useState('1000')
  const [plan, setPlan] = useState<PlanOut | null>(null)
  const [errors, setErrors] = useState<string[]>([])
  const payload = JSON.stringify({
    variants: toVariants(form),
    // The key doesn't affect sample size; a placeholder keeps the Designer live while it's empty.
    primary_metric: { ...toMetric(form.primary), key: form.primary.key.trim() || 'primary' },
    mde: Number(form.mde),
    alpha: Number(form.alpha),
    power: Number(form.power),
    planned_total_units: toPreRegistration(form).planned_total_units,
    daily_units: daily.trim() ? Number(daily) : null,
  })
  useEffect(() => {
    let live = true
    const t = setTimeout(() => {
      api.plan(JSON.parse(payload)).then(
        (p) => { if (live) { setPlan(p); setErrors([]) } },
        (e: unknown) => { if (live) { setPlan(null); setErrors(errorText(e)) } },
      )
    }, 250)
    return () => { live = false; clearTimeout(t) }
  }, [payload])

  return (
    <aside className="card sticky" aria-label="Designer">
      <div className="card-head">
        <h2>Designer</h2>
        <span className="sub">from the stats engine</span>
      </div>
      <div className="card-body stack" style={{ gap: 12 }}>
        <div>
          <div className="tile-label">Required sample size</div>
          <div className="designer-figure" data-testid="designer-total">{plan ? fmtInt(plan.total_units) : '–'}</div>
          <div className="small muted">
            {plan?.method === 'provided' ? 'Stated in the plan (no closed form for this metric type).'
              : `units in total, to detect ${form.mde || '–'} at alpha ${form.alpha} with ${form.power} power`}
          </div>
        </div>
        {plan && (
          <table aria-label="Per-variant sample size">
            <tbody>
              {Object.entries(plan.per_variant).map(([k, n]) => (
                <tr key={k}><td className="mono">{k}{k === plan.control_variant && <span className="role"> control</span>}</td><td className="num">{fmtInt(n)}</td></tr>
              ))}
            </tbody>
          </table>
        )}
        <label className="field">Expected units per day
          <input aria-label="Expected units per day" inputMode="numeric" value={daily} onChange={(e) => setDaily(e.target.value)} />
        </label>
        <div>
          <div className="tile-label">Estimated duration</div>
          <div className="designer-figure" style={{ fontSize: 24 }} data-testid="designer-days">
            {plan?.estimated_days != null ? `${fmtInt(plan.estimated_days)} days` : '–'}
          </div>
          <div className="small muted">at {daily ? fmtInt(Number(daily)) : '–'} units per day</div>
        </div>
        <Errors errors={errors} />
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
  const [errors, setErrors] = useState<string[]>([])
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
              .then(() => { setErrors([]); setF({ ...f, eval_name: '', offline_delta: '', offline_se: '' }); reload() }, (err: unknown) => setErrors(errorText(err)))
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
          <Errors errors={errors} />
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
  const [errors, setErrors] = useState<string[]>([])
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
              .then((exp) => navigate(`/experiments/${exp.key}`), (e: unknown) => setErrors(errorText(e)))
              .finally(() => setBusy(false))
          }}>
          Create draft
        </button>
      </div>
      {form.isSimulated && <SimulatedBanner />}
      <div className="stack" style={{ marginBottom: 16 }}><Errors errors={errors} /></div>
      <div className="grid-studio">
        <PreRegForm form={form} setForm={setForm} creating />
        <Designer form={form} />
      </div>
    </>
  )
}

function ExistingStudio({ expKey }: { expKey: string }): ReactElement {
  const { data: exp, error, loading, reload } = useAsync(() => api.getExperiment(expKey), [expKey])
  const [form, setForm] = useState<StudioForm | null>(null)
  const [amending, setAmending] = useState(false)
  const [reason, setReason] = useState('')
  const [errors, setErrors] = useState<string[]>([])
  const [notice, setNotice] = useState('')
  const token = useAdminToken()
  const confirm = useConfirm()

  useEffect(() => {
    if (exp) setForm(formFrom(exp, exp.preregistration.document))
  }, [exp])

  if (loading && !exp) return <div className="loading">Loading…</div>
  if (error || !exp || !form) return <div className="error-box">{error?.message ?? 'Not found'}</div>

  const run = (p: Promise<unknown>, done: string) => {
    setErrors([])
    p.then(() => { setNotice(done); setAmending(false); setReason(''); reload() }, (e: unknown) => setErrors(errorText(e)))
  }
  const locked = exp.preregistration.status === 'locked'
  const started = exp.status === 'running' || exp.status === 'stopped'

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
      <div className="stack" style={{ marginBottom: errors.length || notice ? 16 : 0 }}>
        <Errors errors={errors} />
        {notice && !errors.length && <div className="note-box" role="status">{notice}</div>}
      </div>

      {!locked && (
        <div className="grid-studio">
          <PreRegForm form={form} setForm={setForm} creating={false} />
          <div className="stack">
            <Designer form={form} />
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
                <PreRegForm form={form} setForm={setForm} creating={false} />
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
            {amending && <Designer form={form} />}
            <OfflineEvals exp={exp} writable={!!token} />
          </div>
        </div>
      )}
      {confirm.node}
    </>
  )
}
