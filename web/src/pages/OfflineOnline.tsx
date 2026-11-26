import type { ReactElement } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import { CheckBadge, SimulatedBadge, SimulatedBanner } from '../components/Badges'
import { ScatterPlot } from '../components/Charts'
import { ErrorBox } from '../components/ErrorBox'
import { DASH, fmtP, fmtPct, fmtSigned } from '../format'
import { useAsync } from '../useAsync'

const two = (x: number | null): string => (x == null ? DASH : x.toFixed(2))

export function OfflineOnline(): ReactElement {
  const { data, error, loading } = useAsync(() => api.calibration(), [])
  if (loading) return <div className="loading">Comparing offline and online…</div>
  if (error || !data) return <ErrorBox error={error ?? new Error('Failed')} />
  const cal = data.calibration
  const points = data.rows
    .filter((r) => r.online_delta != null)
    .map((r) => ({ id: `${r.experiment_key}-${r.variant}-${r.eval_name}`, label: r.name, x: r.offline_delta, y: r.online_delta as number }))

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Offline vs online</h1>
          <div className="meta">
            {data.is_simulated && <SimulatedBadge />}
            <span>Do our offline evals predict what real users do? Primary metric, one point per experiment.</span>
          </div>
        </div>
      </div>
      {data.is_simulated && <SimulatedBanner what="At least one experiment in this comparison" />}
      <div className="grid-results">
        <section className="card" aria-label="Offline vs online scatter">
          <div className="card-head">
            <h2>Predicted vs observed effect</h2>
            <span className="sub">Points on the dotted diagonal were predicted exactly</span>
          </div>
          <div className="card-body">
            {points.length ? <ScatterPlot points={points} format={(v) => fmtSigned(v)} /> : <div className="note-box">No experiments have both offline evals and online results yet.</div>}
          </div>
        </section>
        <aside className="card" aria-label="Calibration">
          <div className="card-head"><h2>Calibration</h2><span className="sub">stats engine</span></div>
          <div className="card-body stack" style={{ gap: 12 }}>
            {cal.status === 'insufficient_data' ? (
              <div className="note-box">Need at least 3 experiments with varied deltas to estimate calibration (have {cal.n}).</div>
            ) : (
              <dl className="kv" style={{ marginTop: 0, fontSize: 13 }}>
                <dt>Experiments</dt><dd>{cal.n}</dd>
                <dt>Direction agreement</dt><dd>{fmtPct(cal.sign_agreement_rate, 0)}</dd>
                <dt>Pearson r (p)</dt><dd>{two(cal.pearson_r)} ({fmtP(cal.pearson_p)})</dd>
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
      <section className="card" style={{ marginTop: 16 }} aria-label="Experiments compared">
        <div className="card-head"><h2>Experiments</h2></div>
        <table>
          <thead>
            <tr><th>Experiment</th><th>Offline eval</th><th>Metric</th><th className="num">Predicted</th><th className="num">Observed</th><th>Direction</th></tr>
          </thead>
          <tbody>
            {data.rows.map((r) => (
              <tr key={`${r.experiment_key}-${r.variant}-${r.eval_name}`}>
                <td><Link to={`/experiments/${r.experiment_key}/results`}>{r.name}</Link> {r.is_simulated && <SimulatedBadge />}</td>
                <td>{r.eval_name}</td>
                <td className="mono">{r.metric_key}</td>
                <td className="num">{fmtSigned(r.offline_delta)}</td>
                <td className="num">{fmtSigned(r.online_delta)}</td>
                <td>{r.direction_agrees == null ? DASH : <CheckBadge status={r.direction_agrees ? 'pass' : 'fail'} text={r.direction_agrees ? 'Agrees' : 'Disagrees'} />}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  )
}
