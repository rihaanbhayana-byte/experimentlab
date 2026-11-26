import { useRef, useState, type ReactElement } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api/client'
import type { AnalystRun, Check, Comparison, Experiment, HumanDecision, MetricResult, Results as ResultsT } from '../api/types'
import { AnalystPanel } from '../components/AnalystPanel'
import { useAdminToken } from '../components/Layout'
import { CheckBadge, SimulatedBadge, SimulatedBanner, StatusIcon, StatusPill, VERDICT_TONE, VerdictIcon } from '../components/Badges'
import { ErrorBox } from '../components/ErrorBox'
import { CIMini, IntervalPlot, TrendChart } from '../components/Charts'
import { FileIcon } from '../components/icons'
import {
  CHECK_TITLE,
  DIMENSION_LABEL,
  fmtDays,
  fmtDiff,
  fmtInt,
  fmtInterval,
  fmtP,
  fmtPct,
  pEq,
  fmtProb,
  fmtProgress,
  fmtRelative,
  fmtSigned,
  fmtTick,
  fmtValue,
  metricLabel,
  shortHash,
  VERDICT_LABEL,
} from '../format'
import { useAsync } from '../useAsync'

// Plain-language explanations of what each trust check guards against. Static copy: the
// numbers shown next to it come from the API.
const WHY: Record<string, string> = {
  sample_ratio_mismatch:
    'Checks that traffic was split the way it was planned. A mismatch almost always means a bug in assignment or logging, and it can bias every other number.',
  peeking:
    'Fixed-horizon p-values are only valid at the planned sample size. Every look at results before then is logged; repeated early looks inflate false positives.',
  novelty_effect:
    'Compares the effect for users first exposed on each day. An effect that shrinks for later cohorts can be newness wearing off, so the long-run effect may be smaller.',
  power:
    "The chance this experiment could detect the pre-registered effect at its current size. With low power, \"no significant effect\" doesn't mean \"no effect\".",
  concentration:
    'Repeats the comparison without each arm\'s top 1% of users. If the lift disappears, the average is being carried by a few heavy users, not the typical one.',
}

function detailRows(check: Check, r: ResultsT): [string, string][] {
  const d = check.details as Record<string, unknown>
  const num = (k: string) => (typeof d[k] === 'number' ? (d[k] as number) : null)
  switch (check.name) {
    case 'sample_ratio_mismatch': {
      const observed = (d.observed as number[] | undefined) ?? []
      const share = (d.observed_share as number[] | undefined) ?? []
      const planned = (d.planned_share as number[] | undefined) ?? []
      return [
        ...r.arms.map((a, i): [string, string] => [
          a.variant,
          `${fmtInt(observed[i])} (${fmtPct(share[i])} vs ${fmtPct(planned[i])} planned)`,
        ]),
        ['p-value', fmtP(num('p_value'))],
        ['Fails below', String(d.threshold ?? '–')],
      ]
    }
    case 'peeking':
      return [
        ['Design', String(d.design ?? '').replace('_', '-')],
        ['Looks before planned n', fmtInt(num('n_interim_looks'))],
        ['All logged looks', fmtInt(num('n_looks'))],
        ['Earliest look', d.earliest_look_fraction == null ? '–' : `${fmtProgress(num('earliest_look_fraction'))} of plan`],
      ]
    case 'novelty_effect':
      return d.trend === undefined
        ? [['Cohorts', fmtInt(num('n_days'))]]
        : [
            ['Cohorts', fmtInt(num('n_days'))],
            ['Trend per day', fmtSigned(num('slope'))],
            ['Trend p-value', fmtP(num('p_value'))],
            ['Pattern', String(d.trend)],
          ]
    case 'power':
      return d.achieved_power === undefined
        ? []
        : [
            ['Achieved power', fmtPct(num('achieved_power'), 0)],
            ['Target', fmtPct(num('target_power'), 0)],
            ['Pre-registered MDE', fmtSigned(num('mde'))],
            ['Detectable now', fmtSigned(num('mde_at_current_n'))],
            ['Progress', `${fmtProgress(num('progress'))} of planned n`],
          ]
    case 'concentration':
      return d.p_value_trimmed === undefined
        ? []
        : [
            ['Difference, all users', `${fmtSigned(num('diff_all'))} (${pEq(num('p_value_all'))})`],
            ['Without top 1%', `${fmtSigned(num('diff_trimmed'))} (${pEq(num('p_value_trimmed'))})`],
            ['Top 1% share, treatment', fmtPct(num('top_share_treatment'), 0)],
            ['Top 1% share, control', fmtPct(num('top_share_control'), 0)],
          ]
    default:
      return []
  }
}

