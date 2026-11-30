# ExperimentLab design v2: a premium experimentation platform for PMs

Status: **approved 2026-11-29** (D-046; Phase 5.5 in `docs/spec.md`). §14's recommendations were accepted, with these conditions:
- Purge deletes only expired visitor-sandbox rows, through one SQL function; owner and seeded rows are untouchable, with tests proving it.
- Playground events are generated deterministically from the stored seed and go through the same aggregation and stats engine as real data. The path skips the ingest Worker, which is documented in `docs/decisions.md`.
- A visitor memo concluded without a review states exactly "No second opinion: AI quota reached".
- "Simulated" keeps its own distinct color, and every color pair passes WCAG AA in light and dark.

v1 (D-044, D-045) is implemented; this version replaces v1's visual layer, navigation and screen layouts. The help system (§3) carries over from v1.

**Audience:** a product manager who runs AI-feature experiments and is **not a statistician**. They should be able to:
- read a verdict in 3 seconds
- create a sound experiment in a guided flow
- understand every term on screen without leaving the page
- as a first-time visitor with no login, run their own experiment in about 3 minutes

**Quality bar:** Linear, Stripe, Amplitude and Statsig, with ExperimentLab's own identity. Statsig and Amplitude are layout references only; nothing of their branding is copied.

**What does not change:**
- statistics, decision rules (`stats.decision`), verdict codes, trust checks
- the analyst's tools, number trace and rails
- the assignment algorithm and the shared test vectors
- existing endpoints and response shapes. New fields are additive; new endpoints are listed in §10.

CLAUDE.md rule 1 still holds: the UI computes nothing statistical. It formats numbers and picks copy from API fields. Filtering, sorting and searching lists the API returned is not statistics; counts and roll-ups shown as KPIs come from the API.

---

## 0. Audit: existing capabilities mapped to the v2 information architecture

| v2 module | What exists today | Gap | New work |
|---|---|---|---|
| **Landing** | Nothing (Phase 6 plans a landing page for the live experiment) | Whole page | Web only. The "live experiment" card is a placeholder until Phase 6. |
| **Overview** | `GET /experiments` (verdict, headline, progress, `trust`, `hypothesis`); grouped Home list | KPIs, attention reasons, activity feed, briefing | `GET /overview` (counts, attention list with reason codes, deterministic briefing); `GET /activity` from the lifecycle log, lock times, amendments, conclusions |
| **Experiments** | Grouped list, quick verdicts | Search, filters, sort, grid view, duration, guardrail roll-up, readiness | Additive `ExperimentSummary` fields: `started_at`, `stopped_at`, `guardrails` (worst status), `readiness`, `primary_metric.label`. Filtering happens client-side on the returned list. |
| **Experiment detail** | Studio (plan), Results (decision card, primary CI, guardrails, second opinion, details), Memo | Tab structure, Statsig-style scorecard, separate Guardrails and Segments tabs | Web only. Every number is already in `ResultsOut`. The time series is `daily_effects` (cohort effects, primary metric only). |
| **Creation wizard** | 4-step Studio, `POST /plan`, design critique | 6 steps, plain-English summary, optional metric display label | `Metric.label` (optional, left out of the canonical form and hash when unset) |
| **Second opinion** | Analyst analysis and critique, trace, "All N verified", disagreement callout | Restyle and more prominence | Web only |
| **Decision** | Conclude dialog, frozen memo, fingerprint | Evidence, limitations, risks, next steps shown together | Web only. All of these are in the analyst run and memo already. |
| **Visitor sandboxes** | Writes need the single admin token (D-011) | Everything | Migration 006 (workspaces), visitor tokens, scoped authorization, limits, purge (§7) |
| **Playground** | Seeded demo (fixed), `tests/simulation.py` (test-only) | Everything | `api/simulator` (pure, seeded), templates, sealed hidden truth, day cursor, reveal, naive-peeking counterfactual in `stats` (§8) |
| **AI Copilot** | Two analyst jobs (critique, analysis), bound to one experiment | Question answering, history, cache, per-visitor quota | New analyst job `question` on the same tools, trace and rails; eval scenarios including new held-out ones; quota table (§9) |
| **Feature flags** | `GET /experiments/{key}/config` (variants, weights, salt, status) | List view | `GET /flags`, read-only. No on/off toggles: stopping is final, and there's no kill switch backend. |
| **Metrics library** | Metrics inside each pre-registration | Cross-experiment view | `GET /metrics`, derived from locked pre-registrations |
| **Event explorer** | `events` table | Read API | `GET /experiments/{key}/events` (paged). Real experiments are admin-only, simulated experiments are readable, playground events are generated. |
| **Offline vs online** | `GET /offline-online`, scatter chart, `offline.few` nudge, no correlation below 5 comparisons | Per-variant quality/latency/cost tradeoffs, "didn't translate" highlights, methodology | `CalibrationRow` adds guardrail-dimension deltas per variant (additive, from existing results) |
| **Decision log** | `decision_memos` (append-only) | List | `GET /decisions` |
| **Guided tour** | First-run guide card (v1 §3.5) | Real-element tour | Web only. Replaces the guide card. |
| **Admin console** | Admin token; `docs/calibration.md`, `docs/analyst-eval.md`; `analyst_runs.trace` | Protected UI and APIs, health, logs | `/admin/*` endpoints behind the admin token: reports, traces, health, an in-memory log ring buffer (§11) |
| **Reports, Integrations** | No backend | n/a | **Omitted.** Listed as future work in D-055. |

### Constraints found in the audit

1. **The 24h auto-delete conflicts with the immutability triggers.** Locked pre-registrations, lifecycle rows, events, analyst runs and decision memos are blocked from deletion in Postgres (D-010, D-016, D-036). A purge needs a narrowly scoped exception (§7.4). This needs approval.
2. **Storage.** Neon's free tier is 0.5 GB. A 14-day playground run at 1,000 users/day is about 70k events (~14 MB). Storing playground events would fill the database after a few dozen visitors, so playground events are generated on demand and never stored (§8.3).
3. **The canonical pre-registration form includes nulls** (`model_dump(mode="json")`). An optional `label` must be left out when unset, or every existing hash changes. A regression test pins the seeded hashes.
4. **Groq's free quota is about 10 analyses/day across everyone.** Per-visitor limits alone aren't enough, so there's also a global daily budget (§9.4).
5. **Scope.** None of this except the landing page is in `docs/spec.md`, and the current phase is Phase 6 (deploy). CLAUDE.md rule 6 applies; the proposed phase placement is in §13.

---

## 1. Principles

v1's six principles stay. v2 adds two.

| # | Principle | What it means on screen |
|---|---|---|
| 1 | **Answer first, details later** | Every screen opens with a plain-English answer. p-values and test names sit behind **Show details** or a row expand. |
| 2 | **One job, one primary button** | Each screen has exactly one filled (accent) button (§12). |
| 3 | **Plain language** | Technical terms appear only with a `?` glossary tip. Metric keys show in mono as a secondary label, never as the only name. |
| 4 | **Nudges, not walls** | Short, dismissible hints; at most two per screen. |
| 5 | **AI as a careful reviewer** | **Second opinion** and **Copilot** are review documents. No chat bubbles, avatars, sparkles or gradients. Every number is verified. |
| 6 | **Honest by design** | **Simulated** is unmistakable everywhere. Uncertainty is always a range. |
| 7 | **Three separate signals** | Lifecycle status, statistical readiness and the recommendation are different things, each with its own indicator, and they never merge into one colored badge (§2.3). |
| 8 | **Quiet surfaces** | Neutral cards and small status indicators. Color is for meaning, not decoration: no colored row backgrounds, no colored card fills. |

---

## 2. Visual system

### 2.1 Tokens (`web/src/styles/tokens.css`, still the only place colors live)

The petrol accent (D-030, D-044) is replaced by **indigo**. That means **Simulated** moves off violet to **cyan**, and it also gets a shape cue (dashed border plus a flask icon), so it never reads as the accent or as a status.

| Token | Light | Dark | Use | Contrast (min, on surface/canvas) |
|---|---|---|---|---|
| `--canvas` | `#f7f8fa` | `#0b0f17` | App background | |
| `--surface` | `#ffffff` | `#111722` | Cards, sidebar, header | |
| `--surface-2` | `#f2f4f7` | `#182030` | Table header, hover, inset | |
| `--ink` | `#0f172a` | `#e6e9ef` | Primary text | 16.8 / 13.4 |
| `--ink-2` | `#475569` | `#a7b0be` | Secondary text | 7.1 / 7.5 |
| `--ink-3` | `#5b6779` | `#8b95a5` | Helper text, captions | 5.4 / 5.4 |
| `--line` / `--line-strong` | `#e4e7ec` / `#cdd3dc` | `#232b3a` / `#334055` | Card and table borders (1px, decorative) | |
| `--control-line` | `#7a879b` | `#6b7a92` | Input, select and checkbox boundaries | ≥ 3:1 on every layer (WCAG 1.4.11, tested) |
| `--accent` | `#4f46e5` | `#a5b4fc` | Primary button, links, focus ring, chart marks | 5.9 / 8.2 |
| `--accent-ink` | `#ffffff` | `#0b0f17` | Text on accent | 6.3 / 9.6 |
| `--accent-soft` | `#eef0ff` | `#1c2142` | Selected nav item, active tab | |
| `--launch` (+`-bg`) | `#137a3a` | `#4ade80` | Launch, pass ✓ | ≥ 4.5 incl. on `--launch-bg` (`#15803d` failed there at 4.47, caught by the test) |
| `--iterate` (+`-bg`) | `#b45309` | `#fbbf24` | Iterate, warn ⚠ | 4.7 / 9.8 |
| `--kill` (+`-bg`) | `#b91c1c` | `#f87171` | Kill, fail ✗, breach | 6.1 / 5.9 |
| `--collect` (+`-bg`) | `#3d5a80` | `#9fb6d6` | Keep collecting, in progress | 6.7 / 7.9 |
| `--sim` (+`-bg`) | `#0e7490` | `#5fd4e6` | **Simulated** only | 5.0 / 9.4 (4.8 / 8.7 on `--sim-bg`) |
| `--shadow-1` | `0 1px 2px rgb(15 23 42 / 6%)` | `0 1px 2px rgb(0 0 0 / 40%)` | Cards | |
| `--shadow-2` | `0 8px 24px rgb(15 23 42 / 10%)` | `0 8px 24px rgb(0 0 0 / 50%)` | Popovers, dialogs, tour | |
| `--radius-sm/md/lg` | 6 / 8 / 12 px | | Chips and inputs / buttons / cards and dialogs | |
| `--space-1…8` | 4, 8, 12, 16, 24, 32, 40, 48 px | | 8-point scale, with 4 and 12 for tight spots | |

