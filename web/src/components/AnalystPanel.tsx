// The "Second opinion": the skeptic AI analyst (Phase 5), presented as a careful reviewer,
// not a chatbot (docs/design.md §5.3d). Every claim shows its evidence; the badge counts the
// numbers the API's trace check verified. Values come from the API, which resolved each
// citation; nothing is computed in the browser (CLAUDE.md rules 1 and 2).
import { useState, type ReactElement } from 'react'
import { api } from '../api/client'
import type { AnalystClaim, AnalystFinding, AnalystJob, AnalystPoint, AnalystRun, ResolvedEvidence } from '../api/types'
import { NUDGE } from '../copy/nudges'
import { firstSentence, fmtDate, VERDICT_LABEL } from '../format'
import { useAsync } from '../useAsync'
import { SimulatedBadge } from './Badges'
import { ErrorBox } from './ErrorBox'
import { Term } from './Help'
import { AlertIcon, CheckIcon, ClockIcon, RepeatIcon, RocketIcon, XIcon } from './icons'
import { AI_NEEDS_ADMIN } from '../access'
import { useAdminToken } from './Layout'

const PROVIDER: Record<string, string> = { groq: 'Groq', gemini: 'Gemini' }

const VERDICT_TONE: Record<string, string> = {
  Launch: 'v-launch',
  Iterate: 'v-iterate',
  Kill: 'v-kill',
  'Keep collecting': 'v-collect',
}
const VERDICT_ICON = { Launch: RocketIcon, Iterate: RepeatIcon, Kill: XIcon, 'Keep collecting': ClockIcon } as const

const CATEGORY: Record<AnalystFinding['category'], string> = {
  underpowered: 'Under-powered',
  weak_metric: 'Weak metric',
  gameable_metric: 'Gameable metric',
  missing_guardrail: 'Missing guardrail',
  other: 'Other',
}
const SEVERITY: Record<AnalystFinding['severity'], string> = { high: 'High', medium: 'Medium', low: 'Low' }

function valueText(e: ResolvedEvidence): string {
  if (!e.found) return 'not found'
  if (e.value === null) return 'null'
  return String(e.value)
}

