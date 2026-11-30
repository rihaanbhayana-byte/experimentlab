// App shell v2 (docs/design.md §4): collapsible left sidebar, compact header with
// breadcrumbs, search, theme and settings. Dialogs that any page can open (admin token,
// "How this works", glossary) are mounted here once and opened by window events.
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type ReactElement,
} from 'react'
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom'
import { api, getAdminToken, setAdminToken } from '../api/client'
import type { ExperimentSummary } from '../api/types'
import { GLOSSARY } from '../copy/glossary'
import { GUIDE_STEPS } from '../copy/guide'
import { SHELL } from '../copy/shell'
import { experimentHome, paths } from '../routes'
import { ApiStatusDialog, StaleApiBanner, StatusFooter } from './ApiStatus'
import { SandboxBadge, SimulatedBadge } from './Badges'
import {
  BookIcon,
  CheckIcon,
  BoxIcon,
  ChevronIcon,
  CloseIcon,
  CollapseIcon,
  ExpandIcon,
  ExperimentsIcon,
  GearIcon,
  HelpIcon,
  Logo,
  MenuIcon,
  MonitorIcon,
  MoonIcon,
  OfflineOnlineIcon,
  OverviewIcon,
  PlaygroundIcon,
  SearchIcon,
  SunIcon,
} from './icons'

// --- Theme ---------------------------------------------------------------------------------

export type ThemePref = 'system' | 'light' | 'dark'
const THEME_KEY = 'experimentlab_theme'

function readTheme(): ThemePref {
  const t = document.documentElement.dataset.theme
  return t === 'light' || t === 'dark' ? t : 'system'
}

export function applyTheme(pref: ThemePref): void {
  if (pref === 'system') delete document.documentElement.dataset.theme
  else document.documentElement.dataset.theme = pref
  try {
    if (pref === 'system') localStorage.removeItem(THEME_KEY)
    else localStorage.setItem(THEME_KEY, pref)
  } catch {
    /* preference just won't persist */
  }
  window.dispatchEvent(new Event('experimentlab-theme'))
}

export function useTheme(): [ThemePref, (t: ThemePref) => void] {
  const [theme, setTheme] = useState<ThemePref>(readTheme)
  useEffect(() => {
    const on = () => setTheme(readTheme())
    window.addEventListener('experimentlab-theme', on)
    return () => window.removeEventListener('experimentlab-theme', on)
  }, [])
  return [theme, applyTheme]
}

const THEME_ICON = { system: MonitorIcon, light: SunIcon, dark: MoonIcon } as const
const MENU_ORDER: ThemePref[] = ['light', 'dark', 'system']

/** What "System" resolves to right now, for "System (dark)". */
function useSystemScheme(): 'light' | 'dark' {
  const query = typeof window !== 'undefined' && typeof window.matchMedia === 'function'
    ? window.matchMedia('(prefers-color-scheme: dark)') : null
  const [dark, setDark] = useState(query?.matches ?? false)
  useEffect(() => {
    if (!query) return
    const on = (e: MediaQueryListEvent) => setDark(e.matches)
    query.addEventListener('change', on)
    return () => query.removeEventListener('change', on)
  }, [query])
  return dark ? 'dark' : 'light'
}