Rules:
- Semantic colors appear only as a **small indicator**: a 16px icon, an 8px dot, a chip with a tinted `-bg` and colored text, or a 2px left rule on a callout. They're never a row or card fill, and always come with an icon and a text label.
- No gradients, glows or neon. Elevation is a border plus at most `--shadow-1`. `--shadow-2` is only for things floating above the page.
- `contrast.test.ts` is extended to every pair above, in both themes.

### 2.2 Type and icons

- **Inter** (self-hosted, `@fontsource-variable/inter`, already a dependency). `tabular-nums` on `body`.
- At most four sizes per screen, none oversized:

| Role | Size / line / weight | Where |
|---|---|---|
| Title | 22 / 28 / 600 | Page title or answer line ("Launch it.") |
| Section | 16 / 24 / 600 | Card titles, tab section heads |
| Body | 14 / 20 / 400–500 | Everything else, tables |
| Small | 13 / 18 / 400–500 | Helper text, captions, chips, table headers (sentence case, not all-caps) |

- KPI numbers use Title size, not a larger "hero" size. The only larger text is the landing page headline (32px, 26px on phones).
- KPI cards sit on a CSS subgrid, so labels, values and hints line up even when a label wraps.
- **Lucide** icons via `lucide-react` (ISC license, tree-shaken, free): 16px in text, 20px in nav, 1.75 stroke. They replace the hand-drawn `components/icons.tsx` set. There's no sparkle icon anywhere. The Copilot and Second opinion use `ScanSearch` / `ShieldQuestion`, and Simulated uses `FlaskConical`.

### 2.3 Status vocabulary: three separate indicators

| Signal | Values | Indicator | Source |
|---|---|---|---|
| **Lifecycle** | Draft · Locked · Running · Stopped · Concluded | Neutral chip with a status icon (`PencilLine`, `Lock`, `CircleDot` pulsing only without reduced motion, `Square`, `CheckCheck`). Never colored. | `status` |
| **Readiness** | Ready to decide · Collecting · Investigate · — | Dot plus label: green, slate-blue, amber/red | New `readiness` field (§10): `investigate` if `trust` is warn/fail or the verdict is `invalid`/`error`; `ready` if stopped or progress ≥ 1; `collecting` if running; otherwise null |
| **Recommendation** | Launch · Iterate · Kill · Keep collecting · Invalid | Verdict badge (icon plus label, tinted chip) | `verdict` (unchanged codes, D-030 labels) |

The **Simulated / Live** tag is a fourth, independent marker (cyan, dashed, flask icon). It sits next to the experiment name, never in a status column.

### 2.4 Numbers formatted for humans (`web/src/format.ts`)

| Kind | Example | Rule |
|---|---|---|
| Rate difference | `+1.8 pts` | Percentage points become "pts" with one decimal in headlines and two in details. "pts" has a glossary tip. |
| Relative lift | `+21%` | Whole percent when ≥10%, one decimal below that. |
| Before → after | `4.2% → 5.1%` | Control → treatment |
| Range | `likely between +0.6 and +3.0 pts` | Sentence form in headlines, `+0.6 to +3.0 pts` in tables |
| Latency | `+45 ms`, `1.4 s` | |
| Cost | `+$0.0003 per response` | Three significant digits; "per …" comes from the metric's denominator |
| Users | `7,700 users`, `~8 days` | `~` for planned values |
| p-value | `p < 0.001`, `p = 0.03` | Shown only in details |

### 2.5 States

| State | Pattern |
|---|---|
| Loading | Skeleton blocks shaped like the final layout (no spinners). Animation is off under `prefers-reduced-motion`. |
| Slow first load | After 4s with no response: "Waking up the server (~30s). Free-tier servers sleep when idle." The skeleton stays visible. |
| Empty | It teaches: what goes here, plus one action (§5). |
| Loading | Skeletons appear only if loading takes longer than **250 ms** (fast pages don't flicker); the label is announced at once. |
| Timeout | Requests give up after **10 s**: "The server didn't answer within 10 seconds…" with **Retry** and **Check API status**. |
| Error | What failed ("Couldn't load the overview."), the plain cause, then **Retry** and, where useful, **Check API status**. "Back to experiments" only when an *experiment* is missing. Examples are in §6. |


### 2.6 Accessibility and responsive layout

- WCAG AA for every token pair (tested). Keyboard: every control is a real `<button>`, `<a>` or form control. Dialogs, the tour and the mobile drawer trap focus and restore it. `Esc` closes them. There's a skip link to the main content.
- The focus ring shows on `:focus-visible` only (keyboard), as in v1.
- `prefers-reduced-motion`: no shimmer, no sidebar or tab transitions, no running-dot pulse, no playback auto-advance animation (playback still steps).
- Charts: an `aria-label` sentence plus the numbers in an adjacent table or caption.

| Width | Layout |
|---|---|
| ≥ 1280 | Sidebar expanded (240px) by default; content max 1200px |
| 1024–1279 | Sidebar collapsed to icons (64px, labels in tooltips); expandable |
| 768–1023 | Sidebar collapsed; tables scroll inside their card; the wizard's plan box moves below the step |
| < 768 | Sidebar becomes a drawer (hamburger in the header). The experiments table becomes cards. Overview, Results and Memo are designed for this width: scorecard rows stack (name and lift on one line, CI bar full-width below). Breadcrumbs collapse to "‹ Back". |

The collapsed/expanded preference is stored in `localStorage` (`experimentlab_sidebar`).

---

## 3. Help system

Carried over from v1 unchanged (§3.1–3.4, §3.6). v2 adds nudges and replaces the first-run guide with a guided tour (§3.5).

### 3.1 Glossary tooltips: `web/src/copy/glossary.ts`

- All glossary copy lives in one file as `Record<TermId, { term, short, example }>`.
- `<Term id="mde">MDE</Term>` renders the word plus a small `?` button.
- The tip opens on hover, focus or click, closes on `Esc` or blur, and is linked by `aria-describedby`.
- Tips are one line plus one example, no paragraphs.

| id | Term | Plain explanation | Example |
|---|---|---|---|
| `mde` | Smallest lift worth detecting (MDE) | The smallest change you'd act on. Smaller means you need more users. | Purchases 10% → 12% is an MDE of 2 pts. |
| `power` | Power | The chance the test catches a real effect of your MDE size. | 80% power: 1 in 5 real wins of that size would be missed. |
| `ci` | Likely range (confidence interval) | The range the true effect probably falls in. Narrow means precise. | "+0.6 to +3.0 pts": the real lift is probably in there. If the range crosses 0, it might be no effect. |
| `p_value` | p-value | How surprising the result would be if the change did nothing. It is not the chance the change works. | p = 0.03: a gap this big would show up by luck about 3% of the time. |
| `alpha` | False-win rate (alpha) | How often you accept calling a win that isn't real. | 5% (standard): about 1 in 20 no-effect tests would look like a win. |
| `prob_improvement` | Chance it's better | Given the data, the probability the new version beats the old one. | 97%: very likely better, but not certain. |
| `srm` | Traffic split check (SRM) | Checks users were split the way you planned. A mismatch usually means a logging or assignment bug. | Planned 50/50 but got 48/52 on 100,000 users: something is broken. |
| `peeking` | Early peeking | Looking at results before the planned sample and acting on them makes false wins more likely. | Stopping the first day it looks good often "wins" by luck. |
| `guardrail` | Guardrail | A metric that must not get worse beyond a limit, even if the main metric wins. | p95 latency may not rise more than 250 ms. |
| `novelty` | Novelty effect | People react to anything new, then settle down. A lift that shrinks day by day may not last. | Clicks +8% on day 1, +1% by day 10. |
| `holm` | Holm correction | With several secondary metrics, one will look like a win by luck. Holm raises the bar so flukes don't count. | With 5 metrics at 5%, the strongest must clear 1%. |
| `bh` | Benjamini–Hochberg | A gentler correction than Holm. It limits the share of false wins among the ones you call. | Good when you track many exploratory metrics. |
| `fixed_horizon` | Fixed horizon | Read the result once, at the planned sample size. Simplest and most powerful. | Plan 8 days; decide on day 8. |
| `sequential` | Sequential | A test designed to be checked as data arrives, so early looks are safe. It needs a bit more data. | Look daily; stop early only if the evidence is overwhelming. |
| `primary_metric` | Primary metric | The one number that decides the experiment. Exactly one. | Share of users who purchase. |
| `secondary_metric` | Secondary metric | Extra metrics you watch. They inform but don't decide. | Clicks on tips, answer quality. |
| `baseline` | Today's rate | What the primary metric is now, without the change. It's used to size the test. | 10% of visitors purchase today. |
| `sigma` | Typical spread (standard deviation) | How much the metric varies from user to user. Ask your analyst or check last month's data. | Messages per user: average 5, spread 3. |
| `pts` | Points (pts) | Percentage points: the plain difference between two percentages. | 10% → 12% is +2 pts (and +20% relative). |
| `relative_lift` | Relative lift | The change as a share of the old value. | 10% → 12% is +20%. |
| `p95` | p95 | 95% of requests are faster than this. It captures the slow tail users notice. | p95 = 1.4 s: 1 in 20 requests takes longer. |
| `sample_size` | Planned users | How many users the test needs to reach its power. It's fixed when you lock. | ~7,700 users, about 8 days at 1,000/day. |
| `preregistration` | Plan (pre-registration) | Your hypothesis, metrics and decision rule, written down before data exists. | Locking it stops "moving the goalposts". |
| `lock_hash` | Fingerprint (SHA-256) | A unique code computed from the locked plan. Any change would change it. | `7a208ae5…`: proof the plan wasn't edited. |
| `amendment` | Amendment | A dated, append-only change to a locked plan, with a reason. The original stays visible. | "Added cost guardrail after finance review." |
| `offline_eval` | Offline eval | A score from a test set before launch (LLM-judge, user study). | Helpfulness 0.71 → 0.77 on 500 prompts. |
| `heavy_users` | Heavy-user check | Checks whether a few very active users drive the whole lift. | Lift disappears without the top 1% of users. |
| `segment` | Segment | A slice of users (e.g. mobile). Segment results are exploratory and never decide. | "Mobile looks better" is a lead to retest, not a launch reason. |
| `exploratory` | Exploratory | Not in the locked plan. Interesting, but it can't justify a decision on its own. | |
| `control_treatment` | Control / treatment | Control is today's experience; treatment is the change you're testing. | Control: hand-written tips. Treatment: AI tips. |
| `simulated` | Simulated | Synthetic users generated to show how ExperimentLab works. Not real-user results. | |

The second-opinion reviewer is not a glossary term. It has its own one-line explainer in its card (§5.4, Second opinion).

### 3.2 Helper text under every field

Every input has a helper line in `--ink-3`, Small size, with a concrete example. v2 moves this copy into `web/src/copy/studio.ts` (today it is inline in `Studio.tsx`); the fields are listed in §5.5.

### 3.3 Smart defaults

To create a valid experiment a PM fills in only:
- **hypothesis**
- **variants** (prefilled `control` / `treatment` at 50/50)
- **primary metric**: name, kind and today's rate

Everything else gets a default the PM can see and change:

| Setting | Default | Where |
|---|---|---|
| Key | Slug of the name (`AI onboarding tips` → `ai-onboarding-tips`) | Advanced, editable |
| Smallest lift worth detecting (MDE) | `0.02` (2 pts) for yes/no metrics. Must be set for other kinds (no safe default). | Step 2, visible |
| Event source | Event = metric key, field `count` | "Where does this data come from?" disclosure per metric |
| Alpha | 0.05 **Recommended** | Advanced |
| Power | 0.80 **Recommended** | Advanced |
| Analysis | Fixed horizon **Recommended** | Advanced |
| Correction | Holm **Recommended** | Advanced |
| Decision rule | Generated from the form, e.g. "Launch if *purchased* rises significantly at the planned sample size and every guardrail stays within its limit." It updates live until the PM edits it, then it's theirs. | Advanced |
| Expected users per day | 1,000 | Step 2 (feeds the plan estimate only; not stored in the plan) |

The `Recommended` tag appears next to each default option. A PM who changes a default sees "Changed from recommended · Reset".

### 3.4 Contextual nudges: `web/src/copy/nudges.ts`

- `<Nudge id tone onDismiss>`: one or two sentences, an optional action link and an `×` dismiss.
- Dismissal is stored in `localStorage` (`experimentlab_nudges_dismissed`, keyed by `nudgeId:experimentKey`).
- Trust warnings with status **fail** can't be dismissed (they're facts, not tips), but they never block anything.
- `{x}` placeholders are filled only from API fields, formatted by `format.ts`.

