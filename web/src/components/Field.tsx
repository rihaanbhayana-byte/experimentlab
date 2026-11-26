import type { ReactElement, ReactNode } from 'react'

/** Label above, input, then an optional plain-English hint below, so rows align. */
export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }): ReactElement {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
      {hint ? <span className="hint">{hint}</span> : null}
    </label>
  )
}