/** Theme menu: Light, Dark, System (with what System is now), a check on the active one. */
export function ThemeToggle(): ReactElement {
  const [theme, set] = useTheme()
  const system = useSystemScheme()
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const Icon = THEME_ICON[theme]
  const label = (t: ThemePref) => t === 'system' ? `${SHELL.theme.system} (${SHELL.theme[system].toLowerCase()})` : SHELL.theme[t]
  useEffect(() => {
    if (!open) return
    box.current?.querySelector<HTMLButtonElement>('[aria-checked="true"]')?.focus()
    const onDown = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { setOpen(false); button.current?.focus() }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault()
        const items = [...(box.current?.querySelectorAll<HTMLButtonElement>('[role="menuitemradio"]') ?? [])]
        const i = items.indexOf(document.activeElement as HTMLButtonElement)
        items[(i + (e.key === 'ArrowDown' ? 1 : items.length - 1)) % items.length]?.focus()
      }
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey) }
  }, [open])
  return (
    <div className="menu-wrap theme-menu" ref={box}>
      <button ref={button} type="button" className="icon-btn" onClick={() => setOpen((o) => !o)}
        aria-haspopup="menu" aria-expanded={open} aria-label={`Theme: ${label(theme)}`} title={`Theme: ${label(theme)}`}>
        <Icon width={18} height={18} />
      </button>
      {open && (
        <div role="menu" aria-label="Theme" className="menu theme-pop">
          {MENU_ORDER.map((t) => {
            const ItemIcon = THEME_ICON[t]
            return (
              <button key={t} type="button" role="menuitemradio" aria-checked={theme === t} className="menu-item"
                onClick={() => { set(t); setOpen(false); button.current?.focus() }}>
                <ItemIcon width={16} height={16} />
                <span>{label(t)}</span>
                {theme === t && <CheckIcon width={16} height={16} className="menu-check" />}
              </button>
            )
          })}
        </div>
      )}
    </div>
  )
}

// --- Admin token -------------------------------------------------------------------------

export function useAdminToken(): string | null {
  const [token, setToken] = useState(getAdminToken)
  useEffect(() => {
    const on = () => setToken(getAdminToken())
    window.addEventListener('experimentlab-token', on)
    return () => window.removeEventListener('experimentlab-token', on)
  }, [])
  return token
}

export const openAdminDialog = (): void => { window.dispatchEvent(new Event('experimentlab-open-admin')) }

function AdminTokenDialog(): ReactElement {
  const token = useAdminToken()
  const ref = useRef<HTMLDialogElement>(null)
  const [value, setValue] = useState('')
  useEffect(() => {
    const show = () => { setValue(''); ref.current?.showModal() }
    window.addEventListener('experimentlab-open-admin', show)
    return () => window.removeEventListener('experimentlab-open-admin', show)
  }, [])
  return (
    <dialog ref={ref} aria-labelledby="admin-title">
      <form method="dialog" onSubmit={() => { if (value.trim()) setAdminToken(value.trim()) }}>
        <div className="dialog-body">
          <h2 id="admin-title">Admin token</h2>
          <p className="muted small">
            Creating, editing, locking and amending experiments needs the API's admin token
            (<code>EXPERIMENTLAB_ADMIN_TOKEN</code>). It's kept in this tab's session storage only and
            cleared when the tab closes.
          </p>
          <label className="field">
            Token
            <input type="password" autoComplete="off" value={value} onChange={(e) => setValue(e.target.value)}
              placeholder={token ? 'A token is set. Paste a new one to replace it.' : 'Paste the token'} />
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
  )
}

// --- "How this works" (four steps; the guided tour replaces it in Part 4) ------------------

export const openGuide = (): void => { window.dispatchEvent(new Event('experimentlab-open-guide')) }

function GuideDialog(): ReactElement {
  const ref = useRef<HTMLDialogElement>(null)
  const [step, setStep] = useState(0)
  const headingId = useId()
  useEffect(() => {
    const show = () => { setStep(0); ref.current?.showModal() }
    window.addEventListener('experimentlab-open-guide', show)
    return () => window.removeEventListener('experimentlab-open-guide', show)
  }, [])
  const last = step === GUIDE_STEPS.length - 1
  const s = GUIDE_STEPS[step]!
  return (
    <dialog ref={ref} aria-labelledby={headingId} className="guide"
      onKeyDown={(e) => {
        if (e.key === 'ArrowRight') setStep((i) => Math.min(i + 1, GUIDE_STEPS.length - 1))
        if (e.key === 'ArrowLeft') setStep((i) => Math.max(i - 1, 0))
      }}>
      <div className="dialog-body">
        <p className="faint small">Step {step + 1} of {GUIDE_STEPS.length}</p>
        <h2 id={headingId}>{s.title}</h2>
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
  )
}