| id | Where | Shows when | Copy |
|---|---|---|---|
| `studio.no_guardrails` | Studio step 3 | 0 guardrails | "No guardrails yet. Most teams add latency or cost so a 'win' can't hide a slowdown." Action: **Add suggested guardrails** |
| `studio.only_one_variant_weight` | Step 2 | Weights don't sum to 10,000 | "Splits must add up to 100%. Right now they add to {sum}%." (Plain sum of form inputs, not a statistic.) |
| `designer.long` | Step 2 plan box and Review | `estimated_days > 28` | "At your traffic this takes ~{days} days. Consider a bigger lift to detect, or more traffic." |
| `designer.short` | Same | `estimated_days < 7` | "This could finish in {days} days. Run at least a full week anyway so weekday and weekend users are both counted." |
| `designer.no_traffic` | Same | `daily_units` empty | "Add your expected users per day to see how long this takes." |
| `designer.mean_needs_spread` | Step 2 | Kind = average, no spread | "Averages need a typical spread to size the test. Last month's data or your analyst can tell you." |
| `review.critique_not_run` | Review | No critique run | "Get a second opinion on the plan before you lock it. It catches weak metrics and under-powered designs." Action: **Get second opinion** |
| `results.collecting_fixed` | Results, running, fixed horizon | `collecting` | "Still collecting: {progress} of planned users. Checking early and acting on it can fool you; ExperimentLab logs every early look and warns if it matters." |
| `results.collecting_seq` | Results, running, sequential | `collecting` | "Still collecting: {progress} of planned users. This experiment uses a sequential test, so looking early is safe." |
| `trust.srm` | Results decision card | SRM warn/fail | "Traffic split is off ({actual} expected {planned}). This usually means a logging bug. Fix before deciding." `{actual}` and `{planned}` are share percentages from the check details, e.g. `49.7/50.3` and `50/50`. |
| `trust.peeking` | Results | Peeking warn/fail | "Results were checked {n} times before the planned sample. Early looks make false wins more likely; treat this result with extra caution." |
| `trust.novelty` | Results | Novelty warn/fail | "The effect is shrinking over time. The long-run lift may be smaller than it looks today." |
| `trust.power` | Results | Power warn/fail, not collecting | "Too few users to detect your target lift. 'No difference' here means 'not enough data', not 'no effect'." |
| `results.amended` | Results | `amended` | "This plan was changed after locking. See the history to check the change was made for good reasons." |
| `results.disagree` | Results, second opinion | Analyst verdict ≠ stats verdict label | "The math says **{stats}**, but the reviewer says **{analyst}**: {first sentence of analyst summary}" The reason is the reviewer's own text, which has already passed the number-trace check. The UI never invents a reason. |
| `results.flagged` | Results, second opinion | `run.flagged` | "This review failed the automatic number checks, so it's kept out of the memo. Rely on the stats above, or run it again." |
| `conclude.override` | Conclude dialog | Decision ≠ reviewer verdict | "You're choosing differently from the reviewer ({analyst}). Add a short reason; it goes in the memo." |
| `conclude.simulated` | Conclude dialog | Simulated | "You're recording a decision on **simulated** data. The memo will say so." |
| `offline.few` | Offline vs online | `calibration.n < 5` | "Only {n} comparisons so far. This gets meaningful after about 5 to 10 experiments." |


Additions in v2 (same rules, same file):

| id | Where | Shows when | Copy |
|---|---|---|---|
| `playground.peeking_on` | Playground, hidden-truth panel | "Peek every day" on | "You'll look at results every day. Watch whether the trust lights catch it; the reveal shows what a naive test would have concluded." |
| `playground.before_horizon` | Playground results | Day cursor < planned days | "Day {day} of ~{planned}. A fixed-horizon test should be read at the end; scrub forward to see whether today's picture holds." |
| `sandbox.limit` | Wizard, Playground | Visitor has 5 experiments | "Your practice workspace holds 5 experiments. Conclude or wait for the oldest to expire ({expires})." |
| `sandbox.expiry` | Settings, Overview (visitor) | Visitor workspace | "This practice workspace is private to this browser and is deleted {expires}." |
| `copilot.quota` | Copilot | Live answer budget used | "The AI reviewer is out of free quota for today. Earlier answers are still here, and every stats result is unaffected." |
| `metric.label_unset` | Wizard step 3 | No display label | "Optional: give this metric a friendly name, e.g. *Resolution rate*. Otherwise we show *% resolved*." |

### 3.5 Guided tour (replaces v1's first-run guide card)

- **Optional.** It's offered on the landing page ("Take the 3-minute tour") and from **Help → Restart tour**. It never takes up dashboard space; the v1 Home guide card is removed.
- **It highlights real elements:** each step anchors to a `data-tour="…"` attribute on a live element, with a spotlight cutout plus a popover (`--shadow-2`) holding a title, one or two sentences, a step count and **Back / Next / Skip**. The last step has **Finish**.
- **It runs on a seeded Simulated example** (the clear-win experiment), navigating between real routes. If no seeded example exists, the steps that need one are skipped, with a one-line note.
- **Progress** is stored in `localStorage` (`experimentlab_tour` = `{step, done}`). Reopening resumes at the saved step.
- **Keyboard:** ← → move between steps, `Esc` skips. Focus moves into the popover, and the highlighted element is announced.

| # | Anchor | Title | Copy |
|---|---|---|---|
| 1 | Overview KPIs | Your experiments at a glance | "How many experiments are running, which are ready to decide, and which need a closer look." |
| 2 | New experiment button | Plan before you test | "Write down what you expect and how you'll decide before any data arrives. Locking the plan stops goalposts moving." |
| 3 | Scorecard primary row | The one number that decides | "The bar is the likely range of the true effect. Fully right of zero means a real improvement; the dashed line is the smallest lift you said was worth it." |
| 4 | Trust lights | Can I trust this? | "Four checks for broken splits, early peeking, fading effects and too little data. Amber or red means look closer." |
| 5 | Guardrails tab | What must not get worse | "A win doesn't count if it makes answers slower, pricier or worse beyond your limit." |
| 6 | Second opinion card | A reviewer that argues against launching | "It reads only the computed stats, and every number it writes is checked against them." |
| 7 | Offline vs online nav | Do your evals predict reality? | "Compare the eval scores you had before launch with what real users did." |
| 8 | Decision tab | You make the call | "Pick Launch, Iterate or Kill with a reason. ExperimentLab freezes a decision memo with the plan's fingerprint." |

The Finish step's primary button is **Try it in the Playground**.

### 3.6 Empty states

v1 entries still apply where the screen exists:

| Where | Copy | Action |
|---|---|---|
| Home, no experiments | "No experiments yet. An experiment compares a change against today's version and tells you whether to launch it." | **Create your first experiment**. If none are seeded, also the line "Want to look around first? Load three simulated examples with `python -m scripts.seed_demo`." (see open question 3) |
| Home group empty (e.g. Ready to decide) | The group is hidden. When *all* non-draft groups are empty: "Nothing to decide yet. Experiments show up here once they're collecting data." | |
| Guardrails, none | `studio.no_guardrails` nudge plus suggestion chips | **Add suggested guardrails** |
| Secondary metrics, none | "Optional. Extra metrics you'd like to watch, like clicks or answer quality. They don't decide the result." | **+ Add a metric** (secondary) |
| Second opinion, none yet | "No second opinion yet. The reviewer reads only the computed stats and argues the case against launching." | **Get second opinion** (secondary on Results) |
| Offline evals, none | "No offline scores recorded. Add the eval scores you had before launch to see later whether they predicted real results." | **+ Add offline score** |
| Offline vs online, no data | "Nothing to compare yet. Once experiments with offline eval scores finish, this shows whether your evals predict real users." | **Go to experiments** |

---

v2 empty states (additions and changes):

