// Every in-app path in one place (docs/design.md §4.1). Pages link through these helpers so
// routes can move without hunting for string literals.
const enc = encodeURIComponent

export const paths = {
  landing: '/',
  overview: '/app',
  experiments: '/app/experiments',
  newExperiment: '/app/experiments/new',
  plan: (key: string) => `/app/experiments/${enc(key)}`,
  results: (key: string) => `/app/experiments/${enc(key)}/results`,
  memo: (key: string) => `/app/experiments/${enc(key)}/memo`,
  offlineOnline: '/app/offline-online',
  playground: '/app/playground',
  playgroundRun: (id: string) => `/app/playground/${enc(id)}`,
  playgroundReveal: (id: string) => `/app/playground/${enc(id)}/reveal`,
  settings: '/app/settings',
} as const

/** Where an experiment opens: its plan before it starts, its results after. */
export function experimentHome(s: { key: string; status: string }): string {
  return s.status === 'draft' || s.status === 'locked' ? paths.plan(s.key) : paths.results(s.key)
}
