// Offline vs online (docs/design.md §5.5): do our offline evals predict real results?
// One sentence and one chart; the stats engine's calibration numbers sit behind details.
import type { ReactElement } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import { CheckBadge, SimulatedBadge, SimulatedBanner } from '../components/Badges'
import { ScatterPlot } from '../components/Charts'
import { ErrorBox } from '../components/ErrorBox'
import { Details, Nudge, Term } from '../components/Help'
import { Loading } from '../components/Loading'
import { NUDGE } from '../copy/nudges'
import { DASH, fmtInt, fmtP, fmtPct, fmtSigned } from '../format'
import { useAsync } from '../useAsync'
import { paths } from '../routes'

const two = (x: number | null): string => (x == null ? DASH : x.toFixed(2))

export function OfflineOnline(): ReactElement {
  const { data, error, loading, slow, reload } = useAsync(() => api.calibration(), [])
  if (loading) return <Loading label="Comparing offline and online…" slow={slow} lines={2} />
  if (error || !data) return <ErrorBox error={error ?? new Error('Failed')} onRetry={reload} what="the offline vs online comparison" />
  const cal = data.calibration
  const points = data.rows
    .filter((r) => r.online_delta != null)
    .map((r) => ({ id: `${r.experiment_key}-${r.variant}-${r.eval_name}`, label: r.name, x: r.offline_delta, y: r.online_delta as number, agrees: r.direction_agrees }))

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Offline vs online</h1>
          <div className="meta">
            {data.is_simulated && <SimulatedBadge />}
            <span>Do our <Term id="offline_eval">offline evals</Term> predict what real users do?</span>
          </div>
        </div>
      </div>
      {data.is_simulated && <SimulatedBanner what="At least one experiment in this comparison" />}
      {data.rows.length === 0 ? (
        <div className="card empty">
          <p>Nothing to compare yet. Once experiments with offline eval scores finish, this shows whether your evals predict real users.</p>
          <p style={{ marginTop: 12 }}><Link to={paths.experiments} className="btn">Go to experiments</Link></p>
        </div>
      ) : (
        <div className="stack">
          <p className="answer" data-testid="offline-answer">
            {cal.status === 'ok' && cal.sign_agreement_rate != null ? (
              <>Across {fmtInt(cal.n)} comparisons, offline evals called the direction right {fmtPct(cal.sign_agreement_rate, 0)} of the time.</>
            ) : (
              <>Not enough finished experiments yet to judge your offline evals.</>
            )}
          </p>
          {/* With few comparisons a correlation is noise: show direction agreement only (fewer than 5). */}
          {cal.status === 'ok' && cal.pearson_r != null && cal.n >= 5 && (
            <p className="muted">
              {cal.pearson_r >= 0 ? 'Bigger offline gains went with bigger real gains' : 'Bigger offline gains went with smaller real gains'}{' '}
              (<Term id="correlation">correlation</Term> {two(cal.pearson_r)}).
            </p>
          )}
          {cal.n < 5 && <Nudge id="offline.few" tone="info">{NUDGE.offlineFew(fmtInt(cal.n))}</Nudge>}
          <section className="card" aria-label="Offline vs online scatter">
            <div className="card-head">
              <h2>Predicted vs real effect</h2>
              <span className="sub">● agreed on direction · ✕ disagreed · on the dotted line = predicted exactly</span>
            </div>
            <div className="card-body">
              {points.length
                ? <ScatterPlot points={points} format={(v) => fmtSigned(v)} />
                : <p className="muted">No experiments have both offline scores and online results yet.</p>}
              {data.is_simulated && <p className="chart-caption">Simulated data.</p>}
            </div>
          </section>
          <Details>
            <div className="grid-results">
              <section className="card" aria-label="Experiments compared">
                <div className="card-head"><h2>Experiments</h2></div>
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr><th>Experiment</th><th>Offline eval</th><th>Metric</th><th className="num">Predicted</th><th className="num">Observed</th><th>Direction</th></tr>
                    </thead>
                    <tbody>
                      {data.rows.map((r) => (
                        <tr key={`${r.experiment_key}-${r.variant}-${r.eval_name}`}>
                          <td><Link to={paths.results(r.experiment_key)}>{r.name}</Link> {r.is_simulated && <SimulatedBadge />}</td>
                          <td>{r.eval_name}</td>
                          <td className="mono">{r.metric_key}</td>
                          <td className="num">{fmtSigned(r.offline_delta)}</td>
                          <td className="num">{fmtSigned(r.online_delta)}</td>
                          <td>{r.direction_agrees == null ? DASH : <CheckBadge status={r.direction_agrees ? 'pass' : 'fail'} text={r.direction_agrees ? 'Agrees' : 'Disagrees'} />}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
              <aside className="card" aria-label="Calibration">
                <div className="card-head"><h2>Calibration</h2><span className="sub">stats engine</span></div>
                <div className="card-body stack" style={{ gap: 12 }}>
                  {cal.status === 'insufficient_data' ? (
                    <div className="note-box">Need at least 3 experiments with varied results to estimate calibration (have {cal.n}).</div>
                  ) : (
                    <dl className="kv">
                      <dt>Comparisons</dt><dd>{cal.n}</dd>
                      <dt>Direction agreement</dt><dd>{fmtPct(cal.sign_agreement_rate, 0)}</dd>
                      <dt><Term id="correlation">Pearson r</Term> (p)</dt><dd>{two(cal.pearson_r)} ({fmtP(cal.pearson_p)})</dd>
                      <dt>Spearman ρ (p)</dt><dd>{two(cal.spearman_rho)} ({fmtP(cal.spearman_p)})</dd>
                      <dt>Slope (online on offline)</dt><dd>{two(cal.slope)}</dd>
                    </dl>
                  )}
                  {cal.n < 10 && (
                    <p className="small muted">
                      With only {cal.n} experiments, correlation and slope are very uncertain. Treat direction agreement as the
                      main signal until more experiments accumulate.
                    </p>
                  )}
                </div>
              </aside>
            </div>
          </Details>
        </div>
      )}
    </>
  )
}
