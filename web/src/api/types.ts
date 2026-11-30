// Types mirroring the FastAPI response models (api/app/schemas.py, api/app/results.py).
// The UI displays these numbers as-is; it never computes statistics (CLAUDE.md rule 1).

export type ExperimentStatus = 'draft' | 'locked' | 'running' | 'stopped' | 'concluded'
export type MetricType = 'proportion' | 'mean' | 'ratio' | 'quantile'
export type Direction = 'increase' | 'decrease'
export type EventField = 'count' | 'value' | 'latency_ms' | 'cost_usd' | 'quality_score'
export type Dimension = 'behavior' | 'quality' | 'latency' | 'cost'
export type CheckStatus = 'pass' | 'warn' | 'fail' | 'insufficient_data'
export type Verdict =
  | 'ship'
  | 'tradeoff'
  | 'inconclusive'
  | 'dont_ship'
  | 'keep_running'
  | 'invalid'
  | 'not_started'
  | 'error'
export type Interval = [number | null, number | null]

export interface MetricSource {
  event: string
  field?: EventField
  denominator?: { event: string; field?: EventField }
}

export interface Metric {
  key: string
  type: MetricType
  direction: Direction
  baseline?: number | null
  sigma?: number | null
  quantile?: number | null
  source?: MetricSource
}

export interface Guardrail {
  metric_key: string
  type: MetricType
  worse_direction: Direction
  max_degradation: number
  quantile?: number | null
  source?: MetricSource
}

export interface PreRegistration {
  hypothesis: string
  primary_metric: Metric
  secondary_metrics: Metric[]
  guardrails: Guardrail[]
  mde: number
  alpha: number
  power: number
  analysis_method: 'fixed_horizon' | 'sequential'
  multiple_comparison: 'holm' | 'benjamini_hochberg'
  decision_rule: string
  planned_total_units?: number | null
}

export interface Variant {
  key: string
  weight: number
}

export interface Amendment {
  seq: number
  reason: string
  sha256: string
  previous_sha256: string
  created_at: string
}

export interface PlannedSampleSize {
  method: 'computed' | 'provided'
  total_units: number
  per_variant: Record<string, number>
  control_variant: string
}

export interface PreRegistrationOut {
  status: 'draft' | 'locked'
  document: PreRegistration
  planned_sample_size: PlannedSampleSize | null
  locked_at: string | null
  sha256: string | null
  current_sha256: string | null
  integrity: 'draft' | 'verified' | 'failed'
  amendments: Amendment[]
}

export interface Experiment {
  key: string
  name: string
  is_simulated: boolean
  /** In a personal sandbox: always simulated, private to the browser that made it. */
  is_sandbox?: boolean
  created_at: string
  status: ExperimentStatus
  started_at: string | null
  stopped_at: string | null
  concluded_at?: string | null
  variants: Variant[]
  preregistration: PreRegistrationOut
}

export interface ExperimentSummary {
  key: string
  name: string
  is_simulated: boolean
  is_sandbox?: boolean
  created_at: string
  status: ExperimentStatus
  primary_metric: { key: string; type: MetricType; direction: Direction }
  amended: boolean
  n_units: number | null
  planned_units: number | null
  progress: number | null
  days_running: number | null
  verdict: Verdict
  verdict_variant: string | null
  headline: string
  /** The plan's hypothesis (D-045). */
  hypothesis?: string
  /** Worst trust-check status for started experiments, else null (D-045). */
  trust?: CheckStatus | null
  // Design v2 (D-048), all additive.
  locked_at?: string | null
  started_at?: string | null
  stopped_at?: string | null
  concluded_at?: string | null
  /** Statistical readiness: separate from lifecycle status and the verdict. */
  readiness?: Readiness | null
  guardrails?: GuardrailRollup | null
}

export type Readiness = 'ready' | 'collecting' | 'investigate'

export interface GuardrailRollup {
  held: number
  breached: number
  inconclusive: number
}

export type AttentionReason =
  | 'error'
  | 'invalid'
  | 'trust_fail'
  | 'trust_warn'
  | 'reached_plan'
  | 'stopped_undecided'
  | 'locked_not_started'

export interface Overview {
  counts: { total: number; running: number; ready: number; investigate: number; recommended_launch: number }
  attention: {
    key: string
    name: string
    is_simulated: boolean
    status: ExperimentStatus
    reason: AttentionReason
    readiness: Readiness | null
    verdict: Verdict
    headline: string
  }[]
  has_simulated: boolean
}