function TrustCheck({ check, r, children }: { check: Check; r: ResultsT; children?: ReactElement }): ReactElement {
  const rows = detailRows(check, r)
  return (
    <section className="check" id={`check-${check.name}`} data-check={check.name}>
      <div className="check-head">
        <h3 className="check-title">{CHECK_TITLE[check.name] ?? check.name}</h3>
        <CheckBadge status={check.status} />
      </div>
      <p className="check-msg">{check.message}</p>
      <p className="check-why">{WHY[check.name]}</p>
      {rows.length > 0 && (
        <dl className="kv">
          {rows.map(([k, v]) => (
            <div key={k} style={{ display: 'contents' }}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
      )}
      {children}
    </section>
  )
}

function checksOf(r: ResultsT, c: Comparison | undefined): Check[] {
  return [r.srm, r.peeking, c?.novelty, c?.power, c?.concentration].filter((x): x is Check => x != null)
}

/** A few words per check, from the API's status and numbers: readable at a glance. */
function shortTrust(check: Check, r: ResultsT): string {
  const d = check.details as Record<string, unknown>
  const pct = (k: string) => (typeof d[k] === 'number' ? fmtPct(d[k] as number, 0) : '')
  switch (check.name) {
    case 'sample_ratio_mismatch':
      return check.status === 'pass' ? 'Traffic split as planned' : check.status === 'fail' ? 'Traffic split is broken' : 'Too early to check'
    case 'peeking':
      if (check.status === 'warn') return `Looked early ${fmtInt(d.n_interim_looks as number)}×`
      return r.analysis_method === 'sequential' ? 'Sequential: safe to look' : 'No early looks'
    case 'novelty_effect':
      if (check.status === 'warn') return 'Effect fading over time'
      if (check.status === 'insufficient_data') return 'Too few days to tell'
      return d.trend === 'growing' ? 'Effect growing over time' : 'Effect stable over time'
    case 'power':
      if (check.status === 'insufficient_data') return 'Not enough data yet'
      return check.status === 'pass' ? `Well powered (${pct('achieved_power')})` : `Under-powered (${pct('achieved_power')})`
    case 'concentration':
      if (check.status === 'insufficient_data') return 'Too few users to tell'
      return check.status === 'warn' ? 'Lift from a few heavy users' : 'Lift is broad-based'
    default:
      return check.message
  }
}

function VerdictPanel({ r, c }: { r: ResultsT; c: Comparison | undefined }): ReactElement {
  const tone = VERDICT_TONE[r.verdict]
  return (
    <section className={`verdict v-${tone}`} aria-label="Verdict" data-verdict={r.verdict}>
      <div className="verdict-main">
        <div className="verdict-top">
          <span className={`verdict-pill v-${tone}`}>
            <VerdictIcon verdict={r.verdict} />
            {VERDICT_LABEL[r.verdict]}
          </span>
          <span className="verdict-label">under the pre-registered decision rule</span>
        </div>
        <h2 className="verdict-headline">{r.headline}</h2>
        <p className="verdict-meta">
          {fmtInt(r.n_units)} of {fmtInt(r.planned_units)} planned users ({fmtProgress(r.progress)})
          {' · '}{fmtDays(r.days_running)}
          {' · '}{r.analysis_method === 'sequential' ? 'sequential' : 'fixed horizon'}
        </p>
        {c && r.verdict !== 'ship' && c.decision.reasons.length > 0 && (
          <ul className="verdict-reasons">
            {c.decision.reasons.map((reason) => <li key={reason}>{reason}</li>)}
          </ul>
        )}
      </div>
      <div className="trust-grid" aria-label="Can I trust this? (summary)">
        <div className="trust-grid-title">Can I trust this?</div>
        {checksOf(r, c).map((check) => (
          <a key={check.name} href={`#check-${check.name}`} className={`trust-cell s-${check.status}`} data-trust={check.name} data-status={check.status}>
            <span className="trust-icon"><StatusIcon status={check.status} /></span>
            <span>
              <span className="trust-name">{CHECK_TITLE[check.name] ?? check.name}</span>
              <span className="trust-short">{shortTrust(check, r)}</span>
            </span>
          </a>
        ))}
      </div>
    </section>
  )
}

function PrimaryCard({ r, c, exp }: { r: ResultsT; c: Comparison; exp: Experiment }): ReactElement {
  const p = c.primary
  const level = fmtPct(1 - r.alpha, 0)
  const doc = exp.preregistration.document
  if (p.status !== 'ok' || p.diff == null || !p.ci || p.ci[0] == null || p.ci[1] == null) {
    return (
      <section className="card">
        <div className="card-head"><h2>Primary metric · <span className="mono">{p.key}</span></h2></div>
        <div className="card-body"><div className="note-box">{p.message ?? 'No result yet.'}</div></div>
      </section>
    )
  }
  const av = p.always_valid
  const pi = c.probability_of_improvement
  return (
    <section className="card" aria-label="Primary metric">
      <div className="card-head">
        <h2>Primary metric · <span className="mono">{metricLabel(p)}</span></h2>
        <span className="sub">Pre-registered · expected to {doc.primary_metric.direction} · {p.method?.replaceAll('_', ' ')}</span>
      </div>
      <div className="primary-grid">
        <div>
          <div className="tile-label">{r.control_variant} → {c.variant}</div>
          <div className="arm-vs" style={{ marginTop: 4 }}>
            <span className="big" style={{ fontSize: 20 }}>{fmtValue(p, p.control_value)}</span>
            <span className="arrow">→</span>
            <span className="big" style={{ fontSize: 20 }}>{fmtValue(p, p.treatment_value)}</span>
          </div>
          <div className="tile-sub">n = {fmtInt(p.n_control)} / {fmtInt(p.n_treatment)}</div>
        </div>
        <div>
          <div className="tile-label">Difference ({level} CI)</div>
          <div className="big" data-testid="primary-diff">{fmtDiff(p, p.diff)}</div>
          <div className="tile-sub">{fmtInterval(p, p.ci)} · relative {fmtRelative(p.relative_lift)}</div>
          <div className="tile-sub">
            {pEq(p.p_value)}
            {av && <> · always-valid {pEq(av.p_value)}</>}
            {' · '}{p.significant ? 'significant' : 'not significant'}
          </div>
        </div>
        <div>
          <div className="tile-label">Probability of improvement</div>
          <div className="big" data-testid="prob-improvement">{fmtProb(pi?.probability)}</div>
          <div className="tile-sub">
            {pi?.method === 'beta_binomial' && pi.prior
              ? `Bayesian, Beta(${pi.prior[0]}, ${pi.prior[1]}) prior`
              : 'Bayesian, normal approx., flat prior'}
          </div>
        </div>
      </div>
      <div className="card-body" style={{ paddingTop: 12 }}>
        <IntervalPlot
          estimate={p.diff}
          ci={[p.ci[0], p.ci[1]]}
          alwaysValid={av && av.ci[0] != null && av.ci[1] != null ? [av.ci[0], av.ci[1]] : null}
          mde={doc.mde}
          format={(v) => fmtDiff(p, v)}
          tickFormat={(v) => fmtTick(p, v)}
          levelLabel={level}
        />
        <p className="chart-caption">
          {c.variant} minus {r.control_variant}, with the {level} confidence interval. Dashed lines mark no effect and the
          pre-registered minimum detectable effect.
        </p>
      </div>
    </section>
  )
}

function toneVar(status: string | undefined): string {
  return status === 'fail' ? 'var(--bad)' : status === 'warn' ? 'var(--warn)' : status === 'pass' ? 'var(--good)' : 'var(--series)'
}

function GuardrailsTable({ c, r }: { c: Comparison; r: ResultsT }): ReactElement {
  return (
    <section className="card" aria-label="Guardrails">
      <div className="card-head">
        <h2>Guardrails</h2>
        <span className="sub">Must not get worse by more than the pre-registered limit · {fmtPct(1 - r.alpha, 0)} CIs</span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Metric</th>
              <th className="num">Change</th>
              <th className="num">Allowed</th>
              <th className="num">Worst case</th>
              <th>Interval</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {c.guardrails.length === 0 && (
              <tr><td colSpan={6} className="muted">No guardrails were pre-registered.</td></tr>
            )}
            {c.guardrails.map((g) => {
              const gr = g.guardrail
              return (
                <tr key={g.key} data-guardrail={g.key} data-status={gr?.status}>
                  <td>
                    <span className="mono">{metricLabel(g)}</span>
                    <div className="faint small">{DIMENSION_LABEL[g.dimension]} · worse if it {gr?.worse_direction}s</div>
                  </td>
                  <td className="num">{fmtDiff(g, g.diff)}</td>
                  <td className="num">{gr ? fmtDiff(g, gr.worse_direction === 'increase' ? gr.max_degradation : -gr.max_degradation) : '–'}</td>
                  <td className="num">{gr?.harm_ci[1] != null ? fmtDiff(g, gr.worse_direction === 'increase' ? gr.harm_ci[1] : -gr.harm_ci[1]) : '–'}</td>
                  <td>
                    <CIMini
                      estimate={g.diff}
                      ci={g.ci}
                      tone={toneVar(gr?.status)}
                      limit={gr ? (gr.worse_direction === 'increase' ? gr.max_degradation : -gr.max_degradation) : null}
                      label={`${g.key} change ${fmtInterval(g, g.ci)}`}
                    />
                  </td>
                  <td style={{ minWidth: 240 }}>
                    {gr && <CheckBadge status={gr.status} />}
                    <div className="small muted" style={{ marginTop: 3 }}>{gr?.message ?? g.message}</div>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p className="chart-caption" style={{ padding: '0 16px 12px' }}>
        "Worst case" is the end of the interval in the harmful direction. The shaded band runs from no change to the allowed limit (red tick); a pass means the whole interval stays inside it.
      </p>
    </section>
  )
}

const ROLE_LABEL = { primary: 'Primary', secondary: 'Secondary', guardrail: 'Guardrail' } as const

function Scorecard({ c, r }: { c: Comparison; r: ResultsT }): ReactElement {
  const metrics: MetricResult[] = [c.primary, ...c.secondaries, ...c.guardrails]
  const dims = (['behavior', 'quality', 'latency', 'cost'] as const).map((d) => ({
    d,
    rows: metrics.filter((m) => m.dimension === d),
  }))
  return (
    <section className="card" aria-label="Scorecard">
      <div className="card-head">
        <h2>Four-dimension scorecard</h2>
        <span className="sub">
          Behavior, quality, latency and cost together · secondaries corrected with {r.multiple_comparison.replaceAll('_', '-')}
        </span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Metric</th>
              <th className="num">{r.control_variant}</th>
              <th className="num">{c.variant}</th>
              <th className="num">Difference</th>
              <th>{fmtPct(1 - r.alpha, 0)} CI</th>
              <th className="num">p (adj.)</th>
              <th>Result</th>
            </tr>
          </thead>
          <tbody>
            {dims.map(({ d, rows }) => (
              <ScorecardGroup key={d} label={DIMENSION_LABEL[d]} rows={rows} />
            ))}
          </tbody>
        </table>
      </div>
      <p className="chart-caption" style={{ padding: '0 16px 12px' }}>
        Every analysis shown was pre-registered. There are no exploratory analyses on this page.
      </p>
    </section>
  )
}

function ScorecardGroup({ label, rows }: { label: string; rows: MetricResult[] }): ReactElement {
  return (
    <>
      <tr className="group-row" data-dimension={label}><td colSpan={7}>{label}</td></tr>
      {rows.length === 0 && (
        <tr><td colSpan={7} className="faint small">Nothing measured in this dimension.</td></tr>
      )}
      {rows.map((m) => (
        <tr key={`${m.role}-${m.key}`}>
          <td>
            <span className="mono">{metricLabel(m)}</span> <span className="role">{ROLE_LABEL[m.role]}</span>
          </td>
          <td className="num">{fmtValue(m, m.control_value)}</td>
          <td className="num">{fmtValue(m, m.treatment_value)}</td>
          <td className="num">{fmtDiff(m, m.diff)}</td>
          <td>
            {m.status === 'ok' ? (
              <span className="small muted num">{fmtInterval(m, m.ci)}</span>
            ) : (
              <span className="small faint">{m.message}</span>
            )}
          </td>
          <td className="num">
            {fmtP(m.p_value)}
            {m.adjusted_p_value != null && <span className="faint"> ({fmtP(m.adjusted_p_value)})</span>}
          </td>
          <td>
            {m.guardrail ? (
              <CheckBadge status={m.guardrail.status} />
            ) : m.significant == null ? (
              <span className="faint">–</span>
            ) : (
              <span className={`badge ${m.significant ? 'info' : ''}`}>{m.significant ? 'Significant' : 'Not significant'}</span>
            )}
          </td>
        </tr>
      ))}
    </>
  )
}

/** Exploratory segment breakdown (D-038): never part of the verdict. */
function SegmentsCard({ r, c }: { r: ResultsT; c: Comparison }): ReactElement | null {
  const segments = c.segments ?? []
  if (segments.length === 0) return null
  const level = fmtPct(1 - r.alpha, 0)
  return (
    <section className="card" aria-label="Segments">
      <div className="card-head">
        <h2>Segments</h2>
        <span className="badge warn" data-exploratory="true">Exploratory</span>
        <span className="sub">{metricLabel(c.primary)} by segment</span>
      </div>
      <div className="card-body">
        <div className="note-box warn-box" role="note">
          <strong>Not pre-registered.</strong> {c.segment_note} Never launch on a segment-only result.
        </div>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Segment</th>
              <th className="num">Users ({r.control_variant} / {c.variant})</th>
              <th className="num">Difference</th>
              <th className="num">{level} CI</th>
              <th className="num">p</th>
              <th className="num">Adjusted p (BH)</th>
            </tr>
          </thead>
          <tbody>
            {segments.map((s) => (
              <tr key={s.segment} data-segment={s.segment}>
                <td className="mono">{s.segment}</td>
                <td className="num">{fmtInt(s.n_control)} / {fmtInt(s.n_treatment)}</td>
                {s.diff == null ? (
                  <td colSpan={4} className="faint">{s.message ?? 'Not enough data'}</td>
                ) : (
                  <>
                    <td className="num">{fmtDiff(c.primary, s.diff)}</td>
                    <td className="num">{fmtInterval(c.primary, s.ci)}</td>
                    <td className="num">{fmtP(s.p_value)}</td>
                    <td className="num" data-adjusted-significant={String(s.significant_adjusted)}>{fmtP(s.adjusted_p_value)}</td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function OfflineOnlineCard({ c }: { c: Comparison }): ReactElement {
  return (
    <section className="card" aria-label="Offline vs online">
      <div className="card-head">
        <h2>Offline vs online</h2>
        <Link to="/offline-online" className="small">Across all experiments →</Link>
      </div>
      {c.offline_online.length === 0 ? (
        <div className="card-body"><div className="note-box">No offline eval results were recorded before launch.</div></div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Offline eval</th>
                <th>Metric</th>
                <th className="num">Predicted</th>
                <th className="num">Observed</th>
                <th>Direction</th>
                <th className="num">Gap (p)</th>
              </tr>
            </thead>
            <tbody>
              {c.offline_online.map((o) => (
                <tr key={`${o.eval_name}-${o.metric_key}`}>
                  <td>{o.eval_name}</td>
                  <td><span className="mono">{o.metric_key}</span>{o.is_primary && <span className="role"> Primary</span>}</td>
                  <td className="num">{fmtSigned(o.offline_delta)}</td>
                  <td className="num">{fmtSigned(o.online_delta)}</td>
                  <td>
                    {o.direction_agrees == null ? <span className="faint">–</span> : (
                      <CheckBadge status={o.direction_agrees ? 'pass' : 'fail'} text={o.direction_agrees ? 'Agrees' : 'Disagrees'} />
                    )}
                  </td>
                  <td className="num">
                    {o.same_scale ? <>{fmtSigned(o.gap)} <span className="faint">({fmtP(o.p_value)})</span></> : <span className="faint small">different scales</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function Tiles({ r, exp }: { r: ResultsT; exp: Experiment }): ReactElement {
  const pre = exp.preregistration
  return (
    <div className="card">
      <div className="tiles" style={{ borderTop: 'none' }}>
        <div className="tile">
          <div className="tile-label">Sample</div>
          <div className="tile-value">{fmtInt(r.n_units)}</div>
          <div className={`progress ${(r.progress ?? 0) >= 1 ? 'full' : ''}`} style={{ margin: '6px 0 4px' }} aria-hidden="true">
            <span style={{ width: `${Math.min(100, (r.progress ?? 0) * 100)}%` }} />
          </div>
          <div className="tile-sub">{fmtProgress(r.progress)} of planned {fmtInt(r.planned_units)}</div>
        </div>
        <div className="tile">
          <div className="tile-label">Days running</div>
          <div className="tile-value">{fmtDays(r.days_running)}</div>
          <div className="tile-sub">{r.arms.map((a) => `${a.variant} ${fmtInt(a.n_units)}`).join(' · ')}</div>
        </div>
        <div className="tile">
          <div className="tile-label">Analysis</div>
          <div className="tile-value" style={{ fontSize: 17, marginTop: 5 }}>
            {r.analysis_method === 'sequential' ? 'Sequential (mSPRT)' : 'Fixed horizon'}
          </div>
          <div className="tile-sub">alpha {r.alpha} · power target {fmtPct(pre.document.power, 0)}</div>
        </div>
        <div className="tile">
          <div className="tile-label">Pre-registration</div>
          <div className="tile-value mono" style={{ fontSize: 14, marginTop: 7 }} title={pre.sha256 ?? ''}>
            {shortHash(pre.sha256, 14)}
          </div>
          <div className="tile-sub">
            {pre.integrity === 'verified' ? 'Hash chain verified' : `Integrity: ${pre.integrity}`}
            {pre.amendments.length > 0 && ` · ${pre.amendments.length} amendment(s)`}
          </div>
        </div>
      </div>
    </div>
  )
}

const DECISIONS: HumanDecision[] = ['Launch', 'Iterate', 'Kill']

/** Conclude: the human decision, defaulting to the analyst's recommendation. Final. */
function ConcludeButton({ exp, run }: { exp: Experiment; run: AnalystRun | null }): ReactElement {
  const ref = useRef<HTMLDialogElement>(null)
  const navigate = useNavigate()
  const recommended = run && !run.flagged && run.verdict && run.verdict !== 'Keep collecting' ? run.verdict : null
  const [decision, setDecision] = useState<HumanDecision>('Iterate')
  const [rationale, setRationale] = useState('')
  const [by, setBy] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const open = () => {
    setDecision(recommended ?? 'Iterate')
    setError(null)
    ref.current?.showModal()
  }
  const submit = () => {
    setBusy(true)
    setError(null)
    api.conclude(exp.key, { decision, rationale: rationale.trim(), decided_by: by.trim(), analysis_run_id: run?.id ?? null })
      .then(() => { ref.current?.close(); navigate(`/experiments/${exp.key}/memo`) }, (e: unknown) => setError(e))
      .finally(() => setBusy(false))
  }
  return (
    <>
      <button type="button" className="btn" onClick={open}>Conclude</button>
      <dialog ref={ref} aria-labelledby="conclude-title">
        <div className="dialog-body">
          <h2 id="conclude-title">Conclude the experiment</h2>
          <div className="muted small">
            Records your decision with a frozen decision memo. This is final: the memo can't be edited
            {exp.status === 'running' ? ', and the experiment stops collecting events now' : ''}.
            {!run && ' No analysis has been run yet, so the analyst runs first (this uses LLM quota).'}
          </div>
          {exp.is_simulated && <div className="note-box small">This decision is recorded on <strong>simulated</strong> data.</div>}
          <fieldset className="decision-choice">
            <legend>Decision</legend>
            {DECISIONS.map((d) => (
              <label key={d} className="check-row">
                <input type="radio" name="decision" value={d} checked={decision === d} onChange={() => setDecision(d)} />
                {d}{recommended === d && <span className="faint small"> (analyst's recommendation)</span>}
              </label>
            ))}
          </fieldset>
          {recommended && decision !== recommended && (
            <div className="note-box small">You're overriding the analyst ({recommended}). Say why in the rationale.</div>
          )}
          <label className="field">Rationale (required)
            <textarea aria-label="Rationale" value={rationale} onChange={(e) => setRationale(e.target.value)}
              placeholder="Why this decision? What evidence carried it?" />
          </label>
          <label className="field">Decided by (required)
            <input aria-label="Decided by" value={by} onChange={(e) => setBy(e.target.value)} placeholder="Name or team" />
          </label>
          <ErrorBox error={error} />
        </div>
        <div className="dialog-foot">
          <button type="button" className="btn" onClick={() => ref.current?.close()}>Cancel</button>
          <button type="button" className="btn primary" disabled={busy || !rationale.trim() || !by.trim()} onClick={submit}>
            {busy ? 'Concluding…' : `Conclude: ${decision}`}
          </button>
        </div>
      </dialog>
    </>
  )
}

export function Results(): ReactElement {
  const { key = '' } = useParams()
  const token = useAdminToken()
  const [run, setRun] = useState<AnalystRun | null>(null)
  const latest = useAsync(() => api.latestRun(key, 'analysis'), [key])
  const { data, error, loading } = useAsync(
    () => Promise.all([api.results(key), api.getExperiment(key)]),
    [key],
  )
  const [tab, setTab] = useState(0)

  if (loading) return <div className="loading">Computing results…</div>
  if (error || !data) {
    return (
      <div className="stack">
        <ErrorBox error={error ?? new Error('Not found')} />
        <Link to={`/experiments/${key}`}>Open the pre-registration</Link>
      </div>
    )
  }
  const [r, exp] = data
  const c = r.comparisons[Math.min(tab, r.comparisons.length - 1)]
  const level = fmtPct(1 - r.alpha, 0)

  return (
    <>
      <div className="page-head">
        <div>
          <div className="crumbs"><Link to="/">Experiments</Link> / {r.experiment_key}</div>
          <h1>{r.name}</h1>
          <div className="meta">
            <StatusPill status={r.status} />
            {r.is_simulated && <SimulatedBadge />}
            {r.amended && <span className="badge outline">Amended after locking</span>}
          </div>
        </div>
        <div className="row">
          <Link to={`/experiments/${key}`} className="btn">Pre-registration</Link>
          {token && (r.status === 'running' || r.status === 'stopped') && (
            <ConcludeButton exp={exp} run={run ?? latest.data ?? null} />
          )}
          <Link to={`/experiments/${key}/memo`} className="btn primary"><FileIcon width={15} />Decision memo</Link>
        </div>
      </div>
      {r.is_simulated && <SimulatedBanner />}
      {r.status === 'concluded' && (
        <div className="note-box" role="status" style={{ marginBottom: 16 }}>
          <strong>Concluded.</strong> The decision and its memo are frozen. <Link to={`/experiments/${key}/memo`}>Read the decision memo</Link>.
        </div>
      )}
      {r.comparisons.length > 1 && (
        <div className="tabs" role="tablist">
          {r.comparisons.map((cmp, i) => (
            <button key={cmp.variant} role="tab" aria-selected={i === tab} onClick={() => setTab(i)}>
              {cmp.variant} vs {r.control_variant}
            </button>
          ))}
        </div>
      )}
      <div className="stack">
        <VerdictPanel r={r} c={c} />
        <AnalystPanel expKey={key} job="analysis" simulated={r.is_simulated}
          canRun={r.status === 'running' || r.status === 'stopped'} onRun={setRun} />
        {r.collecting && (
          <div className="note-box">
            Fixed-horizon experiment still collecting. These numbers aren't final until the planned sample size, and this
            view was logged as a look for the peeking check.
          </div>
        )}
        {c && <PrimaryCard r={r} c={c} exp={exp} />}
        {c && <GuardrailsTable r={r} c={c} />}
        <h2 className="section-title">Details</h2>
        <div className="grid-results">
          <div className="stack">
            {c && <Scorecard r={r} c={c} />}
            {c && <SegmentsCard r={r} c={c} />}
            {c && <OfflineOnlineCard c={c} />}
            <Tiles r={r} exp={exp} />
          </div>
          <aside className="card" aria-label="Can I trust this?">
            <div className="card-head">
              <h2>Can I trust this?</h2>
              {r.is_simulated && <SimulatedBadge />}
            </div>
            {checksOf(r, c).map((check) => (
              <TrustCheck key={check.name} check={check} r={r}>
                {check.name === 'novelty_effect' && c && c.daily_effects.length > 1 ? (
                  <div style={{ marginTop: 10 }}>
                    <TrendChart
                      points={c.daily_effects}
                      format={(v) => fmtDiff(c.primary, v)}
                      tickFormat={(v) => fmtTick(c.primary, v)}
                      levelLabel={level}
                    />
                  </div>
                ) : undefined}
              </TrustCheck>
            ))}
          </aside>
        </div>
      </div>
    </>
  )
}
