import { useEffect, useRef, useState, type ReactElement } from 'react'
import { NavLink, Outlet, Link } from 'react-router-dom'
import { getAdminToken, setAdminToken } from '../api/client'
import { GUIDE_STEPS } from '../copy/guide'
import { GearIcon, HelpIcon, KeyIcon, Logo, MoonIcon, SunIcon } from './icons'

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

/** Small settings menu in the header; today it holds only the admin token. */
export function SettingsMenu(): ReactElement {
  const token = useAdminToken()
  const ref = useRef<HTMLDialogElement>(null)
  const wrap = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const [value, setValue] = useState('')
  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => { if (!wrap.current?.contains(e.target as Node)) setOpen(false) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey) }
  }, [open])
  return (
    <>
      <div className="menu-wrap" ref={wrap}>
        <button type="button" className="btn ghost small" aria-expanded={open} aria-controls="settings-menu"
          aria-label={token ? 'Settings (admin on)' : 'Settings'} title="Settings" onClick={() => setOpen((o) => !o)}>
          <GearIcon width={15} />
          {token && <span className="dot-on" aria-hidden="true" />}
        </button>
        {open && (
          <div className="menu" id="settings-menu">
            <button type="button" className="menu-item" onClick={() => { setOpen(false); setValue(''); ref.current?.showModal() }}>
              <KeyIcon width={14} />
              {token ? 'Admin token: on' : 'Admin token'}
              <span className="faint small menu-note">needed to create, lock and decide</span>
            </button>
          </div>
        )}
      </div>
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

/** Opens the four-step "How this works" guide (docs/design.md §3.5). */
export function HowItWorksButton({ asLink = false }: { asLink?: boolean }): ReactElement {
  const ref = useRef<HTMLDialogElement>(null)
  const [step, setStep] = useState(0)
  const last = step === GUIDE_STEPS.length - 1
  const s = GUIDE_STEPS[step]!
  return (
    <>
      <button type="button" className={asLink ? 'link-btn' : 'btn ghost small'} onClick={() => { setStep(0); ref.current?.showModal() }}>
        {!asLink && <HelpIcon width={15} />}How this works
      </button>
      <dialog ref={ref} aria-labelledby="guide-title" className="guide"
        onKeyDown={(e) => {
          if (e.key === 'ArrowRight') setStep((i) => Math.min(i + 1, GUIDE_STEPS.length - 1))
          if (e.key === 'ArrowLeft') setStep((i) => Math.max(i - 1, 0))
        }}>
        <div className="dialog-body">
          <p className="faint small">Step {step + 1} of {GUIDE_STEPS.length}</p>
          <h2 id="guide-title">{s.title}</h2>
          <p>{s.body}</p>
          <ol className="guide-dots" aria-hidden="true">
            {GUIDE_STEPS.map((g, i) => <li key={g.title} className={i === step ? 'on' : ''} />)}
          </ol>
        </div>
        <div className="dialog-foot">
          <button type="button" className="btn" onClick={() => ref.current?.close()}>Close</button>
          {step > 0 && <button type="button" className="btn" onClick={() => setStep(step - 1)}>Back</button>}
          {last
            ? <button type="button" className="btn primary" onClick={() => ref.current?.close()}>Got it</button>
            : <button type="button" className="btn primary" onClick={() => setStep(step + 1)}>Next</button>}
        </div>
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
          <HowItWorksButton />
          <ThemeToggle />
          <SettingsMenu />
        </div>
      </header>
      <main>
        <Outlet />
      </main>
    </>
  )
}
