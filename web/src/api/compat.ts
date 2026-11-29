// Detects an API process still running old code (D-049). The API reports `api_revision` in
// GET /health and bumps it when the dashboard starts needing new routes; this dashboard
// needs at least REQUIRED_API_REVISION. A test in api/tests keeps the two numbers equal.
import { api, API_URL, ApiError } from './client'
import type { ApiHealth } from './types'

export const REQUIRED_API_REVISION = 2

export type ApiState = 'ok' | 'stale' | 'unreachable'

export interface ApiStatus {
  state: ApiState
  health: ApiHealth | null
  checkedAt: number
}

export function classify(health: ApiHealth): ApiState {
  return (health.api_revision ?? 0) >= REQUIRED_API_REVISION ? 'ok' : 'stale'
}

export async function checkApi(): Promise<ApiStatus> {
  try {
    const health = await api.health()
    return { state: classify(health), health, checkedAt: Date.now() }
  } catch (e) {
    if (e instanceof ApiError && e.status !== 0) {
      // Reachable but /health failed (e.g. the database is down): not a stale-code problem.
      return { state: 'ok', health: null, checkedAt: Date.now() }
    }
    return { state: 'unreachable', health: null, checkedAt: Date.now() }
  }
}

/** The stale-API banner and the restart hint are for local development only. */
export function isLocalApi(apiUrl: string = API_URL): boolean {
  try {
    return ['localhost', '127.0.0.1', '[::1]'].includes(new URL(apiUrl).hostname)
  } catch {
    return false
  }
}
