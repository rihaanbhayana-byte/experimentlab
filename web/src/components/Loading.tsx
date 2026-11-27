import type { ReactElement } from 'react'

/** Skeleton loading in the rough shape of the page. After a few seconds without an answer
 *  it says why: free-tier servers sleep when idle and take ~30s to wake (docs/design.md §2.4). */
export function Loading({ label, slow = false, lines = 3 }: { label: string; slow?: boolean; lines?: number }): ReactElement {
  return (
    <div className="loading" role="status" aria-live="polite">
      <span className="sr-only">{label}</span>
      <div className="skeleton skel-title" />
      {Array.from({ length: lines }, (_, i) => <div key={i} className="skeleton skel-card" />)}
      {slow && <p className="slow-note">Waking up the server (~30s). Free-tier servers sleep when idle.</p>}
    </div>
  )
}
