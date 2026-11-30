// Settings (docs/design.md §5.9): theme, admin token, help. The practice-workspace section
// arrives with visitor sandboxes (Part 3).
import type { ReactElement } from 'react'
import { setAdminToken } from '../api/client'
import { openApiStatus } from '../components/ApiStatus'
import { KeyIcon } from '../components/icons'
import {
  openAdminDialog,
  openGlossary,
  openGuide,
  useAdminToken,
  usePageHeader,
  useTheme,
  type ThemePref,
} from '../components/Layout'
import { SHELL } from '../copy/shell'

const THEMES: ThemePref[] = ['system', 'light', 'dark']

export function Settings(): ReactElement {
  usePageHeader([{ label: 'Settings' }])
  const [theme, setTheme] = useTheme()
  const token = useAdminToken()
  return (
    <>
      <div className="page-head"><div><h1>Settings</h1></div></div>
      <div className="stack settings">
        <section className="card" aria-labelledby="theme-title">
          <div className="card-head"><h2 id="theme-title">Appearance</h2></div>
          <div className="card-body">
            <fieldset className="plain-fieldset">
              <legend className="field-label">Theme</legend>
              <div className="segmented" role="radiogroup" aria-label="Theme">
                {THEMES.map((t) => (
                  <label key={t} className={theme === t ? 'on' : ''}>
                    <input type="radio" name="theme" value={t} checked={theme === t} onChange={() => setTheme(t)} />
                    {SHELL.theme[t]}
                  </label>
                ))}
              </div>
              <span className="hint">System follows your device's light or dark setting.</span>
            </fieldset>
          </div>
        </section>

        <section className="card" aria-labelledby="token-title">
          <div className="card-head"><h2 id="token-title">Admin token</h2></div>
          <div className="card-body stack">
            <p className="muted small">
              Without a token you're in <strong>sandbox mode</strong>: create, save, lock and run experiments in a
              personal sandbox. Sandbox experiments are labeled Sandbox and Simulated, are private to this browser,
              receive no real traffic and expire after 24 hours. The admin token is for real experiments; it stays
              in this tab's session storage and is cleared when the tab closes.
            </p>
            <p className="small" data-token-state={token ? 'set' : 'unset'}>
              {token ? <><span className="readiness r-ready"><span className="dot" aria-hidden="true" /></span>A token is set for this tab: changes apply to real experiments.</> : <>No token set: <strong>sandbox mode</strong>.</>}
            </p>
            <div className="row">
              <button type="button" className="btn" onClick={openAdminDialog}><KeyIcon />{token ? 'Replace token' : 'Set admin token'}</button>
              {token && <button type="button" className="btn danger" onClick={() => setAdminToken(null)}>Clear token (use the sandbox)</button>}
            </div>
          </div>
        </section>

        <section className="card" aria-labelledby="api-title">
          <div className="card-head"><h2 id="api-title">API</h2></div>
          <div className="card-body row">
            <span className="small muted">The address, version and revision of the API this dashboard talks to.</span>
            <button type="button" className="btn" onClick={openApiStatus}>Check API status</button>
          </div>
        </section>

        <section className="card" aria-labelledby="help-title">
          <div className="card-head"><h2 id="help-title">Help</h2></div>
          <div className="card-body row">
            <button type="button" className="btn" onClick={openGuide}>How this works</button>
            <button type="button" className="btn" onClick={openGlossary}>Open the glossary</button>
          </div>
        </section>
      </div>
    </>
  )
}
