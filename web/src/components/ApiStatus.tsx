// API status (D-049): one /health check on load, shared by the stale-API banner, the
// "Check API status" dialog and error boxes. Nothing here is statistical.
import { useEffect, useRef, useState, useSyncExternalStore, type ReactElement } from 'react'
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
