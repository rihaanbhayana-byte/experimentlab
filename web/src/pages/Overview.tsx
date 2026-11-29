// Overview (docs/design.md §5.2): KPI cards, a deterministic briefing, what needs attention,
// and recent activity. Every count comes from GET /overview; the page only picks copy.
import type { ReactElement } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import type { ActivityItem, Overview as OverviewData } from '../api/types'
import { ReadinessIndicator, SimulatedBadge } from '../components/Badges'
import { ErrorBox } from '../components/ErrorBox'
import { ArrowIcon, PlusIcon } from '../components/icons'
import { usePageHeader } from '../components/Layout'
import { Loading } from '../components/Loading'
import { OVERVIEW, REASON, activityLabel, briefing } from '../copy/overview'
import { fmtAgo, fmtDate, fmtInt } from '../format'
import { experimentHome, paths } from '../routes'
import { useAsync } from '../useAsync'

type CountKey = keyof OverviewData['counts']
const KPI_ORDER: CountKey[] = ['total', 'running', 'ready', 'investigate', 'recommended_launch']

/** Each card opens Experiments filtered by the same rule (query understood by ExperimentsList). */
const KPI_LINK: Record<CountKey, string> = {
  total: paths.experiments,
  running: `${paths.experiments}?status=running`,
  ready: `${paths.experiments}?readiness=ready`,
  investigate: `${paths.experiments}?readiness=investigate`,
  recommended_launch: `${paths.experiments}?verdict=ship&status=running,stopped`,
}
const KPI_DOT: Partial<Record<CountKey, string>> = { ready: 'r-ready', investigate: 'r-investigate' }

function KpiCards({ o }: { o: OverviewData }): ReactElement {
  return (
    <ul className="kpi-row" aria-label="Key numbers">
      {KPI_ORDER.map((k) => (
        <li key={k}>
          <Link to={KPI_LINK[k]} className="kpi-card" data-kpi={k}>
            <span className="kpi-label">
              {KPI_DOT[k] && <span className={`readiness ${KPI_DOT[k]}`}><span className="dot" aria-hidden="true" /></span>}
              {OVERVIEW.kpi[k]}
            </span>
            <span className="kpi-value num">{fmtInt(o.counts[k])}</span>
            <span className="kpi-hint">{OVERVIEW.kpiHint[k]}</span>
          </Link>
        </li>
      ))}
    </ul>
  )
}

function Briefing({ o }: { o: OverviewData }): ReactElement | null {
  const lines = briefing(o)
  if (lines.length === 0) return null
  return (
    <section className="card briefing" aria-labelledby="briefing-title">
      <div className="card-head">
        <h2 id="briefing-title">{OVERVIEW.briefingTitle}</h2>
        <span className="sub">{OVERVIEW.briefingSource}</span>
      </div>
      <div className="card-body"><p data-briefing>{lines.join(' ')}</p></div>
    </section>
  )
}

function Attention({ o }: { o: OverviewData }): ReactElement {
  return (
    <section className="card" aria-labelledby="attention-title">
      <div className="card-head"><h2 id="attention-title">{OVERVIEW.attentionTitle}</h2></div>
      {o.attention.length === 0
        ? <p className="card-body faint small">{OVERVIEW.attentionEmpty}</p>
        : (
          <ul className="list-rows" aria-label={OVERVIEW.attentionTitle}>
            {o.attention.map((a) => (
              <li key={a.key} data-attention={a.reason} data-key={a.key}>
                <Link to={experimentHome(a)} className="list-row">
                  <span className="list-main">
                    <span className="row">
                      <span className="row-title">{a.name}</span>
                      {a.is_simulated && <SimulatedBadge compact />}
                    </span>
                    <span className="small muted">{REASON[a.reason]}</span>
                    {a.status !== 'locked' && <span className="small faint row-reason">{a.headline}</span>}
                  </span>
                  <span className="list-side">
                    <ReadinessIndicator readiness={a.readiness} />
                    <ArrowIcon className="faint" />
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
    </section>
  )
}

function Activity(): ReactElement {
  const { data, error, loading, slow, reload } = useAsync(() => api.activity(8), [])
  return (
    <section className="card" aria-labelledby="activity-title">
      <div className="card-head"><h2 id="activity-title">{OVERVIEW.activityTitle}</h2></div>
      {loading && <Loading label="Loading activity…" slow={slow} lines={3} />}
      {error && <div className="card-body"><ErrorBox error={error} onRetry={reload} what="recent activity" /></div>}
      {data && data.length === 0 && <p className="card-body faint small">{OVERVIEW.activityEmpty}</p>}
      {data && data.length > 0 && (
        <ol className="list-rows activity" aria-label={OVERVIEW.activityTitle}>
          {data.map((a: ActivityItem, i) => (
            <li key={`${a.experiment_key}-${a.kind}-${i}`} data-activity={a.kind}>
              <Link to={a.kind === 'locked' || a.kind === 'amended' ? paths.plan(a.experiment_key) : paths.results(a.experiment_key)} className="list-row">
                <span className="list-main">
                  <span className="small"><strong>{activityLabel(a)}</strong> · {a.name} {a.is_simulated && <SimulatedBadge compact />}</span>
                  {a.kind === 'amended' && a.detail && <span className="small faint">“{a.detail}”</span>}
                </span>
                <time className="small faint nowrap" dateTime={a.at} title={fmtDate(a.at)}>{fmtAgo(a.at)}</time>
              </Link>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

export function Overview(): ReactElement {
  usePageHeader([{ label: OVERVIEW.title }])
  const { data, error, loading, slow, reload } = useAsync(() => api.overview(), [])
  return (
    <>
      <div className="page-head">
        <div>
          <div className="row">
            <h1>{OVERVIEW.title}</h1>
            {data?.has_simulated && <span className="badge sim outline-sim" data-includes-simulated>{OVERVIEW.includesSimulated}</span>}
          </div>
          <p className="muted small page-sub">{OVERVIEW.subtitle}</p>
        </div>
        <Link to={paths.newExperiment} className="btn primary" data-tour="new-experiment"><PlusIcon />New experiment</Link>
      </div>
      {loading && <div className="card"><Loading label="Loading overview…" slow={slow} lines={4} /></div>}
      {error && <ErrorBox error={error} onRetry={reload} what="the overview" />}
      {data && data.counts.total === 0 && (
        <div className="card empty">
          <p>{OVERVIEW.empty}</p>
          <p className="faint small">{OVERVIEW.emptySeed}</p>
        </div>
      )}
      {data && data.counts.total > 0 && (
        <div className="stack">
          <KpiCards o={data} />
          <Briefing o={data} />
          <div className="grid-2">
            <Attention o={data} />
            <Activity />
          </div>
        </div>
      )}
    </>
  )
}
