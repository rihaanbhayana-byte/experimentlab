import type { ReactElement } from 'react'
import { API_URL, ApiError } from '../api/client'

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
    if (e.status === 401 || e.status === 503) return [`${e.message}. Set the admin token (top right) to make changes.`]
    return e.details.length ? e.details : [e.message]
  }
  return [e instanceof Error ? e.message : String(e)]
}

/** One place for API errors. An unreachable local API comes with the command to start it. */
export function ErrorBox({ error }: { error: unknown }): ReactElement | null {
  if (error == null) return null
  if (error instanceof ApiError && error.status === 0) {
    const cmd = startCommand()
    return (
      <div className="error-box" role="alert">
        <strong>The API isn't responding at {API_URL}.</strong>
        {cmd ? (
          <>
            <div style={{ marginTop: 4 }}>Start it from the repository root:</div>
            <pre className="cmd"><code>{cmd}</code></pre>
            <div className="small">It needs Postgres (DATABASE_URL in .env) with migrations applied.</div>
          </>
        ) : (
          <div style={{ marginTop: 4 }}>Check that the API is running and reachable.</div>
        )}
      </div>
    )
  }
  const lines = errorLines(error)
  return (
    <div className="error-box" role="alert">
      {lines.length === 1 ? lines[0] : <ul style={{ margin: 0, paddingLeft: 18 }}>{lines.map((l) => <li key={l}>{l}</li>)}</ul>}
    </div>
  )
}
