// Decision memo (docs/design.md §5.4): a clean document, frozen once concluded,
// readable on a phone and printable. The Markdown and every number in it come from the API.
import { useState, type ReactElement } from 'react'
import Markdown from 'react-markdown'
import { useParams } from 'react-router-dom'
import remarkGfm from 'remark-gfm'
import { api } from '../api/client'
import { SimulatedBadge, SimulatedBanner } from '../components/Badges'
import { ErrorBox } from '../components/ErrorBox'
import { ExperimentTabs } from '../components/ExperimentTabs'
import { Term } from '../components/Help'
import { CopyIcon, DownloadIcon, LockIcon, PrintIcon } from '../components/icons'
import { Loading } from '../components/Loading'
import { fmtDate, shortHash } from '../format'
import { useAsync } from '../useAsync'
import { paths } from '../routes'
import { PageHeader } from '../components/Layout'

export function Memo(): ReactElement {
  const { key = '' } = useParams()
  const { data, error, loading, slow, reload } = useAsync(() => api.memo(key), [key])
  const [copied, setCopied] = useState(false)

  if (loading) return <Loading label="Writing the memo…" slow={slow} lines={2} />
  if (error || !data) return <ErrorBox error={error ?? new Error('Not found')} onRetry={reload} what="the decision memo" scope="experiment" />

  const download = () => {
    const url = URL.createObjectURL(new Blob([data.markdown], { type: 'text/markdown;charset=utf-8' }))
    const a = document.createElement('a')
    a.href = url
    a.download = data.filename
    a.click()
    URL.revokeObjectURL(url)
  }
  const d = data.decision

  return (
    <>
      <div className="page-head no-print">
        <div>
          <PageHeader crumbs={[{ label: 'Experiments', to: paths.experiments }, { label: key, to: paths.results(key) }, { label: 'Memo' }]} simulated={data.is_simulated} />
          <h1>Decision memo</h1>
        </div>
        <div className="row">
          <button type="button" className="btn" onClick={() => window.print()}><PrintIcon width={14} />Print</button>
          <button type="button" className="btn" onClick={() => {
            void navigator.clipboard?.writeText(data.markdown).then(() => setCopied(true))
          }}>
            <CopyIcon width={14} />{copied ? 'Copied' : 'Copy Markdown'}
          </button>
          <button type="button" className="btn primary" onClick={download}><DownloadIcon width={14} />Download .md</button>
        </div>
      </div>
      <div className="no-print"><ExperimentTabs expKey={key} status={d ? 'concluded' : 'stopped'} /></div>
      {data.is_simulated && <div className="no-print"><SimulatedBanner what="This memo" /></div>}
      {data.is_simulated && <p className="print-sim" aria-hidden="true">SIMULATED DATA: not real-user results</p>}
      <article className="memo" aria-label="Decision memo">
        <header className="memo-head">
          {data.is_simulated && <SimulatedBadge />}
          {d ? (
            <span className="memo-frozen" data-memo="frozen">
              <span className="badge frozen"><LockIcon />Frozen</span>
              <span>
                Frozen on {fmtDate(d.created_at)}: decision <strong>{d.human_decision}</strong> by {d.decided_by}.{' '}
                <Term id="lock_hash">Fingerprint</Term> <code title={d.sha256}>{shortHash(d.sha256)}</code>
              </span>
            </span>
          ) : (
            <span className="memo-draft" data-memo="draft">
              Live draft: numbers from the stats engine, narrative from the latest verified review. Conclude the
              experiment to freeze it.
            </span>
          )}
        </header>
        {/* react-markdown renders no raw HTML, so user-entered plan text can't inject markup. */}
        <div className="memo-body">
          <Markdown remarkPlugins={[remarkGfm]} components={{ table: ({ children }) => <div className="table-wrap"><table>{children}</table></div> }}>
            {data.markdown}
          </Markdown>
        </div>
      </article>
    </>
  )
}