/** Reviewer text with `identifiers` shown as code. Plain React text: no HTML is rendered. */
function Prose({ text }: { text: string }): ReactElement {
  const parts = text.split(/(`[^`]+`)/g)
  return <>{parts.map((part, i) => (part.startsWith('`') && part.endsWith('`') && part.length > 2
    ? <code key={i}>{part.slice(1, -1)}</code>
    : <span key={i}>{part}</span>))}</>
}

/** Evidence chips: the exact value, with its source on hover or focus. */
function Evidence({ items }: { items: ResolvedEvidence[] }): ReactElement {
  if (items.length === 0) return <div className="evidence"><span className="evidence-chip missing">No evidence cited</span></div>
  return (
    <div className="evidence" aria-label="Evidence">
      {items.map((e, i) => (
        <span key={i} tabIndex={0} className={`evidence-chip${e.found ? '' : ' missing'}${e.untrusted ? ' untrusted' : ''}`}
          title={`${valueText(e)} · from ${e.tool ?? e.call_id} → ${e.path}`}>
          <span className="evidence-value">{e.untrusted ? `user text: “${valueText(e)}”` : valueText(e)}</span>
          <span className="evidence-src" role="tooltip">
            from <code>{e.tool ?? e.call_id}</code> → <span className="evidence-path">{e.path}</span>
          </span>
        </span>
      ))}
    </div>
  )
}

function Claims({ title, items, start = 1 }: { title: ReactElement | string; items: AnalystPoint[] | undefined; start?: number }): ReactElement | null {
  if (!items || items.length === 0) return null
  return (
    <div className="analyst-section">
      <h3>{title}</h3>
      <ol start={start}>
        {items.map((p, i) => (
          <li key={i}>
            <p><Prose text={p.text} /></p>
            <Evidence items={p.evidence} />
          </li>
        ))}
      </ol>
    </div>
  )
}

function Findings({ items }: { items: AnalystFinding[] }): ReactElement {
  if (items.length === 0) return <p className="muted">No weaknesses found.</p>
  return (
    <ol className="analyst-findings">
      {items.map((f, i) => (
        <li key={i} data-severity={f.severity}>
          <div className="row">
            <span className={`badge ${f.severity === 'high' ? 'bad' : f.severity === 'medium' ? 'warn' : 'neutral'}`}>{SEVERITY[f.severity]}</span>
            <span className="badge outline">{CATEGORY[f.category]}</span>
          </div>
          <p><Prose text={f.text} /></p>
          <Evidence items={f.evidence} />
        </li>
      ))}
    </ol>
  )
}

/** How many numbers the API's trace check verified on the accepted attempt, if it says. */
export function verifiedCount(run: AnalystRun): number | null {
  const attempts = (run.trace as { attempts?: { n_numbers?: unknown }[] }).attempts
  const last = attempts?.[attempts.length - 1]
  return typeof last?.n_numbers === 'number' ? last.n_numbers : null
}

export function TraceBadge({ run }: { run: AnalystRun }): ReactElement {
  if (run.flagged) {
    return <span className="badge bad" data-trace="flagged"><AlertIcon />Failed number checks</span>
  }
  const n = verifiedCount(run)
  const text = n == null || n === 0 ? 'Verified: every number traced' : n === 1 ? 'Verified: the 1 number traced' : `Verified: all ${n} numbers traced`
  return (
    <span className="badge good" data-trace="passed"
      title="Every number matched a stats-engine output, and every statement cites evidence that resolves">
      <CheckIcon />{text}{run.attempts > 1 ? ' (after one retry)' : ''}
    </span>
  )
}

/** "The math says Launch, but the reviewer says Iterate: …" — the reason is the reviewer's own verified text. */
function Disagreement({ run }: { run: AnalystRun }): ReactElement | null {
  if (run.job !== 'analysis' || run.flagged || !run.verdict || !run.stats_verdict || !run.output) return null
  const stats = VERDICT_LABEL[run.stats_verdict]
  if (stats === run.verdict) return null
  return (
    <div className="disagree" role="note" data-disagree>
      The math says <strong>{stats}</strong>, but the reviewer says <strong>{run.verdict}</strong>: <Prose text={firstSentence(run.output.summary)} />
    </div>
  )
}

export function AnalystRunView({ run }: { run: AnalystRun }): ReactElement {
  const o = run.output
  const claims = o?.claims ?? []
  const pre = claims.filter((c: AnalystClaim) => c.basis === 'pre_registered')
  const exploratory = claims.filter((c: AnalystClaim) => c.basis === 'exploratory')
  const rule = run.provider === 'deterministic'
  const Icon = o?.verdict ? VERDICT_ICON[o.verdict] : null
  return (
    <div className="analyst-run" data-run-id={run.id}>
      <div className="analyst-meta">
        <TraceBadge run={run} />
      </div>
      {run.flagged && (
        <div className="note-box warn-box" role="alert">
          <strong>Unverified.</strong> {NUDGE.flagged}
          <ul>{run.failures.slice(0, 8).map((f, i) => <li key={i}>{f}</li>)}</ul>
        </div>
      )}
      <Disagreement run={run} />
      {o && (
        <>
          {o.verdict && Icon && (
            <div className="row analyst-verdict">
              <span className="verdict-label">Reviewer recommends</span>
              <span className={`badge verdict-badge ${VERDICT_TONE[o.verdict] ?? ''}`} data-analyst-verdict={o.verdict}>
                <Icon />{o.verdict}
              </span>
            </div>
          )}
          <p className="analyst-summary"><Prose text={o.summary} /></p>
          {o.findings && <Findings items={o.findings} />}
          <Claims title="From the plan" items={pre} />
          <Claims title={<Term id="exploratory">Exploratory</Term>} items={exploratory} start={pre.length + 1} />
          <Claims title="Tradeoffs" items={o.tradeoffs} />
          <Claims title="Risks" items={o.risks} />
          <Claims title="What would change the decision" items={o.what_would_change} />
        </>
      )}
      {run.fallbacks.length > 0 && <p className="small faint">Fell back after: {run.fallbacks.join('; ')}.</p>}
      <p className="analyst-foot small faint" data-provider={run.provider}>
        {rule
          ? <>Decided by a rule (no AI): not enough data yet · <code>{run.model}</code></>
          : <>Reviewed by {PROVIDER[run.provider] ?? run.provider} · <code>{run.model}</code></>}
        {' · '}{fmtDate(run.created_at)}
        {run.is_simulated && <> · Reviewing <strong>simulated</strong> data</>}
      </p>
    </div>
  )
}

export function AnalystPanel({
  expKey,
  job,
  simulated,
  canRun,
  dailyUnits = null,
  onRun,
}: {
  expKey: string
  job: AnalystJob
  simulated: boolean
  canRun: boolean
  dailyUnits?: number | null
  onRun?: (run: AnalystRun) => void
}): ReactElement {
  const token = useAdminToken()
  const { data, error, loading, reload } = useAsync(() => api.latestRun(expKey, job), [expKey, job])
  const [running, setRunning] = useState(false)
  const [runError, setRunError] = useState<unknown>(null)
  const [fresh, setFresh] = useState<AnalystRun | null>(null)
  const run = fresh ?? data ?? null
  const label = job === 'analysis' ? 'Skeptic analyst' : 'Design critique'

  const start = () => {
    setRunning(true)
    setRunError(null)
    const p = job === 'analysis' ? api.analysis(expKey) : api.critique(expKey, dailyUnits)
    p.then(
      (r) => { setFresh(r); onRun?.(r); reload() },
      (e: unknown) => setRunError(e),
    ).finally(() => setRunning(false))
  }

  return (
    <section className="card analyst" aria-label={label}>
      <div className="card-head">
        <div>
          <h2>{job === 'analysis' ? 'Second opinion' : 'Second opinion on the design'}</h2>
          <p className="small muted" style={{ marginTop: 2 }}>
            {job === 'analysis'
              ? 'A reviewer that argues against launching. It reads only computed stats, and every number it writes is checked.'
              : 'A reviewer that looks for weak spots before launch: under-powered plans, weak or gameable metrics, missing guardrails.'}
          </p>
        </div>
        <div className="row" style={{ flexWrap: 'nowrap' }}>
          {simulated && <SimulatedBadge />}
          {canRun && (
            <button type="button" className="btn small" disabled={!token || running} onClick={start}
              title={token ? 'Uses free-tier AI quota' : AI_NEEDS_ADMIN}>
              {running ? 'Reviewing…' : run ? 'Run again' : 'Get second opinion'}
            </button>
          )}
        </div>
      </div>
      <div className="card-body stack" style={{ gap: 12 }}>
        <ErrorBox error={runError} />
        {loading && !run ? <div className="skeleton skel-line" aria-label="Loading" /> : null}
        {error && !run ? <ErrorBox error={error} onRetry={reload} /> : null}
        {!loading && !error && !run && (
          <p className="muted" data-empty>
            No second opinion yet. {job === 'analysis'
              ? 'The reviewer reads only the computed stats and argues the case against launching.'
              : 'Ask for one before you lock the plan.'}
            {canRun && !token && ` ${AI_NEEDS_ADMIN}`}
          </p>
        )}
        {run && <AnalystRunView run={run} />}
      </div>
    </section>
  )
}
