// Playground home (docs/design.md §8, D-058): pick a scenario. Starting one creates a run in
// the browser's personal sandbox; no login, no admin token.
import { useEffect, useState, type ReactElement } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, warmUpApi } from '../api/client'
import { SimulatedBadge } from '../components/Badges'
import { ErrorBox } from '../components/ErrorBox'
import { ArrowIcon, BoxIcon, ClockIcon, ScaleIcon, TrendIcon } from '../components/icons'
import { usePageHeader } from '../components/Layout'
import { PLAYGROUND } from '../copy/playground'
import { SCENARIO_SNAPSHOT } from '../copy/playground-scenarios'
import { fmtInt } from '../format'
import { paths } from '../routes'
import { useAsync } from '../useAsync'

const ICON: Record<string, (p: { width?: number; height?: number }) => ReactElement> = {
  'early-winner': TrendIcon,
  'hidden-cost': ScaleIcon,
  'real-win': ClockIcon,
}

export function Playground(): ReactElement {
  usePageHeader([{ label: PLAYGROUND.title }], true)
  const navigate = useNavigate()
  // The built-in snapshot shows at once; the live list replaces it when the API answers, so a
  // sleeping free-tier API never blocks the page (D-065). A failed list fetch is not shown:
  // starting a run reports any real problem.
  const { data } = useAsync(() => api.scenarios(), [])
  const scenarios = data ?? SCENARIO_SNAPSHOT
  const [starting, setStarting] = useState<string | null>(null)
  const [startError, setStartError] = useState<unknown>(null)
  const [startSlow, setStartSlow] = useState(false)
  useEffect(() => { warmUpApi() }, [])
  useEffect(() => {
    if (starting == null) { setStartSlow(false); return }
    const t = setTimeout(() => setStartSlow(true), 4000)
    return () => clearTimeout(t)
  }, [starting])

  const start = (id: string) => {
    setStarting(id)
    setStartError(null)
    api.startRun(id).then(
      (run) => navigate(paths.playgroundRun(run.id)),
      (e: unknown) => { setStartError(e); setStarting(null) },
    )
  }

  return (
    <div className="stack pg-page">
      <div className="page-head">
        <div>
          <h1>{PLAYGROUND.title}</h1>
          <p className="muted page-sub">{PLAYGROUND.intro}</p>
        </div>
      </div>
      <p className="small muted row pg-sandbox-note"><BoxIcon width={14} />{PLAYGROUND.sandboxNote}</p>
      {startError != null && <ErrorBox error={startError} what="a new playground run" scope="section" onRetry={() => setStartError(null)} />}
      {startSlow && (
        <p className="small muted" role="status">Waking the free server. The first start can take up to a minute; after that it's quick.</p>
      )}
      <ul className="pg-scenarios" aria-label="Scenarios">
        {scenarios.map((s, i) => {
          const Icon = ICON[s.id] ?? TrendIcon
          return (
            <li key={s.id} className="card pg-scenario" data-scenario={s.id}>
              <div className="row pg-scenario-head">
                <Icon width={20} height={20} />
                <span className="chip">Teaches: {s.teaches}</span>
                <SimulatedBadge compact />
              </div>
              <h2 id={`pg-title-${s.id}`}>{s.title}</h2>
              <p>{s.story}</p>
              <p className="small muted">
                {fmtInt(s.daily_units)} visitors a day · plan: {fmtInt(s.planned_units)} visitors ({s.planned_day} days)
              </p>
              <button type="button" className={`btn ${i === 0 ? 'primary' : ''}`} onClick={() => start(s.id)}
                disabled={starting != null} aria-describedby={`pg-title-${s.id}`}>
                {starting === s.id ? 'Starting…' : PLAYGROUND.start}<ArrowIcon />
              </button>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
