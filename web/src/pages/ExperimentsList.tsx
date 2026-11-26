import type { ReactElement } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import type { ExperimentSummary } from '../api/types'
import { SimulatedBadge, StatusPill, VerdictBadge } from '../components/Badges'
import { ErrorBox } from '../components/ErrorBox'
import { PlusIcon } from '../components/icons'
import { fmtDays, fmtInt, fmtProgress } from '../format'
import { useAsync } from '../useAsync'

function target(s: ExperimentSummary): string {
  return s.status === 'draft' || s.status === 'locked' ? `/experiments/${s.key}` : `/experiments/${s.key}/results`
}

export function ExperimentsList(): ReactElement {
  const { data, error, loading } = useAsync(() => api.listExperiments(), [])
  const navigate = useNavigate()

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Experiments</h1>
          <p className="muted small" style={{ marginTop: 4 }}>
            Every verdict applies the experiment's pre-registered decision rule to the stats engine's results.
          </p>
        </div>
        <Link to="/new" className="btn primary"><PlusIcon width={15} />New experiment</Link>
      </div>
      <div className="card">
        {loading && <div className="loading">Loading experiments…</div>}
        {error && <div className="card-body" style={{ paddingTop: 16 }}><ErrorBox error={error} /></div>}
        {data && data.length === 0 && (
          <div className="empty">No experiments yet. Create one, or run the seed script for simulated examples.</div>
        )}
        {data && data.length > 0 && (
          <div className="table-wrap">
            <table aria-label="Experiments">
              <thead>
                <tr>
                  <th style={{ minWidth: 300 }}>Experiment</th>
                  <th>Status</th>
                  <th>Primary metric</th>
                  <th className="num">Days running</th>
                  <th>Sample</th>
                  <th>Quick verdict</th>
                </tr>
              </thead>
              <tbody>
                {data.map((s) => (
                  <tr key={s.key} className="clickable" data-key={s.key} onClick={() => navigate(target(s))}>
                    <td>
                      <Link to={target(s)} onClick={(e) => e.stopPropagation()} style={{ fontWeight: 600, color: 'var(--ink)' }}>
                        {s.name}
                      </Link>
                      <div className="row" style={{ gap: 6, marginTop: 3 }}>
                        <span className="faint mono">{s.key}</span>
                        {s.is_simulated && <SimulatedBadge />}
                        {s.amended && <span className="badge outline" title="Pre-registration amended after locking">Amended</span>}
                      </div>
                    </td>
                    <td><StatusPill status={s.status} /></td>
                    <td>
                      <span className="mono">{s.primary_metric.key}</span>{' '}
                      <span className="faint small">
                        {s.primary_metric.direction === 'increase' ? '↑' : '↓'} {s.primary_metric.type}
                      </span>
                    </td>
                    <td className="num">{fmtDays(s.days_running)}</td>
                    <td style={{ minWidth: 150 }}>
                      {s.n_units != null && s.planned_units ? (
                        <>
                          <div className="progress" aria-hidden="true" title={fmtProgress(s.progress)}>
                            <span style={{ width: `${Math.min(100, (s.progress ?? 0) * 100)}%` }} />
                          </div>
                          <div className="small muted num" style={{ textAlign: 'left', marginTop: 3 }}>
                            {fmtInt(s.n_units)} / {fmtInt(s.planned_units)} ({fmtProgress(s.progress)})
                          </div>
                        </>
                      ) : (
                        <span className="faint small">{s.planned_units ? `Plan: ${fmtInt(s.planned_units)}` : '–'}</span>
                      )}
                    </td>
                    <td>
                      <div className="row" style={{ gap: 8, flexWrap: 'nowrap' }}>
                        <VerdictBadge verdict={s.verdict} />
                        <span className="small muted">{s.headline}</span>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  )
}
