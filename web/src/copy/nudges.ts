// Contextual nudges (docs/design.md §3.4). Numbers in {…} come only from API fields,
// formatted by format.ts; the UI never derives them.

export const NUDGE = {
  studioNoGuardrails: "No guardrails yet. Most teams add latency or cost so a 'win' can't hide a slowdown.",
  studioSplit: (sum: string) => `Splits must add up to 100%. Right now they add to ${sum}%.`,
  designerLong: (days: string) => `At your traffic this takes ~${days} days. Consider a bigger lift to detect, or more traffic.`,
  designerShort: (days: string) =>
    `This could finish in ${days} ${days === '1' ? 'day' : 'days'}. Run at least a full week anyway so weekday and weekend users are both counted.`,
  designerNoTraffic: 'Add your expected users per day to see how long this takes.',
  designerMeanNeedsSpread: "Averages need a typical spread to size the test. Last month's data or your analyst can tell you.",
  reviewCritiqueNotRun: 'Get a second opinion on the plan before you lock it. It catches weak metrics and under-powered designs.',
  collectingFixed: (progress: string) =>
    `Still collecting: ${progress} of planned users. Checking early and acting on it can fool you; ExperimentLab logs every early look and warns if it matters.`,
  collectingSequential: (progress: string) =>
    `Still collecting: ${progress} of planned users. This experiment uses a sequential test, so looking early is safe.`,
  trustSrm: (actual: string, planned: string) =>
    `Traffic split is off (${actual}, expected ${planned}). This usually means a logging bug. Fix before deciding.`,
  trustPeeking: (n: string) =>
    `Results were checked ${n} ${n === '1' ? 'time' : 'times'} before the planned sample. Early looks make false wins more likely; treat this result with extra caution.`,
  trustNovelty: 'The effect is shrinking over time. The long-run lift may be smaller than it looks today.',
  trustPower: "Too few users to detect your target lift. 'No difference' here means 'not enough data', not 'no effect'.",
  amended: 'This plan was changed after locking. See the history to check the change was made for good reasons.',
  flagged: "This review failed the automatic number checks, so it's kept out of the memo. Rely on the stats above, or run it again.",
  concludeOverride: (analyst: string) =>
    `You're choosing differently from the reviewer (${analyst}). Add a short reason; it goes in the memo.`,
  concludeSimulated: "You're recording a decision on simulated data. The memo will say so.",
  offlineFew: (n: string) => `Only ${n} ${n === '1' ? 'comparison' : 'comparisons'} so far. This gets meaningful after about 5 to 10 experiments.`,
} as const
