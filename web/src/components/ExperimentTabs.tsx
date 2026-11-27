import type { ReactElement } from 'react'
import { NavLink } from 'react-router-dom'
import type { ExperimentStatus } from '../api/types'

/** Plan · Results · Memo for one experiment. Results and Memo exist once it has started. */
export function ExperimentTabs({ expKey, status }: { expKey: string; status: ExperimentStatus }): ReactElement {
  const started = status !== 'draft' && status !== 'locked'
  const tab = (to: string, label: string, enabled: boolean, end = false) =>
    enabled ? (
      <NavLink to={to} end={end} className="exp-tab">{label}</NavLink>
    ) : (
      <span className="exp-tab disabled" aria-disabled="true" title="Available once the experiment starts">{label}</span>
    )
  return (
    <nav className="exp-tabs" aria-label="Experiment pages">
      {tab(`/experiments/${expKey}`, 'Plan', true, true)}
      {tab(`/experiments/${expKey}/results`, 'Results', started)}
      {tab(`/experiments/${expKey}/memo`, 'Memo', started)}
    </nav>
  )
}
