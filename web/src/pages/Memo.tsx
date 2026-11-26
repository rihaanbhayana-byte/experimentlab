import { useState, type ReactElement } from 'react'
import Markdown from 'react-markdown'
import { Link, useParams } from 'react-router-dom'
import remarkGfm from 'remark-gfm'
import { api } from '../api/client'
import { SimulatedBadge, SimulatedBanner } from '../components/Badges'
import { ErrorBox } from '../components/ErrorBox'
import { CopyIcon, DownloadIcon } from '../components/icons'
import { fmtDate, shortHash } from '../format'
import { useAsync } from '../useAsync'

export function Memo(): ReactElement {
  const { key = '' } = useParams()
  const { data, error, loading } = useAsync(() => api.memo(key), [key])
  const [copied, setCopied] = useState(false)

  if (loading) return <div className="loading">Writing the memo…</div>
  if (error || !data) return <ErrorBox error={error ?? new Error('Not found')} />

  const download = () => {
    const url = URL.createObjectURL(new Blob([data.markdown], { type: 'text/markdown;charset=utf-8' }))
    const a = document.createElement('a')
    a.href = url
    a.download = data.filename
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <>
      <div className="page-head">
        <div>
          <div className="crumbs">
            <Link to="/">Experiments</Link> / <Link to={`/experiments/${key}/results`}>{key}</Link> / memo
          </div>
          <h1>Decision memo</h1>
          <div className="meta">
            {data.is_simulated && <SimulatedBadge />}
            {data.decision ? (
              <span data-memo="frozen">
                Frozen at conclusion on {fmtDate(data.decision.created_at)}: decision <strong>{data.decision.human_decision}</strong> by{' '}
                {data.decision.decided_by}. SHA-256 <code>{shortHash(data.decision.sha256)}</code>.
              </span>
            ) : (
              <span data-memo="draft">
                Live draft: numbers from the stats engine, narrative from the latest verified analyst run. Conclude the
                experiment to freeze it.
              </span>
            )}
          </div>
        </div>
        <div className="row">
          <button type="button" className="btn" onClick={() => {
            void navigator.clipboard?.writeText(data.markdown).then(() => setCopied(true))
          }}>
            <CopyIcon width={14} />{copied ? 'Copied' : 'Copy Markdown'}
          </button>
          <button type="button" className="btn primary" onClick={download}><DownloadIcon width={14} />Download .md</button>
        </div>
      </div>
      {data.is_simulated && <SimulatedBanner what="This memo" />}
      <article className="card memo" aria-label="Decision memo">
        {/* react-markdown renders no raw HTML, so user-entered plan text can't inject markup. */}
        <Markdown remarkPlugins={[remarkGfm]}>{data.markdown}</Markdown>
      </article>
    </>
  )
}
