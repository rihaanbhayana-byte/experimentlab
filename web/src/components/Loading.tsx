import { useEffect, useState, type ReactElement } from 'react'

/** Skeletons appear only if loading takes longer than this, so fast pages don't flicker. */
export const SKELETON_DELAY_MS = 250

/** Skeleton loading in the rough shape of the page, shown after SKELETON_DELAY_MS. After a
 *  few seconds without an answer it says why: free-tier servers sleep when idle and take
 *  about a minute to wake (docs/design.md §2.5). Until the API first answers, requests
 *  wait up to 70 s (api/client.ts, D-061). */
export function Loading({ label, slow = false, lines = 3 }: { label: string; slow?: boolean; lines?: number }): ReactElement {
  const [visible, setVisible] = useState(false)
  useEffect(() => {
    const t = setTimeout(() => setVisible(true), SKELETON_DELAY_MS)
    return () => clearTimeout(t)
  }, [])
  return (
    <div className="loading" role="status" aria-live="polite" aria-busy="true">
      <span className="sr-only">{label}</span>
      {visible && (
        <>
          <div className="skeleton skel-title" />
          {Array.from({ length: lines }, (_, i) => <div key={i} className="skeleton skel-card" />)}
        </>
      )}
      {slow && <p className="slow-note" data-waking>Waking up the server. This can take up to a minute: free-tier servers sleep when idle.</p>}
    </div>
  )
}
