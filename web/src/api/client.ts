// Thin fetch wrapper for the ExperimentLab API. Reads are public; writes send the admin
// token, which the user pastes into the Admin dialog. It lives in sessionStorage only
// (D-027), so it is gone when the tab closes and is never written to disk by the app.
import type {
  ActivityItem,
  ApiHealth,
  AnalystJob,
  AnalystRun,
  Calibration,
  Experiment,
  ExperimentSummary,
  HumanDecision,
  Memo,
  Metric,
  OfflineEval,
  Overview,
  PlanOut,
  PreRegistration,
  Results,
  Variant,
} from './types'

export const API_URL: string = (import.meta.env.VITE_API_URL as string | undefined) ?? 'http://localhost:8000'

const TOKEN_KEY = 'experimentlab_admin_token'

export function getAdminToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_KEY)
  } catch {
    return null
  }
}

export function setAdminToken(token: string | null): void {
  try {
    if (token) sessionStorage.setItem(TOKEN_KEY, token)
    else sessionStorage.removeItem(TOKEN_KEY)
  } catch {
    /* storage blocked: writes will fail with a clear 401 */
  }
  window.dispatchEvent(new Event('experimentlab-token'))
}

export class ApiError extends Error {
  readonly status: number
  readonly details: string[]
  /** What failed, e.g. "GET /overview", so pages can say which request broke. */
  request = ''
  /** No answer within REQUEST_TIMEOUT_MS (status is 0, like a network failure). */
  timedOut = false

  constructor(status: number, message: string, details: string[] = []) {
    super(message)
    this.status = status
    this.details = details
  }
}

/** Requests give up after this long (free-tier servers can take ~30 s to wake). */
export const REQUEST_TIMEOUT_MS = 10_000

interface ValidationIssue {
  loc?: (string | number)[]
  msg?: string
}

function describe(status: number, body: unknown): ApiError {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (Array.isArray(detail)) {
    const issues = (detail as ValidationIssue[]).map((d) => {
      const where = (d.loc ?? []).filter((p) => p !== 'body').join('.')
      const msg = (d.msg ?? 'invalid').replace(/^Value error, /, '')
      return where ? `${where}: ${msg}` : msg
    })
    return new ApiError(status, issues[0] ?? 'Invalid input', issues)
  }
  if (typeof detail === 'string') return new ApiError(status, detail)
  if (status === 401) return new ApiError(status, 'Missing or invalid admin token')
  return new ApiError(status, `Request failed (${status})`)
}

async function request<T>(method: string, path: string, body?: unknown, write = false): Promise<T> {
  const headers: Record<string, string> = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (write) {
    const token = getAdminToken()
    if (token) headers.Authorization = `Bearer ${token}`
  }
  const what = `${method} ${path.split('?')[0]}`
  const tag = (e: ApiError): ApiError => { e.request = what; return e }
  const abort = new AbortController()
  let timedOut = false
  const timer = setTimeout(() => { timedOut = true; abort.abort() }, REQUEST_TIMEOUT_MS)
  let res: Response
  try {
    res = await fetch(`${API_URL}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: abort.signal,
    })
  } catch {
    clearTimeout(timer)
    const e = tag(new ApiError(0, timedOut
      ? `The API didn't answer within ${REQUEST_TIMEOUT_MS / 1000} seconds.`
      : `Can't reach the API at ${API_URL}.`))
    e.timedOut = timedOut
    throw e
  }
  let text: string
  try {
    text = await res.text()
  } finally {
    clearTimeout(timer)
  }
  let parsed: unknown = null
  try {
    parsed = text ? JSON.parse(text) : null
  } catch {
    if (res.ok) throw tag(new ApiError(res.status, 'The API sent a response the dashboard could not read.'))
  }
  if (!res.ok) throw tag(describe(res.status, parsed))
  return parsed as T
}

const enc = encodeURIComponent

export const api = {
  health: () => request<ApiHealth>('GET', '/health'),
  listExperiments: () => request<ExperimentSummary[]>('GET', '/experiments'),
  overview: () => request<Overview>('GET', '/overview'),
  activity: (limit = 8) => request<ActivityItem[]>('GET', `/activity?limit=${limit}`),
  getExperiment: (key: string) => request<Experiment>('GET', `/experiments/${enc(key)}`),
  createExperiment: (body: {
    key: string
    name: string
    variants: Variant[]
    preregistration: PreRegistration
    is_simulated: boolean
  }) => request<Experiment>('POST', '/experiments', body, true),
  updateDraft: (key: string, prereg: PreRegistration) =>
    request<Experiment>('PUT', `/experiments/${enc(key)}/preregistration`, prereg, true),
  lock: (key: string) => request<Experiment>('POST', `/experiments/${enc(key)}/preregistration/lock`, undefined, true),
  amend: (key: string, reason: string, preregistration: PreRegistration) =>
    request<Experiment>('POST', `/experiments/${enc(key)}/preregistration/amendments`, { reason, preregistration }, true),
  start: (key: string) => request<Experiment>('POST', `/experiments/${enc(key)}/start`, undefined, true),
  stop: (key: string) => request<Experiment>('POST', `/experiments/${enc(key)}/stop`, undefined, true),
  plan: (body: {
    variants: Variant[]
    primary_metric: Metric
    mde: number
    alpha: number
    power: number
    planned_total_units?: number | null
    daily_units?: number | null
  }) => request<PlanOut>('POST', '/plan', body),
  results: (key: string) => request<Results>('GET', `/experiments/${enc(key)}/results`),
  memo: (key: string) => request<Memo>('GET', `/experiments/${enc(key)}/memo`),
  offlineEvals: (key: string) => request<OfflineEval[]>('GET', `/experiments/${enc(key)}/offline-evals`),
  addOfflineEval: (key: string, body: Omit<OfflineEval, 'created_at'>) =>
    request<OfflineEval>('POST', `/experiments/${enc(key)}/offline-evals`, body, true),
  calibration: () => request<Calibration>('GET', '/offline-online'),
  // AI analyst (Phase 5). Running it uses free-tier LLM quota, so it needs the admin token.
  latestRun: (key: string, job: AnalystJob) =>
    request<AnalystRun | null>('GET', `/experiments/${enc(key)}/analyst/latest?job=${job}`),
  critique: (key: string, dailyUnits: number | null) =>
    request<AnalystRun>('POST', `/experiments/${enc(key)}/analyst/critique`, { daily_units: dailyUnits }, true),
  analysis: (key: string) => request<AnalystRun>('POST', `/experiments/${enc(key)}/analyst/analysis`, undefined, true),
  conclude: (key: string, body: { decision: HumanDecision; rationale: string; decided_by: string; analysis_run_id: number | null }) =>
    request<Experiment>('POST', `/experiments/${enc(key)}/conclude`, body, true),
}
