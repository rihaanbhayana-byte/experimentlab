// The three Playground scenarios as the API serves them (GET /playground/scenarios), built in
// so the cards show at once while a sleeping free-tier API wakes up (D-065). The live list
// replaces this as soon as it arrives; no hidden truth is in here, same as the API response.
import type { PlaygroundScenario } from '../api/types'

export const SCENARIO_SNAPSHOT: PlaygroundScenario[] = [
  {
    id: 'early-winner', title: 'The early winner', teaches: 'Peeking',
    story: 'An AI-written headline on the signup page. By day 2 it looks like a big win.',
    feature: 'AI-written signup headline',
    daily_units: 800, planned_units: 7682, planned_day: 10, max_day: 15, is_simulated: true,
  },
  {
    id: 'hidden-cost', title: 'The hidden cost', teaches: 'Guardrails',
    story: 'A bigger model writes support answers. Users rate them more helpful.',
    feature: 'Larger model for support answers',
    daily_units: 1000, planned_units: 7526, planned_day: 8, max_day: 12, is_simulated: true,
  },
  {
    id: 'real-win', title: 'The real win', teaches: 'Power and sample size',
    story: 'AI-written onboarding tips. The lift is real but small, and it takes patience to see.',
    feature: 'AI-written onboarding tips',
    daily_units: 1000, planned_units: 13020, planned_day: 14, max_day: 21, is_simulated: true,
  },
]