| Where | Copy | Action |
|---|---|---|
| Overview, no experiments (owner) | "No experiments yet. An experiment compares a change against today's version and tells you whether to launch it." | **New experiment**; secondary: **Try the Playground** |
| Overview, visitor with nothing of their own | Seeded examples still show (read-only). Below them: "Your practice experiments will appear here." | **Run your own experiment** |
| Experiments, filters match nothing | "No experiments match these filters." | **Clear filters** |
| Copilot, no history | Suggested questions for the selected experiment (§9.2) | — |
| Decision log, empty | "No decisions yet. Concluding an experiment records the decision and freezes its memo here." | **Go to experiments** |
| Event explorer, no events | "No events yet. Events arrive once the experiment is running and your app sends exposures." | **View SDK setup** (opens Feature flags) |
| Metrics library, empty | "Metrics appear here once a plan is locked." | — |

---

## 4. Navigation and shell

### 4.1 Routes

The public landing lives at `/`; the product lives under `/app`; the admin console lives under `/admin` (§11). v1 routes redirect, so old links and screenshots keep working.

| Route | Screen |
|---|---|
| `/` | Landing (no sidebar) |
| `/app` | Overview |
| `/app/experiments` | Experiments workspace |
| `/app/experiments/new` | Creation wizard |
| `/app/experiments/:key/:tab?` | Detail; tab ∈ `summary · results · guardrails · segments · second-opinion · decision`. A draft opens the wizard. |
| `/app/experiments/:key/memo` | Decision memo (document view) |
| `/app/copilot` | AI Copilot |
| `/app/playground`, `/app/playground/:key` | Playground setup / run |
| `/app/challenges/:id` | Challenge |
| `/app/flags`, `/app/metrics`, `/app/events`, `/app/offline-online`, `/app/decisions` | Modules |
| `/app/settings` | Settings |
| `/admin`, `/admin/:section` | Admin console |
| v1 `/new`, `/experiments/:key`, `/experiments/:key/results`, `/experiments/:key/memo`, `/offline-online` | Redirect to the v2 equivalent |

### 4.2 Sidebar

```
┌──────────────────────────┐
│ ◧ ExperimentLab      «   │  logo + collapse toggle
│ [Practice workspace ▾]   │  only for visitors: expiry, reset
│                          │
│ WORKSPACE                │  group labels: Small, ink-3, sentence case in markup
│ ▣ Overview               │
│ ⚗ Experiments        12  │  count = visible experiments
│ ⌕ AI Copilot             │
│ ▶ Playground             │
│                          │
│ EXPERIMENTATION          │
│ ⚑ Feature flags          │
│ ∑ Metrics library        │
│ ≡ Event explorer         │
│ ⇄ Offline vs online      │
│                          │
│ DECISIONS                │
│ ✓ Decision log           │
│                          │
│ ⚙ Settings               │  bottom group
│ ? Help              ▸    │  menu: Restart tour · Glossary · Keyboard shortcuts
└──────────────────────────┘
```

- **Active item:** `--accent-soft` background and `--accent` icon and text, plus `aria-current="page"`.
- **Collapsed:** icons only, with labels as tooltips and the item's accessible name.
- **Admin:** the admin console link appears in Settings only when an admin token is set. Hiding it is cosmetic; the server enforces access (§11).
- **Help → Glossary** opens a searchable drawer listing every `glossary.ts` entry.

### 4.3 Header (56px, `--surface`, bottom border)

- **Left:** breadcrumbs (`Experiments › AI onboarding tips › Results`), plus the Simulated tag on experiment pages.
- **Middle/right:** contextual actions for the page. The page's one primary button lives in the page, not the header, so the header holds secondary actions only (e.g. **Share memo link**, **Download .md**).
- **Search (⌘K / Ctrl+K)** jumps to experiments by name, key or hypothesis, and to modules. It searches the list the API already returned; there's no new search endpoint.
- **Theme toggle** (System / Light / Dark) and **Settings** (gear; a dot when an admin token is set).
- **On mobile:** hamburger, page title, overflow menu.

---

## 5. Screens

### 5.1 Landing (`/`, public)

- **Answer:** *what is this, and how do I try it?*
- **Primary button:** **Take the 3-minute tour**

Layout, top to bottom, max width 1120px:
1. A compact header: logo, **Open the app** (secondary), theme toggle.
2. **Hero** (Title size, not oversized):
   - "Know whether your AI feature actually worked."
   - Sub: "ExperimentLab tests AI features on behavior, quality, speed and cost together, with a locked plan, honest statistics and a reviewer that argues against launching."
3. **Three entry cards** (equal width; one column on mobile):

| Card | Copy | Action |
|---|---|---|
| Take the 3-minute tour | "Walk through a real (simulated) experiment: plan, results, trust checks, decision." | **Take the 3-minute tour** (primary) → `/app` + tour |
| Run your own experiment | "Pick a template, set the hidden truth, play the days forward, then decide and see if you were right. No sign-up." | **Open the Playground** (secondary) → creates a visitor workspace, `/app/playground` |
| You're in an experiment right now | "This page will run a live, pre-registered experiment on its visitors, with public results." | Disabled chip: "Starts with the public launch". There's no fake data or fake variant. It becomes live in Phase 6. |

4. **A product screenshot** (light or dark to match the theme). It's a static PNG of the seeded results page, captioned "**Simulated** example".
5. **Four short proof points**, each with an icon and one line: Locked plans, Trust checks, Second opinion, Offline vs online.
6. **Footer:** "Free and open; runs on free tiers. No cookies beyond an anonymous ID."

### 5.2 Overview (`/app`)

- **Answer:** *what needs my attention?*
- **Primary button:** **New experiment** (visitor: **Run your own experiment** → Playground)

```
Overview                                                     [New experiment]
──────────────────────────────────────────────────────────────────────────────
┌ Total ──┐ ┌ Running ┐ ┌ Ready to decide ┐ ┌ Investigate ┐ ┌ Recommended launches ┐
│   12    │ │    4    │ │       3         │ │      1      │ │          2           │
└─────────┘ └─────────┘ └─────────────────┘ └─────────────┘ └──────────────────────┘
Briefing                                              (deterministic · from stats)
  3 experiments are ready to decide; 2 are recommended for launch. One needs
  investigation: the traffic split is off on "Cheaper support model".

Needs your attention                               Recent activity
  ● Cheaper support model   Investigate             Locked  AI review summaries  2h
    Traffic split off: likely a logging bug   →     Started Onboarding tips      1d
  ● AI onboarding tips      Ready to decide         Concluded … (Launch)         2d
    Reached planned sample                     →    Amended  … "added cost limit" 3d
```

- **KPI cards** come from `GET /overview` counts, with no client arithmetic. Each card is a link to Experiments filtered the same way. The cards are neutral, with only a small colored dot on Ready (green) and Investigate (amber).
- **Needs your attention** lists experiments with a reason code mapped to copy: `trust_fail`, `trust_warn`, `invalid`, `error`, `reached_plan`, `stopped_undecided`, `locked_not_started` (older than 7 days). It's ordered by the API.
- **Briefing:** a **deterministic** template filled from the overview counts and attention reasons, labeled "From the stats engine". An AI briefing needs a new multi-experiment analyst job (tools are bound to one experiment, D-033), so v2 doesn't build one (open question 6).
- **Recent activity** comes from `GET /activity`: lock, start, stop, amendment (with reason), conclusion (with decision). Each row has a relative time with the absolute time in a tooltip, and links to its experiment.
- **Removed:** v1's onboarding card.
- **Simulated:** a dataset with any simulated experiment shows a cyan "Includes simulated examples" tag next to the title, and each list row carries its own tag.

### 5.3 Experiments workspace (`/app/experiments`)

- **Answer:** *where does each experiment stand?*
- **Primary button:** **New experiment**

**Toolbar:**
- search (name, hypothesis, key)
- **Status** multi-select (Draft, Locked, Running, Stopped, Concluded)
- **Readiness** (Ready, Collecting, Investigate)
- **Recommendation** (Launch, Iterate, Kill, Keep collecting, Invalid)
- **Primary metric** (from the returned list)
- **Data** (Simulated, Live)
- **Sort:** needs attention (default, API order), newest, progress, name
- a **Table / Grid** toggle

Filter state lives in the URL query (shareable, back-button safe). Every filter acts on the list the API returned.

**Table columns:**

| Column | Content |
|---|---|
| Experiment | Name (Body 500); hypothesis summary underneath (ink-3, one line, truncated with tooltip); Simulated / Amended tags |
| Primary metric | Human label: `label` if set, else v1's `metricName()` rule; ↑/↓ for the good direction |
| Sample | Bar plus "11,800 / 11,140 (106%)". The track spans 0–125% with a **100% marker**. The bar is neutral `--ink-3` and `--accent` once reached; it isn't status-colored, because readiness has its own column. |
| Duration | "Day 9 of ~14", "Ran 5.2 days", "Not started", from the API's `days_running` (the data window the results use). Not computed from `started_at`/`stopped_at`: seeded examples are started at seed time but carry backdated events, so lifecycle times and data duration differ (both honest, both labeled Simulated). |
| Readiness | Dot plus label (§2.3) |
| Guardrails | `✓ 3 held` / `⚠ 1 inconclusive` / `✗ 1 breached` / — (from the new `guardrails` roll-up) |
| Lifecycle | Neutral chip |
| Recommendation | Verdict badge |

