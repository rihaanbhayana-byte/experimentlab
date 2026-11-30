import type { ReactElement } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import type { ExperimentSummary } from '../api/types'
import { SandboxBadge, SimulatedBadge, StatusIcon, VerdictBadge } from '../components/Badges'
import { ErrorBox } from '../components/ErrorBox'
import { FlagIcon, PlusIcon } from '../components/icons'
import { HowItWorksButton, usePageHeader } from '../components/Layout'
import { Loading } from '../components/Loading'
import { HOME } from '../copy/home'
import { TRUST_LIGHT } from '../copy/verdicts'
import { READINESS_LABEL } from '../copy/overview'
import { VERDICT_LABEL, directionHint, fmtElapsed, fmtInt, fmtProgress, metricName } from '../format'
import { experimentHome, paths } from '../routes'
import { useAsync } from '../useAsync'
import { groupExperiments, progressState, reachedPlan } from './listGroups'

const target = experimentHome

/** Filters from the URL (the Overview's KPI cards link here with them). Each value can be a
 * comma list. They filter the list the API returned; nothing is computed. */
const FILTER_KEYS = ['status', 'readiness', 'verdict'] as const
type FilterKey = (typeof FILTER_KEYS)[number]

export function applyFilters(list: ExperimentSummary[], params: URLSearchParams): ExperimentSummary[] {
  const active = FILTER_KEYS.map((k) => [k, params.get(k)?.split(',').filter(Boolean) ?? []] as const)
    .filter(([, v]) => v.length > 0)
  return list.filter((s) => active.every(([k, values]) => values.includes(String(s[k as FilterKey] ?? ''))))
}

function filterLabel(params: URLSearchParams): string | null {
  const parts: string[] = []
  const status = params.get('status')
  const readiness = params.get('readiness')
  const verdict = params.get('verdict')
  if (verdict === 'ship') parts.push('Recommended launches')
  else if (verdict) parts.push(`Verdict: ${verdict.split(',').map((v) => VERDICT_LABEL[v as keyof typeof VERDICT_LABEL] ?? v).join(', ')}`)
  if (readiness) parts.push(readiness.split(',').map((r) => READINESS_LABEL[r as keyof typeof READINESS_LABEL] ?? r).join(', '))
  if (status && verdict !== 'ship') parts.push(status.split(',').map((x) => x[0]!.toUpperCase() + x.slice(1)).join(', '))
  return parts.length ? parts.join(' · ') : null
}

// The track shows 0–125% of plan so overshoot stays visible; the marker sits at 100%.
const TRACK_MAX = 1.25

function Progress({ s }: { s: ExperimentSummary }): ReactElement {
  if (s.n_units == null || !s.planned_units) {
    return <span className="faint small">{s.planned_units ? `Plan: ${fmtInt(s.planned_units)} users` : '–'}</span>
  }
  const state = progressState(s)
  const width = (Math.min(s.progress ?? 0, TRACK_MAX) / TRACK_MAX) * 100
  return (
    <div data-progress-state={state}>
      <div className={`progress-track p-${state}`} aria-hidden="true">
        <span className="progress-fill" style={{ width: `${width}%` }} />
        <span className="progress-mark" style={{ left: `${100 / TRACK_MAX}%` }} title="Planned sample (100%)" />
      </div>
      <div className="small muted num" style={{ marginTop: 4, textAlign: 'left' }}>
        {fmtInt(s.n_units)} of {fmtInt(s.planned_units)} users ({fmtProgress(s.progress)})
      </div>
    </div>
  )
}

/** The trust light: icon and word, never color alone. */
function TrustLight({ s }: { s: ExperimentSummary }): ReactElement {
  if (!s.trust) return <span className="faint small">–</span>
  return (
    <span className={`trust-light s-${s.trust}`} data-trust-light={s.trust}>
      <StatusIcon status={s.trust} />{TRUST_LIGHT[s.trust]}
    </span>
  )
}

