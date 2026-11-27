// Copy for the experiments list (home). Kept here so it is easy to edit.
export const HOME = {
  subtitle: 'Each verdict follows the rules you set before the test started.',
  reached: 'Reached planned sample, time to decide',
  stoppedEarly: (pct: string) => `Stopped at ${pct} of the planned sample`,
  empty: 'No experiments yet. An experiment compares a change against today\'s version and tells you whether to launch it.',
  emptySeed: 'Want to look around first? Load three simulated examples with python -m scripts.seed_demo (in /api).',
  groups: {
    ready: 'Ready to decide',
    collecting: 'Collecting data',
    planned: 'Drafts and planned',
    decided: 'Decided',
  },
  summary: {
    ready: (n: number) => `${n} ready to decide`,
    collecting: (n: number) => `${n} collecting`,
    planned: (n: number) => `${n} ${n === 1 ? 'draft' : 'drafts'}`,
    decided: (n: number) => `${n} decided`,
  },
} as const
