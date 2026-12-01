// Thin fetch wrapper for the ExperimentLab API.
//
// Two modes (D-050):
// - Admin: the user pasted the admin token (sessionStorage only, D-027: gone when the tab
//   closes). Every request sends it; writes change real experiments.
// - Sandbox (the default with no admin token): the first write creates a personal sandbox
//   (POST /visitor) and keeps its token in localStorage. Every request then sends it, so
//   lists include the sandbox's own experiments. Sandbox experiments are always simulated
//   and private to this browser.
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
  PlaygroundAnswer,
  PlaygroundDay,
  PlaygroundDecision,
  PlaygroundReveal,
  PlaygroundRun,
  PlaygroundScenario,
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

export type WriteMode = 'admin' | 'sandbox'

/** Admin with an admin token, otherwise sandbox. */
export function writeMode(): WriteMode {
  return getAdminToken() ? 'admin' : 'sandbox'
}

const SANDBOX_KEY = 'experimentlab_sandbox'
/** The API's 401 detail for an unknown or expired sandbox token (app/main.py). */
export const SANDBOX_GONE = 'sandbox expired or unknown'

export interface SandboxInfo { token: string; expires_at: string; max_experiments: number }

export function getSandbox(): SandboxInfo | null {
  try {
    const raw = localStorage.getItem(SANDBOX_KEY)
    return raw ? (JSON.parse(raw) as SandboxInfo) : null
  } catch {
    return null
  }
}

function setSandbox(info: SandboxInfo | null): void {
  try {
    if (info) localStorage.setItem(SANDBOX_KEY, JSON.stringify(info))
    else localStorage.removeItem(SANDBOX_KEY)
  } catch {
    /* storage blocked: a new sandbox per page load */
  }
  window.dispatchEvent(new Event('experimentlab-sandbox'))
}

let creatingSandbox: Promise<SandboxInfo> | null = null

/** The browser's sandbox, created on first need. */
function ensureSandbox(): Promise<SandboxInfo> {
  const have = getSandbox()
  if (have) return Promise.resolve(have)
  creatingSandbox ??= request<SandboxInfo>('POST', '/visitor', undefined, false, 'none')
    .then((info) => { setSandbox(info); return info })
    .finally(() => { creatingSandbox = null })
  return creatingSandbox
}

export class ApiError extends Error {
  readonly status: number
  readonly details: string[]
  /** What failed, e.g. "GET /overview", so pages can say which request broke. */
  request = ''
  /** How long this request waited, when it timed out. */
  timeoutMs = REQUEST_TIMEOUT_MS
  /** No answer within the timeout (status is 0, like a network failure). */
  timedOut = false

  constructor(status: number, message: string, details: string[] = []) {
    super(message)
    this.status = status
    this.details = details
  }
}

/** Requests give up after this long, once the API has answered at least once. */
export const REQUEST_TIMEOUT_MS = 10_000
/** Until then, the API may be asleep (a free host sleeps after 15 idle minutes and takes
 *  about a minute to wake), so requests wait up to this long instead (D-061). */
export const WAKE_TIMEOUT_MS = 70_000
/** And for this long after it first answers: a just-woken API answers /health at once but
 *  can take ~15 s on its first data requests while it warms up (D-063). */
export const WAKE_GRACE_MS = 120_000

let awakeAt: number | null = null

/** The timeout for a request: the wake-up allowance until the API has answered, and for
 *  WAKE_GRACE_MS after that; then `base`. */
export function requestTimeout(base: number = REQUEST_TIMEOUT_MS): number {
  const waking = awakeAt === null || Date.now() - awakeAt < WAKE_GRACE_MS
  return waking ? Math.max(base, WAKE_TIMEOUT_MS) : base
}

/** For tests: forget that the API has answered. */
export function resetApiAwake(): void {
  awakeAt = null
}

/** Start waking the API without waiting (the landing page calls this on load, so the
 *  server is usually up by the time a visitor clicks "Try it live"). Never throws. */
export function warmUpApi(): void {
  void request('GET', '/health', undefined, false, 'none').catch(() => { /* the next request reports it */ })
}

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

