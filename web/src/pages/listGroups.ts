// Groups the experiments list by what needs attention. Uses only API fields (status,
// progress); comparing progress with 1 is a threshold on an API number, not statistics.
import type { ExperimentSummary } from '../api/types'

export type Group = 'ready' | 'collecting' | 'planned' | 'decided'
export const GROUP_ORDER: Group[] = ['ready', 'collecting', 'planned', 'decided']

/** True when a started, undecided experiment has reached its planned sample. */
export function reachedPlan(s: ExperimentSummary): boolean {
  return (s.status === 'running' || s.status === 'stopped') && s.progress != null && s.progress >= 1
}

export function groupOf(s: ExperimentSummary): Group {
  if (s.status === 'concluded') return 'decided'
  if (s.status === 'draft' || s.status === 'locked') return 'planned'
  if (s.status === 'stopped' || reachedPlan(s)) return 'ready'
  return 'collecting'
}

/** Groups in display order; within "ready", experiments that reached their plan come first. */
export function groupExperiments(list: ExperimentSummary[]): { group: Group; items: ExperimentSummary[] }[] {
  const out = GROUP_ORDER.map((group) => ({ group, items: list.filter((s) => groupOf(s) === group) }))
  const ready = out[0]!.items
  ready.sort((a, b) => Number(reachedPlan(b)) - Number(reachedPlan(a)) || (b.progress ?? 0) - (a.progress ?? 0))
  return out.filter((g) => g.items.length > 0)
}

/** Progress-bar state: drives its color, always paired with a text label. */
export function progressState(s: ExperimentSummary): 'reached' | 'collecting' | 'short' | 'decided' | 'none' {
  if (s.progress == null) return 'none'
  if (s.status === 'concluded') return 'decided'
  if (s.progress >= 1) return 'reached'
  return s.status === 'stopped' ? 'short' : 'collecting'
}
