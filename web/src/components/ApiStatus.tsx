// API status (D-049): one /health check on load (then every 30 s), shared by the
// stale-API banner, the status footer, the "Check API status" dialog and error boxes.
// Nothing here is statistical.
import { Fragment, useEffect, useId, useRef, useState, useSyncExternalStore, type ReactElement } from 'react'
import { API_URL } from '../api/client'
import { checkApi, isLocalApi, REQUIRED_API_REVISION, type ApiStatus } from '../api/compat'
import { AlertIcon, CheckIcon, XIcon } from './icons'

// --- a tiny shared store ------------------------------------------------------------------

let current: ApiStatus | null = null
let inflight: Promise<ApiStatus> | null = null
const listeners = new Set<() => void>()

export function recheckApi(): Promise<ApiStatus> {
  inflight ??= checkApi().then((s) => {
    current = s
    inflight = null
    listeners.forEach((l) => l())
    return s
  })
  return inflight
}

/** For tests: forget the last check. */
export function resetApiStatus(): void {
  current = null
  inflight = null
}

export function useApiStatus(): ApiStatus | null {
  const status = useSyncExternalStore(
    (l) => { listeners.add(l); return () => listeners.delete(l) },
    () => current,
  )
  useEffect(() => { if (!current) void recheckApi() }, [])
  return status
}

/** The command that starts the API locally with auto-reload, matching API_URL's port. */
export function startCommand(apiUrl: string = API_URL): string | null {
  if (!isLocalApi(apiUrl)) return null
  const port = new URL(apiUrl).port
  const flag = port && port !== '8000' ? ` --port ${port}` : ''
  return `cd api && uv run --env-file ../.env uvicorn app.main:create_app --factory --reload${flag}`
}

// --- banner (localhost only) ----------------------------------------------------------

export function StaleApiBanner(): ReactElement | null {
  const status = useApiStatus()
  const cmd = startCommand()
  if (status?.state !== 'stale' || !cmd) return null
  const served = status.health?.api_revision
  return (
    <div className="stale-banner" role="alert" data-api-state="stale">
      <AlertIcon width={18} height={18} />
      <div className="stale-body">
        <strong>Your API is running old code. Restart it.</strong>
        <span className="small">
          The dashboard needs API revision {REQUIRED_API_REVISION}; the API at {API_URL} reports{' '}
          {served == null ? 'no revision (it predates this check)' : `revision ${served}`}. Stop it, then run (with
          auto-reload, so it stays current):
        </span>
        <pre className="cmd"><code>{cmd}</code></pre>
      </div>
      <button type="button" className="btn small" onClick={() => void recheckApi()}>Check again</button>
    </div>
  )
}

// --- status footer (API, Database, AI) ---------------------------------------------------

export const RECHECK_MS = 30_000

export interface StatusItem { name: 'API' | 'Database' | 'AI'; ok: boolean | null; detail: string }

/** The three checks, each with a one-line fix when it fails. null = not known yet. */
export function statusItems(status: ApiStatus | null): StatusItem[] {
  const h = status?.health ?? null
  const local = isLocalApi()
  const run = local ? 'Run make dev from the repository root' : 'Check the API deployment'
  if (!status) {
    return [
      { name: 'API', ok: null, detail: 'Checking…' },
      { name: 'Database', ok: null, detail: 'Checking…' },
      { name: 'AI', ok: null, detail: 'Checking…' },
    ]
  }
  const api: StatusItem = status.state === 'ok'
    ? { name: 'API', ok: true, detail: `API: running${h?.version ? ` (version ${h.version})` : ''}` }
    : status.state === 'stale'
      ? { name: 'API', ok: false, detail: `API: running old code. ${local ? 'Restart it: stop it, then run make dev' : 'Redeploy it'}.` }
      : { name: 'API', ok: false, detail: `API: not reachable at ${API_URL}. ${run}.` }
  const dbOk = status.state === 'unreachable' ? null : h?.database === 'ok' ? true : h?.database === 'unreachable' || !h ? false : null
  const database: StatusItem = dbOk === true
    ? { name: 'Database', ok: true, detail: 'Database: connected' }
    : dbOk === false
      ? { name: 'Database', ok: false, detail: `Database: not reachable. ${local ? 'Open Docker Desktop, then run make dev' : 'Check DATABASE_URL on the API'}.` }
      : { name: 'Database', ok: null, detail: 'Database: unknown until the API answers' }
  const aiOk = h?.ai ? h.ai.configured : null
  const ai: StatusItem = aiOk === true
    ? { name: 'AI', ok: true, detail: `AI: configured (${h!.ai!.providers.join(', ')})` }
    : aiOk === false
      ? { name: 'AI', ok: false, detail: 'AI: no provider key. Add GROQ_API_KEY or GEMINI_API_KEY to .env, then restart the API.' }
      : { name: 'AI', ok: null, detail: 'AI: unknown until the API answers' }
  return [api, database, ai]
}