/** auto: the admin token if set, else the sandbox. sandbox: always the browser's sandbox
 *  (the Playground runs there even for the owner). none: no credentials. */
type Auth = 'auto' | 'sandbox' | 'none'

/** The AI can take a while (a tool loop, a retry, a fallback provider). */
export const AI_TIMEOUT_MS = 90_000

async function request<T>(method: string, path: string, body?: unknown, write = false, auth: Auth = 'auto', timeoutMs = REQUEST_TIMEOUT_MS): Promise<T> {
  try {
    return await send<T>(method, path, body, write, auth, timeoutMs)
  } catch (e) {
    // The sandbox expired (24 h) or the database was reset: forget it and try again, with a
    // new sandbox for writes and anonymously for reads.
    if (auth !== 'none' && e instanceof ApiError && e.status === 401 && e.message === SANDBOX_GONE) {
      setSandbox(null)
      return send<T>(method, path, body, write, auth, timeoutMs)
    }
    throw e
  }
}

async function send<T>(method: string, path: string, body: unknown, write: boolean, auth: Auth, timeoutMs: number): Promise<T> {
  const headers: Record<string, string> = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (auth === 'auto') {
    const admin = getAdminToken()
    const sandbox = admin ? null : write ? await ensureSandbox() : getSandbox()
    if (admin) headers.Authorization = `Bearer ${admin}`
    else if (sandbox) headers.Authorization = `Visitor ${sandbox.token}`
  } else if (auth === 'sandbox') {
    headers.Authorization = `Visitor ${(await ensureSandbox()).token}`
  }
  const what = `${method} ${path.split('?')[0]}`
  const tag = (e: ApiError): ApiError => { e.request = what; return e }
  const abort = new AbortController()
  let timedOut = false
  const limit = requestTimeout(timeoutMs)
  const timer = setTimeout(() => { timedOut = true; abort.abort() }, limit)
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
      ? `The API didn't answer within ${limit / 1000} seconds.`
      : `Can't reach the API at ${API_URL}.`))
    e.timedOut = timedOut
    e.timeoutMs = limit
    throw e
  }
  awakeAt ??= Date.now() // any answer, even an error status, means the server is up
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
    request<AnalystRun>('POST', `/experiments/${enc(key)}/analyst/critique`, { daily_units: dailyUnits }, true, 'auto', AI_TIMEOUT_MS),
  analysis: (key: string) => request<AnalystRun>('POST', `/experiments/${enc(key)}/analyst/analysis`, undefined, true, 'auto', AI_TIMEOUT_MS),
  conclude: (key: string, body: { decision: HumanDecision; rationale: string; decided_by: string; analysis_run_id: number | null }) =>
    request<Experiment>('POST', `/experiments/${enc(key)}/conclude`, body, true, 'auto', AI_TIMEOUT_MS),
  // Playground (D-058): always in the browser's own sandbox, never with the admin token.
  scenarios: () => request<PlaygroundScenario[]>('GET', '/playground/scenarios', undefined, false, 'none'),
  startRun: (scenario: string) =>
    request<PlaygroundRun>('POST', '/playground/runs', { scenario }, true, 'sandbox'),
  getRun: (id: string) => request<PlaygroundRun>('GET', `/playground/runs/${enc(id)}`, undefined, false, 'sandbox'),
  playDay: (id: string, day: number) =>
    request<PlaygroundDay>('GET', `/playground/runs/${enc(id)}/days/${day}`, undefined, false, 'sandbox'),
  explain: (id: string, day: number, prompt: string) =>
    request<PlaygroundAnswer>('POST', `/playground/runs/${enc(id)}/explain`, { day, prompt }, true, 'sandbox', AI_TIMEOUT_MS),
  decide: (id: string, decision: PlaygroundDecision, day: number) =>
    request<PlaygroundReveal>('POST', `/playground/runs/${enc(id)}/decision`, { decision, day }, true, 'sandbox'),
  reveal: (id: string) => request<PlaygroundReveal>('GET', `/playground/runs/${enc(id)}/reveal`, undefined, false, 'sandbox'),
}
