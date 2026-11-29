import type { ReactElement } from 'react'
import { Link } from 'react-router-dom'
import { API_URL, ApiError } from '../api/client'
import { paths } from '../routes'

/** The command that starts the API locally, matching API_URL's port (CLAUDE.md). */
export function startCommand(apiUrl: string = API_URL): string | null {
  let url: URL
  try {
    url = new URL(apiUrl)
  } catch {
    return null
  }
  if (!['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)) return null
  const port = url.port && url.port !== '8000' ? ` --port ${url.port}` : ''
  return `cd api && uv run --env-file ../.env uvicorn app.main:create_app --factory --reload${port}`
}

export function errorLines(e: unknown): string[] {
  if (e instanceof ApiError) {
    if (e.status === 401) return ['This needs the admin token. Set the admin token in Settings (top right) to make changes.']
    if (e.status === 503) return [`${e.message}. Set the admin token in Settings if it's missing, or try again later.`]
    if (e.status === 429) return ['The AI reviewer is out of free quota for today. Stats results are unaffected; try again later.']
    return e.details.length ? e.details : [e.message]
  }
  return [e instanceof Error ? e.message : String(e)]
}

/** Opens the admin-token dialog in the Settings menu. */
export function openAdminDialog(): void {
  window.dispatchEvent(new Event('experimentlab-open-admin'))
}

/** One place for errors: the plain cause, then the next step (docs/design.md §5.6). */
export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }): ReactElement | null {
  if (error == null) return null
  const retry = onRetry && <button type="button" className="btn small" onClick={onRetry}>Try again</button>
  if (error instanceof ApiError && error.status === 0) {
    const cmd = startCommand()
    return (
      <div className="error-box" role="alert">
        <strong>Can't reach the ExperimentLab server.</strong>{' '}
        <span>The API isn't responding at {API_URL}. It may be waking up, or not running.</span>
        {cmd && (
          <>
            <div style={{ marginTop: 6 }}>To start it locally, from the repository root:</div>
            <pre className="cmd"><code>{cmd}</code></pre>
            <div className="small">It needs Postgres (DATABASE_URL in .env) with migrations applied.</div>
          </>
        )}
        {retry && <div className="error-actions">{retry}</div>}
      </div>
    )
  }
  const lines = errorLines(error)
  const status = error instanceof ApiError ? error.status : null
  return (
    <div className="error-box" role="alert">
      {lines.length === 1 ? <div>{lines[0]}</div> : <ul style={{ margin: 0, paddingLeft: 18 }}>{lines.map((l) => <li key={l}>{l}</li>)}</ul>}
      {(status === 401 || status === 404 || retry) && (
        <div className="error-actions">
          {status === 401 && <button type="button" className="btn small" onClick={openAdminDialog}>Set admin token</button>}
          {status === 404 && <Link to={paths.experiments} className="btn small">Back to experiments</Link>}
          {retry}
        </div>
      )}
    </div>
  )
}