- **Grid view:** cards with the same fields stacked; the recommendation sits top-right and readiness bottom-left.
- Mobile always uses cards.
- Rows have no colored backgrounds (v1's green-tinted "reached plan" row is removed). The "Reached planned sample" signal now lives in Readiness.

### 5.4 Experiment detail (`/app/experiments/:key/:tab`)

**Page header:**
- breadcrumbs
- name (Title)
- lifecycle chip, readiness dot, recommendation badge, Simulated tag
- secondary actions: **Amend plan**, **Stop**, **View memo**
- below it, a **tab bar**: Summary · Results · Guardrails · Segments · Second opinion · Decision

Rules:
- Tabs that don't apply are disabled with a reason tooltip, as in v1 (e.g. Results: "Available once the experiment starts").
- **Segments** is hidden when there's no segment data.
- **The page has one primary button**, shown in the header area and chosen by state:

| State | Primary |
|---|---|
| locked | **Start experiment** |
| running/stopped, ready to decide | **Conclude** |
| running, keep collecting | none |
| concluded | **View memo** |

**a. Summary**
- Hypothesis (what / for whom / why), objective (primary metric plus direction), and the variants with split.
- Configuration: alpha, power, MDE, analysis, correction, planned users, estimated days.
- Lifecycle timeline: created → locked → started → stopped → concluded, with dates.
- Recommendation plus the API headline.
- Evidence: the four trust lights.
- **Lock fingerprint** (first 12 characters, a copy button, "hash verified ✓"), and amendments history.
- Offline scores (editable only before start).

**b. Results: metric scorecard** (Statsig-style, all from `ResultsOut`)

```
                     Control → Treatment     Change            Likely range vs 0                     Sig.
Primary
 Purchase rate ↑     4.2% → 5.1%    +0.9 pts (+21%)   |──0────[====●====]──┊MDE──|            ✓ p<0.001
Guardrails
 Response time p95 ↓ 1.20 s → 1.25 s  +45 ms          |────────0─[=●=]──────┃limit|          ✓ held
Secondary (Holm-adjusted)
 Tip clicks ↑        0.31 → 0.33        +0.02 (+6%)   |─────[==0==●==]────────|              — n.s.
                                                                       ▸ expand row for details
```

- Each row's CI bar uses **one shared, labeled axis per section**, so bars compare within a section. It marks **0**, the **MDE** (dashed, primary only) and the **guardrail limit** (solid `--kill` tick, guardrails only).
- **Significance** is shown as an icon plus text (`✓ significant` / `— not significant`) with the p-value (adjusted where relevant) in Small.
- A row expands to show: p and adjusted p, chance it's better, the test used (plain words plus the method in mono), n per arm, the always-valid result for sequential designs, and the metric's event source.
- Above the scorecard: **planned vs observed sample** ("13,600 of 13,020 planned users · 14 days · fixed horizon") and the decision card (verdict answer line, headline, trust chips) carried over from v1 (below).
- **Time series:** a chart of `daily_effects` (the primary metric's effect by exposure-day cohort), shown only when it has ≥ 2 points. Captioned "Effect by day of first exposure", and "Simulated" when relevant. There's no cumulative or invented series.
- The four-dimension scorecard (behavior, quality, latency, cost) groups rows by dimension, with a dimension label column on desktop. Heavy users, novelty detail and data tiles go in **Show all details**.

v1's decision card and its content rules are unchanged:

#### Carried over from v1 (content rules unchanged; v2 layout follows)

**a. Decision card** (top, full width)

```
[🚀 Launch]                                                         [Simulated]
Launch it.
Treatment won on the primary metric and every guardrail held.       ← API headline
──────────────────────────────────────────────────────────────────────────────
✓ Traffic split ?   ✓ Early peeking ?   ✓ Novelty ?   ✓ Enough data ?
13,600 of 13,020 planned users · 14 days · fixed horizon ?
```

The badge shows the verdict vocabulary. The answer line in Display size is plain English:

| Verdict | Badge | Answer line |
|---|---|---|
| `ship` | 🚀 Launch | "Launch it." |
| `tradeoff` | ↻ Iterate | "Promising, but there's a tradeoff." |
| `inconclusive` | ↻ Iterate | "No clear winner. Rework and retest." |
| `dont_ship` | ✗ Kill | "Don't launch this." |
| `keep_running` | ◷ Keep collecting | "Wait for more data." |
| `invalid` | ✗ Invalid | "Don't trust this yet." |
| `not_started` | — Not started | "No data yet." |
| `error` | ✗ Error | "We couldn't compute a result." |

The sentence under it is the API's `headline`, unchanged.

The four **trust chips** each show an icon, a name and a state word. They map existing checks, and each has a glossary `?`. Clicking a chip scrolls to its full explanation in details.

| Chip | Check | pass / warn / fail / insufficient |
|---|---|---|
| Traffic split | `srm` | "As planned" / "Slightly off" / "Off: likely a bug" / "Too early" |
| Early peeking | `peeking` | "No risky looks" / "Some early looks" / "Many early looks" / — |
| Novelty | `novelty` | "Stable over time" / "Shrinking a little" / "Fading" / "Too early" |
| Enough data | `power` | "Enough data" / "Borderline" / "Not enough" / "Too early" |

Below the card, at most two nudges show: trust fail/warn first, then `results.collecting_*`, then `results.amended`.

**b. Primary metric**

```
Purchases   +1.8 pts   (+21%)
likely between +0.6 and +3.0 pts ?          4.2% → 5.1%
 ├──────────┼───────────●──────────┼──────────┤
 0 (no change)     target +2.0 pts
                                               ▸ Show details
```

- The headline is the diff with relative lift, the range in words, and control → treatment.
- The interval chart has only three marks: the point and range, a **0 / no change** line, and a **target lift (MDE)** line. The caption says "The bar shows where the true effect probably is. Fully right of 0 means a real improvement."
- **Show details** reveals:
  - p-value (and adjusted, if any)
  - chance it's better (Bayesian)
  - the test used, in plain words with the method name in mono
  - sample sizes per arm
  - the always-valid result for sequential designs

**c. Guardrails:** a checklist, one row per guardrail, with icon, plain sentence and limit:

> ✓ **Response time (p95)** rose 45 ms; the limit is 300 ms. Worst case +64 ms, still within the limit.
> ⚠ **Cost per response** rose $0.0003; the limit is $0.002. Not enough data yet to rule out going over.
> ✗ **Answer quality** dropped 0.04; the limit is 0.02. This guardrail failed.

Each row shows the existing mini interval bar (limit tick in red) at the right. **Show details** shows the existing table.

**d. Second opinion** (the analyst, `aria-label` kept as "Skeptic analyst" so tests and links still work)

- **Header:** "Second opinion". **Sub:** "A reviewer that argues against launching. It reads only computed stats, and every number it writes is checked." **Run / Run again** is a secondary button.
- **Verification badge:** ✓ **All {n} numbers verified** (`n` = `trace.attempts[-1].n_numbers`; "after one retry" if `attempts > 1`), or ✗ **Failed number checks** (flagged).
- A **disagreement callout** (`results.disagree`) appears above the claims when the analyst verdict ≠ stats verdict label. It has a neutral border and an iterate-amber left rule.
- **Claims** are a numbered list, grouped "From the plan" (pre-registered) and "Exploratory" (`?` exploratory). After each claim come small **evidence chips**:
  - each chip shows the cited value (e.g. `0.47`)
  - on hover or focus it shows a tip with "{value} · from {tool} → {path}"
  - unresolved evidence shows as a struck chip "not found"
- Then **Tradeoffs**, **Risks**, **What would change the decision**, each as a short list with chips.
- **Footer:** "Reviewed by Groq · `gpt-oss-120b` · Nov 26, 14:02 UTC", Small. For simulated data: "Reviewing **simulated** data" (the analyst also says so itself, D-036).
- The deterministic Keep-collecting rule shows "Decided by a rule (no AI): not enough data yet" in place of the provider (keeps D-042 behavior).
- **Style:** no chat bubbles, avatars, sparkles or gradients. It's a review document.

**e. Decide**

**Conclude** opens a dialog:
- the reviewer's verdict preselected and labeled "(reviewer's recommendation)"
- radio options Launch / Iterate / Kill, each with an icon
- **Why?** (required, as the API requires): "One or two sentences for the memo, e.g. *Clear win, guardrails held, cost increase acceptable.*"
- **Decided by** (required)
- the `conclude.override` nudge when overriding
- the `conclude.simulated` nudge when simulated

The confirm button is **Conclude: {decision}**. On success it goes to the memo. If the experiment is running, the dialog adds "This also stops the experiment."

**Show all details** (one disclosure at the bottom) holds the existing deeper cards, restyled but with no content removed:
- four-dimension scorecard
- full trust explanations (including heavy users and the novelty daily chart)
- segments (with the exploratory note)
- offline vs online for this experiment
- data tiles

All `aria-label`s stay so tests and deep links keep working.


**v2 layout of the carried-over parts:**
- **c. Guardrails tab:** one row per guardrail, each with threshold, observed change and worst case. A status chip reads **Held / Breached / Inconclusive**: pass is "held", fail is "breached", and insufficient or "can't rule out" is "inconclusive". **Why it matters** is a one-line explanation per metric kind (latency: "Users notice slow tails"; cost: "Every response costs money at scale"; quality: "Worse answers erode trust"), from `copy/guardrails.ts`.
- **Segments tab:** v1's segment tables, under an **Exploratory** tag and a persistent warning: "Testing many segments finds flukes. These are BH-adjusted leads to retest, not reasons to launch." (D-038).
- **d. Second opinion tab:** v1's design, made more prominent. A summary card (verdict, "All N numbers verified" badge, the disagreement callout) also appears at the top of **Results**, linking to the tab.
- **e. Decision tab:** one page that gathers:
  - the recommendation (stats)
  - the reviewer's verdict
  - **evidence** (trust lights, guardrails)
  - **limitations and risks** (the reviewer's risks, plus failed/warn checks)
  - **next steps** (the reviewer's "what would change the decision")
  - the **human decision** form (v1's Conclude dialog becomes an inline form; the confirm dialog stays)
  - once concluded, the frozen memo summary with fingerprint and date
  - Primary: **Conclude: {decision}**

### 5.5 Creation wizard (`/app/experiments/new`; also any draft)

Six steps. A progress stepper sits on top (`1 Problem · 2 Variants · 3 Metrics · 4 Sizing · 5 Review · 6 Second opinion & lock`), with the sticky **plan box** from step 4.

| Step | Fields (helper text carried over from v1, git `bb0a9d4:docs/design.md` §5.2) | Validation |
|---|---|---|
| 1 Problem and hypothesis | Name; **What will change?** **For whom?** **Why?** (joined into `hypothesis` as in v1); Simulated checkbox (forced on and disabled for visitors) | Inline, on blur; required fields |
| 2 Control and treatment | Variant names and splits (%), with control first | Splits sum to 100% (`studio.only_one_variant_weight`) |
| 3 Primary metric and guardrails | Primary metric: name, **display label (optional)**, kind (radio cards), direction, event source disclosure. Guardrails: **suggested chips** (Response time p95, Cost per response, Answer quality), each as a sentence row. Secondary metrics under "Also watch (optional)". | `studio.no_guardrails` nudge |
| 4 Sizing (Advanced disclosure, defaults marked **Recommended**) | Today's rate / typical spread, smallest lift worth detecting (live `baseline → target`), users per day. Advanced: alpha 5%, power 80%, analysis fixed horizon, correction Holm, decision rule (generated), key | `designer.*` nudges |
| 5 Review | Plain-English plan summary ("We'll show **50%** of users the **treatment** and measure **purchased**. We need **~7,700 users**, about **8 days** at 1,000 a day…") plus the plan sheet with **Edit** per section. Sample size, duration, traffic and stopping criteria all come from `POST /plan` ("Stop when ~7,700 users are reached, about 8 days; read once at the end"). | 422 errors mapped to steps |
| 6 Second opinion and lock | Design critique (existing job) with its verification badge, then **Lock plan** with the v1 confirmation and fingerprint | — |

Rules:
- Leaving step 3 saves the draft, as in v1.
- **AI suggestions:** v2 suggests hypotheses and metrics **deterministically** from the templates and the guardrail chips, and nothing is applied without a click. An LLM hypothesis suggester would be a new prompt, eval and quota use, so v2 doesn't build one (open question 6).
- **Visitors:** the wizard adds **step 4b "Hidden truth"** (§8.2), so the experiment has data to play. Its default is "Surprise me": a seeded random truth that stays hidden until the reveal.

### 5.6 Decision memo (`/app/experiments/:key/memo`)

Unchanged from v1, restyled with v2 tokens:

- **Answer:** *what did we decide and why?*
- **Primary button:** **Download .md**. **Print** is secondary.
- **Document view:**
  - reading column ~68ch, Body size, generous line height
  - the header block shows the experiment name, **Simulated** (if any), and the decision badge
  - concluded memos also show **Frozen** with a lock icon, the fingerprint (first 12 characters, full value in the tip, `?` lock_hash) and the decision date
- **Print CSS (`@media print`):**
  - header, nav, buttons and nudges hidden
  - black on white, no backgrounds
  - links show their URL
  - page breaks avoid splitting tables
  - **Simulated** prints as a bordered text label at the top of every page (`position: fixed` in print)
- **Mobile:** single column, tables scroll inside their own container.


### 5.7 Offline vs online (`/app/offline-online`)

- **Answer:** *do our offline evals predict what real users do?*
- **Primary button:** none (read-only)

1. **Explainer strip:** "Offline evals score a model on a test set before launch. Online results are what users actually did. When they disagree, trust the users, and question the eval." `?` offline_eval.
2. **Headline sentence:** "Across **{n}** comparisons, offline evals called the direction right **{sign_agreement_rate}** of the time", plus the correlation sentence when present. If `calibration.n < 5` there's **no correlation**; show direction agreement plus the `offline.few` nudge.
3. **Scatter:** offline change vs real lift. Kept from v1, with ● agree / ✕ disagree shapes.
4. **Comparison table**, one row per experiment × variant:
   - eval name and offline change
   - online primary lift with its likely range
   - online **quality / latency / cost** changes (from that experiment's existing four-dimension scorecard)
   - a **Translated?** column: ✓ / ✗ "Offline gain didn't show up" / — no data, from the new `translated` field (§10)
   - rows that didn't translate are sorted first and marked with an icon (no row fill)
5. **Methodology** (disclosure):
   - what's compared: the primary-metric delta vs the eval delta
   - how agreement is defined
   - why correlation needs ≥ 5 comparisons
   - which `stats.offline_online` function produced the numbers
6. **Missing data:** experiments excluded and why ("no offline scores", "not started", "results can't be computed"), from the API.

### 5.8 Feature flags, Metrics library, Event explorer, Decision log

All four are read-only list screens with search and filters over API data. None has a primary button. Each has a one-line explainer under the title.

| Screen | Explainer | Columns / content | Source |
|---|---|---|---|
| **Feature flags** | "Each experiment is a flag: who gets which variant, decided by a deterministic hash." | Flag key, serving state (Serving = running; Not serving otherwise), variant split bar with %, salt (masked, reveal button), last change; row expand shows an SDK snippet (`assign`/`expose`) | `GET /flags` |
| **Metrics library** | "Every metric from a locked plan, and where it's used." | Name (label), key (mono), kind, good direction, event source, used in (experiment chips with role: primary / guardrail / secondary) | `GET /metrics` |
| **Event explorer** | "Raw events as they arrived. Use it to check your app is logging what you think." | Experiment picker; type/name filters; table: received, type, unit (first 8 characters), variant, segment, name, value, latency, cost, quality; cursor pagination; Simulated tag per experiment | `GET /experiments/{key}/events`; playground: generated (§8.3) |
| **Decision log** | "Every concluded experiment, what was decided and why. Memos are frozen." | Date, experiment, human decision, stats recommendation, reviewer verdict, **Override** tag when they differ, decided by, fingerprint, link to memo | `GET /decisions` |

### 5.9 Settings (`/app/settings`)

- **Theme:** System / Light / Dark.
- **Admin token** (owner): paste, clear, and "Open admin console".
- **Practice workspace** (visitor): created and expires times, experiment count n / 5, AI answers left today, and **Start a new practice workspace** (issues a new token; the old workspace expires on schedule).
- **Help:** restart tour, open glossary.

---

## 6. Error and system states

v1's error copy stays:

| Case | Copy | Next step |
|---|---|---|
| Network / API down | "Can't reach the ExperimentLab server." | "Check it's running (`uvicorn …`) or wait for it to wake up." **Try again** |
| 401/403 on write | "This needs the admin token." | **Set admin token** opens the Admin dialog |
| 404 | "We couldn't find experiment *{key}*." | **Back to experiments** |
| 409 (e.g. already locked) | The API's message | **Reload** |
| 422 | Field-level messages placed on the fields and step | — |
| 429 / analyst quota | "The AI reviewer is out of free quota for today. Stats results are unaffected." | Try later |

---


v2 changes and additions:

| Case | Copy | Next step |
|---|---|---|
| Network / API down, **on localhost** | "Can't reach the ExperimentLab server." | The start command (with `--reload`), **Retry**, **Check API status**. The command shows only for a local API URL. |
| Network / API down, deployed | "Can't reach the ExperimentLab server." | "It may be waking up; free-tier servers sleep when idle." **Retry**, **Check API status** |
| **Stale API** (local): `/health` reports no `api_revision`, or one below the dashboard's `REQUIRED_API_REVISION` | Banner: "Your API is running old code. Restart it." with the exact restart command and **Check again**. A page whose route is missing says "Couldn't load {page}. The API answered “Not Found” for `GET /path`." | **Retry**, **Check API status** (dialog: address, status, version, revision) |
| 404 on a list page, API current | "Couldn't load {page}. The API answered “Not Found” for `GET /path`. The API may be running an older version…" | **Retry**, **Check API status** (never "Back to experiments") |
| No answer in 10 s | "Couldn't load {page}. The server didn't answer within 10 seconds…" | **Retry**, **Check API status** |
| Slow first response (> 4s) | "Waking up the server (~30s). Free-tier servers sleep when idle." The skeleton stays visible. | — |
| 401/403 on a visitor write | "Your practice workspace has expired." | **Start a new practice workspace** |
| 404 on another visitor's experiment | Same as any 404 (existence is never revealed) | **Back to experiments** |
| 429 sandbox limit | `sandbox.limit` nudge | — |
| 429 AI quota | `copilot.quota` | Try tomorrow; cached answers remain |

Loading states are skeletons shaped like the final layout, everywhere, including KPI cards, scorecard rows and table rows.

---

## 7. Visitor sandboxes

**Status (2026-11-29): §7.1 to §7.3 built ahead of Part 3 at the user's request, as sandbox mode (D-050). The route is `POST /visitor`. §7.4 (purge) is still Part 3, and the AI reviewer and Conclude stay owner-only until Part 4's quotas.**

### 7.1 Model (migration 006)

- `workspaces(id, kind 'owner'|'visitor', token_sha256, created_at, expires_at)`. One `owner` row is created by the migration. Visitors get `expires_at = created_at + 24h`.
- `experiments.workspace_id` references `workspaces`, with existing rows going to owner. This is an `ALTER TABLE … ADD COLUMN … DEFAULT`, not a row update, so the immutability triggers are untouched.
- A trigger forces `is_simulated = true` on every visitor-workspace experiment (rule 5, enforced where the data is stored).
- `events_guard_insert` additionally **rejects ingest events for visitor experiments**, so real traffic can't land in a sandbox. Sandbox data is only ever generated (§8).
- Visitor experiment keys are namespaced server-side (`v{8 hex of workspace}-{slug}`), so they never collide with or reveal owner keys.

### 7.2 Identity and authorization

- `POST /visitor` returns a fresh random 256-bit token (shown once; only its SHA-256 is stored). The browser keeps it in `localStorage` and sends `Authorization: Visitor <token>`. There's no login, cookie, email or IP stored.
- A single dependency resolves the **actor**: `owner` (admin bearer token), `visitor(workspace)` (valid, unexpired visitor token) or `anonymous`.

| Resource | Owner | Visitor | Anonymous |
|---|---|---|---|
| Owner-workspace experiments (incl. seeded examples) | read/write | **read-only** | read |
| Own sandbox experiments | — | read/write | — (404) |
| Another visitor's sandbox | read (admin) | **404** | 404 |
| Copilot / analyst runs | yes (owner quota) | own experiments and seeded examples (visitor quota) | no |
| `/admin/*` | yes | 401 | 401 |

- Lists (`/experiments`, `/overview`, `/activity`, `/decisions`, `/metrics`, `/flags`, `/offline-online`) are filtered by the actor **in SQL**, never in the UI.
- Writes by visitors are limited to their own workspace's experiments. A visitor creating an experiment goes into their workspace; they can't write to the owner workspace.
- **Tests:** a matrix test runs every endpoint × actor (owner, visitor A, visitor B, expired visitor, anonymous) and asserts the table above, including that visitor B gets 404 on A's keys and that list responses for B contain none of A's rows.

### 7.3 Limits

- Max **5 experiments** per visitor workspace (checked in the store and enforced by a DB trigger).
- `POST /visitor` is rate-limited in memory per client address, e.g. 10/hour. The address is held in process memory only, never stored or logged.
- AI calls follow the quotas in §9.4.

### 7.4 Purge after 24h (needs approval: it relaxes D-010 for sandbox rows only)

- Expired visitor workspaces must be deleted, but locked pre-registrations, lifecycle, analyst runs and memos refuse deletes.
- The proposal is one SQL function, `purge_expired_sandboxes()`. It sets a transaction-local flag, and the delete-guard triggers allow a delete **only if** that flag is set **and** the row's experiment belongs to a visitor workspace whose `expires_at < now()`. Owner rows stay undeletable even with the flag set (tested), and normal application paths never set it.
- Purge runs at API startup and opportunistically on `POST /visitor` (at most once per 10 minutes), because the free tier has no cron. Tests cover: expired sandbox purged completely; unexpired sandbox untouched; owner rows untouched with the flag forced on; flag without purge function has no effect on owner rows.

---

## 8. Playground

**Status (2026-11-30): built first, at the user's request, as three sealed scenarios (D-058)** rather than templates plus a truth panel: *The early winner* (peeking), *The hidden cost* (guardrails) and *The real win* (power). §8.3 (same pipeline, events generated on demand, Postgres parity), §8.4 (playback, speed, decide any day), §8.5 (reveal, grading, what was caught) are built; the template builder, the truth panel and challenges (§8.6) are not. Routes: `/app/playground`, `/app/playground/:id`, `/app/playground/:id/reveal`; API `GET /playground/scenarios`, `POST /playground/runs`, `GET /playground/runs/{id}`, `GET …/days/{day}`, `POST …/explain`, `POST …/decision`, `GET …/reveal`. §7.4 (purge) is built (D-059).

### 8.1 Templates (`api/simulator/templates.py`, served by `GET /playground/templates`)

| Template | Primary | Guardrails | Story |
|---|---|---|---|
| **AI review summaries** | Purchase rate ↑ (baseline 4%, MDE 0.6 pts) | Response time p95, cost per page view | An AI summary of reviews on product pages |
| **Cheaper support model** | Cost per conversation ↓ | Resolution rate, answer quality | Switching the support bot to a smaller model |
| **AI onboarding tips** | Activation rate ↑ (baseline 30%, MDE 3 pts) | Response time p95, cost per tip | AI-written tips for new users |
| **Blank** | — | — | Opens the wizard with the hidden-truth step |

Picking a template creates a **pre-filled draft** in the visitor's workspace. The visitor can edit it, and must still lock it. That's the real lock and hash flow, and it teaches the habit.

### 8.2 Hidden truth panel

| Control | Values | Meaning (relative to the plan, so it works for any template) |
|---|---|---|
| True effect | None / Small / Large | 0 / 0.5 × MDE (real but below what you said is worth it) / 1.5 × MDE |
| Guardrail damage | None / Cost up / Latency up / Quality down | Chosen guardrail worsens by 1.5 × its limit |
| Users per day | 200 – 5,000 (slider) | Arrival rate |
| SRM logging bug | on/off | 8% of treatment exposures are dropped |
| Novelty effect | on/off | Effect starts at 3 × true and decays to true over ~5 days |
| Peek every day | on/off | A look is recorded on each day before the planned horizon |
| Seed | Auto (shown) / editable | Same seed, same data |

- The truth is **sealed**: it's stored in `playground_runs` (with the seed and template), never returned by any endpoint before conclusion, and never visible to the analyst. The `ToolContext` doesn't load it, and a test asserts it can't be found in any tool output.
- The panel shows the visitor's own choices until they press **Start**; after that it collapses to "Hidden truth locked. Revealed when you conclude."

### 8.3 Simulator and the pipeline

- **`api/simulator`** is pure and seeded (NumPy `Generator(PCG64(seed))`). It takes `(pre-registration, variants, salt, truth, seed, n_days)` and returns events. Variants come from the **real** `assignment.assign`, and metrics are generated by kind:
  - proportion: Bernoulli at the baseline or treated rate
  - mean: a gamma with the plan's spread
  - ratio: per-request fields
  - quantile: lognormal latency
- **Events are generated on demand, never stored.** For each request, the API builds an **in-memory DuckDB** holding the same tables the analytics layer reads (`experiments`, `variants`, `experiment_lifecycle`, `events`, `result_views`), on a **virtual clock** (day 0 = start). It then runs the **unchanged** `analytics` aggregation and `results` assembly, cut at the day cursor.
- `results` assembly gains an explicit `as_of` time. It already reads looks from `result_views`; in the playground those rows are the simulated daily looks.
- **What's real:** assignment, pre-registration, lock and hash, lifecycle, aggregation SQL, stats engine, trust checks, decision rule, analyst, memo.
- **What's skipped:** the Worker and the Postgres event triggers. A **parity test** inserts one generated dataset through the real Postgres path (triggers included) and asserts identical `ResultsOut`.
- **Determinism test:** same seed and truth give byte-identical results. Different seeds give different data.

### 8.4 Playback

- A day scrubber (0 … planned days + 50%), **Play/Pause** (one day per 1.2 s; it steps without animation under reduced motion) and ← → keys.
- Each step calls `GET /playground/{key}/results?day=d`. Results, trust lights and nudges update from the API.
- **Conclude** is available at any day. The frozen memo records the day concluded and is labeled "**Simulated** · Playground".

### 8.5 Reveal (`GET /playground/{key}/reveal`, only once concluded)

```
Hidden truth                          Your decision           ExperimentLab's verdict
True effect +1.5 × MDE (+0.9 pts)     Launch                  Launch
No guardrail damage                   ✓ Correct
──────────────────────────────────────────────────────────────────────────────
You looked every day. A naive test that stopped at the first p < 0.05 would
have stopped on day 3 and called it a Launch, with an effect 2.4 × the truth.
```

- **Grading** lives in `api/simulator/grading.py` (a pure rule with tests). It returns `correct` / `acceptable` / `wrong` with a reason:

| Truth | Best | Acceptable |
|---|---|---|
| Large, no damage, no SRM bug | Launch | — |
| Large, with guardrail damage | Iterate | Kill |
| Small (below MDE) | Iterate | Kill |
| None | Kill | Iterate |
| SRM bug on (any effect) | Iterate (fix logging, rerun) | Kill |

- **Naive counterfactual:** a new pure function in `stats` (e.g. `stats.trust.naive_peeking_stop`, written test-first). Given daily cumulative sufficient statistics and alpha, it returns the first day a naive fixed-horizon test hits significance, the verdict it would have given, and its estimate. It's shown only when "peek every day" was on.

### 8.6 Challenges (`/app/challenges/:id`)

| # | Title | Setup (fixed seed, seeded read-only experiments) | ExperimentLab's verdict |
|---|---|---|---|
| 1 | Spot the fake win | Novelty plus daily peeking; shown on day 4 with a significant-looking lift; true effect none | Not Launch (novelty and peeking flags) |
| 2 | Find the logging bug | SRM bug; lift looks positive | Invalid: fix logging |
| 3 | Should this ship? | Large primary win, cost guardrail breached | Iterate |

Flow:
1. The user sees the results page at the fixed day.
2. They pick Launch / Iterate / Kill plus an optional reason chip, **before** anything else is revealed. This is the primary button.
3. They see ExperimentLab's verdict, the trust evidence, the hidden truth and a score. The score is stored in `localStorage` only.

The challenges are seeded by `scripts/seed_demo` as owner-workspace simulated experiments with a `playground_runs` row, and their events are generated on demand.

---

## 9. AI Copilot (`/app/copilot`)

### 9.1 Layout

```
┌ History ─────────┐ ┌ Context: [AI onboarding tips ▾]  Simulated ───────────────────┐
│ Today            │ │ Suggested                                                      │
│ · Is the lift    │ │  [Is the lift real or novelty?] [Did any guardrail come close?]│
│   real?    ✓     │ │  [What would change the decision?] [Why is it Iterate?]        │
│ · Why Iterate? ✓ │ │ ────────────────────────────────────────────────────────────── │
│ Yesterday        │ │ Q  Is the lift real or novelty?                                │
│ · …              │ │ ✓ Verified · all 6 numbers checked · Groq gpt-oss-120b         │
│                  │ │ Answer   The effect is stable across exposure days…            │
│                  │ │ Findings 1. Novelty check passes (p = 0.41) [0.41]             │
│                  │ │          2. …                                                  │
│                  │ │ Recommended  → Open Guardrails tab   → Run full second opinion │
│                  │ │ References   AI onboarding tips · get_results · novelty_check  │
│                  │ │ [Ask a question about this experiment…               ] [Ask]   │
└──────────────────┘ └────────────────────────────────────────────────────────────────┘
```

- **Primary button:** **Ask**.
- It's a review workspace, not a chat: no bubbles or avatars. Each answer is a structured card with the badge, answer, findings with **evidence chips** (as in Second opinion), **recommended actions** and **references**.

### 9.2 Behavior

- **The new analyst job `question`** takes one experiment (the context picker), the user's question wrapped in `untrusted_user_text`, the same read-only tools, the same number trace (`trace.py`) and rails (`rails.py`), and regenerate-once-then-flag.
- **Output schema:** `answer`, `findings[] {text, evidence[]}`, `actions[]` from a **fixed enum** (`open_tab:{summary|results|guardrails|segments|second-opinion|decision}`, `run_second_opinion`, `keep_collecting`, `open_offline_online`), and `references` (tool names). The model can't invent links.
- **Badges:** "Verified · all N numbers checked" or "Failed checks · kept out of decisions". If a needed number isn't available from a tool, the answer says so (rail).
- **Suggested questions** are a fixed list chosen by experiment state, in `copy/copilot.ts`.
- **One experiment per question:** tools are bound to one experiment (D-033). Cross-experiment questions get a polite "Pick one experiment" state.
- **Eval:** add `question` scenarios to `analyst/eval` (SIMULATED), with **new held-out ones** (D-043 rule: a new prompt needs new held-out scenarios). There are still no live LLM calls in tests.

### 9.3 History and cache

- `copilot_threads(id, workspace_id, experiment_id, created_at)`. Analyst runs gain nullable `thread_id` and `question` columns. Everything is append-only, as before.
- **Cache:** a repeated `(experiment, normalized question, data fingerprint)` returns the stored run, marked "Saved answer from {time}". The data fingerprint is the pre-registration hash plus the amendments head plus the event count and the latest `received_at` (playground: seed plus day).

### 9.4 Quotas (all analyst jobs: question, critique, analysis)

| Actor | Live runs per UTC day |
|---|---|
| Visitor workspace | 3 |
| All visitors combined | 6 (protects the ~10/day Groq budget) |
| Owner | No per-workspace cap (bounded by provider limits) |

- Usage lives in an `analyst_usage(day, workspace_id, count)` table. Cached answers are free.
- When the budget is used, or both providers are rate-limited, the answer is a 429 with the `copilot.quota` state.
- **Conclude without a review:** today, Conclude runs an analysis if none exists. For visitors out of quota, Conclude proceeds **without** a reviewer, and the memo says exactly "No second opinion: AI quota reached". This is a small change to the conclude contract (open question 4).

---

## 10. API additions (all additive; existing shapes unchanged)

| Endpoint / field | Notes |
|---|---|
| `ExperimentSummary`: `started_at`, `stopped_at`, `readiness`, `guardrails {held, breached, inconclusive}`, `primary_metric.label`, `workspace` (`owner`/`sandbox`) | `readiness` and the roll-ups use `app.results.worst_status`-style ranking, with no new statistics |
| `Metric.label?` | Optional, ≤ 60 characters. **Left out of the canonical form when unset**; a regression test pins the seeded hashes. In the analyst, it's user text, so it goes in `untrusted_user_text` envelopes. |
| `GET /overview` | Counts, attention list with reason codes, deterministic briefing fields |
| `GET /activity?limit` | Lock / start / stop / amend / conclude, newest first |
| `GET /flags`, `GET /metrics`, `GET /decisions` | Read-only, filtered by actor |
| `GET /experiments/{key}/events?type&name&cursor&limit` | Real (non-simulated) experiments are owner-only; simulated experiments are readable; playground events are generated |
| `CalibrationRow`: `online_ci_low/high`, `translated`, `dimensions` | `translated` = offline improved and online direction agrees with a significant online result; rule in `app/results.py`, tested |
| `POST /visitor` | §7.2 |
| `GET /playground/templates`, `POST /playground` (template → draft), `PUT /playground/{key}/truth` (before start), `GET /playground/{key}/results?day`, `GET /playground/{key}/events?day`, `POST /playground/{key}/conclude {day, …}`, `GET /playground/{key}/reveal` | §8 |
| `POST /experiments/{key}/analyst/question`, `GET /copilot/threads`, `GET /copilot/threads/{id}` | §9 |
| `GET /admin/health`, `/admin/reports/{calibration\|analyst-eval}`, `/admin/traces`, `/admin/traces/{id}`, `/admin/logs` | §11 |
| Visitor actor on existing write endpoints | Create, update draft, lock, amend, start, stop, conclude, offline evals, critique and analysis, all scoped to their workspace |

---

## 11. Admin console (`/admin`)

- **A separate shell:** same tokens, a minimal sidebar (Health · Calibration · Analyst eval · AI traces · Logs) and a clear "Admin" chip in the header.
- **Every `/admin/*` endpoint requires the admin bearer token** (`require_admin`). Visitor tokens get 401. The UI route asks for a token first, but that's convenience; the server is the gate. Tests: every admin endpoint × {none, visitor, wrong token} gets 401, and admin gets 200.

| Section | Content |
|---|---|
| Health | DB reachable, migration version, providers configured (names only, never keys), today's analyst usage vs budget, sandbox counts, last purge time, API version and uptime |
| Calibration | `docs/calibration.md`, rendered (A/A, coverage, power results) |
| Analyst eval | `docs/analyst-eval.md`, rendered (per-provider columns, held-out set) |
| AI traces | Every analyst run across workspaces: time, job, experiment, provider/model, attempts, numbers checked, flagged; the detail view shows tool calls and the trace report |
| Logs | An in-memory ring buffer of the last 500 requests: time, method, **route template** (not the raw path), status, duration. No query strings, headers, bodies, tokens or addresses. It's lost on restart, and the UI says so. |

- The Markdown reports are packaged with the API (read from `docs/` at startup). If they're missing, the section shows "Report not bundled with this build".
- Visitor questions appear in traces. The landing footer and Copilot say: "Questions you ask the AI may be reviewed to improve quality. Don't include personal information."

---

## 12. One primary button: summary

| Screen | Primary |
|---|---|
| Landing | Take the 3-minute tour |
| Overview | New experiment (visitor: Run your own experiment) |
| Experiments | New experiment |
| Wizard steps 1–5 | Next |
| Wizard step 6 | Lock plan |
| Detail (locked) | Start experiment |
| Detail (ready to decide) | Conclude |
| Detail (collecting) | — |
| Detail (concluded) | View memo |
| Decision tab | Conclude: {decision} |
| Memo | Download .md |
| Playground setup | Start |
| Playground run | Conclude (once at least 1 day is played) |
| Reveal | Try another |
| Challenge | Lock in my decision |
| Copilot | Ask |
| Offline vs online, Flags, Metrics, Events, Decision log, Settings, Admin | — |
| Dialogs | Their confirm action |

---

## 13. Build plan

**Phase placement (CLAUDE.md rule 6):** the proposal is a new **Phase 5.5: Product experience (design v2)** in `docs/spec.md`, before Phase 6, with the parts below as its exit criteria. The landing page moves forward from Phase 6 without the live experiment; Phase 6 keeps the live experiment, the deploy and the public results page.

**Every part ends with:**
- the full suite passing: `uv run pytest -m "slow or not slow"`, `sdk: npm run check`, `ingest: npm run check`, `web: npm run check && npm run e2e`
- screenshots in light and dark (`docs/screenshots/v2-*`)
- a self-review against the brief, recorded in the commit message
- decisions logged
- a commit

| Part | Scope | Backend | Key tests | Decisions |
|---|---|---|---|---|
| **1** ✓ | Tokens v2, Lucide, sidebar shell and header, ⌘K search, routes plus v1 redirects, landing, Overview | `GET /overview`, `GET /activity`, summary fields (`readiness`, `guardrails`, `started_at`/`stopped_at`) | Contrast over all pairs; overview counts and reason codes (pytest); sidebar keyboard and collapse; redirects; one primary per screen | D-046 (phase), D-047 (design system), D-048 (navigation, readiness) |
| **2** | Experiments workspace (filters, sort, table/grid), detail tabs, scorecard, guardrails, segments, second opinion, decision tab | `Metric.label` (hash-stable) | Every filter against fixture data; hash regression for seeded plans; scorecard renders only API numbers; disagreement callout | D-049 (metric label) |
| **3** | Wizard (6 steps), visitor sandboxes, Playground (templates, truth, playback, reveal), challenges | Migration 006, actor auth, limits, purge; `api/simulator`, grading, `stats` naive-peeking function (test-first), playground endpoints, `as_of` in results | Authorization matrix; purge scope; simulator determinism and Postgres parity; grading table; naive-stop reference values; sealed-truth test | D-050 (sandboxes and purge), D-051 (simulator, on-demand events) |
| **4** | Offline vs online workspace, Copilot, Feature flags, Metrics library, Event explorer, Decision log, guided tour, admin console | `question` job plus eval scenarios (incl. new held-out), threads, cache, quotas; module read APIs; `/admin/*`; log ring buffer | Analyst question job with scripted replies (trace, rails, flag); quota and cache; admin 401 matrix; event privacy; tour progress; `translated` rule | D-052 (Copilot), D-053 (module APIs, event privacy), D-054 (admin), D-055 (out of scope: Reports, Integrations, AI briefing, AI hypothesis suggestions) |
| **5** | Responsive and a11y pass (tablet and phone for Overview, Results, Memo), reduced-motion, keyboard-only Playwright, full regression, final screenshots, CLAUDE.md status update | — | Playwright at 390/834/1280 widths; axe-core checks in Playwright (`@axe-core/playwright`, MPL-2.0, free) | — |

**Part 1 status (2026-11-29): built.** Shipped as specified, with these notes: the sidebar shows only Overview, Experiments and Offline vs online until later parts add modules; Help holds "How this works" and the Glossary until the tour (Part 4); the Experiments list keeps v1's grouped table (it gains `?status=`, `?readiness=` and `?verdict=` filters for the KPI links) and its green-tinted "reached plan" rows until Part 2 rebuilds it; the Simulated tag has a compact size for dense lists.

**Part 3 wizard requirements (user report, 2026-11-29), in addition to §5 and §7:**
1. **Write access is checked up front, never at the last step.** With no admin token and no sandbox, "New experiment" opens a choice first: **Try it in a sandbox (no setup)** or **Add admin token**. Nobody fills in three steps and then fails.
2. **Visitors never need an admin token.** The sandbox flow saves to the visitor's own sandbox with no token.
3. **Error copy:** replace the raw "write access is not configured" (503) and "missing or invalid admin token" (401) messages with "You can't save yet. Add your admin token in Settings, or try the sandbox." plus an **Open Settings** button (and the sandbox entry). The API codes and messages stay the same; only the dashboard copy changes.
4. **No lost work:** the wizard keeps a draft in `localStorage` as the user types. It is restored after an error or reload and cleared after a successful save.
Tests: Playwright for a no-token user (choice shown before step 1, the sandbox path saves with no token); component tests for the copy, the Open Settings button, and draft restore after a failed save.

**Landing in Part 1:** "every visible button works", so in Part 1 the landing shows only working entries: **Explore the simulated examples** in place of the tour. The Playground card appears in Part 3, and the tour card in Part 4.

**New dependencies (all free, no accounts):** `lucide-react` (ISC) and `@axe-core/playwright` (MPL-2.0, dev only). No new services.

---

## 14. Open questions for approval

1. **Phase placement.** Add "Phase 5.5: Product experience" before Phase 6 in `docs/spec.md` (§13)? **Recommendation:** yes. Without it, rule 6 blocks everything except the landing page.
2. **Sandbox purge vs immutability (§7.4).** Allow a scoped delete of *expired visitor* rows only, through one SQL function, with owner rows provably undeletable? **Recommendation:** yes. The alternative, soft-expiring (hide but keep), stays fully append-only, but grows storage without bound on Neon's 0.5 GB.
3. **Playground events generated on demand, not stored (§8.3).** **Recommendation:** yes. Storing them would fill Neon's free tier after a few dozen visitors. The parity test proves the shortcut gives identical results to the Postgres path.
4. **Conclude without a review when out of quota (§9.4).** Visitors could otherwise be stuck unable to conclude. **Recommendation:** allow it for visitor workspaces only; owners keep today's behavior.
5. **Indigo accent and cyan Simulated (§2.1).** This supersedes the petrol accent from D-030 and D-044, as the brief asks. **Recommendation:** go with the brief.
6. **Not built:** an AI-written Overview briefing (needs a multi-experiment analyst job) and AI hypothesis suggestions in the wizard (new prompt, eval and quota). Both use deterministic versions instead. **Recommendation:** defer and log in D-055.
7. **Event explorer privacy.** Raw events of real (non-simulated) experiments are owner-only, even though results are public. **Recommendation:** yes, ahead of the Phase 6 privacy review.
