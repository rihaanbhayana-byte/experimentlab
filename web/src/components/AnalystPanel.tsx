// The skeptic AI analyst's output (Phase 5). Shows which provider answered, whether every
// number traced to a stats-engine tool output, and the cited evidence for each statement.
// All values shown here come from the API, which resolved each citation; nothing is
// computed in the browser (CLAUDE.md rules 1 and 2).
import { useState, type ReactElement } from 'react'
import { api } from '../api/client'
import type { AnalystClaim, AnalystFinding, AnalystJob, AnalystPoint, AnalystRun, ResolvedEvidence } from '../api/types'
import { fmtDate } from '../format'
import { useAsync } from '../useAsync'
import { SimulatedBadge } from './Badges'
import { ErrorBox } from './ErrorBox'
import { AlertIcon, CheckIcon } from './icons'
import { useAdminToken } from './Layout'

const PROVIDER: Record<string, string> = { groq: 'Groq', gemini: 'Gemini', deterministic: 'a deterministic rule (no AI)' }

const VERDICT_TONE: Record<string, string> = {
  Launch: 'v-launch',
  Iterate: 'v-iterate',
  Kill: 'v-kill',
  'Keep collecting': 'v-collect',
}

const CATEGORY: Record<AnalystFinding['category'], string> = {
  underpowered: 'Under-powered',
  weak_metric: 'Weak metric',
  gameable_metric: 'Gameable metric',
  missing_guardrail: 'Missing guardrail',
  other: 'Other',
}

function valueText(e: ResolvedEvidence): string {
  if (!e.found) return 'not found'
  if (e.value === null) return 'null'
  return String(e.value)
}

