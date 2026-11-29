# ExperimentLab design: simple by default, explained everywhere

Status: **approved and implemented** (D-044, D-045). §8's recommendations were accepted.

Built differently from the draft, after the screenshot review:
- The list has no separate Time column; time sits under the progress bar so the Verdict column fits at 1280px.
- Rate differences read "pts" everywhere in the UI.
- On the plan page, the second-opinion and offline-score cards span the full width below the plan.

Audience: a product manager who runs AI-feature experiments and is **not a statistician**. They should be able to:
- read a verdict in 3 seconds
- create a sound experiment by filling in three things
- understand every term on screen without leaving the page

This redesign replaces the visual layer from D-030. API verdict codes, endpoints, response shapes and stats behavior do not change. The one exception is a single additive field, proposed in §8.

---

## 1. Principles

| # | Principle | What it means on screen |
|---|---|---|
| 1 | **Answer first, details later** | Every screen opens with a plain-English answer ("Launch it", "Wait for more data", "Don't trust this yet"). p-values, test names and tables sit behind **Show details**. |
| 2 | **One job, one primary button** | Each screen has exactly one filled (accent) button. Everything else is secondary (outlined) or a text link. §6 names the primary button for every screen and state. |
| 3 | **Plain language** | Technical terms appear only with a `?` glossary tip or a helper line. Metric keys (`latency_p95`) show in mono as a secondary label, never as the only name. |
| 4 | **Nudges, not walls** | Short hints appear where they matter, can be dismissed, and never block. At most two nudges show at once per screen, highest priority first. |
| 5 | **AI as a careful reviewer** | The analyst is called the **Second opinion**. It has no chat bubbles, no sparkle icons and no purple gradients. Every claim shows its evidence, and every number is verified. |
| 6 | **Honest by design** | **Simulated** is visible on every simulated view, export and print. Uncertainty is always shown as a range, never just a point. Nudges never promise more than the method delivers (e.g. early-look copy depends on fixed-horizon vs sequential). |