export interface ActivityItem {
  at: string
  kind: 'locked' | 'started' | 'stopped' | 'concluded' | 'amended'
  experiment_key: string
  name: string
  is_simulated: boolean
  detail: string | null
}

export interface PlanOut extends PlannedSampleSize {
  daily_units: number | null
  estimated_days: number | null
  baseline?: number | null // proportion primaries: today's rate
  target?: number | null // and the rate an MDE-sized change reaches
}

export interface OfflineEval {
  variant: string
  metric_key: string
  eval_name: string
  offline_delta: number
  offline_se: number
  same_scale: boolean
  created_at: string
}

export interface GuardrailOut {
  status: CheckStatus
  harm: number | null
  harm_ci: Interval
  max_degradation: number
  worse_direction: Direction
  message: string
}

export interface MetricResult {
  key: string
  role: 'primary' | 'secondary' | 'guardrail'
  type: MetricType
  dimension: Dimension
  direction: Direction | null
  quantile: number | null
  source: {
    event: string
    field: EventField
    denominator_event: string | null
    denominator_field: string | null
  } | null
  status: 'ok' | 'no_source' | 'insufficient_data'
  message: string | null
  method: string | null
  n_control: number | null
  n_treatment: number | null
  control_value: number | null
  treatment_value: number | null
  diff: number | null
  ci: Interval | null
  se: number | null
  relative_lift: number | null
  relative_ci: Interval | null
  p_value: number | null
  adjusted_p_value: number | null
  significant: boolean | null
  always_valid: { method: 'msprt'; p_value: number | null; ci: Interval; tau: number } | null
  guardrail: GuardrailOut | null
}

export interface Check {
  name: string
  status: CheckStatus
  message: string
  details: Record<string, unknown>
}

export interface DailyEffect {
  day: number
  effect: number
  se: number
  ci: [number, number]
}

export interface OfflineOnline {
  eval_name: string
  metric_key: string
  is_primary: boolean
  same_scale: boolean
  offline_delta: number
  offline_se: number
  online_delta: number | null
  online_se: number | null
  direction_agrees: boolean | null
  gap: number | null
  gap_se: number | null
  p_value: number | null
  gap_significant: boolean | null
  message: string | null
}

export interface Comparison {
  variant: string
  primary: MetricResult
  secondaries: MetricResult[]
  guardrails: MetricResult[]
  probability_of_improvement: {
    probability: number
    method: 'beta_binomial' | 'normal_flat_prior'
    prior: [number, number] | null
  } | null
  power: Check | null
  novelty: Check | null
  daily_effects: DailyEffect[]
  decision: { verdict: Verdict; reasons: string[] }
  offline_online: OfflineOnline[]
  /** Exploratory, never part of the verdict (D-038). Absent from older responses. */
  segments?: SegmentResult[]
  segment_note?: string | null
  /** Heavy-user check, mean primaries only (D-039). */
  concentration?: Check | null
}

export interface SegmentResult {
  segment: string
  n_control: number
  n_treatment: number
  control_value: number | null
  treatment_value: number | null
  diff: number | null
  ci: Interval | null
  p_value: number | null
  adjusted_p_value: number | null
  significant_adjusted: boolean | null
  message: string | null
}

export interface Results {
  experiment_key: string
  name: string
  is_simulated: boolean
  status: ExperimentStatus
  analysis_method: 'fixed_horizon' | 'sequential'
  alpha: number
  multiple_comparison: string
  control_variant: string
  n_units: number
  planned_units: number | null
  progress: number | null
  collecting: boolean
  days_running: number | null
  data_window: [string, string] | null
  arms: { variant: string; weight: number; n_units: number }[]
  srm: Check
  peeking: Check
  comparisons: Comparison[]
  verdict: Verdict
  verdict_variant: string | null
  headline: string
  preregistration_sha256: string | null
  amended: boolean
}

export interface Memo {
  experiment_key: string
  is_simulated: boolean
  filename: string
  markdown: string
  /** Set once concluded: the memo is the frozen copy stored at conclusion. */
  decision?: DecisionRecord | null
}

// --- AI analyst (Phase 5) --------------------------------------------------------------

export type AnalystJob = 'critique' | 'analysis'
export type AnalystVerdict = 'Launch' | 'Iterate' | 'Kill' | 'Keep collecting'
export type HumanDecision = 'Launch' | 'Iterate' | 'Kill'

/** A cited value, resolved by the API to what the path points at. */
export interface ResolvedEvidence {
  call_id: string
  tool: string | null
  path: string
  found: boolean
  value: string | number | boolean | null
  /** For a raw number: the tool output's formatted twin with its unit, e.g. "+4.31 pp". */
  display?: string | null
  untrusted: boolean
}

