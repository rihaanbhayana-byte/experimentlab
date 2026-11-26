import type { ReactElement } from 'react'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { ExperimentsList } from './pages/ExperimentsList'
import { Memo } from './pages/Memo'
import { OfflineOnline } from './pages/OfflineOnline'
import { Results } from './pages/Results'
import { Studio } from './pages/Studio'

export function AppRoutes(): ReactElement {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<ExperimentsList />} />
        <Route path="new" element={<Studio />} />
        <Route path="experiments/:key" element={<Studio />} />
        <Route path="experiments/:key/results" element={<Results />} />
        <Route path="experiments/:key/memo" element={<Memo />} />
        <Route path="offline-online" element={<OfflineOnline />} />
        <Route path="*" element={<div className="empty">Page not found.</div>} />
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
