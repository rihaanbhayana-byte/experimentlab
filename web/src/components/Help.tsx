// The help system (docs/design.md §3): glossary "?" tips, dismissible nudges and
// "Show details" disclosures. Copy lives in src/copy/.
import { useId, useState, type ReactElement, type ReactNode } from 'react'
import { GLOSSARY, type TermId } from '../copy/glossary'
import { AlertIcon, CheckIcon, InfoIcon, XIcon } from './icons'

/** A term with a small "?" that explains it. Opens on hover, focus or click; Esc closes. */
export function Term({ id, children }: { id: TermId; children?: ReactNode }): ReactElement {
  const g = GLOSSARY[id]
  const tipId = useId()
  const [hover, setHover] = useState(false)
  const [focus, setFocus] = useState(false)
  const [pinned, setPinned] = useState(false)
  const open = hover || focus || pinned
  return (
    <span className="term" data-term={id}>
      {children != null && <span className="term-text">{children}</span>}
      <span className="term-anchor" onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}>
        <button
          type="button"
          className="term-q"
          aria-label={`What does "${g.term}" mean?`}
          aria-expanded={open}
          aria-describedby={open ? tipId : undefined}
          onFocus={() => setFocus(true)}
          onBlur={() => { setFocus(false); setPinned(false) }}
          onClick={() => setPinned((p) => !p)}
          onKeyDown={(e) => {
            if (e.key === 'Escape') { setHover(false); setFocus(false); setPinned(false) }
          }}
        >?</button>
        {open && (
          <span role="tooltip" id={tipId} className="term-tip">
            <strong>{g.term}</strong>
            <span>{g.short}</span>
            <span className="term-eg">e.g. {g.example}</span>
          </span>
        )}
      </span>
    </span>
  )
}

const NUDGE_KEY = 'experimentlab_nudges_dismissed'

function dismissed(): string[] {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(NUDGE_KEY) ?? '[]')
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : []
  } catch {
    return []
  }
}

export type NudgeTone = 'info' | 'warn' | 'fail' | 'good'

/**
 * A short hint at the moment it matters. Dismissal is remembered per `id` (include the
 * experiment key in it when the hint is about one experiment). Failures can't be dismissed:
 * they're facts, not tips. Nudges never block anything.
 */
export function Nudge({
  id,
  tone = 'info',
  children,
  action,
  dismissible = tone !== 'fail',
}: {
  id: string
  tone?: NudgeTone
  children: ReactNode
  action?: ReactNode
  dismissible?: boolean
}): ReactElement | null {
  // Callers key nudges by id, so this initial read is enough.
  const [hidden, setHidden] = useState(() => dismissible && dismissed().includes(id))
  if (hidden) return null
  const Icon = tone === 'good' ? CheckIcon : tone === 'fail' ? XIcon : tone === 'warn' ? AlertIcon : InfoIcon
  return (
    <div className={`nudge n-${tone}`} role="note" data-nudge={id}>
      <Icon className="nudge-icon" />
      <div className="nudge-text">
        {children}
        {action && <div className="nudge-action">{action}</div>}
      </div>
      {dismissible && (
        <button type="button" className="nudge-x" aria-label="Dismiss tip"
          onClick={() => {
            try { localStorage.setItem(NUDGE_KEY, JSON.stringify([...new Set([...dismissed(), id])])) } catch { /* not remembered */ }
            setHidden(true)
          }}>
          <XIcon width={14} />
        </button>
      )}
    </div>
  )
}

/** "Show details": hides the numbers a non-statistician doesn't need first. */
export function Details({
  children,
  label = 'Show details',
  hideLabel = 'Hide details',
  defaultOpen = false,
  className = '',
}: {
  children: ReactNode
  label?: string
  hideLabel?: string
  defaultOpen?: boolean
  className?: string
}): ReactElement {
  const [open, setOpen] = useState(defaultOpen)
  const id = useId()
  return (
    <div className={`details ${className}`} data-open={open}>
      <button type="button" className="details-toggle" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
        <span className="chev" aria-hidden="true">{open ? '▾' : '▸'}</span>{open ? hideLabel : label}
      </button>
      {open && <div id={id} className="details-body">{children}</div>}
    </div>
  )
}
