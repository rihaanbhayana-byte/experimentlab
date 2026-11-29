// Copy for the Overview (docs/design.md §5.2). The briefing is a deterministic template filled
// from API counts and attention reasons; it is not AI-written (D-046: an AI briefing is
// future work) and computes nothing.
import type { ActivityItem, AttentionReason, Overview, Readiness } from '../api/types'

export const OVERVIEW = {
  title: 'Overview',
  subtitle: 'What needs your attention across every experiment.',
  includesSimulated: 'Includes simulated examples',
  kpi: {
    total: 'Total experiments',
    running: 'Running',
    ready: 'Ready to decide',
    investigate: 'Needs investigation',
    recommended_launch: 'Recommended launches',
  },
  kpiHint: {
    total: 'All experiments, any status',
    running: 'Collecting data now',
    ready: 'Enough data, trust checks fine',
    investigate: 'A trust check or the result needs a look',
    recommended_launch: 'Launch under their own plan',
  },
  briefingTitle: 'Briefing',
  briefingSource: 'From the stats engine · no AI',
  attentionTitle: 'Needs your attention',
  attentionEmpty: 'Nothing needs your attention right now.',
  activityTitle: 'Recent activity',
  activityEmpty: 'No activity yet. Locking, starting and concluding experiments shows up here.',
  empty: "No experiments yet. An experiment compares a change against today's version and tells you whether to launch it.",
  emptySeed: 'Want to look around first? Load three simulated examples with python -m scripts.seed_demo (in /api).',
} as const

export const REASON: Record<AttentionReason, string> = {
  error: "Results can't be computed",
  invalid: "Result is invalid: don't trust it yet",
  trust_fail: 'A trust check failed',
  trust_warn: 'A trust check needs a closer look',
  reached_plan: 'Reached its planned sample: time to decide',
  stopped_undecided: 'Stopped and waiting for a decision',
  locked_not_started: 'Plan locked over a week ago, not started yet',
}

export const READINESS_LABEL: Record<Readiness, string> = {
  ready: 'Ready to decide',
  collecting: 'Collecting',
  investigate: 'Investigate',
}

function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`
}

/** The deterministic briefing: one to three sentences, only from API fields. */
export function briefing(o: Overview): string[] {
  const c = o.counts
  if (c.total === 0) return []
  const out: string[] = []
  const head = [`${plural(c.running, 'experiment')} running`, `${c.ready} ready to decide`]
  out.push(`${plural(c.total, 'experiment')} in total: ${head.join(', ')}.`)
  if (c.recommended_launch > 0) {
    out.push(`${c.recommended_launch} ${c.recommended_launch === 1 ? 'is' : 'are'} recommended for launch under ${c.recommended_launch === 1 ? 'its' : 'their'} own plan.`)
  }
  const first = o.attention.find((a) => ['error', 'invalid', 'trust_fail', 'trust_warn'].includes(a.reason))
  if (c.investigate > 0 && first) {
    const others = c.investigate - 1
    out.push(`${c.investigate === 1 ? 'One needs' : `${c.investigate} need`} investigation, starting with “${first.name}”: ${REASON[first.reason].toLowerCase()}${others > 0 ? ` (and ${others} more)` : ''}.`)
  } else if (o.attention.length === 0) {
    out.push(OVERVIEW.attentionEmpty)
  }
  return out
}

export function activityLabel(a: ActivityItem): string {
  switch (a.kind) {
    case 'locked': return 'Plan locked'
    case 'started': return 'Started'
    case 'stopped': return 'Stopped'
    case 'concluded': return a.detail ? `Concluded: ${a.detail}` : 'Concluded'
    case 'amended': return 'Plan amended'
  }
}
