// Results (docs/design.md §5.3): answer first, then the primary metric, guardrails, the
// second opinion and the decision; every other number sits behind "Show all details".
// All numbers come from the API; this page only formats them (CLAUDE.md rule 1).
import { useRef, useState, type ReactElement, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api/client'
import type { AnalystRun, Check, Comparison, Experiment, HumanDecision, MetricResult, Results as ResultsT } from '../api/types'
import { AnalystPanel } from '../components/AnalystPanel'
import { useWriteMode } from '../access'
import { CheckBadge, SandboxBadge, SimulatedBadge, SimulatedBanner, StatusIcon, StatusPill, VERDICT_TONE, VerdictIcon } from '../components/Badges'
import { CIMini, IntervalPlot, TrendChart } from '../components/Charts'
import { ErrorBox } from '../components/ErrorBox'
import { ExperimentTabs } from '../components/ExperimentTabs'
import { Details, Nudge, Term, type NudgeTone } from '../components/Help'
import { FileIcon, RepeatIcon, RocketIcon, XIcon } from '../components/icons'
import { PageHeader } from '../components/Layout'
import { Loading } from '../components/Loading'
import { NUDGE } from '../copy/nudges'
import { ANSWER, TRUST_CHIP } from '../copy/verdicts'
import type { TermId } from '../copy/glossary'
import {
  CHECK_TITLE,
  DIMENSION_LABEL,
  fmtAmount,
  fmtDays,
  fmtDiff,
  fmtDiffShort,
  fmtInt,
  fmtInterval,
  fmtP,
  fmtPct,
  fmtProb,
  fmtProgress,
  fmtRangeWords,
  fmtRelativeShort,
  fmtShares,
  fmtSigned,
  fmtTick,
  fmtValue,
  fmtValueShort,
  metricLabel,
  metricName,
  metricUnit,
  pEq,
  shortHash,
  VERDICT_LABEL,
} from '../format'
import { useAsync } from '../useAsync'
import { paths } from '../routes'

// --- trust ------------------------------------------------------------------------------

// What each check guards against, for the full trust panel. Numbers beside it come from the API.
const WHY: Record<string, string> = {
  sample_ratio_mismatch:
    'Checks that traffic was split the way it was planned. A mismatch almost always means a bug in assignment or logging, and it can bias every other number.',
  peeking:
    'A standard (fixed-horizon) test is only valid at the planned sample size. Every look at results before then is logged; repeated early looks make false wins more likely.',
  novelty_effect:
    'Compares the effect for users first exposed on each day. An effect that shrinks for later groups can be newness wearing off, so the long-run effect may be smaller.',
  power:
    "The chance this experiment could detect the target lift at its current size. With low power, \"no significant effect\" doesn't mean \"no effect\".",
  concentration:
    "Repeats the comparison without each group's top 1% of users. If the lift disappears, a few heavy users carry the average, not the typical one.",
}

const CHECK_TERM: Record<string, TermId> = {
  sample_ratio_mismatch: 'srm', peeking: 'peeking', novelty_effect: 'novelty', power: 'power', concentration: 'heavy_users',
}

function num(d: Record<string, unknown>, k: string): number | null {
  return typeof d[k] === 'number' ? (d[k] as number) : null
}

function detailRows(check: Check, r: ResultsT): [string, string][] {
  const d = check.details as Record<string, unknown>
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
        ['p-value', fmtP(num(d, 'p_value'))],
        ['Fails below', String(d.threshold ?? '–')],
      ]
    }
    case 'peeking':
      return [
        ['Design', String(d.design ?? '').replace('_', '-')],
        ['Looks before planned users', fmtInt(num(d, 'n_interim_looks'))],
        ['All logged looks', fmtInt(num(d, 'n_looks'))],
        ['Earliest look', d.earliest_look_fraction == null ? '–' : `${fmtProgress(num(d, 'earliest_look_fraction'))} of plan`],
      ]
    case 'novelty_effect':
      return d.trend === undefined
        ? [['Days compared', fmtInt(num(d, 'n_days'))]]
        : [
            ['Days compared', fmtInt(num(d, 'n_days'))],
            ['Trend per day', fmtSigned(num(d, 'slope'))],
            ['Trend p-value', fmtP(num(d, 'p_value'))],
            ['Pattern', String(d.trend)],
          ]
    case 'power':
      return d.achieved_power === undefined
        ? []
        : [
            ['Achieved power', fmtPct(num(d, 'achieved_power'), 0)],
            ['Target', fmtPct(num(d, 'target_power'), 0)],
            ['Target lift (MDE)', fmtSigned(num(d, 'mde'))],
            ['Detectable now', fmtSigned(num(d, 'mde_at_current_n'))],
            ['Progress', `${fmtProgress(num(d, 'progress'))} of planned users`],
          ]
    case 'concentration':
      return d.p_value_trimmed === undefined
        ? []
        : [
            ['Difference, all users', `${fmtSigned(num(d, 'diff_all'))} (${pEq(num(d, 'p_value_all'))})`],
            ['Without top 1%', `${fmtSigned(num(d, 'diff_trimmed'))} (${pEq(num(d, 'p_value_trimmed'))})`],
            ['Top 1% share, treatment', fmtPct(num(d, 'top_share_treatment'), 0)],
            ['Top 1% share, control', fmtPct(num(d, 'top_share_control'), 0)],
          ]
    default:
      return []
  }
}