Unchanged rule (CLAUDE.md #1): the UI computes nothing statistical. Every number shown comes from the API. The UI only formats numbers (units, rounding, signs) and picks which copy to show from API fields and fixed thresholds.

---

## 2. Visual system

### 2.1 Tokens (`web/src/styles/tokens.css`, the only place colors live)

| Token | Light | Dark | Use |
|---|---|---|---|
| `--accent` | `#0a6c7d` (petrol) | `#4cc0d0` | Primary button, links, focus ring, chart marks |
| `--accent-ink` | `#ffffff` | `#071a1d` | Text on accent |
| `--accent-soft` | `#e1eff1` | `#0f2a2e` | Selected step, active tab |
| `--page` / `--surface` / `--surface-2` | `#f7f7f5` / `#fff` / `#fafaf9` | `#0f0f0f` / `#181818` / `#1e1e1e` | Layers |
| `--ink` / `--ink-2` / `--ink-3` | `#18181b` / `#52525b` / `#71717a` | `#f0f0f0` / `#b0b0b0` / `#8a8a8a` | Text: primary, secondary, faint (all ≥ 4.5:1 on surface) |
| `--line` / `--line-strong` | `#e5e5e2` / `#cacac6` | `#2c2c2c` / `#404040` | Borders |
| `--launch` (+`-bg`, `-line`) | `#0f6b2f` | `#5fd17d` | Launch, pass ✓ |
| `--iterate` | `#8a5300` | `#f5b743` | Iterate, warn ⚠ |
| `--kill` | `#b3261e` | `#f2766f` | Kill, fail ✗, Invalid |
| `--collect` | `#3f5677` (slate-blue) | `#a9bbd6` | Keep collecting |
| `--sim` | `#6a3fc9` | `#b49bf5` | **Simulated** tag only (not used for AI) |
| `--focus` | `0 0 0 3px` accent at 45% | same | Focus ring on every interactive element |
| `--radius` / `--radius-sm` | 10px / 6px | | Cards / controls |
| `--space-1…6` | 4, 8, 12, 16, 24, 40 px | | Spacing scale |

I'm keeping the petrol accent from D-030. It's distinctive, it isn't default blue, and it passes AA on white (5.9:1). Verdict and status colors always come with an **icon and a text label**, never color alone.

### 2.2 Type

- **Inter**, self-hosted via `@fontsource-variable/inter` (npm, SIL OFL, no runtime CDN call, free). It gets its own decision entry, D-044.
- Every number uses `font-variant-numeric: tabular-nums`, set on `body` so it can't be forgotten.
- At most three sizes per screen:

| Role | Size / weight | Where |
|---|---|---|
| Display | 28px / 650 | Page answer (verdict line, plan summary) |
| Body | 15px / 400–600 | Everything else; card titles are 15/600 |
| Small | 13px / 400 | Helper text, captions, chips, tooltips |

Mono (`ui-monospace`) is used only for metric keys and hashes, at Small size.

### 2.3 Numbers formatted for humans (`web/src/format.ts`)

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

### 2.4 States

| State | Pattern |
|---|---|
| Loading | Skeleton blocks shaped like the final layout (no spinners). Animation is off under `prefers-reduced-motion`. |
| Slow first load | After 4s with no response: "Waking up the server (~30s). Free-tier servers sleep when idle." The skeleton stays visible. |
| Empty | It teaches: what goes here, plus one action (§5). |
| Error | Plain cause, then the next step, then a **Try again** button. Technical detail goes in a collapsed "Technical details". Examples are in §5.6. |

### 2.5 Accessibility and layout

- WCAG AA contrast for text and UI in both themes, checked for every token pair.
- Full keyboard use:
  - every `?` tip, nudge dismiss, step, chip and "Show details" is a real `<button>`
  - dialogs trap focus and return it when they close
  - `Esc` closes tips and dialogs
- Visible focus ring (`:focus-visible`) on everything.
- `prefers-reduced-motion` turns off skeleton shimmer, step transitions and details expand animation.
- Charts have a text alternative: each chart has an `aria-label` sentence plus the numbers in an adjacent table or caption.
- Layout:
  - **1280px:** content max 1120px. Results uses a single column; details expand inline.
  - **Tablet (768–1023):** single column, the Studio stepper becomes a compact top bar, tables scroll horizontally inside their card.
  - **Mobile (<768):** the memo is fully readable. Other screens are usable but not optimized.

---

## 3. Help system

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

The second-opinion reviewer is not a glossary term. It has its own one-line explainer in its card (§5.3d).

### 3.2 Helper text under every field

Every input has a helper line in `--ink-3`, Small size, with a concrete example. The copy is in `web/src/copy/studio.ts` and listed field by field in §5.2.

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

### 3.5 First-run guide

- A dismissible 4-step card on Home. It's not a modal and blocks nothing.
- **How this works** in the header reopens it as a dialog at any time.
- Dismissal is stored in `localStorage` (`experimentlab_guide_dismissed=1`).
- Keyboard: ← → between steps, `Esc` closes.

| Step | Title | Copy |
|---|---|---|
| 1 | What's an experiment? | "Show some users a change (the *treatment*) and others today's version (the *control*), then compare what they do. For AI features we also compare quality, speed and cost." |
| 2 | Plan and lock | "Write down what you expect and how you'll decide *before* any data arrives. Locking the plan stops anyone moving the goalposts later." |
| 3 | Read results | "Start with the answer at the top: Launch, Iterate, Kill or Keep collecting. Then check the four trust lights. Red or amber means look closer before deciding." |
| 4 | Decide | "A second-opinion reviewer argues against launching and shows its evidence. You make the call, and ExperimentLab writes a frozen decision memo." |

The last step's button is **Create your first experiment** (primary) or **Explore a simulated example** if one exists.

### 3.6 Empty states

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

## 4. Navigation and shell

- **Header:**
  - left: logo and **ExperimentLab**
  - nav: **Experiments**, **Offline vs online**
  - right: **How this works**, theme toggle, **Settings** menu (gear; it holds the admin token, with a green dot when a token is set)
- Every experiment page has breadcrumbs and a three-tab sub-nav: **Plan · Results · Memo**. Tabs that don't apply yet are disabled with a tooltip, e.g. Results: "Available once the experiment starts".
- Every simulated experiment shows the **Simulated** tag in its page header, plus the existing banner on Results, Plan and Memo. Charts carry "Simulated" in their caption. Print and export keep it.

---

## 5. Screens

### 5.1 Home: experiments list

**Implemented ahead of the rest of the redesign.** This section includes the design-review fixes.

- **Answer:** *what needs my attention?*
- **Primary button:** **New experiment**

**Subtitle:** "Each verdict follows the rules you set before the test started."

**Summary line** under the subtitle, built from group counts with zero counts omitted, plus a **How this works** link: "3 ready to decide · 1 collecting · 1 decided · How this works".

Groups appear in this order (`web/src/pages/listGroups.ts`). Empty groups are hidden.

| Group | Rule (from `ExperimentSummary`) |
|---|---|
| **Ready to decide** | `stopped`, or `running` with `progress ≥ 1` (reached its planned sample). Within the group, experiments that reached their plan come first, highest progress first. |
| **Collecting data** | `running` with `progress < 1` |
| **Drafts and planned** | `draft` or `locked` |
| **Decided** | `concluded` |

Columns: **Experiment · Primary metric · Time · Progress to plan · Verdict**.

- **Experiment:**
  - name (Body 600)
  - a highlight for experiments that reached their planned sample: a flag icon and "**Reached planned sample, time to decide**", a green-tinted row and a left rule
  - "Stopped at 32% of the planned sample" for stopped-short experiments
  - the one-line reason (the API `headline`) under the name
  - **Simulated** and **Amended** tags
  - experiment keys are hidden; the key stays in `data-key` for tests
- **Primary metric:** a human label from `metricName()`, plus an arrow with "higher/lower is better" for screen readers and tooltips. The raw key is the cell tooltip.

  | Kind | Rule | Example |
  |---|---|---|
  | yes/no, key ends in -ed | "% {key}" | `% resolved ↑` |
  | other yes/no | "{Key} rate" | `Purchase rate ↑` |
  | everything else | sentence case | `Cost per response ↓` |

- **Time:** "Running 12.3 days", "Ran 5.2 days" (stopped and concluded), "Not started", "Ready to start".
- **Progress to plan:**
  - the bar is colored by state, always with the text "11,800 of 11,140 users (106%)":
    - reached: launch green
    - collecting: slate blue
    - stopped short: iterate amber
    - decided: grey
  - the track spans 0–125%, with a **100% marker** so overshoot stays visible
- **Verdict:** the badge only (icon and label). None for drafts.
- **Trust dot:** waits on open question 1 (additive `trust` field).

**Header:**
- the admin token moves into a small **Settings** menu (gear icon; a green dot when a token is set)
- **How this works** sits in the header and on Home
- focus rings show only for keyboard focus (`:focus-visible`); mouse and initial focus never draw an outline, which fixes the logo outline on load

### 5.2 Experiment Studio: a 4-step guided flow

- **Routes:** `/new`, and `/experiments/:key` while the experiment is a **draft**.
- **Layout:** stepper on top (`1 Hypothesis · 2 Variants & metric · 3 Guardrails · 4 Review & lock`), one step's card in the middle, and a sticky **plan box** on the right from step 2 onward ("~7,700 users · about 8 days at 1,000/day", from `POST /plan`).
- **Primary button per step:** **Next** (steps 1–3), **Lock plan** (step 4). **Back** is secondary.
- **Saving:** leaving step 3 saves the draft (create or update via the existing endpoints), so step 4 can run the design critique against the saved draft.
- **Validation:** errors from the API's 422 map back to their step, and the stepper shows a ⚠ on that step.

**Step 1: Hypothesis.** "What will change, for whom, and why?"

| Field | Helper text |
|---|---|
| Name | "Short and specific, e.g. *AI-written onboarding tips*." |
| What will change? | "The change users will see, e.g. *new users get AI-written tips instead of hand-written ones*." |
| For whom? | "Which users, e.g. *new users in their first week*." |
| Why do you expect it to work? | "Your reasoning, e.g. *tips tailored to what they've done so far feel more useful*." |
| Simulated (checkbox) | "Tick for demo or practice data. Everything about this experiment will be labeled Simulated." |

The three hypothesis fields are combined into the single `hypothesis` string ("{change} for {whom}, because {why}."). The API contract doesn't change. If an existing draft's hypothesis doesn't follow that pattern, it opens in a single free-text field instead.

**Step 2: Variants and primary metric.**

| Field | Helper text |
|---|---|
| Variants (name + split %) | "The first is today's version (control). Splits must add to 100%." The UI shows % and sends weights out of 10,000. |
| Primary metric name | "The one number that decides, e.g. *purchased*." `?` primary_metric |
| What kind of number? | Radio cards. **Yes/no per user**: "Did they purchase?" (proportion). **Average per user**: "Messages sent per user" (mean). **Rate per event**: "Cost per response" (ratio). **Percentile**: "p95 response time" (quantile). |
| Should it go up or down? | "Up for purchases, down for complaints." |
| Today's rate *(yes/no)* | "What it is now, e.g. *10%* if 1 in 10 users purchase." `?` baseline |
| Typical spread *(average)* | "How much it varies per user, e.g. *3* if most users send 2 to 8." `?` sigma |
| Smallest lift worth detecting | "Smallest change you'd act on, e.g. 10% → 12%." A live line shows the API's `baseline → target`. `?` mde |
| Expected users per day | "Your traffic estimate, used only to estimate duration." |
| ▸ Where does this data come from? | Event, field, "per" event. "Defaults to an event with the same name as the metric. Change it if your app logs it differently." |

**Step 3: Guardrails.** "What must not get worse?"

- **Suggested guardrails:** one-click chips that add a prefilled row. The PM still types the limit, with an example in the placeholder:
  - **Response time (p95)**: quantile 0.95, `ai_response.latency_ms`, "must not rise by more than __ ms" (e.g. 250)
  - **Cost per response**: ratio, `ai_response.cost_usd / ai_response`, "must not rise by more than $__" (e.g. 0.002)
  - **Answer quality**: ratio, `ai_response.quality_score / ai_response`, "must not drop by more than __" (e.g. 0.02)
- **Each row reads as a sentence:** "*{name}* must not get **{worse}** by more than **{limit}** {unit}", plus a "Where the data comes from" disclosure.
- **Secondary metrics** sit below, under "Also watch (optional)", with the empty-state copy from §3.6.
- **▸ Advanced (all Recommended):**

| Setting | Helper text |
|---|---|
| False-win rate (alpha) | "5% recommended." |
| Power | "80% recommended." |
| How you'll read results | "Fixed horizon (recommended): look once, at the end." / "Sequential: safe to check as data arrives; needs a little more data." |
| Correction for extra metrics | Holm (recommended) / Benjamini–Hochberg |
| Decision rule | Generated text, editable |
| Key | Generated slug, editable until lock |

**Step 4: Review and lock.**

- **Plan summary** (Display size, one or two sentences). It's assembled from form values plus `POST /plan`:

  > We'll show **50%** of users the **treatment** and measure **purchased**. We need **~7,700 users**, about **8 days** at 1,000 a day. We'll call it a win if purchased rises by at least **2 pts** without **response time** or **cost** getting worse than their limits.

- Below it, a compact plan sheet (hypothesis, metric, guardrails, settings) with an **Edit** link per section that jumps back to that step.
- **Second opinion on the design:** the existing critique panel restyled (§5.3d), with the `review.critique_not_run` nudge.
- The primary button **Lock plan** opens a confirmation:

  > **Lock this plan?**
  > Once locked, this plan can't be edited, only amended. That keeps results honest. ExperimentLab will record a fingerprint of exactly what you locked.
  > [Cancel] [**Lock plan**]

**Plan page after lock** (`/experiments/:key`, locked or later).

The answer line reads "Plan locked {date}", with the fingerprint (`?` lock_hash) and a hash-verified ✓. Then:
- the plan sheet, read-only
- history (amendments)
- offline scores (editable only before start)
- **Amend plan** (secondary, needs a reason)

| Status | Primary button | Secondary |
|---|---|---|
| locked | **Start experiment** (confirm: "Users start being assigned and events are accepted. You can't add offline scores after this.") | Amend, Add offline score |
| running | **View results** | Stop (confirm: "Stopping is final; no new events are accepted."), Amend |
| stopped / concluded | **View results** | — |

### 5.3 Results

- **Answer:** *should I launch?*
- **Primary button:**
  - **Conclude** when ready to decide (stopped, or running with a non-`keep_running` verdict)
  - **View memo** when concluded
  - none while `keep_running`: "Get second opinion" and "Conclude anyway" stay secondary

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

### 5.4 Decision memo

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

### 5.5 Offline vs online

- **Answer:** *do our offline evals predict real results?*
- **Primary button:** none. It's a read-only screen; the only links go to experiments.
- One sentence at the top, built from `calibration` fields:
  - status `ok`: "Across **{n}** comparisons, offline evals called the direction right **{sign_agreement_rate}** of the time." If `pearson_r` is present and there are at least 5 comparisons: "Bigger offline gains went with bigger real gains (correlation {r})." Below 5, only direction agreement and the `offline.few` nudge show.
  - otherwise the `offline.few` nudge
- One scatter chart:
  - x = offline score change, y = real lift
  - a diagonal "perfect prediction" line and a zero cross
  - points colored by whether the direction agreed, with icon shapes (● agree / ✕ disagree) so color isn't the only cue
  - points are labeled on hover or focus and listed in the table below
- **Show details:** the stats-engine calibration numbers (Pearson, Spearman, slope) with glossary tips. The existing experiments table stays.

### 5.6 Error copy

| Case | Copy | Next step |
|---|---|---|
| Network / API down | "Can't reach the ExperimentLab server." | "Check it's running (`uvicorn …`) or wait for it to wake up." **Try again** |
| 401/403 on write | "This needs the admin token." | **Set admin token** opens the Admin dialog |
| 404 | "We couldn't find experiment *{key}*." | **Back to experiments** |
| 409 (e.g. already locked) | The API's message | **Reload** |
| 422 | Field-level messages placed on the fields and step | — |
| 429 / analyst quota | "The AI reviewer is out of free quota for today. Stats results are unaffected." | Try later |

---

## 6. One primary button: summary

| Screen | Primary |
|---|---|
| Home | New experiment |
| Studio steps 1–3 | Next |
| Studio step 4 | Lock plan |
| Plan (locked) | Start experiment |
| Plan (running / stopped / concluded) | View results |
| Results (ready to decide) | Conclude |
| Results (collecting) | — (none) |
| Results (concluded) | View memo |
| Memo | Download .md |
| Offline vs online | — (none) |
| Dialogs | Their confirm action |

---

## 7. Implementation plan (after approval)

**New files:**
- `src/styles/tokens.css`
- `src/copy/glossary.ts`, `src/copy/nudges.ts`, `src/copy/studio.ts`, `src/copy/verdicts.ts`
- `src/components/` `Term.tsx`, `Nudge.tsx`, `Guide.tsx`, `Stepper.tsx`, `Details.tsx`, `Skeleton.tsx`, `TrustChips.tsx`, `IntervalChart.tsx`

**Reworked:** `Layout`, `ExperimentsList`, `Studio` (split into `StudioSteps` and `PlanPage`), `Results` (split into section components), `AnalystPanel`, `Memo`, `OfflineOnline`, `format.ts`, `useAsync` (slow-load flag).

**Dependency:** `@fontsource-variable/inter`.

**Tests:**
- **Vitest:**
  - each glossary entry is non-empty and every `Term id` used exists
  - nudge show/dismiss persistence
  - guide dismissal persistence
  - list grouping rules
  - verdict → answer-line mapping
  - disagreement callout
  - "All n numbers verified"
  - one `.btn.primary` per screen (asserted in each page test)
  - Studio step navigation, defaults and the generated decision rule
  - slow-load message after 4s (fake timers)
  - existing coverage thresholds kept
- **Playwright:** update `flows.spec.ts` for the stepper and new labels; add a keyboard-only pass (tab to a `?`, open with Enter, close with Esc) and a reduced-motion run.
- **Screenshots:** regenerate light and dark for:
  1. home
  2. Studio step 2
  3. Studio review
  4. plan locked
  5. results clear win
  6. results tradeoff
  7. results under-powered/collecting
  8. results with second opinion and disagreement
  9. conclude dialog
  10. memo (frozen)
  11. offline vs online
  12. first-run guide
- **Self-review:** check each screenshot against the checklist (3-second verdict, every term explained, one primary button), fix and re-shoot. Notes go in the commit message.
- **Decisions:** D-044 (redesign plus Inter), D-045 (additive summary fields, if approved).
- **Commit:** the full suite (`uv run pytest -m "slow or not slow"`, `web: npm run check && npm run e2e`) must pass before committing.

---

## 8. Open questions for approval

1. **Additive API fields on `GET /experiments`.** The list needs `trust` (worst of SRM / peeking / novelty / power for started experiments, else `null`) and `hypothesis`. Both are computed server-side from existing stats outputs, so no TS statistics are involved.
   - Additive fields don't break the contract or tests.
   - Without them I'd drop the trust dot from the list, or fetch results per row (slow).
   - **Recommendation:** add them.
2. **Splitting the hypothesis into three prompts** (what / for whom / why) that join into the existing single `hypothesis` string. **Recommendation:** yes. No schema change, and old drafts fall back to one text box.
3. **"Explore a simulated example" on an empty install.** There's no seed endpoint, and adding one would be a new write API. **Recommendation:** show the seed command as a hint and don't add an endpoint. When seeded examples exist, link to them.
4. **Accent.** Keep petrol (D-030), or change to something new? **Recommendation:** keep petrol. It's distinctive and already AA-checked.
