import type { ReactElement } from 'react'
import type { CheckStatus, ExperimentStatus, Readiness, Verdict } from '../api/types'
import { READINESS_LABEL } from '../copy/overview'
import { VERDICT_LABEL } from '../format'
import {
  AlertIcon,
  BoxIcon,
  CheckIcon,
  ClockIcon,
  ConcludedIcon,
  DraftIcon,
  FlaskIcon,
  LockIcon,
  MinusIcon,
  RepeatIcon,
  RocketIcon,
  RunningIcon,
  StoppedIcon,
  XIcon,
} from './icons'

export type Tone = 'good' | 'warn' | 'serious' | 'bad' | 'info' | 'neutral'
/** Verdict families: each display label (Launch / Iterate / Kill / Keep collecting) has its own color. */
export type VerdictTone = 'launch' | 'iterate' | 'kill' | 'collect' | 'neutral'

export const VERDICT_TONE: Record<Verdict, VerdictTone> = {
  ship: 'launch',
  tradeoff: 'iterate',
  inconclusive: 'iterate',
  dont_ship: 'kill',
  keep_running: 'collect',
  invalid: 'kill',
  not_started: 'neutral',
  error: 'kill',
}

export function VerdictIcon({ verdict }: { verdict: Verdict }): ReactElement {
  switch (verdict) {
    case 'ship':
      return <RocketIcon />
    case 'tradeoff':
    case 'inconclusive':
      return <RepeatIcon />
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
    <span className={`badge verdict-badge v-${VERDICT_TONE[verdict]}`} data-verdict={verdict}>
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

export function StatusIcon({ status }: { status: CheckStatus }): ReactElement {
  return status === 'pass' ? <CheckIcon /> : status === 'warn' ? <AlertIcon /> : status === 'fail' ? <XIcon /> : <MinusIcon />
}

export function CheckBadge({ status, label, text }: { status: CheckStatus; label?: string; text?: string }): ReactElement {
  const icon = <StatusIcon status={status} />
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
  concluded: 'info',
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
export function SimulatedBadge({ compact = false }: { compact?: boolean }): ReactElement {
  return (
    <span className={`badge sim${compact ? ' compact' : ''}`} title="Simulated data: synthetic users, not real-user results">
      <FlaskIcon />
      Simulated
    </span>
  )
}

/** A personal-sandbox experiment (D-050). Always shown with the Simulated badge. */
export function SandboxBadge({ compact = false }: { compact?: boolean }): ReactElement {
  return (
    <span className={`badge sandbox${compact ? ' compact' : ''}`} title="In your personal sandbox: private to this browser, expires after 24 hours">
      <BoxIcon />
      Sandbox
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

const LIFECYCLE_ICON: Record<ExperimentStatus, (p: { width?: number }) => ReactElement> = {
  draft: DraftIcon,
  locked: LockIcon,
  running: RunningIcon,
  stopped: StoppedIcon,
  concluded: ConcludedIcon,
}

/** Lifecycle status: a neutral chip with an icon, never colored (docs/design.md §2.3). */
export function LifecycleChip({ status }: { status: ExperimentStatus }): ReactElement {
  const Icon = LIFECYCLE_ICON[status]
  return (
    <span className={`chip lifecycle l-${status}`} data-lifecycle={status}>
      <Icon />
      {status[0]!.toUpperCase() + status.slice(1)}
    </span>
  )
}

/** Statistical readiness: a dot plus a label. */
export function ReadinessIndicator({ readiness }: { readiness: Readiness | null | undefined }): ReactElement {
  if (!readiness) return <span className="faint small">–</span>
  return (
    <span className={`readiness r-${readiness}`} data-readiness={readiness}>
      <span className="dot" aria-hidden="true" />
      {READINESS_LABEL[readiness]}
    </span>
  )
}