/** Analyst text with `identifiers` shown as code. Plain React text: no HTML is rendered. */
function Prose({ text }: { text: string }): ReactElement {
  const parts = text.split(/(`[^`]+`)/g)
  return <>{parts.map((part, i) => (part.startsWith('`') && part.endsWith('`') && part.length > 2
    ? <code key={i}>{part.slice(1, -1)}</code>
    : <span key={i}>{part}</span>))}</>
}

function Evidence({ items }: { items: ResolvedEvidence[] }): ReactElement | null {
  if (items.length === 0) return <div className="evidence"><span className="evidence-chip missing">No evidence cited</span></div>
  return (
    <div className="evidence" aria-label="Evidence">
      {items.map((e, i) => (
        <span key={i} className={`evidence-chip${e.found ? '' : ' missing'}${e.untrusted ? ' untrusted' : ''}`}
          title={`${e.call_id}: ${e.tool ?? 'unknown call'} → ${e.path}`}>
          <code>{e.tool ?? e.call_id}</code>
          <span className="evidence-path">{e.path}</span>
          <span className="evidence-value">{e.untrusted ? `user text: “${valueText(e)}”` : valueText(e)}</span>
        </span>
      ))}
    </div>
  )
}

function Points({ title, items }: { title: string; items: AnalystPoint[] | undefined }): ReactElement | null {
  if (!items || items.length === 0) return null
  return (
    <div className="analyst-section">
      <h3>{title}</h3>
      <ul>
        {items.map((p, i) => (
          <li key={i}>
            <p><Prose text={p.text} /></p>
            <Evidence items={p.evidence} />
          </li>
        ))}
      </ul>
    </div>
  )
}

function Findings({ items }: { items: AnalystFinding[] }): ReactElement {
  if (items.length === 0) return <p className="muted">No weaknesses found.</p>
  return (
    <ul className="analyst-findings">
      {items.map((f, i) => (
        <li key={i} data-severity={f.severity}>
          <div className="row">
            <span className={`badge ${f.severity === 'high' ? 'bad' : f.severity === 'medium' ? 'warn' : 'neutral'}`}>{f.severity}</span>
            <span className="badge outline">{CATEGORY[f.category]}</span>
          </div>
          <p><Prose text={f.text} /></p>
          <Evidence items={f.evidence} />
        </li>
      ))}
    </ul>
  )
}

export function TraceBadge({ run }: { run: AnalystRun }): ReactElement {
  if (run.flagged) {
    return <span className="badge bad" data-trace="flagged"><AlertIcon />Flagged: failed checks twice</span>
  }
  return (
    <span className="badge good" data-trace="passed"
      title="Every number matched a tool output, and every statement cites evidence that resolves">
      <CheckIcon />Every number traced{run.attempts > 1 ? ' (after one retry)' : ''}
    </span>
  )
}

export function AnalystRunView({ run }: { run: AnalystRun }): ReactElement {
  const o = run.output
  const claims = o?.claims ?? []
  const pre = claims.filter((c: AnalystClaim) => c.basis === 'pre_registered')
  const exploratory = claims.filter((c: AnalystClaim) => c.basis === 'exploratory')
  return (
    <div className="analyst-run" data-run-id={run.id}>
      <div className="analyst-meta">
        <span className="badge outline" data-provider={run.provider}>
          Answered by {PROVIDER[run.provider] ?? run.provider} · <code>{run.model}</code>
        </span>
        <TraceBadge run={run} />
        <span className="faint small">{fmtDate(run.created_at)}</span>
      </div>
      {run.fallbacks.length > 0 && (
        <div className="note-box small">Fell back after: {run.fallbacks.join('; ')}.</div>
      )}
      {run.flagged && (
        <div className="note-box warn-box" role="alert">
          <strong>Unverified.</strong> This answer failed the automatic checks after one regeneration, so it is
          kept out of the decision memo.
          <ul>{run.failures.slice(0, 8).map((f, i) => <li key={i}>{f}</li>)}</ul>
        </div>
      )}
      {o && (
        <>
          {o.verdict && (
            <div className="row analyst-verdict">
              <span className="verdict-label">Analyst recommends</span>
              <span className={`badge verdict-badge ${VERDICT_TONE[o.verdict] ?? ''}`} data-analyst-verdict={o.verdict}>{o.verdict}</span>
            </div>
          )}
          <p className="analyst-summary"><Prose text={o.summary} /></p>
          {o.findings && <Findings items={o.findings} />}
          <Points title="Pre-registered conclusions" items={pre} />
          <Points title="Exploratory observations" items={exploratory} />
          <Points title="Tradeoffs" items={o.tradeoffs} />
          <Points title="Risks" items={o.risks} />
          <Points title="What would change the decision" items={o.what_would_change} />
        </>
      )}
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
  const title = job === 'analysis' ? 'Skeptic analyst' : 'Design critique'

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
    <section className="card analyst" aria-label={title}>
      <div className="card-head">
        <h2>{title}</h2>
        {simulated && <SimulatedBadge />}
        {canRun && (
          <button type="button" className="btn small" disabled={!token || running} onClick={start}
            title={token ? 'Uses free-tier LLM quota' : 'Set the admin token to run the analyst'}>
            {running ? 'Thinking…' : run ? 'Run again' : job === 'analysis' ? 'Run analysis' : 'Critique design'}
          </button>
        )}
      </div>
      <div className="card-body stack" style={{ gap: 12 }}>
        <p className="muted small">
          {job === 'analysis'
            ? 'Argues the case against launching. It reads only stats-engine tool outputs, and code checks that every number it writes appears in one of them.'
            : 'Looks for weaknesses before launch: under-powered plans, weak or gameable metrics, missing guardrails.'}
          {canRun && !token && ' Set the admin token to run it.'}
        </p>
        <ErrorBox error={runError} />
        {loading && !run ? <div className="loading small">Loading…</div> : null}
        {error && !run ? <ErrorBox error={error} /> : null}
        {!loading && !error && !run && <p className="faint small">No {job === 'analysis' ? 'analysis' : 'critique'} has been run yet.</p>}
        {run && <AnalystRunView run={run} />}
      </div>
    </section>
  )
}