/** A text button that opens "How this works". */
export function HowItWorksButton(): ReactElement {
  return <button type="button" className="link-btn" onClick={openGuide}>How this works</button>
}

// --- Glossary drawer ---------------------------------------------------------------------

export const openGlossary = (): void => { window.dispatchEvent(new Event('experimentlab-open-glossary')) }

function GlossaryDrawer(): ReactElement {
  const ref = useRef<HTMLDialogElement>(null)
  const [q, setQ] = useState('')
  useEffect(() => {
    const show = () => { setQ(''); ref.current?.showModal() }
    window.addEventListener('experimentlab-open-glossary', show)
    return () => window.removeEventListener('experimentlab-open-glossary', show)
  }, [])
  const needle = q.trim().toLowerCase()
  const entries = Object.entries(GLOSSARY).filter(([, e]) =>
    !needle || `${e.term} ${e.short} ${e.example}`.toLowerCase().includes(needle))
  return (
    <dialog ref={ref} className="drawer drawer-right" aria-labelledby="glossary-title">
      <div className="drawer-head">
        <h2 id="glossary-title">Glossary</h2>
        <button type="button" className="icon-btn" aria-label="Close glossary" onClick={() => ref.current?.close()}>
          <CloseIcon width={18} height={18} />
        </button>
      </div>
      <div className="drawer-body">
        <label className="sr-only" htmlFor="glossary-q">Search the glossary</label>
        <input id="glossary-q" type="search" placeholder="Search terms…" value={q} onChange={(e) => setQ(e.target.value)} />
        <dl className="glossary-list">
          {entries.map(([id, e]) => (
            <div key={id} data-term={id}>
              <dt>{e.term}</dt>
              <dd>{e.short}{e.example && <span className="faint"> {e.example}</span>}</dd>
            </div>
          ))}
        </dl>
        {entries.length === 0 && <p className="faint small">No terms match “{q}”.</p>}
      </div>
    </dialog>
  )
}

// --- Breadcrumbs (pages declare theirs; the header renders them) -------------------------

export interface Crumb { label: string; to?: string }
interface PageHead { crumbs: Crumb[]; simulated: boolean }
const HeadContext = createContext<(h: PageHead | null) => void>(() => {})

