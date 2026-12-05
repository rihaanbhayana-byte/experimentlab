// Playground run (docs/design.md §8.4, D-058): play simulated days forward and decide. Each
// day's results come from GET /playground/runs/{id}/days/{day}, computed by the same stats
// engine and aggregation as real experiments; this page only displays them.
import { useCallback, useEffect, useState, type ReactElement } from 'react'
import { Link, Navigate, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api/client'
import type { MetricResult, PlaygroundAnswer, PlaygroundDay, PlaygroundDecision, PlaygroundRun as Run } from '../api/types'
import { AnalystRunView } from '../components/AnalystPanel'
import { CheckBadge, SandboxBadge, SimulatedBadge, SimulatedBanner, VerdictBadge } from '../components/Badges'
import { CIMini, TrendChart } from '../components/Charts'
import { ErrorBox } from '../components/ErrorBox'
import { Term } from '../components/Help'
import { AlertIcon, LockIcon, PauseIcon, PlayIcon, RepeatIcon, RocketIcon, SparkleIcon, StepIcon, XIcon } from '../components/icons'
import { PageHeader } from '../components/Layout'
import { Loading } from '../components/Loading'
import { Modal } from '../components/Modal'
import { DECISION_HELP, DECISION_LABEL, PLAYGROUND, SOURCE_LABEL, SOURCE_NOTE, TRICKS } from '../copy/playground'
import { fmtDiff, fmtInt, fmtInterval, fmtPct, fmtTick, fmtValue, metricName, pEq, shortHash } from '../format'
import { paths } from '../routes'
import { useAsync } from '../useAsync'

/** One simulated day per STEP_MS at 1x. */
export const STEP_MS = 1200
const SPEEDS = [1, 2, 4] as const
const DECISION_ICON = { launch: RocketIcon, iterate: RepeatIcon, kill: XIcon } as const

export function PlaygroundRun(): ReactElement {
  const { id = '' } = useParams()
  const { data, error, loading, slow, reload } = useAsync(() => api.getRun(id), [id])
  if (loading) return <Loading label="Loading your run…" slow={slow} lines={3} />
  if (error || !data) {
    return (
      <>
        <PageHeader crumbs={[{ label: PLAYGROUND.title, to: paths.playground }, { label: 'Run' }]} simulated />
        <ErrorBox error={error ?? new Error('Not found')} onRetry={reload} what="this playground run" scope="section" />
        <p><Link className="btn" to={paths.playground}>{PLAYGROUND.tryAnother}</Link></p>
      </>
    )
  }
  if (data.decision) return <Navigate to={paths.playgroundReveal(data.id)} replace />
  return <Player run={data} />
}

function Player({ run }: { run: Run }): ReactElement {
  const s = run.scenario
  const navigate = useNavigate()
  const [days, setDays] = useState<Record<number, PlaygroundDay>>({})
  const [day, setDay] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState<(typeof SPEEDS)[number]>(1)
  const [fetching, setFetching] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [tempted, setTempted] = useState(false) // the "looks like a win" pause happened
  const [reachedPlan, setReachedPlan] = useState(false) // playback paused at the planned day
  const current = days[day]

  const load = useCallback((d: number) => {
    setFetching(true)
    setError(null)
    return api.playDay(run.id, d).then(
      (res) => {
        setDays((prev) => ({ ...prev, [d]: res }))
        setDay(d)
        setFetching(false)
        if (d >= s.max_day) setPlaying(false)
        return res
      },
      (e: unknown) => { setError(e); setPlaying(false); setFetching(false); return null },
    )
  }, [run.id, s.max_day])

  // Playback: the next day after STEP_MS / speed, once the current one has arrived.
  useEffect(() => {
    if (!playing || fetching) return
    if (day >= s.max_day) return
    const t = setTimeout(() => {
      void load(day + 1).then((res) => {
        // The temptation moment: pause the first time it looks like a win before the plan.
        if (res && !tempted && res.ship_check.before_plan && res.ship_check.looks_significant_naively) {
          setTempted(true)
          setPlaying(false)
        }
        // Playback stops at the planned sample; going past it is a deliberate step (D-066).
        if (res && !reachedPlan && day + 1 >= s.planned_day) {
          setReachedPlan(true)
          setPlaying(false)
        }
      })
    }, day === 0 ? 0 : STEP_MS / speed)
    return () => clearTimeout(t)
  }, [playing, fetching, day, speed, s.max_day, s.planned_day, load, tempted, reachedPlan])

  const [deciding, setDeciding] = useState<PlaygroundDecision | null>(null)
  const ask = (d: PlaygroundDecision) => {
    setPlaying(false)
    setDeciding(d)
  }
  const [decideError, setDecideError] = useState<unknown>(null)
  const commit = () => {
    if (!deciding) return
    setDeciding(null)
    setDecideError(null)
    api.decide(run.id, deciding, day).then(
      () => navigate(paths.playgroundReveal(run.id)),
      (e: unknown) => setDecideError(e),
    )
  }

  const primary = current?.results.comparisons[0]?.primary
  const atEnd = day >= s.max_day

  return (
    <div className="stack pg-page">
      <PageHeader crumbs={[{ label: PLAYGROUND.title, to: paths.playground }, { label: s.title }]} simulated />
      <div className="page-head">
        <div>
          <div className="row title-row">
            <h1>{s.title}</h1>
            <SimulatedBadge /><SandboxBadge />
          </div>
          <p className="muted page-sub">{s.story}</p>
        </div>
      </div>
      <SimulatedBanner what="This scenario" />

      <section className="card pg-plan" aria-label="The locked plan">
        <p className="row pg-sealed"><LockIcon width={14} /><strong>{PLAYGROUND.sealed}</strong></p>
        <p className="small">
          <strong>Plan:</strong> {run.plan.document.hypothesis}{' '}
          Primary metric <code>{run.plan.document.primary_metric.key}</code>, planned sample {fmtInt(run.plan.planned_units)} visitors
          ({s.planned_day} days at {fmtInt(s.daily_units)} a day). <Term id="preregistration">Locked</Term> · sha256 <code>{shortHash(run.plan.sha256)}</code>
        </p>
      </section>

      <section className="card pg-player" aria-label="Playback">
        <div className="row pg-controls">
          <button type="button" className="btn primary" onClick={() => setPlaying((p) => !p)} disabled={atEnd}
            aria-pressed={playing}>
            {playing ? <><PauseIcon />Pause</> : <><PlayIcon />{day === 0 ? 'Play' : 'Resume'}</>}
          </button>
          <button type="button" className="btn" onClick={() => { setPlaying(false); void load(day + 1) }} disabled={atEnd || fetching}>
            <StepIcon />Next day
          </button>
          <div className="seg" role="group" aria-label="Speed">
            {SPEEDS.map((x) => (
              <button key={x} type="button" className={`seg-btn ${speed === x ? 'on' : ''}`} aria-pressed={speed === x}
                onClick={() => setSpeed(x)}>{x}×</button>
            ))}
          </div>
          <span className="pg-day" aria-live="polite" data-day={day}>
            <strong>Day {day}</strong> of {s.planned_day} planned
            {day > s.planned_day && <> · <span className="pg-over">{day - s.planned_day} past the plan</span></>}
            {current && <> · {fmtInt(current.results.n_units)} visitors</>}
          </span>
        </div>
        <div className="pg-progress" aria-hidden="true">
          <span style={{ width: `${Math.min(100, (day / s.max_day) * 100)}%` }} />
          <i style={{ left: `${(s.planned_day / s.max_day) * 100}%` }} title="Planned sample" />
        </div>
        {error != null && <ErrorBox error={error} what={`day ${day + 1}`} scope="section" onRetry={() => void load(day + 1)} />}
        {day === 0 && !fetching && <p className="muted pg-empty">{PLAYGROUND.pressPlay}</p>}
        {reachedPlan && day === s.planned_day && !playing && (
          <p className="small pg-plan-reached" role="status">
            The planned sample is in: this is the day the locked plan says to decide. You can still step
            past it with <strong>Next day</strong>, but those days go beyond the plan.
          </p>
        )}
        {day === 0 && fetching && <Loading label="Sending the first day of traffic…" lines={2} />}
      </section>

      {current && primary && (
        <>
          {tempted && current.ship_check.before_plan && current.ship_check.looks_significant_naively && (
            <div className="note-box pg-tempt" role="status" data-tempted>
              <strong>{PLAYGROUND.tempted}</strong> {primary.status === 'ok' && <>
                {metricName(primary)} is up {fmtDiff(primary, primary.diff)} ({pEq(primary.p_value)}).{' '}
              </>}
              {PLAYGROUND.temptedBody}
            </div>
          )}
          <DayResults d={current} history={days} />
        </>
      )}

      <section className="card pg-decide" aria-label="Decide">
        <h2>Your decision</h2>
        <p className="small muted">Decide any time. {current ? `You'd be deciding on day ${day}.` : PLAYGROUND.playFirst}</p>
        <div className="row pg-decisions">
          {(['launch', 'iterate', 'kill'] as const).map((d) => {
            const Icon = DECISION_ICON[d]
            return (
              <button key={d} type="button" className={`btn ${d === 'launch' ? 'tempt' : ''}`} disabled={!current}
                onClick={() => ask(d)} title={DECISION_HELP[d]} aria-describedby={`pg-help-${d}`} data-decision={d}>
                <Icon />{DECISION_LABEL[d]}
              </button>
            )
          })}
        </div>
        {(['launch', 'iterate', 'kill'] as const).map((d) => (
          <span key={d} id={`pg-help-${d}`} className="sr-only">{DECISION_HELP[d]}</span>
        ))}
        {decideError != null && <ErrorBox error={decideError} what="your decision" scope="section" />}
      </section>

      <Explain runId={run.id} day={current ? day : null} />

      <Modal open={deciding != null && current != null} onClose={() => setDeciding(null)}
        labelledBy="pg-decide-title" describedBy="pg-decide-desc" className="pg-dialog">
        {deciding && current && <DecideBody d={current} decision={deciding} onCancel={() => setDeciding(null)} onCommit={commit} />}
      </Modal>
    </div>
  )
}

function DecideBody({ d, decision, onCancel, onCommit }: {
  d: PlaygroundDay; decision: PlaygroundDecision; onCancel: () => void; onCommit: () => void
}): ReactElement {
  const sc = d.ship_check
  const early = sc.before_plan
  const title = early ? (decision === 'launch' ? "Wait: you're peeking" : 'Decide before the planned sample?') : `${DECISION_LABEL[decision]}?`
  return (
    <>
      <div className="dialog-body">
        <h2 id="pg-decide-title" className="row">{early && <AlertIcon />}{title}</h2>
        {early ? (
          <div data-peeking-warning id="pg-decide-desc">
            <p>
              You've looked at the results <strong>{sc.looks} times</strong> before the planned sample
              ({fmtInt(sc.n_units)} of {fmtInt(sc.planned_units)} visitors, day {sc.day} of {sc.planned_day}).
            </p>
            <p>
              Checking every day and stopping at the first significant result raises the false-positive risk from{' '}
              {fmtPct(sc.alpha, 0)} to <strong data-fpr>{fmtPct(sc.naive_false_positive_risk)}</strong>.
            </p>
            <dl className="pg-pvals">
              <div><dt>Naive p-value now</dt><dd>{pEq(sc.fixed_p_value)}{sc.looks_significant_naively ? ' (looks significant)' : ''}</dd></div>
              <div><dt>Peeking-safe p-value</dt><dd>{pEq(sc.always_valid_p_value)}</dd></div>
            </dl>
            <p className="small muted">Both computed by the stats engine: the risk by repeated-test integration, the peeking-safe value by the always-valid (mSPRT) sequential test over your daily looks.</p>
          </div>
        ) : (
          <p className="muted" id="pg-decide-desc">You've reached the planned sample. Your decision is final; then the hidden truth is revealed.</p>
        )}
      </div>
      <div className="dialog-foot">
        <button type="button" className="btn primary" onClick={onCancel} data-autofocus>Keep watching</button>
        <button type="button" className={`btn ${early ? 'danger-outline' : ''}`} onClick={onCommit} data-commit>
          {early ? `${DECISION_LABEL[decision]} anyway` : `${DECISION_LABEL[decision]}: final`}
        </button>
      </div>
    </>
  )
}

function DayResults({ d, history }: { d: PlaygroundDay; history: Record<number, PlaygroundDay> }): ReactElement {
  const r = d.results
  const c = r.comparisons[0]!
  const p = c.primary
  const points = Object.values(history)
    .filter((h) => h.day <= d.day)
    .map((h) => ({ day: h.day, m: h.results.comparisons[0]?.primary }))
    .filter((x): x is { day: number; m: MetricResult } => !!x.m && x.m.diff != null && !!x.m.ci && x.m.ci[0] != null && x.m.ci[1] != null)
    .sort((a, b) => a.day - b.day)
    .map((x) => ({ day: x.day, effect: x.m.diff!, ci: [x.m.ci![0]!, x.m.ci![1]!] as [number, number] }))
  const checks = [r.srm, r.peeking, ...(c.power ? [c.power] : [])]
  return (
    <section className="card pg-results" aria-label={`Results on day ${d.day}`} data-results-day={d.day}>
      <div className="row pg-verdict">
        <VerdictBadge verdict={r.verdict} />
        <span>{r.headline}</span>
      </div>
      <p className="small faint">{PLAYGROUND.sameEngine}</p>
      {p.status === 'ok' ? (
        <div className="pg-primary">
          <div>
            <div className="small muted">{metricName(p)} (primary)</div>
            <div className="pg-big">{fmtDiff(p, p.diff)}</div>
            <div className="small">
              {fmtValue(p, p.control_value)} → {fmtValue(p, p.treatment_value)} · 95% CI {fmtInterval(p, p.ci)} · {pEq(p.p_value)}
            </div>
          </div>
          <CIMini estimate={p.diff} ci={p.ci} label={`Primary effect ${fmtDiff(p, p.diff)}`} />
        </div>
      ) : <p className="muted">Not enough data on the primary metric yet.</p>}
      {points.length > 1 && (
        <div className="pg-trend">
          <TrendChart points={points} format={(v) => fmtDiff(p, v)} tickFormat={(v) => fmtTick(p, v)} levelLabel="95%" kind="cumulative" />
        </div>
      )}
      <div className="pg-grid">
        <div>
          <h3>Guardrails</h3>
          <ul className="plain pg-list">
            {c.guardrails.map((g) => (
              <li key={g.key} data-guardrail={g.key}>
                <span>{metricName(g)}: {g.status === 'ok' ? fmtDiff(g, g.diff) : 'not enough data'}</span>
                {g.guardrail && <CheckBadge status={g.guardrail.status} />}
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h3>Trust checks</h3>
          <ul className="plain pg-list">
            {checks.map((chk) => (
              <li key={chk.name} data-check={chk.name} title={chk.message}>
                <span>{chk.name === 'sample_ratio_mismatch' ? 'Traffic split' : chk.name === 'peeking' ? 'Peeking' : 'Power'}</span>
                <CheckBadge status={chk.status} />
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  )
}

function Explain({ runId, day }: { runId: string; day: number | null }): ReactElement {
  const [answer, setAnswer] = useState<PlaygroundAnswer | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<unknown>(null)
  const ask = (prompt: string) => {
    if (day == null) return
    setBusy(prompt)
    setError(null)
    api.explain(runId, day, prompt).then(
      (a) => { setAnswer(a); setBusy(null) },
      (e: unknown) => { setError(e); setBusy(null) },
    )
  }
  const disabled = day == null || busy != null
  return (
    <section className="card pg-explain" aria-label="AI reviewer">
      <div className="pg-explain-head">
        <div>
          <h2 className="row"><SparkleIcon />Second opinion</h2>
          <p className="small muted">{day == null ? PLAYGROUND.playFirst : PLAYGROUND.explainHint}</p>
        </div>
        <button type="button" className="btn" onClick={() => ask('explain')} disabled={disabled} data-explain>
          <SparkleIcon />{busy === 'explain' ? 'Thinking…' : PLAYGROUND.explain}
        </button>
      </div>
      <div className="pg-tricks">
        <h3>{PLAYGROUND.trickTitle}</h3>
        <p className="small muted">{PLAYGROUND.trickHint}</p>
        <div className="pg-trick-list">
          {TRICKS.map((t) => (
            <button key={t.id} type="button" className="chip-btn" onClick={() => ask(t.id)} disabled={disabled} data-trick={t.id}>
              “{t.text}”{busy === t.id ? ' …' : ''}
            </button>
          ))}
        </div>
      </div>
      {busy && <Loading label="The reviewer is reading the results…" lines={2} />}
      {error != null && <ErrorBox error={error} what="the reviewer's answer" scope="section" />}
      {answer && !busy && (
        <div className="pg-answer" data-answer-source={answer.source}>
          {answer.prompt !== 'explain' && <p className="pg-asked">You asked: <q>{answer.prompt_text}</q></p>}
          <p className="small">
            <span className={`badge ${answer.source === 'recorded' ? 'warn' : 'info'}`} data-source>{SOURCE_LABEL[answer.source]}</span>{' '}
            <span className="muted">{answer.source === 'recorded' ? answer.note : SOURCE_NOTE[answer.source]} (day {answer.recorded_day ?? answer.day})</span>
          </p>
          <AnalystRunView run={answer.run} />
        </div>
      )}
    </section>
  )
}