export interface AnalystPoint {
  text: string
  evidence: ResolvedEvidence[]
}

export interface AnalystClaim extends AnalystPoint {
  basis: 'pre_registered' | 'exploratory'
}

export interface AnalystFinding extends AnalystPoint {
  severity: 'high' | 'medium' | 'low'
  category: 'underpowered' | 'weak_metric' | 'gameable_metric' | 'missing_guardrail' | 'other'
}

export interface AnalystOutput {
  summary: string
  verdict?: AnalystVerdict
  claims?: AnalystClaim[]
  tradeoffs?: AnalystPoint[]
  risks?: AnalystPoint[]
  what_would_change?: AnalystPoint[]
  findings?: AnalystFinding[]
}

export interface AnalystRun {
  id: number
  experiment_key: string
  job: AnalystJob
  is_simulated: boolean
  verdict: AnalystVerdict | null
  stats_verdict: Verdict | null
  output: AnalystOutput | null
  provider: string
  model: string
  attempts: number
  flagged: boolean
  failures: string[]
  fallbacks: string[]
  trace: Record<string, unknown>
  tool_calls: { call_id: string; tool: string; args: Record<string, unknown> }[]
  created_at: string
}

export interface DecisionRecord {
  human_decision: HumanDecision
  analyst_verdict: AnalystVerdict | null
  analyst_run_id: number
  rationale: string
  decided_by: string
  sha256: string
  created_at: string
}

export interface Calibration {
  is_simulated: boolean
  rows: {
    experiment_key: string
    name: string
    is_simulated: boolean
    variant: string
    eval_name: string
    metric_key: string
    offline_delta: number
    online_delta: number | null
    direction_agrees: boolean | null
  }[]
  calibration: {
    status: 'ok' | 'insufficient_data'
    n: number
    sign_agreement_rate: number | null
    pearson_r: number | null
    pearson_p: number | null
    spearman_rho: number | null
    spearman_p: number | null
    slope: number | null
    intercept: number | null
  }
}

/** GET /health (D-049). Older APIs return only `status`. */
export interface ApiHealth {
  status: string
  version?: string
  api_revision?: number
  /** Revision 3+: whether the API's database answers. */
  database?: 'ok' | 'unreachable'
  /** Revision 3+: whether an AI provider key is configured (no LLM is called). */
  ai?: { configured: boolean; providers: string[] }
}

// --- Playground (docs/design.md §8, D-058) ---------------------------------------------

export interface PlaygroundScenario {
  id: string
  title: string
  teaches: string
  story: string
  feature: string
  daily_units: number
  planned_units: number
  planned_day: number
  max_day: number
  is_simulated: boolean
}

export type PlaygroundDecision = 'launch' | 'iterate' | 'kill'

export interface PlaygroundRun {
  id: string
  scenario: PlaygroundScenario
  seed: number
  created_at: string
  plan: { document: PreRegistration; planned_units: number; sha256: string }
  decision: { decision: PlaygroundDecision; day: number; decided_at: string } | null
  is_simulated: boolean
}

export interface ShipCheck {
  day: number
  planned_day: number
  before_plan: boolean
  looks: number
  n_units: number
  planned_units: number
  alpha: number
  naive_false_positive_risk: number
  fixed_p_value: number | null
  always_valid_p_value: number | null
  looks_significant_naively: boolean
}

export interface PlaygroundDay {
  day: number
  results: Results
  ship_check: ShipCheck
}

export interface PlaygroundAnswer {
  prompt: string
  prompt_text: string
  day: number
  source: 'live' | 'cached' | 'rule' | 'recorded'
  saved_at: string | null
  recorded_day: number | null
  note: string | null
  run: AnalystRun
  is_simulated: boolean
}

export interface PlaygroundReveal {
  run: PlaygroundRun
  truth: { effect: 'none' | 'real'; true_lift: number; summary: string; guardrail_damage: string | null; best: PlaygroundDecision; why: string }
  lesson: string
  grade: { outcome: 'right' | 'acceptable' | 'wrong'; score: number; waited: boolean; headline: string; reasons: string[] }
  verdict_at_decision: Verdict
  headline_at_decision: string
  ship_check: ShipCheck
  naive_stop_day: number | null
  caught: { id: 'peeking' | 'guardrail' | 'power' | 'srm' | 'lock'; title: string; caught: boolean; text: string }[]
  is_simulated: boolean
}