/** Pages call this to set the header breadcrumbs and the Simulated tag. */
export function usePageHeader(crumbs: Crumb[], simulated = false): void {
  const set = useContext(HeadContext)
  const key = JSON.stringify(crumbs) + String(simulated)
  useEffect(() => {
    set({ crumbs, simulated })
    return () => set(null)
    // `key` captures the content of crumbs; the array identity changes every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, set])
}

function Breadcrumbs({ head }: { head: PageHead }): ReactElement {
  const last = head.crumbs.length - 1
  const back = [...head.crumbs].reverse().find((c) => c.to)
  return (
    <nav aria-label="Breadcrumb" className="crumbs-nav">
      <ol className="crumbs-list">
        {head.crumbs.map((c, i) => (
          <li key={`${c.label}-${i}`}>
            {i > 0 && <ChevronIcon className="crumb-sep" width={14} height={14} />}
            {c.to && i < last
              ? <Link to={c.to} title={c.label}>{c.label}</Link>
              : <span aria-current={i === last ? 'page' : undefined} title={c.label}>{c.label}</span>}
          </li>
        ))}
      </ol>
      {back && <Link to={back.to!} className="crumbs-back">‹ {back.label}</Link>}
      {head.simulated && <SimulatedBadge />}
    </nav>
  )
}

// --- Sidebar -----------------------------------------------------------------------------

const SIDEBAR_KEY = 'experimentlab_sidebar'

function initialCollapsed(): boolean {
  try {
    const saved = localStorage.getItem(SIDEBAR_KEY)
    if (saved === 'collapsed') return true
    if (saved === 'expanded') return false
  } catch { /* fall through */ }
  return typeof window !== 'undefined' && window.innerWidth < 1280
}

interface NavItem { to: string; label: string; icon: (p: { width?: number; height?: number }) => ReactElement; end?: boolean }
const NAV_GROUPS: { label: string; items: NavItem[] }[] = [
  { label: 'Workspace', items: [
    { to: paths.overview, label: 'Overview', icon: OverviewIcon, end: true },
    { to: paths.experiments, label: 'Experiments', icon: ExperimentsIcon },
    { to: paths.playground, label: 'Playground', icon: PlaygroundIcon },
  ] },
  { label: 'Experimentation', items: [
    { to: paths.offlineOnline, label: 'Offline vs online', icon: OfflineOnlineIcon },
  ] },
]

function SidebarNav({ collapsed, onNavigate }: { collapsed: boolean; onNavigate?: () => void }): ReactElement {
  const token = useAdminToken()
  const [helpOpen, setHelpOpen] = useState(false)
  const helpRef = useRef<HTMLLIElement>(null)
  useEffect(() => {
    if (!helpOpen) return
    const onDown = (e: MouseEvent) => { if (!helpRef.current?.contains(e.target as Node)) setHelpOpen(false) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setHelpOpen(false) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey) }
  }, [helpOpen])
  const item = (it: NavItem) => (
    <li key={it.to}>
      <NavLink to={it.to} end={it.end} className="side-link" title={collapsed ? it.label : undefined} onClick={onNavigate}>
        <it.icon width={20} height={20} />
        <span className={collapsed ? 'sr-only' : 'side-label'}>{it.label}</span>
      </NavLink>
    </li>
  )
  return (
    <>
      <nav aria-label="Main" className="side-nav">
        {NAV_GROUPS.map((g) => (
          <div key={g.label} className="side-group">
            <div className={collapsed ? 'sr-only' : 'side-group-label'}>{g.label}</div>
            <ul>{g.items.map(item)}</ul>
          </div>
        ))}
      </nav>
      <div className="side-bottom">
        <ul>
          <li>
            <NavLink to={paths.settings} className="side-link" title={collapsed ? 'Settings' : undefined} onClick={onNavigate}>
              <GearIcon width={20} height={20} />
              <span className={collapsed ? 'sr-only' : 'side-label'}>Settings</span>
              {token && <span className="dot-on" title="Admin token set"><span className="sr-only">(admin token set)</span></span>}
            </NavLink>
          </li>
          <li className="menu-wrap" ref={helpRef}>
            <button type="button" className="side-link" aria-expanded={helpOpen} aria-controls="help-menu"
              title={collapsed ? 'Help' : undefined} onClick={() => setHelpOpen((o) => !o)}>
              <HelpIcon width={20} height={20} />
              <span className={collapsed ? 'sr-only' : 'side-label'}>Help</span>
            </button>
            {helpOpen && (
              <div className="menu menu-up" id="help-menu">
                <button type="button" className="menu-item" onClick={() => { setHelpOpen(false); onNavigate?.(); openGuide() }}>
                  <HelpIcon width={16} />How this works
                  <span className="faint small menu-note">Four steps, one minute</span>
                </button>
                <button type="button" className="menu-item" onClick={() => { setHelpOpen(false); onNavigate?.(); openGlossary() }}>
                  <BookIcon width={16} />Glossary
                  <span className="faint small menu-note">Every term, in plain words</span>
                </button>
              </div>
            )}
          </li>
        </ul>
      </div>
    </>
  )
}

function Sidebar({ collapsed, onToggle }: { collapsed: boolean; onToggle: () => void }): ReactElement {
  return (
    <aside className={`sidebar${collapsed ? ' collapsed' : ''}`} aria-label="Sidebar">
      <div className="side-brand">
        <Link to={paths.overview} className="brand" aria-label="ExperimentLab overview">
          <Logo className="brand-mark" />
          {!collapsed && <span>ExperimentLab</span>}
        </Link>
        <button type="button" className="icon-btn side-toggle" onClick={onToggle} aria-expanded={!collapsed}
          aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}>
          {collapsed ? <ExpandIcon width={18} height={18} /> : <CollapseIcon width={18} height={18} />}
        </button>
      </div>
      <SidebarNav collapsed={collapsed} />
    </aside>
  )
}

