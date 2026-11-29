// Public landing page (docs/design.md §5.1). No sidebar, no data calls: it only links into
// the app. The live-experiment card is an honest placeholder until Phase 6 (no fake data).
import type { ReactElement } from 'react'
import { Link } from 'react-router-dom'
import { SimulatedBadge } from '../components/Badges'
import { ArrowIcon, FlaskIcon, LockIcon, Logo, OfflineOnlineIcon, RunningIcon, ScaleIcon } from '../components/icons'
import { ThemeToggle } from '../components/Layout'
import { LANDING } from '../copy/landing'
import { paths } from '../routes'

const PROOF_ICONS = [LockIcon, ScaleIcon, FlaskIcon, OfflineOnlineIcon]

export function Landing(): ReactElement {
  return (
    <div className="landing">
      <header className="landing-head">
        <Link to={paths.landing} className="brand" aria-label="ExperimentLab home">
          <Logo className="brand-mark" />ExperimentLab
        </Link>
        <div className="row">
          <ThemeToggle />
          <Link to={paths.overview} className="btn">{LANDING.openApp}</Link>
        </div>
      </header>
      <main id="main" className="landing-main">
        <section className="landing-hero">
          <h1>{LANDING.hero}</h1>
          <p className="landing-sub">{LANDING.sub}</p>
        </section>

        <ul className="entry-grid" aria-label="Ways to start">
          <li className="entry-card">
            <h2>{LANDING.entries.explore.title}</h2>
            <p className="muted">{LANDING.entries.explore.body}</p>
            <Link to={paths.overview} className="btn primary">{LANDING.entries.explore.action}<ArrowIcon /></Link>
          </li>
          <li className="entry-card is-soon" aria-disabled="true">
            <h2>{LANDING.entries.live.title}</h2>
            <p className="muted">{LANDING.entries.live.body}</p>
            <span className="chip" data-soon><RunningIcon />{LANDING.entries.live.status}</span>
          </li>
        </ul>

        <figure className="landing-shot">
          <img className="shot-light" src="/landing/overview-light.png" alt={LANDING.screenshotAlt} width={1440} height={900} loading="lazy" />
          <img className="shot-dark" src="/landing/overview-dark.png" alt={LANDING.screenshotAlt} width={1440} height={900} loading="lazy" />
          <figcaption><SimulatedBadge /> {LANDING.screenshotCaption}</figcaption>
        </figure>

        <ul className="proof-grid" aria-label="What makes it different">
          {LANDING.proofs.map((p, i) => {
            const Icon = PROOF_ICONS[i]!
            return (
              <li key={p.title}>
                <Icon width={20} height={20} className="proof-icon" />
                <h3>{p.title}</h3>
                <p className="muted small">{p.body}</p>
              </li>
            )
          })}
        </ul>
      </main>
      <footer className="landing-foot faint small">{LANDING.footer}</footer>
    </div>
  )
}
