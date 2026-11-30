import type { ReactElement } from 'react'
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation, useParams } from 'react-router-dom'
import { Layout } from './components/Layout'
import { ExperimentsList } from './pages/ExperimentsList'
import { Landing } from './pages/Landing'
import { Memo } from './pages/Memo'
import { OfflineOnline } from './pages/OfflineOnline'
import { Overview } from './pages/Overview'
import { Playground } from './pages/Playground'
import { PlaygroundReveal } from './pages/PlaygroundReveal'
import { PlaygroundRun } from './pages/PlaygroundRun'
import { Results } from './pages/Results'
import { Settings } from './pages/Settings'
import { Studio } from './pages/Studio'
import { paths } from './routes'

/** v1 links keep working (docs/design.md §4.1): redirect to the v2 path, keeping the query. */
function Redirect({ to }: { to: (key: string) => string }): ReactElement {
  const { key = '' } = useParams()
  const { search } = useLocation()
  return <Navigate to={`${to(key)}${search}`} replace />
}

function RedirectTo({ to }: { to: string }): ReactElement {
  const { search } = useLocation()
  return <Navigate to={`${to}${search}`} replace />
}

function NotFound(): ReactElement {
  return (
    <div className="card empty">
      <p>Page not found.</p>
      <p><Link to={paths.overview} className="btn">Go to the overview</Link></p>
    </div>
  )
}

export function AppRoutes(): ReactElement {
  return (
    <Routes>
      <Route index element={<Landing />} />
      <Route path="app" element={<Layout />}>
        <Route index element={<Overview />} />
        <Route path="experiments" element={<ExperimentsList />} />
        <Route path="experiments/new" element={<Studio />} />
        <Route path="experiments/:key" element={<Studio />} />
        <Route path="experiments/:key/results" element={<Results />} />
        <Route path="experiments/:key/memo" element={<Memo />} />
        <Route path="offline-online" element={<OfflineOnline />} />
        <Route path="playground" element={<Playground />} />
        <Route path="playground/:id" element={<PlaygroundRun />} />
        <Route path="playground/:id/reveal" element={<PlaygroundReveal />} />
        <Route path="settings" element={<Settings />} />
        <Route path="*" element={<NotFound />} />
      </Route>
      {/* v1 routes */}
      <Route path="play" element={<RedirectTo to={paths.playground} />} />
      <Route path="new" element={<RedirectTo to={paths.newExperiment} />} />
      <Route path="experiments" element={<RedirectTo to={paths.experiments} />} />
      <Route path="experiments/:key" element={<Redirect to={paths.plan} />} />
      <Route path="experiments/:key/results" element={<Redirect to={paths.results} />} />
      <Route path="experiments/:key/memo" element={<Redirect to={paths.memo} />} />
      <Route path="offline-online" element={<RedirectTo to={paths.offlineOnline} />} />
      <Route element={<Layout />}>
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  )
}

export default function App(): ReactElement {
  return (
    <BrowserRouter>
      <AppRoutes />
    </BrowserRouter>
  )
}
