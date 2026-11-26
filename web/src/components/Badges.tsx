import type { ReactElement } from 'react'
import type { CheckStatus, ExperimentStatus, Verdict } from '../api/types'
import { VERDICT_LABEL } from '../format'
import { AlertIcon, CheckIcon, ClockIcon, FlaskIcon, LockIcon, MinusIcon, ScaleIcon, XIcon } from './icons'

export type Tone = 'good' | 'warn' | 'serious' | 'bad' | 'info' | 'neutral'

export const VERDICT_TONE: Record<Verdict, Tone> = {
  ship: 'good',
  tradeoff: 'serious',
  inconclusive: 'warn',
  dont_ship: 'bad',
  keep_running: 'info',
  invalid: 'bad',
  not_started: 'neutral',
  error: 'bad',
}

export function VerdictIcon({ verdict }: { verdict: Verdict }): ReactElement {
  switch (verdict) {
    case 'ship':
      return <CheckIcon />
    case 'tradeoff':
      return <ScaleIcon />
    case 'inconclusive':
      return <AlertIcon />
    case 'dont_ship':
    case 'invalid':
    case 'error':
      return <XIcon />
    case 'keep_running':
      return <ClockIcon />
    default:
      return <MinusIcon />
  }
}

export function VerdictBadge({ verdict }: { verdict: Verdict }): ReactElement {
  return (
    <span className={`badge ${VERDICT_TONE[verdict]}`} data-verdict={verdict}>
      <VerdictIcon verdict={verdict} />
      {VERDICT_LABEL[verdict]}
    </span>
  )
}

const CHECK_TONE: Record<CheckStatus, Tone> = {
  pass: 'good',
  warn: 'warn',
  fail: 'bad',
  insufficient_data: 'neutral',
}
const CHECK_LABEL: Record<CheckStatus, string> = {
  pass: 'Pass',
  warn: 'Warn',
  fail: 'Fail',
  insufficient_data: 'Not enough data',
}

export function CheckBadge({ status, label, text }: { status: CheckStatus; label?: string; text?: string }): ReactElement {
  const icon =
    status === 'pass' ? <CheckIcon /> : status === 'warn' ? <AlertIcon /> : status === 'fail' ? <XIcon /> : <MinusIcon />
  return (
    <span className={`badge ${CHECK_TONE[status]}`} data-status={status}>
      {icon}
      {text ?? (label ? `${label}: ${CHECK_LABEL[status]}` : CHECK_LABEL[status])}
    </span>
  )
}

const STATUS_TONE: Record<ExperimentStatus, Tone> = {
  draft: 'neutral',
  locked: 'info',
  running: 'good',
  stopped: 'neutral',
}

export function StatusPill({ status }: { status: ExperimentStatus }): ReactElement {
  return (
    <span className={`badge outline ${STATUS_TONE[status]}`} data-experiment-status={status}>
      {status === 'locked' ? <LockIcon /> : status === 'running' ? <ClockIcon /> : null}
      {status[0]!.toUpperCase() + status.slice(1)}
    </span>
  )
}

/** CLAUDE.md rule 5: simulated data always carries a visible "Simulated" label. */
export function SimulatedBadge(): ReactElement {
  return (
    <span className="badge sim" title="Simulated data: synthetic users, not real-user results">
      <FlaskIcon />
      Simulated
    </span>
  )
}

export function SimulatedBanner({ what = 'This experiment' }: { what?: string }): ReactElement {
  return (
    <div className="sim-banner" role="note">
      <FlaskIcon />
      <span>
        <strong>Simulated data.</strong> {what} uses simulated users. These are not real-user results.
      </span>
    </div>
  )
}
