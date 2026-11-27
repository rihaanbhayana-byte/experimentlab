// Plain-English answers for each verdict, and the trust-chip words (docs/design.md §5.3a).
// The API's verdict codes are unchanged (D-030); these are display copy only.
import type { CheckStatus, Verdict } from '../api/types'
import type { TermId } from './glossary'

/** The big answer line above the API's one-sentence headline. */
export const ANSWER: Record<Verdict, string> = {
  ship: 'Launch it.',
  tradeoff: "Promising, but there's a tradeoff.",
  inconclusive: 'No clear winner. Rework and retest.',
  dont_ship: "Don't launch this.",
  keep_running: 'Wait for more data.',
  invalid: "Don't trust this yet.",
  not_started: 'No data yet.',
  error: "We couldn't compute a result.",
}

export interface ChipCopy {
  name: string
  term: TermId
  words: Partial<Record<CheckStatus, string>>
}

/** Trust chips: a short name and one or two words per status. Numbers come from the API. */
export const TRUST_CHIP: Record<string, ChipCopy> = {
  sample_ratio_mismatch: {
    name: 'Traffic split', term: 'srm',
    words: { pass: 'As planned', warn: 'Slightly off', fail: 'Off: likely a bug', insufficient_data: 'Too early' },
  },
  peeking: {
    name: 'Early peeking', term: 'peeking',
    words: { pass: 'No risky looks', insufficient_data: 'Too early' },
  },
  novelty_effect: {
    name: 'Novelty', term: 'novelty',
    words: { pass: 'Stable over time', warn: 'Fading', fail: 'Fading', insufficient_data: 'Too early' },
  },
  power: {
    name: 'Enough data', term: 'power',
    words: { pass: 'Well powered', insufficient_data: 'Too early' },
  },
  concentration: {
    name: 'Heavy users', term: 'heavy_users',
    words: { pass: 'Broad-based', warn: 'A few heavy users', fail: 'A few heavy users', insufficient_data: 'Too early' },
  },
}

/** List view: the trust light's word. */
export const TRUST_LIGHT: Record<CheckStatus, string> = {
  pass: 'Trustworthy',
  warn: 'Check',
  fail: "Don't trust yet",
  insufficient_data: 'Too early',
}
