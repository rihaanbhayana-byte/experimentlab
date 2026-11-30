// Playground reveal (docs/design.md §8.5, D-058): the hidden truth, the visitor's decision,
// whether it was right, the score, and what ExperimentLab's checks caught, each linked to
// the same feature on a real (simulated example) results page.
import { useState, type ReactElement } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api/client'
import type { PlaygroundReveal as Reveal } from '../api/types'
import { SandboxBadge, SimulatedBadge, SimulatedBanner, VerdictBadge } from '../components/Badges'
import { ErrorBox } from '../components/ErrorBox'
import { AlertIcon, ArrowIcon, CheckIcon, RepeatIcon, TargetIcon } from '../components/icons'
import { PageHeader } from '../components/Layout'
import { Loading } from '../components/Loading'
import { CAUGHT_LINK, DECISION_LABEL, PLAYGROUND } from '../copy/playground'
import { fmtPct } from '../format'
import { paths } from '../routes'
import { useAsync } from '../useAsync'

const OUTCOME_TONE = { right: 'good', acceptable: 'warn', wrong: 'bad' } as const

export function PlaygroundReveal(): ReactElement {
  const { id = '' } = useParams()
  const { data, error, loading, slow, reload } = useAsync(() => api.reveal(id), [id])
  if (loading) return <Loading label="Revealing the truth…" slow={slow} lines={3} />
  if (error || !data) {
    return (
      <>
        <PageHeader crumbs={[{ label: PLAYGROUND.title, to: paths.playground }, { label: 'Reveal' }]} simulated />
        <ErrorBox error={error ?? new Error('Not found')} onRetry={reload} what="the reveal" scope="section" />
      </>
    )
  }
  return <RevealView r={data} />
}

function RevealView({ r }: { r: Reveal }): ReactElement {
  const navigate = useNavigate()
  const s = r.run.scenario
  const d = r.run.decision!
  const g = r.grade
  const [again, setAgain] = useState<unknown>(null)
  const replay = () => {
    api.startRun(s.id).then((run) => navigate(paths.playgroundRun(run.id)), (e: unknown) => setAgain(e))
  }
  return (
    <div className="stack pg-page">
      <PageHeader crumbs={[{ label: PLAYGROUND.title, to: paths.playground }, { label: s.title, to: paths.playgroundRun(r.run.id) }, { label: 'Reveal' }]} simulated />
      <div className="page-head">
        <div>
          <div className="row title-row"><h1>{PLAYGROUND.revealTitle}: {s.title}</h1><SimulatedBadge /><SandboxBadge /></div>
          <p className="muted page-sub">{s.story}</p>
        </div>
      </div>
      <SimulatedBanner what="This scenario" />

      <section className={`card pg-score ${OUTCOME_TONE[g.outcome]}`} aria-label="Your score" data-outcome={g.outcome}>
        <div className="pg-score-num" aria-label={`Score ${g.score} out of 100`}>{g.score}<span>/100</span></div>
        <div>
          <h2 className="row">{g.outcome === 'wrong' ? <AlertIcon /> : <CheckIcon />}{g.headline}</h2>
          <ul className="plain">{g.reasons.map((x) => <li key={x}>{x}</li>)}</ul>
        </div>
      </section>

      <div className="pg-reveal-grid">
        <section className="card" aria-label="Hidden truth" data-truth>
          <h3 className="row"><TargetIcon />Hidden truth</h3>
          <p><strong>{r.truth.summary}</strong></p>
          {r.truth.guardrail_damage && <p className="small">Hidden cost: {r.truth.guardrail_damage}.</p>}
          <p className="small muted">Best call: {DECISION_LABEL[r.truth.best]}. {r.truth.why}</p>
        </section>
        <section className="card" aria-label="Your decision">
          <h3>Your decision</h3>
          <p><strong data-your-decision={d.decision}>{DECISION_LABEL[d.decision]}</strong> on day {d.day} of {s.planned_day} planned</p>
          <p className="small muted">After {r.ship_check.looks} looks{r.ship_check.before_plan ? `: a naive test's false-positive risk was ${fmtPct(r.ship_check.naive_false_positive_risk)}` : ''}.</p>
        </section>
        <section className="card" aria-label="ExperimentLab's verdict">
          <h3>ExperimentLab said, on day {d.day}</h3>
          <p><VerdictBadge verdict={r.verdict_at_decision} /></p>
          <p className="small">{r.headline_at_decision}</p>
        </section>
      </div>

      <section className="card" aria-label="What ExperimentLab caught for you">
        <h2>What ExperimentLab caught for you</h2>
        <ul className="plain pg-caught">
          {r.caught.map((c) => (
            <li key={c.id} data-caught={c.id} data-flagged={c.caught}>
              <span className={`pg-caught-icon ${c.caught ? 'warn' : 'good'}`}>{c.caught ? <AlertIcon /> : <CheckIcon />}</span>
              <div>
                <strong>{c.title}</strong> <span className="small muted">{c.caught ? 'caught' : 'checked'}</span>
                <p className="small">{c.text}</p>
                <Link className="small" to={CAUGHT_LINK[c.id].to}>{CAUGHT_LINK[c.id].label}<ArrowIcon /></Link>
              </div>
            </li>
          ))}
        </ul>
        <p className="pg-lesson"><strong>The lesson:</strong> {r.lesson}</p>
      </section>

      {again != null && <ErrorBox error={again} what="a new run" scope="section" />}
      <div className="row pg-reveal-actions">
        <Link to={paths.playground} className="btn primary">{PLAYGROUND.tryAnother}<ArrowIcon /></Link>
        <button type="button" className="btn" onClick={replay}><RepeatIcon />{PLAYGROUND.replay}</button>
        <Link to={paths.newExperiment} className="btn ghost">Design your own experiment</Link>
      </div>
    </div>
  )
}