function MobileDrawer({ open, onClose }: { open: boolean; onClose: () => void }): ReactElement {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) d.showModal()
    if (!open && d.open) d.close()
  }, [open])
  return (
    <dialog ref={ref} className="drawer drawer-left" aria-label="Navigation" onClose={onClose}>
      <div className="drawer-head">
        <Link to={paths.overview} className="brand" onClick={onClose}><Logo className="brand-mark" />ExperimentLab</Link>
        <button type="button" className="icon-btn" aria-label="Close navigation" onClick={onClose}><CloseIcon width={18} height={18} /></button>
      </div>
      <div className="drawer-nav"><SidebarNav collapsed={false} onNavigate={onClose} /></div>
    </dialog>
  )
}

// --- Search (⌘K) ---------------------------------------------------------------------------

export const openSearch = (): void => { window.dispatchEvent(new Event('experimentlab-open-search')) }

interface Hit { id: string; label: string; sub?: string; to: string; simulated?: boolean; sandbox?: boolean }

const MODULE_HITS: Hit[] = [
  { id: 'm-overview', label: 'Overview', to: paths.overview },
  { id: 'm-experiments', label: 'Experiments', to: paths.experiments },
  { id: 'm-new', label: 'New experiment', to: paths.newExperiment },
  { id: 'm-offline', label: 'Offline vs online', to: paths.offlineOnline },
  { id: 'm-settings', label: 'Settings', to: paths.settings },
]

/** Filters what the API already returned (experiments) plus the modules. No search API. */
export function searchHits(q: string, experiments: ExperimentSummary[]): Hit[] {
  const n = q.trim().toLowerCase()
  const exp: Hit[] = experiments.map((s) => ({
    id: `e-${s.key}`, label: s.name, sub: s.hypothesis || s.key, to: experimentHome(s), simulated: s.is_simulated, sandbox: s.is_sandbox,
  }))
  if (!n) return [...MODULE_HITS, ...exp.slice(0, 6)]
  const match = (h: Hit, extra = '') => `${h.label} ${h.sub ?? ''} ${extra}`.toLowerCase().includes(n)
  return [
    ...MODULE_HITS.filter((h) => match(h)),
    ...exp.filter((h, i) => match(h, experiments[i]!.key)),
  ]
}

function SearchDialog(): ReactElement {
  const ref = useRef<HTMLDialogElement>(null)
  const navigate = useNavigate()
  const [q, setQ] = useState('')
  const [active, setActive] = useState(0)
  const [experiments, setExperiments] = useState<ExperimentSummary[]>([])
  const [loadError, setLoadError] = useState(false)
  const listId = useId()
  useEffect(() => {
    const show = () => {
      setQ(''); setActive(0); setLoadError(false)
      ref.current?.showModal()
      api.listExperiments().then(setExperiments, () => setLoadError(true))
    }
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); show() }
    }
    window.addEventListener('experimentlab-open-search', show)
    window.addEventListener('keydown', onKey)
    return () => { window.removeEventListener('experimentlab-open-search', show); window.removeEventListener('keydown', onKey) }
  }, [])
  const hits = useMemo(() => searchHits(q, experiments), [q, experiments])
  const go = (h: Hit | undefined) => { if (!h) return; ref.current?.close(); navigate(h.to) }
  return (
    <dialog ref={ref} className="search-dialog" aria-label="Search">
      <div className="search-input-row">
        <SearchIcon width={18} height={18} />
        <input type="text" role="combobox" aria-expanded="true" aria-controls={listId} aria-autocomplete="list"
          aria-activedescendant={hits[active] ? `${listId}-${hits[active]!.id}` : undefined}
          aria-label="Search experiments and pages" placeholder="Search experiments and pages…" value={q} autoFocus
          onChange={(e) => { setQ(e.target.value); setActive(0) }}
          onKeyDown={(e) => {
            if (e.key === 'ArrowDown') { e.preventDefault(); setActive((i) => Math.min(i + 1, hits.length - 1)) }
            if (e.key === 'ArrowUp') { e.preventDefault(); setActive((i) => Math.max(i - 1, 0)) }
            if (e.key === 'Enter') { e.preventDefault(); go(hits[active]) }
          }} />
        <kbd className="kbd">Esc</kbd>
      </div>
      <ul role="listbox" id={listId} className="search-list" aria-label="Results">
        {hits.map((h, i) => (
          <li key={h.id} id={`${listId}-${h.id}`} role="option" aria-selected={i === active}
            className={i === active ? 'on' : ''} onMouseEnter={() => setActive(i)} onClick={() => go(h)}>
            <span className="search-label">{h.label}</span>
            {h.sandbox && <SandboxBadge compact />}
            {h.simulated && <SimulatedBadge />}
            {h.sub && <span className="search-sub faint small">{h.sub}</span>}
          </li>
        ))}
        {hits.length === 0 && <li className="search-empty faint small" role="presentation">Nothing matches “{q}”.</li>}
      </ul>
      {loadError && <p className="faint small search-foot">Couldn't load experiments; pages are still searchable.</p>}
    </dialog>
  )
}