function TrustCheck({ check, r, children }: { check: Check; r: ResultsT; children?: ReactElement }): ReactElement {
  const rows = detailRows(check, r)
  const term = CHECK_TERM[check.name]
  const title = CHECK_TITLE[check.name] ?? check.name
  return (
    <section className="check" id={`check-${check.name}`} data-check={check.name}>
      <div className="check-head">
        <h3 className="check-title">{term ? <Term id={term}>{title}</Term> : title}</h3>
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

/** One or two words per check, from the API's status and numbers. */
export function trustWord(check: Check, r: ResultsT): string {
  const d = check.details as Record<string, unknown>
  switch (check.name) {
    case 'peeking':
      if (check.status === 'warn' || check.status === 'fail') return `Looked early ${fmtInt(num(d, 'n_interim_looks'))}×`
      if (check.status === 'pass' && r.analysis_method === 'sequential') return 'Safe to look (sequential)'
      break
    case 'novelty_effect':
      if (check.status === 'pass' && d.trend === 'growing') return 'Growing over time'
      break
    case 'power':
      if (check.status === 'warn' || check.status === 'fail') return `Not enough (${fmtPct(num(d, 'achieved_power'), 0)} power)`
      break
  }
  return TRUST_CHIP[check.name]?.words[check.status] ?? check.message
}

function TrustChips({ r, c }: { r: ResultsT; c: Comparison | undefined }): ReactElement {
  return (
    <ul className="trust-chips" aria-label="Can I trust this?">
      {checksOf(r, c).map((check) => {
        const copy = TRUST_CHIP[check.name]
        return (
          <li key={check.name} className={`trust-chip s-${check.status}`} data-trust={check.name} data-status={check.status}>
            <span className="trust-icon"><StatusIcon status={check.status} /></span>
            <span className="trust-text">
              <span className="trust-name">
                {copy ? <Term id={copy.term}>{copy.name}</Term> : CHECK_TITLE[check.name]}
              </span>
              <span className="trust-word">{trustWord(check, r)}</span>
            </span>
          </li>
        )
      })}
    </ul>
  )
}

/** At most two nudges under the decision card, most important first (docs/design.md §3.4). */
function resultNudges(r: ResultsT, c: Comparison | undefined): { id: string; tone: NudgeTone; text: ReactNode }[] {
  const out: { id: string; tone: NudgeTone; text: ReactNode }[] = []
  const tone = (s: string): NudgeTone => (s === 'fail' ? 'fail' : 'warn')
  const key = r.experiment_key
  const srm = r.srm.details as Record<string, unknown>
  if (r.srm.status === 'warn' || r.srm.status === 'fail') {
    const actual = fmtShares((srm.observed_share as number[] | undefined) ?? [])
    const planned = fmtShares((srm.planned_share as number[] | undefined) ?? [])
    out.push({ id: `trust.srm:${key}`, tone: tone(r.srm.status), text: NUDGE.trustSrm(actual, planned) })
  }
  if (r.peeking.status === 'warn' || r.peeking.status === 'fail') {
    out.push({ id: `trust.peeking:${key}`, tone: tone(r.peeking.status),
      text: NUDGE.trustPeeking(fmtInt(num(r.peeking.details as Record<string, unknown>, 'n_interim_looks'))) })
  }
  if (c?.novelty && (c.novelty.status === 'warn' || c.novelty.status === 'fail')) {
    out.push({ id: `trust.novelty:${key}`, tone: tone(c.novelty.status), text: NUDGE.trustNovelty })
  }
  if (!r.collecting && c?.power && (c.power.status === 'warn' || c.power.status === 'fail')) {
    out.push({ id: `trust.power:${key}`, tone: tone(c.power.status), text: NUDGE.trustPower })
  }
  if (r.collecting) {
    const p = fmtProgress(r.progress)
    out.push({ id: `results.collecting:${key}`, tone: 'info',
      text: r.analysis_method === 'sequential' ? NUDGE.collectingSequential(p) : NUDGE.collectingFixed(p) })
  }
  if (r.amended) out.push({ id: `results.amended:${key}`, tone: 'info', text: NUDGE.amended })
  return out.slice(0, 2)
}

// --- a. decision card -----------------------------------------------------------------------

function DecisionCard({ r, c }: { r: ResultsT; c: Comparison | undefined }): ReactElement {
  const tone = VERDICT_TONE[r.verdict]
  return (
    <section className={`decision v-${tone}`} aria-label="Verdict" data-verdict={r.verdict}>
      <div className="decision-top">
        <span className={`verdict-pill v-${tone}`}>
          <VerdictIcon verdict={r.verdict} />
          {VERDICT_LABEL[r.verdict]}
        </span>
        {r.is_simulated && <SimulatedBadge />}
      </div>
      <p className="answer" data-testid="answer">{ANSWER[r.verdict]}</p>
      <h2 className="decision-why">{r.headline}</h2>
      {c && r.verdict !== 'ship' && c.decision.reasons.length > 0 && (
        <ul className="decision-reasons">
          {c.decision.reasons.map((reason) => <li key={reason}>{reason}</li>)}
        </ul>
      )}
      <TrustChips r={r} c={c} />
      <p className="decision-meta">
        {fmtInt(r.n_units)} of {fmtInt(r.planned_units)} planned users ({fmtProgress(r.progress)})
        {' · '}{fmtDays(r.days_running)}{' · '}
        {r.analysis_method === 'sequential'
          ? <Term id="sequential">sequential</Term>
          : <Term id="fixed_horizon">fixed horizon</Term>}
      </p>
    </section>
  )
}

// --- b. primary metric ------------------------------------------------------------------------

function PrimaryCard({ r, c, exp }: { r: ResultsT; c: Comparison; exp: Experiment }): ReactElement {
  const p = c.primary
  const level = fmtPct(1 - r.alpha, 0)
  const doc = exp.preregistration.document
  const name = metricName({ key: p.key, type: p.type, quantile: p.quantile })
  const head = (
    <div className="card-head">
      <h2><Term id="primary_metric">{name}</Term></h2>
      <span className="sub mono" title="Metric key">{metricLabel(p)}</span>
    </div>
  )
  if (p.status !== 'ok' || p.diff == null || !p.ci || p.ci[0] == null || p.ci[1] == null) {
    return (
      <section className="card" aria-label="Primary metric">
        {head}
        <div className="card-body"><div className="note-box">{p.message ?? 'No result yet.'}</div></div>
      </section>
    )
  }
  const av = p.always_valid
  const pi = c.probability_of_improvement
  const better = doc.primary_metric.direction === 'increase' ? 'right' : 'left'
  return (
    <section className="card" aria-label="Primary metric">
      {head}
      <div className="card-body">
        <div className="primary-headline">
          <span className="primary-diff" data-testid="primary-diff">{fmtDiffShort(p, p.diff)}</span>
          {metricUnit(p) === 'pct' && <Term id="pts" />}
          {p.relative_lift != null && (
            <span className="primary-rel">({fmtRelativeShort(p.relative_lift)}<span className="sr-only"> relative</span>)</span>
          )}
        </div>
        <p className="primary-range">
          <Term id="ci">{fmtRangeWords(p, p.ci)}</Term>
          <span className="faint"> · </span>
          <span className="nowrap">{fmtValueShort(p, p.control_value)} → {fmtValueShort(p, p.treatment_value)}</span>
        </p>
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
          The bar shows where the true effect probably is. Fully {better} of 0 means a real improvement. Dashed lines mark
          no change and your target lift ({fmtDiffShort(p, doc.mde)}).
        </p>
        <Details>
          <dl className="kv wide">
            <dt>Difference ({level} range)</dt><dd>{fmtDiff(p, p.diff)} ({fmtInterval(p, p.ci)})</dd>
            <dt><Term id="p_value">p-value</Term></dt>
            <dd>{pEq(p.p_value)}{p.significant ? ' · significant' : ' · not significant'}</dd>
            {av && <><dt>Always-valid p-value</dt><dd>{pEq(av.p_value)}</dd></>}
            <dt><Term id="prob_improvement">Chance it's better</Term></dt>
            <dd data-testid="prob-improvement">{fmtProb(pi?.probability)}</dd>
            <dt>Test used</dt>
            <dd>
              {p.method?.replaceAll('_', ' ') ?? '–'}
              {pi && <span className="faint"> · {pi.method === 'beta_binomial' && pi.prior ? `Bayesian, Beta(${pi.prior[0]}, ${pi.prior[1]}) prior` : 'Bayesian, flat prior'}</span>}
            </dd>
            <dt>Users</dt><dd>{r.control_variant} {fmtInt(p.n_control)} · {c.variant} {fmtInt(p.n_treatment)}</dd>
            <dt>Values</dt><dd>{fmtValue(p, p.control_value)} → {fmtValue(p, p.treatment_value)}</dd>
          </dl>
        </Details>
      </div>
    </section>
  )
}

// --- c. guardrails ------------------------------------------------------------------------------

function toneVar(status: string | undefined): string {
  return status === 'fail' ? 'var(--bad)' : status === 'warn' ? 'var(--warn)' : status === 'pass' ? 'var(--good)' : 'var(--series)'
}

function signedLimit(g: MetricResult): number | null {
  const gr = g.guardrail
  return gr ? (gr.worse_direction === 'increase' ? gr.max_degradation : -gr.max_degradation) : null
}

/** "Response time (p95) rose 45 ms; the limit is +300 ms." plus what the status means. */
function guardrailSentence(g: MetricResult): { moved: string; tail: string } {
  const gr = g.guardrail
  const moved = g.diff == null ? 'has no result yet'
    : g.diff === 0 ? "didn't change" : `${g.diff > 0 ? 'rose' : 'fell'} ${fmtAmount(g, g.diff)}`
  const limit = signedLimit(g)
  const lim = limit == null ? '' : `; the limit is ${fmtDiffShort(g, limit)}`
  if (!gr) return { moved: moved + lim, tail: g.message ?? '' }
  const worst = gr.harm_ci[1] == null ? null : gr.worse_direction === 'increase' ? gr.harm_ci[1] : -gr.harm_ci[1]
  const tail = gr.status === 'pass' ? `Worst case ${fmtDiffShort(g, worst)}, still within the limit.`
    : gr.status === 'fail' ? 'This guardrail failed.'
      : gr.status === 'warn' ? 'Not enough data yet to rule out going over.'
        : g.message ?? 'Not enough data yet.'
  return { moved: moved + lim, tail }
}

function Guardrails({ c, r }: { c: Comparison; r: ResultsT }): ReactElement {
  return (
    <section className="card" aria-label="Guardrails">
      <div className="card-head">
        <h2><Term id="guardrail">Guardrails</Term></h2>
        <span className="sub">Must not get worse than the limits you set</span>
      </div>
      <div className="card-body">
        {c.guardrails.length === 0 ? (
          <p className="muted">No guardrails were set in the plan.</p>
        ) : (
          <ul className="checklist">
            {c.guardrails.map((g) => {
              const gr = g.guardrail
              const s = guardrailSentence(g)
              return (
                <li key={g.key} data-guardrail={g.key} data-status={gr?.status}>
                  <span className={`check-mark s-${gr?.status ?? 'insufficient_data'}`}>
                    <StatusIcon status={gr?.status ?? 'insufficient_data'} />
                    <span className="sr-only">{gr?.status ?? 'no result'}</span>
                  </span>
                  <div className="checklist-text">
                    <p><strong>{metricName({ key: g.key, type: g.type, quantile: g.quantile })}</strong> {s.moved}. {s.tail}</p>
                    {gr?.message && <p className="small muted">{gr.message}</p>}
                  </div>
                  <CIMini estimate={g.diff} ci={g.ci} tone={toneVar(gr?.status)} limit={signedLimit(g)}
                    label={`${g.key} change ${fmtInterval(g, g.ci)}`} />
                </li>
              )
            })}
          </ul>
        )}
        {c.guardrails.length > 0 && (
          <Details>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Metric</th><th className="num">Change</th><th className="num">Limit</th>
                    <th className="num">Worst case</th><th className="num">{fmtPct(1 - r.alpha, 0)} range</th>
                  </tr>
                </thead>
                <tbody>
                  {c.guardrails.map((g) => {
                    const gr = g.guardrail
                    return (
                      <tr key={g.key}>
                        <td className="mono">{metricLabel(g)}<div className="faint small">{DIMENSION_LABEL[g.dimension]}</div></td>
                        <td className="num">{fmtDiff(g, g.diff)}</td>
                        <td className="num">{fmtDiff(g, signedLimit(g))}</td>
                        <td className="num">{gr?.harm_ci[1] != null ? fmtDiff(g, gr.worse_direction === 'increase' ? gr.harm_ci[1] : -gr.harm_ci[1]) : '–'}</td>
                        <td className="num">{fmtInterval(g, g.ci)}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            <p className="chart-caption">
              "Worst case" is the end of the range in the harmful direction. A pass means the whole range stays inside the limit.
            </p>
          </Details>
        )}
      </div>
    </section>
  )
}

// --- details ------------------------------------------------------------------------------------

const ROLE_LABEL = { primary: 'Primary', secondary: 'Secondary', guardrail: 'Guardrail' } as const

function Scorecard({ c, r }: { c: Comparison; r: ResultsT }): ReactElement {
  const metrics: MetricResult[] = [c.primary, ...c.secondaries, ...c.guardrails]
  const dims = (['behavior', 'quality', 'latency', 'cost'] as const).map((d) => ({ d, rows: metrics.filter((m) => m.dimension === d) }))
  const correction = r.multiple_comparison === 'holm'
    ? <Term id="holm">Holm</Term> : <Term id="bh">Benjamini–Hochberg</Term>
  return (
    <section className="card" aria-label="Scorecard">
      <div className="card-head">
        <h2>Behavior, quality, latency and cost</h2>
        <span className="sub">Secondary metrics corrected with {correction}</span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Metric</th>
              <th className="num">{r.control_variant}</th>
              <th className="num">{c.variant}</th>
              <th className="num">Difference</th>
              <th>{fmtPct(1 - r.alpha, 0)} range</th>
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
        Every analysis shown was in the locked plan. There are no exploratory analyses in this table.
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
            {metricName({ key: m.key, type: m.type, quantile: m.quantile })} <span className="role">{ROLE_LABEL[m.role]}</span>
            <div className="mono faint">{metricLabel(m)}</div>
          </td>
          <td className="num">{fmtValue(m, m.control_value)}</td>
          <td className="num">{fmtValue(m, m.treatment_value)}</td>
          <td className="num">{fmtDiff(m, m.diff)}</td>
          <td>
            {m.status === 'ok' ? <span className="small muted num">{fmtInterval(m, m.ci)}</span>
              : <span className="small faint">{m.message}</span>}
          </td>
          <td className="num">
            {fmtP(m.p_value)}
            {m.adjusted_p_value != null && <span className="faint"> ({fmtP(m.adjusted_p_value)})</span>}
          </td>
          <td>
            {m.guardrail ? <CheckBadge status={m.guardrail.status} />
              : m.significant == null ? <span className="faint">–</span>
                : <span className={`badge ${m.significant ? 'info' : ''}`}>{m.significant ? 'Significant' : 'Not significant'}</span>}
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
        <h2><Term id="segment">Segments</Term></h2>
        <span className="badge warn" data-exploratory="true">Exploratory</span>
        <span className="sub">{metricName(c.primary)} by segment</span>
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
              <th className="num">{level} range</th>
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
        <h2><Term id="offline_eval">Offline vs online</Term></h2>
        <Link to={paths.offlineOnline} className="small">Across all experiments →</Link>
      </div>
      {c.offline_online.length === 0 ? (
        <div className="card-body"><p className="muted">No offline eval scores were recorded before launch.</p></div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Offline eval</th><th>Metric</th><th className="num">Predicted</th><th className="num">Observed</th>
                <th>Direction</th><th className="num">Gap (p)</th>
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
                    {o.direction_agrees == null ? <span className="faint">–</span>
                      : <CheckBadge status={o.direction_agrees ? 'pass' : 'fail'} text={o.direction_agrees ? 'Agrees' : 'Disagrees'} />}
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
    <div className="card" aria-label="Data summary">
      <div className="tiles">
        <div className="tile">
          <div className="tile-label">Users</div>
          <div className="tile-value">{fmtInt(r.n_units)}</div>
          <div className="tile-sub">{fmtProgress(r.progress)} of planned {fmtInt(r.planned_units)}</div>
        </div>
        <div className="tile">
          <div className="tile-label">Days running</div>
          <div className="tile-value">{fmtDays(r.days_running)}</div>
          <div className="tile-sub">{r.arms.map((a) => `${a.variant} ${fmtInt(a.n_units)}`).join(' · ')}</div>
        </div>
        <div className="tile">
          <div className="tile-label">Analysis</div>
          <div className="tile-value">{r.analysis_method === 'sequential' ? 'Sequential' : 'Fixed horizon'}</div>
          <div className="tile-sub">alpha {r.alpha} · power target {fmtPct(pre.document.power, 0)}</div>
        </div>
        <div className="tile">
          <div className="tile-label"><Term id="lock_hash">Plan fingerprint</Term></div>
          <div className="tile-value mono" title={pre.sha256 ?? ''}>{shortHash(pre.sha256, 14)}</div>
          <div className="tile-sub">
            {pre.integrity === 'verified' ? 'Verified: unchanged since lock' : `Integrity: ${pre.integrity}`}
            {pre.amendments.length > 0 && ` · ${pre.amendments.length} amendment(s)`}
          </div>
        </div>
      </div>
    </div>
  )
}

// --- e. decide ------------------------------------------------------------------------------------

const DECISIONS: HumanDecision[] = ['Launch', 'Iterate', 'Kill']
const DECISION_ICON = { Launch: RocketIcon, Iterate: RepeatIcon, Kill: XIcon } as const

/** Conclude: the human decision, defaulting to the reviewer's recommendation. Final. */
function ConcludeButton({ exp, run, primary }: { exp: Experiment; run: AnalystRun | null; primary: boolean }): ReactElement {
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
      .then(() => { ref.current?.close(); navigate(paths.memo(exp.key)) }, (e: unknown) => setError(e))
      .finally(() => setBusy(false))
  }
  return (
    <>
      <button type="button" className={`btn ${primary ? 'primary' : ''}`} onClick={open}>{primary ? 'Conclude' : 'Conclude anyway'}</button>
      <dialog ref={ref} aria-labelledby="conclude-title">
        <div className="dialog-body">
          <h2 id="conclude-title">Conclude the experiment</h2>
          <p className="muted">
            Records your decision in a frozen decision memo. This is final: the memo can't be edited
            {exp.status === 'running' ? ', and this also stops the experiment' : ''}.
            {!run && ' No second opinion has been run yet, so the reviewer runs first (this uses free AI quota).'}
          </p>
          {exp.is_simulated && <Nudge id="conclude.simulated" tone="info" dismissible={false}>{NUDGE.concludeSimulated}</Nudge>}
          <fieldset className="decision-choice">
            <legend>Decision</legend>
            {DECISIONS.map((d) => {
              const Icon = DECISION_ICON[d]
              return (
                <label key={d} className={`decision-option v-${d === 'Launch' ? 'launch' : d === 'Iterate' ? 'iterate' : 'kill'}`}>
                  <input type="radio" name="decision" value={d} checked={decision === d} onChange={() => setDecision(d)} />
                  <Icon width={15} />
                  {d}{recommended === d && <span className="faint small"> (reviewer's recommendation)</span>}
                </label>
              )
            })}
          </fieldset>
          {recommended && decision !== recommended && (
            <Nudge id="conclude.override" tone="warn" dismissible={false}>{NUDGE.concludeOverride(recommended)}</Nudge>
          )}
          <label className="field">
            <span className="field-label">Why? (required)</span>
            <textarea value={rationale} onChange={(e) => setRationale(e.target.value)}
              placeholder="One or two sentences for the memo, e.g. Clear win, guardrails held, cost increase acceptable." />
          </label>
          <label className="field">
            <span className="field-label">Decided by (required)</span>
            <input value={by} onChange={(e) => setBy(e.target.value)} placeholder="Name or team" />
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

// --- page -------------------------------------------------------------------------------------------

export function Results(): ReactElement {
  const { key = '' } = useParams()
  const mode = useWriteMode()
  const [run, setRun] = useState<AnalystRun | null>(null)
  const latest = useAsync(() => api.latestRun(key, 'analysis'), [key])
  const { data, error, loading, slow, reload } = useAsync(
    () => Promise.all([api.results(key), api.getExperiment(key)]),
    [key],
  )
  const [tab, setTab] = useState(0)

  if (loading) return <Loading label="Computing results…" slow={slow} />
  if (error || !data) {
    return (
      <div className="stack">
        <ErrorBox error={error ?? new Error('Not found')} onRetry={reload} what="this experiment's results" scope="experiment" />
        <Link to={paths.plan(key)}>Open the plan</Link>
      </div>
    )
  }
  const [r, exp] = data
  const c = r.comparisons[Math.min(tab, r.comparisons.length - 1)]
  const level = fmtPct(1 - r.alpha, 0)
  const ready = r.status === 'stopped' || (r.status === 'running' && r.verdict !== 'keep_running' && r.verdict !== 'not_started')
  const canConclude = mode === 'admin' && !exp.is_sandbox && (r.status === 'running' || r.status === 'stopped')
  const currentRun = run ?? latest.data ?? null

  return (
    <>
      <div className="page-head">
        <div>
          <PageHeader crumbs={[{ label: 'Experiments', to: paths.experiments }, { label: r.name }]} simulated={r.is_simulated} />
          <h1>{r.name}</h1>
          <div className="meta">
            <StatusPill status={r.status} />
            {exp.is_sandbox && <SandboxBadge />}
            {r.is_simulated && <SimulatedBadge />}
            {r.amended && <span className="badge outline">Amended after locking</span>}
          </div>
        </div>
        <div className="row">
          {canConclude && <ConcludeButton exp={exp} run={currentRun} primary={ready} />}
          {r.status === 'concluded' && (
            <Link to={paths.memo(key)} className="btn primary"><FileIcon width={15} />View memo</Link>
          )}
        </div>
      </div>
      <ExperimentTabs expKey={key} status={r.status} />
      {r.is_simulated && <SimulatedBanner />}
      {r.status === 'concluded' && (
        <div className="note-box" role="status" style={{ marginBottom: 16 }}>
          <strong>Concluded.</strong> The decision and its memo are frozen. <Link to={paths.memo(key)}>Read the decision memo</Link>.
        </div>
      )}
      {!canConclude && ready && (
        <p className="small muted" style={{ marginBottom: 12 }}>
          {mode === 'admin' ? "Recording a decision isn't available for sandbox experiments." : "Recording a decision needs the admin token (Settings); it isn't available in sandboxes yet."}
        </p>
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
        <DecisionCard r={r} c={c} />
        {resultNudges(r, c).map((n) => <Nudge key={n.id} id={n.id} tone={n.tone}>{n.text}</Nudge>)}
        {c && <PrimaryCard r={r} c={c} exp={exp} />}
        {c && <Guardrails r={r} c={c} />}
        <AnalystPanel expKey={key} job="analysis" simulated={r.is_simulated}
          canRun={r.status === 'running' || r.status === 'stopped'} onRun={setRun} />
        <Details label="Show all details" hideLabel="Hide all details" className="all-details">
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
        </Details>
      </div>
    </>
  )
}