function Mark({ ok }: { ok: boolean | null }): ReactElement {
  if (ok === true) return <span className="status-mark ok" aria-hidden="true">✓</span>
  if (ok === false) return <span className="status-mark bad" aria-hidden="true">✗</span>
  return <span className="status-mark unknown" aria-hidden="true">…</span>
}

export function StatusFooter(): ReactElement {
  const status = useApiStatus()
  const id = useId()
  useEffect(() => {
    const t = window.setInterval(() => { if (document.visibilityState !== 'hidden') void recheckApi() }, RECHECK_MS)
    return () => window.clearInterval(t)
  }, [])
  const items = statusItems(status)
  // Red when the API or the database is down; amber when only AI is missing.
  const core = items.filter((i) => i.name !== 'AI')
  const overall = core.some((i) => i.ok === false) ? 'bad'
    : items.some((i) => i.ok === false) ? 'warn'
      : items.every((i) => i.ok === true) ? 'ok' : 'unknown'
  return (
    <footer className="status-footer" aria-label="System status">
      <span className={`status-dot ${overall}`} aria-hidden="true" />
      {items.map((it, i) => (
        <span key={it.name} className="status-item" tabIndex={0} data-status={it.name} data-ok={String(it.ok)}
          aria-describedby={`${id}-${i}`}>
          {it.name} <Mark ok={it.ok} />
          <span className="sr-only">{it.ok === true ? 'OK' : it.ok === false ? 'problem' : 'unknown'}</span>
          <span role="tooltip" id={`${id}-${i}`} className="status-tip">{it.detail}</span>
        </span>
      ))}
      <button type="button" className="link-btn small" onClick={openApiStatus}>Details</button>
    </footer>
  )
}

// --- "Check API status" dialog -----------------------------------------------------------

export const openApiStatus = (): void => { window.dispatchEvent(new Event('experimentlab-open-api-status')) }

const STATE_COPY = {
  ok: { icon: CheckIcon, cls: 's-pass', text: 'Up to date' },
  stale: { icon: AlertIcon, cls: 's-warn', text: 'Running old code: restart it' },
  unreachable: { icon: XIcon, cls: 's-fail', text: 'Not reachable' },
} as const

export function ApiStatusDialog(): ReactElement {
  const ref = useRef<HTMLDialogElement>(null)
  const status = useApiStatus()
  const [checking, setChecking] = useState(false)
  useEffect(() => {
    const show = () => {
      ref.current?.showModal()
      setChecking(true)
      void recheckApi().finally(() => setChecking(false))
    }
    window.addEventListener('experimentlab-open-api-status', show)
    return () => window.removeEventListener('experimentlab-open-api-status', show)
  }, [])
  const cmd = startCommand()
  const s = status ? STATE_COPY[status.state] : null
  return (
    <dialog ref={ref} aria-labelledby="api-status-title">
      <div className="dialog-body">
        <h2 id="api-status-title">API status</h2>
        <dl className="kv">
          <dt>Address</dt><dd><code>{API_URL}</code></dd>
          <dt>Status</dt>
          <dd data-api-status={status?.state ?? 'checking'}>
            {checking || !s ? 'Checking…' : <span className={`trust-light ${s.cls}`}><s.icon />{s.text}</span>}
          </dd>
          <dt>Version</dt><dd>{status?.health?.version ?? '–'}</dd>
          <dt>Revision</dt>
          <dd>{status?.health?.api_revision ?? 'none reported'} (this dashboard needs {REQUIRED_API_REVISION})</dd>
          {statusItems(status).slice(1).map((it) => (
            <Fragment key={it.name}>
              <dt>{it.name}</dt><dd data-status-detail={it.name}>{it.detail.replace(/^[A-Za-z]+: /, '')}</dd>
            </Fragment>
          ))}
        </dl>
        {status?.state !== 'ok' && cmd && (
          <>
            <p className="small muted">
              {status?.state === 'unreachable' ? 'Start the API' : 'Restart the API'} from the repository root, with
              auto-reload so it picks up code changes:
            </p>
            <pre className="cmd"><code>{cmd}</code></pre>
          </>
        )}
      </div>
      <div className="dialog-foot">
        <button type="button" className="btn" onClick={() => { setChecking(true); void recheckApi().finally(() => setChecking(false)) }}>
          Check again
        </button>
        <button type="button" className="btn primary" onClick={() => ref.current?.close()}>Close</button>
      </div>
    </dialog>
  )
}
