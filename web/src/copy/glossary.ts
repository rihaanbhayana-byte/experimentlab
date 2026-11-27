// Every technical term in the dashboard, explained in one line with a concrete example.
// Edit copy here; <Term id="…"> renders the "?" tip (docs/design.md §3.1).

export interface GlossaryEntry {
  /** The plain name shown in the tip's heading. */
  term: string
  /** One line: what it means. */
  short: string
  /** One concrete example. */
  example: string
}

export const GLOSSARY = {
  mde: {
    term: 'Smallest lift worth detecting (MDE)',
    short: "The smallest change you'd act on. Smaller means you need more users.",
    example: 'Purchases 10% → 12% is an MDE of 2 pts.',
  },
  power: {
    term: 'Power',
    short: 'The chance the test catches a real effect of your MDE size.',
    example: '80% power: 1 in 5 real wins of that size would be missed.',
  },
  ci: {
    term: 'Likely range (confidence interval)',
    short: 'The range the true effect probably falls in. Narrow means precise.',
    example: '"+0.6 to +3.0 pts": the real lift is probably in there. If the range crosses 0, it might be no effect.',
  },
  p_value: {
    term: 'p-value',
    short: 'How surprising the result would be if the change did nothing. It is not the chance the change works.',
    example: 'p = 0.03: a gap this big would show up by luck about 3% of the time.',
  },
  alpha: {
    term: 'False-win rate (alpha)',
    short: "How often you accept calling a win that isn't real.",
    example: '5% (standard): about 1 in 20 no-effect tests would look like a win.',
  },
  prob_improvement: {
    term: "Chance it's better",
    short: 'Given the data, the probability the new version beats the old one.',
    example: '97%: very likely better, but not certain.',
  },
  srm: {
    term: 'Traffic split check (SRM)',
    short: 'Checks users were split the way you planned. A mismatch usually means a logging or assignment bug.',
    example: 'Planned 50/50 but got 48/52 on 100,000 users: something is broken.',
  },
  peeking: {
    term: 'Early peeking',
    short: 'Looking at results before the planned sample and acting on them makes false wins more likely.',
    example: 'Stopping the first day it looks good often "wins" by luck.',
  },
  guardrail: {
    term: 'Guardrail',
    short: 'A metric that must not get worse beyond a limit, even if the main metric wins.',
    example: 'p95 latency may not rise more than 250 ms.',
  },
  novelty: {
    term: 'Novelty effect',
    short: 'People react to anything new, then settle down. A lift that shrinks day by day may not last.',
    example: 'Clicks +8% on day 1, +1% by day 10.',
  },
  holm: {
    term: 'Holm correction',
    short: "With several secondary metrics, one will look like a win by luck. Holm raises the bar so flukes don't count.",
    example: 'With 5 metrics at 5%, the strongest must clear 1%.',
  },
  bh: {
    term: 'Benjamini–Hochberg',
    short: 'A gentler correction than Holm. It limits the share of false wins among the ones you call.',
    example: 'Good when you track many exploratory metrics.',
  },
  fixed_horizon: {
    term: 'Fixed horizon',
    short: 'Read the result once, at the planned sample size. Simplest and most powerful.',
    example: 'Plan 8 days; decide on day 8.',
  },
  sequential: {
    term: 'Sequential',
    short: 'A test designed to be checked as data arrives, so early looks are safe. It needs a bit more data.',
    example: 'Look daily; stop early only if the evidence is overwhelming.',
  },
  primary_metric: {
    term: 'Primary metric',
    short: 'The one number that decides the experiment. Exactly one.',
    example: 'Share of users who purchase.',
  },
  secondary_metric: {
    term: 'Secondary metric',
    short: "Extra metrics you watch. They inform but don't decide.",
    example: 'Clicks on tips, answer quality.',
  },
  baseline: {
    term: "Today's rate",
    short: "What the primary metric is now, without the change. It's used to size the test.",
    example: '10% of visitors purchase today.',
  },
  sigma: {
    term: 'Typical spread (standard deviation)',
    short: "How much the metric varies from user to user. Ask your analyst or check last month's data.",
    example: 'Messages per user: average 5, spread 3.',
  },
  pts: {
    term: 'Points (pts)',
    short: 'Percentage points (the reviewer and memo write "pp"): the plain difference between two percentages.',
    example: '10% → 12% is +2 pts (and +20% relative).',
  },
  relative_lift: {
    term: 'Relative lift',
    short: 'The change as a share of the old value.',
    example: '10% → 12% is +20%.',
  },
  p95: {
    term: 'p95',
    short: '95% of requests are faster than this. It captures the slow tail users notice.',
    example: 'p95 = 1.4 s: 1 in 20 requests takes longer.',
  },
  sample_size: {
    term: 'Planned users',
    short: "How many users the test needs to reach its power. It's fixed when you lock.",
    example: '~7,700 users, about 8 days at 1,000/day.',
  },
  preregistration: {
    term: 'Plan (pre-registration)',
    short: 'Your hypothesis, metrics and decision rule, written down before data exists.',
    example: 'Locking it stops "moving the goalposts".',
  },
  lock_hash: {
    term: 'Fingerprint (SHA-256)',
    short: 'A unique code computed from the locked plan. Any change would change it.',
    example: "7a208ae5…: proof the plan wasn't edited.",
  },
  amendment: {
    term: 'Amendment',
    short: 'A dated, append-only change to a locked plan, with a reason. The original stays visible.',
    example: '"Added cost guardrail after finance review."',
  },
  offline_eval: {
    term: 'Offline eval',
    short: 'A score from a test set before launch (LLM-judge, user study).',
    example: 'Helpfulness 0.71 → 0.77 on 500 prompts.',
  },
  heavy_users: {
    term: 'Heavy-user check',
    short: 'Checks whether a few very active users drive the whole lift.',
    example: 'Lift disappears without the top 1% of users.',
  },
  segment: {
    term: 'Segment',
    short: 'A slice of users (e.g. mobile). Segment results are exploratory and never decide.',
    example: '"Mobile looks better" is a lead to retest, not a launch reason.',
  },
  exploratory: {
    term: 'Exploratory',
    short: "Not in the locked plan. Interesting, but it can't justify a decision on its own.",
    example: 'A pattern spotted in the data after the fact.',
  },
  control_treatment: {
    term: 'Control / treatment',
    short: "Control is today's experience; treatment is the change you're testing.",
    example: 'Control: hand-written tips. Treatment: AI tips.',
  },
  simulated: {
    term: 'Simulated',
    short: 'Synthetic users generated to show how ExperimentLab works. Not real-user results.',
    example: 'The three seeded example experiments.',
  },
  correlation: {
    term: 'Correlation',
    short: 'How closely two numbers move together, from −1 to +1. Near +1: bigger offline gains came with bigger real gains.',
    example: 'r = 0.8: offline scores track real results well.',
  },
} as const satisfies Record<string, GlossaryEntry>

export type TermId = keyof typeof GLOSSARY