function Row({ s, onOpen }: { s: ExperimentSummary; onOpen: () => void }): ReactElement {
  const reached = reachedPlan(s)
  const dir = directionHint(s.primary_metric.direction)
  const stoppedShort = s.status === 'stopped' && !reached && s.progress != null
  return (
    <tr className={`clickable${reached ? ' attn' : ''}`} data-key={s.key} onClick={onOpen}>
      <td>
        <Link to={target(s)} onClick={(e) => e.stopPropagation()} className="row-title">{s.name}</Link>
        {s.hypothesis && <div className="row-hypothesis" title={s.hypothesis}>{s.hypothesis}</div>}
        {reached && (
          <div className="attn-label" data-reached-plan><FlagIcon width={13} />{HOME.reached}</div>
        )}
        {stoppedShort && <div className="small muted" style={{ marginTop: 2 }}>{HOME.stoppedEarly(fmtProgress(s.progress))}</div>}
        {s.status !== 'draft' && s.status !== 'locked' && <div className="small muted row-reason">{s.headline}</div>}
        <div className="row" style={{ gap: 6, marginTop: 4 }}>
          {s.is_sandbox && <SandboxBadge />}
          {s.is_simulated && <SimulatedBadge />}
          {s.amended && <span className="badge outline" title="The plan was changed after locking">Amended</span>}
        </div>
      </td>
      <td title={s.primary_metric.key} className="nowrap">
        {metricName(s.primary_metric)}{' '}
        <span className="faint" title={dir.text}>{dir.arrow}<span className="sr-only"> ({dir.text})</span></span>
      </td>
      <td style={{ minWidth: 170 }}>
        <Progress s={s} />
        <div className="small muted" data-experiment-status={s.status}>{fmtElapsed(s.status, s.days_running)}</div>
      </td>
      <td><TrustLight s={s} /></td>
      <td>{s.status === 'draft' || s.status === 'locked' ? <span className="faint small">–</span> : <VerdictBadge verdict={s.verdict} />}</td>
    </tr>
  )
}

export function ExperimentsList(): ReactElement {
  usePageHeader([{ label: 'Experiments' }])
  const { data, error, loading, slow, reload } = useAsync(() => api.listExperiments(), [])
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const filtered = data ? applyFilters(data, params) : null
  const groups = filtered ? groupExperiments(filtered) : []
  const label = filterLabel(params)

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Experiments</h1>
          <p className="muted small" style={{ marginTop: 4 }}>{HOME.subtitle}</p>
          {groups.length > 0 && (
            <div className="small home-summary">
              <span data-summary>{groups.map((g) => HOME.summary[g.group](g.items.length)).join(' · ')}</span>
              <span className="faint"> · </span>
              <HowItWorksButton />
            </div>
          )}
        </div>
        <Link to={paths.newExperiment} className="btn primary"><PlusIcon />New experiment</Link>
      </div>
      {label && (
        <div className="filter-bar" role="status" data-filter>
          <span className="small">Showing: <strong>{label}</strong></span>
          <button type="button" className="link-btn small" onClick={() => setParams({})}>Clear filters</button>
        </div>
      )}
      <div className="card">
        {loading && <Loading label="Loading experiments…" slow={slow} lines={3} />}
        {error && <div className="card-body" style={{ paddingTop: 16 }}><ErrorBox error={error} onRetry={reload} what="the experiments list" /></div>}
        {data && data.length === 0 && (
          <div className="empty stack" style={{ gap: 10, justifyItems: 'center' }}>
            <p>{HOME.empty}</p>
            <p><Link to={paths.newExperiment} className="btn">Create your first experiment</Link></p>
            <p className="faint small">{HOME.emptySeed}</p>
            <HowItWorksButton />
          </div>
        )}
        {data && data.length > 0 && filtered?.length === 0 && (
          <div className="empty">
            <p>No experiments match these filters.</p>
            <button type="button" className="btn" onClick={() => setParams({})}>Clear filters</button>
          </div>
        )}
        {filtered && filtered.length > 0 && (
          <div className="table-wrap">
            <table aria-label="Experiments" className="exp-table">
              <thead>
                <tr>
                  <th style={{ minWidth: 260 }}>Experiment</th>
                  <th>Primary metric</th>
                  <th>Progress to plan</th>
                  <th>Trust</th>
                  <th>Verdict</th>
                </tr>
              </thead>
              {groups.map((g) => (
                <tbody key={g.group} data-group={g.group}>
                  <tr className="group-row"><th colSpan={5} scope="colgroup">{HOME.groups[g.group]}</th></tr>
                  {g.items.map((s) => <Row key={s.key} s={s} onOpen={() => navigate(target(s))} />)}
                </tbody>
              ))}
            </table>
          </div>
        )}
      </div>
    </>
  )
}
