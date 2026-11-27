import { useCallback, useEffect, useState } from 'react'

export interface AsyncState<T> {
  data: T | null
  error: Error | null
  loading: boolean
  /** Still loading after SLOW_MS: likely a sleeping free-tier server waking up. */
  slow: boolean
  reload: () => void
}

export const SLOW_MS = 4000

/** Run `fn` on mount and whenever `deps` change; ignores results from stale calls. */
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[]): AsyncState<T> {
  const [state, setState] = useState<{ data: T | null; error: Error | null; loading: boolean }>({
    data: null,
    error: null,
    loading: true,
  })
  const [slow, setSlow] = useState(false)
  const [tick, setTick] = useState(0)
  const reload = useCallback(() => setTick((t) => t + 1), [])

  useEffect(() => {
    let live = true
    setState((s) => ({ ...s, loading: true, error: null }))
    setSlow(false)
    const timer = setTimeout(() => { if (live) setSlow(true) }, SLOW_MS)
    const settle = () => { clearTimeout(timer); setSlow(false) }
    fn().then(
      (data) => { if (live) { settle(); setState({ data, error: null, loading: false }) } },
      (error: unknown) => {
        if (live) {
          settle()
          setState({ data: null, error: error instanceof Error ? error : new Error(String(error)), loading: false })
        }
      },
    )
    return () => {
      live = false
      clearTimeout(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- deps are supplied by the caller
  }, [...deps, tick])

  return { ...state, slow, reload }
}
