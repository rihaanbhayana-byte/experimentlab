import { useEffect, useRef, useState, type ReactElement } from 'react'
import { NavLink, Outlet, Link } from 'react-router-dom'
import { getAdminToken, setAdminToken } from '../api/client'
import { KeyIcon, Logo, MoonIcon, SunIcon } from './icons'

type Theme = 'light' | 'dark'
const THEME_KEY = 'experimentlab_theme'

function currentTheme(): Theme {
  const explicit = document.documentElement.dataset.theme
  if (explicit === 'light' || explicit === 'dark') return explicit
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export function ThemeToggle(): ReactElement {
  const [theme, setTheme] = useState<Theme>(() => currentTheme())
  const next: Theme = theme === 'dark' ? 'light' : 'dark'
  return (
    <button
      type="button"
      className="btn ghost small"
      aria-label={`Switch to ${next} mode`}
      title={`Switch to ${next} mode`}
      onClick={() => {
        document.documentElement.dataset.theme = next
        try {
          localStorage.setItem(THEME_KEY, next)
        } catch {
          /* preference just won't persist */
        }
        setTheme(next)
      }}
    >
      {theme === 'dark' ? <SunIcon width={15} /> : <MoonIcon width={15} />}
      {theme === 'dark' ? 'Light' : 'Dark'}
    </button>
  )
}

export function useAdminToken(): string | null {
  const [token, setToken] = useState(getAdminToken)
  useEffect(() => {
    const on = () => setToken(getAdminToken())
    window.addEventListener('experimentlab-token', on)
    return () => window.removeEventListener('experimentlab-token', on)
  }, [])
  return token
}

export function AdminTokenButton(): ReactElement {
  const token = useAdminToken()
  const ref = useRef<HTMLDialogElement>(null)
  const [value, setValue] = useState('')
  return (
    <>
      <button type="button" className="btn small" onClick={() => { setValue(''); ref.current?.showModal() }}>
        <KeyIcon width={14} />
        {token ? 'Admin: on' : 'Admin token'}
      </button>
      <dialog ref={ref} aria-labelledby="admin-title">
        <form
          method="dialog"
          onSubmit={() => {
            if (value.trim()) setAdminToken(value.trim())
          }}
        >
          <div className="dialog-body">
            <h2 id="admin-title">Admin token</h2>
            <p className="muted small">
              Creating, editing, locking and amending experiments needs the API's admin token
              (<code>EXPERIMENTLAB_ADMIN_TOKEN</code>). It's kept in this tab's session storage only and
              cleared when the tab closes.
            </p>
            <label className="field">
              Token
              <input
                type="password"
                autoComplete="off"
                value={value}
                onChange={(e) => setValue(e.target.value)}
                placeholder={token ? 'A token is set. Paste a new one to replace it.' : 'Paste the token'}
              />
            </label>
          </div>
          <div className="dialog-foot">
            {token && (
              <button type="button" className="btn danger" onClick={() => { setAdminToken(null); ref.current?.close() }}>
                Clear
              </button>
            )}
            <button type="button" className="btn" onClick={() => ref.current?.close()}>Cancel</button>
            <button type="submit" className="btn primary" disabled={!value.trim()}>Save</button>
          </div>
        </form>
      </dialog>
    </>
  )
}

export function Layout(): ReactElement {
  return (
    <>
      <header className="topbar">
        <Link to="/" className="brand" aria-label="ExperimentLab home">
          <Logo className="brand-mark" />
          ExperimentLab
        </Link>
        <nav className="nav" aria-label="Main">
          <NavLink to="/" end>Experiments</NavLink>
          <NavLink to="/offline-online">Offline vs online</NavLink>
        </nav>
        <div className="topbar-right">
          <ThemeToggle />
          <AdminTokenButton />
        </div>
      </header>
      <main>
        <Outlet />
      </main>
    </>
  )
}
