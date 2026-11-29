import type { ReactElement } from 'react'
import { Link } from 'react-router-dom'
import { API_URL, ApiError, REQUEST_TIMEOUT_MS } from '../api/client'
import { paths } from '../routes'
import { openApiStatus, startCommand, useApiStatus } from './ApiStatus'

export { startCommand }

export function errorLines(e: unknown): string[] {
  if (e instanceof ApiError) {
    if (e.status === 401) return ['This needs the admin token. Set the admin token in Settings to make changes.']
    if (e.status === 503) return [`${e.message}. Set the admin token in Settings if it's missing, or try again later.`]
    if (e.status === 429) return ['The AI reviewer is out of free quota for today. Stats results are unaffected; try again later.']
    return e.details.length ? e.details : [e.message]
  }
  return [e instanceof Error ? e.message : String(e)]
}

/** Opens the admin-token dialog. */
export function openAdminDialog(): void {
  window.dispatchEvent(new Event('experimentlab-open-admin'))
}

interface Props {
  error: unknown
  onRetry?: () => void
  /** What the page was loading, e.g. "the overview". Errors then say what failed. */
  what?: string
  /** "experiment": a 404 means the experiment doesn't exist (offer the list).
   *  "page" (default): a 404 means the API lacks a route, usually old code. */
  scope?: 'page' | 'experiment'
}

/** One place for errors: what failed, the plain cause, then the next step (docs/design.md §6). */
export function ErrorBox({ error, onRetry, what, scope = 'page' }: Props): ReactElement | null {
  const api = useApiStatus()
  if (error == null) return null
  const e = error instanceof ApiError ? error : null
  const failed = what ? <strong className="error-what">Couldn't load {what}.</strong> : null
  const retry = onRetry && <button type="button" className="btn small" onClick={onRetry}>Retry</button>
  const status = <button type="button" className="btn small" onClick={openApiStatus}>Check API status</button>

  if (e?.timedOut) {
    return (
      <div className="error-box" role="alert" data-error="timeout">
        {failed}{' '}
        <span>
          The server didn't answer within {REQUEST_TIMEOUT_MS / 1000} seconds. Free-tier servers sleep when idle and
          can take about 30 seconds to wake up; try again in a moment.
        </span>
        <div className="error-actions">{retry}{status}</div>
      </div>
    )
  }

  if (e?.status === 0) {
    const cmd = startCommand()
    return (
      <div className="error-box" role="alert" data-error="unreachable">
        {failed}{' '}
        <strong>Can't reach the ExperimentLab server.</strong>{' '}
        <span>The API isn't responding at {API_URL}. It may be waking up, or not running.</span>
        {cmd && (
          <>
            <div style={{ marginTop: 6 }}>To start it locally, from the repository root:</div>
            <pre className="cmd"><code>{cmd}</code></pre>
            <div className="small">It needs Postgres (DATABASE_URL in .env) with migrations applied.</div>
          </>
        )}
        <div className="error-actions">{retry}{status}</div>
      </div>
    )
  }

  if (e?.status === 404 && scope === 'page') {
    const stale = api?.state === 'stale'
    return (
      <div className="error-box" role="alert" data-error="missing-route">
        {failed}{' '}
        <span>
          The API answered “Not Found” for <code>{e.request || 'this request'}</code>.{' '}
          {stale
            ? 'Your API is running old code that predates this page. Restart it (see the banner above).'
            : 'The API may be running an older version than this dashboard. Check its status, or restart it.'}
        </span>
        <div className="error-actions">{retry}{status}</div>
      </div>
    )
  }

  const lines = errorLines(error)
  const code = e?.status ?? null
  const serverSide = code != null && code >= 500
  return (
    <div className="error-box" role="alert" data-error={code ?? 'unknown'}>
      {failed}
      {lines.length === 1 ? <div>{lines[0]}</div> : <ul style={{ margin: 0, paddingLeft: 18 }}>{lines.map((l) => <li key={l}>{l}</li>)}</ul>}
      {(code === 401 || (code === 404 && scope === 'experiment') || retry || serverSide) && (
        <div className="error-actions">
          {code === 401 && <button type="button" className="btn small" onClick={openAdminDialog}>Set admin token</button>}
          {code === 404 && scope === 'experiment' && <Link to={paths.experiments} className="btn small">Back to experiments</Link>}
          {retry}
          {serverSide && status}
        </div>
      )}
    </div>
  )
}