// --- Header and shell ----------------------------------------------------------------------

function Header({ head, onMenu }: { head: PageHead | null; onMenu: () => void }): ReactElement {
  const token = useAdminToken()
  return (
    <header className="app-header">
      <button type="button" className="icon-btn mobile-only" aria-label="Open navigation" onClick={onMenu}>
        <MenuIcon width={20} height={20} />
      </button>
      {head ? <Breadcrumbs head={head} /> : <span />}
      <div className="header-right">
        <button type="button" className="search-btn" onClick={openSearch} aria-label="Search (Ctrl+K)">
          <SearchIcon width={16} height={16} />
          <span className="search-btn-label">Search</span>
          <kbd className="kbd">⌘K</kbd>
        </button>
        {!token && (
          <Link to={paths.settings} className="mode-chip" data-mode="sandbox"
            title="Sandbox mode: you can create, save, lock and run experiments with no admin token. They're private to this browser and expire after 24 hours.">
            <BoxIcon width={14} height={14} />Sandbox mode
          </Link>
        )}
        <ThemeToggle />
        <Link to={paths.settings} className="icon-btn" aria-label={token ? 'Settings (admin token set)' : 'Settings'} title="Settings">
          <GearIcon width={18} height={18} />
          {token && <span className="dot-on" aria-hidden="true" />}
        </Link>
      </div>
    </header>
  )
}

export function Layout(): ReactElement {
  const [collapsed, setCollapsed] = useState(initialCollapsed)
  const [drawer, setDrawer] = useState(false)
  const [head, setHead] = useState<PageHead | null>(null)
  const setHeadStable = useCallback((h: PageHead | null) => setHead(h), [])
  const toggle = () => setCollapsed((c) => {
    try { localStorage.setItem(SIDEBAR_KEY, c ? 'expanded' : 'collapsed') } catch { /* not remembered */ }
    return !c
  })
  return (
    <HeadContext.Provider value={setHeadStable}>
      <a href="#main" className="skip-link">Skip to content</a>
      <div className={`app-shell${collapsed ? ' is-collapsed' : ''}`}>
        <Sidebar collapsed={collapsed} onToggle={toggle} />
        <div className="app-main">
          <Header head={head} onMenu={() => setDrawer(true)} />
          <main id="main" tabIndex={-1}>
            <StaleApiBanner />
            <Outlet />
          </main>
          <StatusFooter />
        </div>
      </div>
      <MobileDrawer open={drawer} onClose={() => setDrawer(false)} />
      <SearchDialog />
      <AdminTokenDialog />
      <GuideDialog />
      <GlossaryDrawer />
      <ApiStatusDialog />
    </HeadContext.Provider>
  )
}

/** Component form of usePageHeader, for pages that know their name only after loading. */
export function PageHeader({ crumbs, simulated = false }: { crumbs: Crumb[]; simulated?: boolean }): null {
  usePageHeader(crumbs, simulated)
  return null
}
