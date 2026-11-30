// Hand-built SVG charts. They only position numbers the API returned (estimates, CI
// bounds, limits); axis ticks and pixel scales are the only arithmetic here.
import { useLayoutEffect, useRef, useState, type ReactElement, type ReactNode } from 'react'

// --- scales -------------------------------------------------------------------------

function niceStep(span: number, target: number): number {
  const raw = span / Math.max(1, target)
  const mag = 10 ** Math.floor(Math.log10(raw))
  const f = raw / mag
  return (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * mag
}

export function ticks(lo: number, hi: number, target = 5): number[] {
  if (!(hi > lo)) return [lo]
  const step = niceStep(hi - lo, target)
  const out: number[] = []
  // Integer multiples of the step: no drift from repeated addition; + 0 turns -0 into 0.
  for (let k = Math.ceil(lo / step - 1e-9); k * step <= hi + step * 1e-9; k++) out.push(Number((k * step).toPrecision(12)) + 0)
  return out
}

/** A domain covering every value, padded, always including zero. */
export function domainOf(values: (number | null | undefined)[], pad = 0.12): [number, number] {
  const xs = values.filter((v): v is number => v != null && Number.isFinite(v))
  let lo = Math.min(0, ...xs)
  let hi = Math.max(0, ...xs)
  if (lo === hi) {
    lo -= 1
    hi += 1
  }
  const p = (hi - lo) * pad
  return [lo - p, hi + p]
}

const scale = (d: [number, number], r: [number, number]) => (v: number) =>
  r[0] + ((v - d[0]) / (d[1] - d[0])) * (r[1] - r[0])

/** Render charts at their real pixel width, so 11px text stays 11px. */
function useWidth(fallback: number): [React.RefObject<HTMLDivElement | null>, number] {
  const ref = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(fallback)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const measure = () => { if (el.clientWidth > 0) setW(el.clientWidth) }
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return [ref, w]
}

// --- tooltip ------------------------------------------------------------------------

interface Tip {
  x: number
  y: number
  body: ReactNode
}

function useTip() {
  const [tip, setTip] = useState<Tip | null>(null)
  const node = tip ? (
    <div className="tooltip" role="status" style={{ left: tip.x, top: tip.y }}>
      {tip.body}
    </div>
  ) : null
  return { show: setTip, hide: () => setTip(null), node }
}

// --- mini CI bar (tables) -----------------------------------------------------------

export function CIMini({
  estimate,
  ci,
  tone = 'var(--series)',
  limit,
  label,
}: {
  estimate: number | null
  ci: [number | null, number | null] | null
  tone?: string
  limit?: number | null // guardrail limit, drawn as a tick in the worse direction
  label: string
}): ReactElement | null {
  if (estimate == null || !ci || ci[0] == null || ci[1] == null) return null
  const W = 150
  const d = domainOf([ci[0], ci[1], estimate, limit ?? null], 0.15)
  const x = scale(d, [4, W - 4])
  return (
    <svg className="ci-mini" viewBox={`0 0 ${W} 18`} role="img" aria-label={label}>
      {limit != null && (
        <rect x={Math.min(x(0), x(limit))} y={4} width={Math.abs(x(limit) - x(0))} height={10} rx={2} fill="var(--surface-sunk)" />
      )}
      <line className="zero" x1={x(0)} x2={x(0)} y1={1} y2={17} />
      {limit != null && <line x1={x(limit)} x2={x(limit)} y1={2} y2={16} stroke="var(--bad)" strokeWidth={2} />}
      <line className="ci" x1={x(ci[0])} x2={x(ci[1])} y1={9} y2={9} stroke={tone} />
      <circle className="pt" cx={x(estimate)} cy={9} r={4} fill={tone} />
    </svg>
  )
}

// --- primary effect interval plot ---------------------------------------------------

export function IntervalPlot({
  estimate,
  ci,
  alwaysValid,
  mde,
  format,
  tickFormat,
  levelLabel,
}: {
  estimate: number
  ci: [number, number]
  alwaysValid?: [number, number] | null
  mde?: number | null
  format: (v: number) => string
  tickFormat?: (v: number) => string
  levelLabel: string
}): ReactElement {
  const [box, W] = useWidth(640)
  const H = alwaysValid ? 104 : 84
  const m = { l: 16, r: 16, t: 14, b: 26 }
  const d = domainOf([ci[0], ci[1], estimate, mde ?? null, ...(alwaysValid ?? [])], 0.1)
  const x = scale(d, [m.l, W - m.r])
  const yMain = m.t + 20
  const yAv = yMain + 24
  const tip = useTip()
  const ts = ticks(d[0], d[1], Math.max(3, Math.floor(W / 130)))
  return (
    <div className="chart" ref={box}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img"
        aria-label={`Effect ${format(estimate)}, ${levelLabel} confidence interval ${format(ci[0])} to ${format(ci[1])}`}>
        {ts.map((t) => (
          <g key={t}>
            <line className="grid" x1={x(t)} x2={x(t)} y1={m.t} y2={H - m.b} />
            <text x={x(t)} y={H - 8} textAnchor="middle">{(tickFormat ?? format)(t)}</text>
          </g>
        ))}
        <line className="axis" x1={m.l} x2={W - m.r} y1={H - m.b} y2={H - m.b} />
        <line className="zero" x1={x(0)} x2={x(0)} y1={m.t - 4} y2={H - m.b} />
        <text x={x(0) + 4} y={m.t + 2} style={{ fill: 'var(--ink-3)' }}>no change</text>
        {mde != null && (
          <g>
            <line className="ref" x1={x(mde)} x2={x(mde)} y1={m.t - 4} y2={H - m.b} />
            <text x={x(mde) + 4} y={m.t + 2} style={{ fill: 'var(--ink-3)' }}>target</text>
          </g>
        )}
        <line className="ci" x1={x(ci[0])} x2={x(ci[1])} y1={yMain} y2={yMain} />
        <line className="ci" x1={x(ci[0])} x2={x(ci[0])} y1={yMain - 5} y2={yMain + 5} />
        <line className="ci" x1={x(ci[1])} x2={x(ci[1])} y1={yMain - 5} y2={yMain + 5} />
        <rect
          className="hit" x={x(ci[0]) - 6} y={yMain - 12} width={Math.max(24, x(ci[1]) - x(ci[0]) + 12)} height={24}
          tabIndex={0} aria-label={`${levelLabel} CI ${format(ci[0])} to ${format(ci[1])}`}
          onPointerMove={(e) => {
            const box = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect()
            tip.show({
              x: e.clientX - box.left,
              y: e.clientY - box.top,
              body: (<><strong>{format(estimate)}</strong><span>{levelLabel} CI {format(ci[0])} to {format(ci[1])}</span></>),
            })
          }}
          onPointerLeave={tip.hide}
          onBlur={tip.hide}
        />
        <circle className="pt" cx={x(estimate)} cy={yMain} r={6} />
        {alwaysValid && (
          <g>
            <line x1={x(alwaysValid[0])} x2={x(alwaysValid[1])} y1={yAv} y2={yAv} stroke="var(--ink-3)" strokeWidth={2} strokeLinecap="round" />
            <text x={x(alwaysValid[1]) + 6} y={yAv + 4} style={{ fill: 'var(--ink-3)' }}>always-valid</text>
          </g>
        )}
      </svg>
      {tip.node}
    </div>
  )
}

// --- novelty trend ------------------------------------------------------------------

export function TrendChart({
  points,
  format,
  tickFormat,
  levelLabel,
  kind = 'cohort',
}: {
  points: { day: number; effect: number; ci: [number, number] }[]
  format: (v: number) => string
  tickFormat?: (v: number) => string
  levelLabel: string
  /** cohort: effect among users first seen that day; cumulative: all data up to that day. */
  kind?: 'cohort' | 'cumulative'
}): ReactElement {
  const cumulative = kind === 'cumulative'
  const [box, W] = useWidth(340)
  const H = 170
  const m = { l: 62, r: 10, t: 10, b: 28 }
  const days = points.map((p) => p.day)
  const xd: [number, number] = [Math.min(...days) - 0.5, Math.max(...days) + 0.5]
  const yd = domainOf(points.flatMap((p) => [p.ci[0], p.ci[1]]), 0.08)
  const x = scale(xd, [m.l, W - m.r])
  const y = scale(yd, [H - m.b, m.t])
  const tip = useTip()
  return (
    <div className="chart" ref={box}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={cumulative ? `Effect with all data up to each day, ${points.length} days` : `Effect by day of first exposure, ${points.length} cohorts`}>
        {ticks(yd[0], yd[1], 4).map((t) => (
          <g key={t}>
            <line className="grid" x1={m.l} x2={W - m.r} y1={y(t)} y2={y(t)} />
            <text x={m.l - 6} y={y(t) + 3.5} textAnchor="end">{(tickFormat ?? format)(t)}</text>
          </g>
        ))}
        <line className="zero" x1={m.l} x2={W - m.r} y1={y(0)} y2={y(0)} />
        <line className="axis" x1={m.l} x2={W - m.r} y1={H - m.b} y2={H - m.b} />
        {ticks(xd[0], xd[1], 6).filter(Number.isInteger).map((t) => (
          <text key={t} x={x(t)} y={H - 10} textAnchor="middle">{t}</text>
        ))}
        {points.map((p) => (
          <g key={p.day}>
            <line className="ci" x1={x(p.day)} x2={x(p.day)} y1={y(p.ci[0])} y2={y(p.ci[1])} style={{ strokeWidth: 1.5, opacity: 0.55 }} />
            <rect
              className="hit" x={x(p.day) - 12} y={m.t} width={24} height={H - m.t - m.b} tabIndex={0}
              aria-label={`Day ${p.day}: ${format(p.effect)}`}
              onPointerMove={(e) => {
                const box = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect()
                tip.show({
                  x: e.clientX - box.left,
                  y: e.clientY - box.top,
                  body: (<><strong>{format(p.effect)}</strong><span>{cumulative ? `Up to day ${p.day}` : `Day ${p.day} cohort`} · {levelLabel} CI {format(p.ci[0])} to {format(p.ci[1])}</span></>),
                })
              }}
              onPointerLeave={tip.hide}
              onBlur={tip.hide}
            />
            <circle className="pt" cx={x(p.day)} cy={y(p.effect)} r={4} />
          </g>
        ))}
      </svg>
      <div className="chart-caption">
        {cumulative ? 'Effect with all data up to each day' : 'Effect by day of first exposure (cohort)'}, with {levelLabel} CIs. Hover a day for values.
      </div>
      {tip.node}
    </div>
  )
}

// --- offline vs online scatter ------------------------------------------------------

export interface ScatterPoint {
  id: string
  label: string
  x: number
  y: number
  /** Did offline and online agree on direction? Drawn as ● (agree) or ✕ (disagree), not color alone. */
  agrees?: boolean | null
}

export function ScatterPlot({
  points,
  format,
}: {
  points: ScatterPoint[]
  format: (v: number) => string
}): ReactElement {
  const [box, W] = useWidth(520)
  const H = 360
  const m = { l: 56, r: 20, t: 16, b: 42 }
  const d = domainOf(points.flatMap((p) => [p.x, p.y]), 0.15)
  const x = scale(d, [m.l, W - m.r])
  const y = scale(d, [H - m.b, m.t])
  const ts = ticks(d[0], d[1], 5)
  const tip = useTip()
  return (
    <div className="chart" ref={box}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Offline predicted versus online observed effect, ${points.length} experiments`}>
        {ts.map((t) => (
          <g key={t}>
            <line className="grid" x1={m.l} x2={W - m.r} y1={y(t)} y2={y(t)} />
            <line className="grid" x1={x(t)} x2={x(t)} y1={m.t} y2={H - m.b} />
            <text x={m.l - 6} y={y(t) + 3.5} textAnchor="end">{format(t)}</text>
            <text x={x(t)} y={H - m.b + 16} textAnchor="middle">{format(t)}</text>
          </g>
        ))}
        <line className="zero" x1={m.l} x2={W - m.r} y1={y(0)} y2={y(0)} />
        <line className="zero" x1={x(0)} x2={x(0)} y1={m.t} y2={H - m.b} />
        <line className="ref" x1={x(d[0])} y1={y(d[0])} x2={x(d[1])} y2={y(d[1])} />
        <text x={x(d[1]) - 4} y={y(d[1]) - 6} textAnchor="end" style={{ fill: 'var(--ink-3)' }}>online = offline</text>
        <text x={(m.l + W - m.r) / 2} y={H - 6} textAnchor="middle">Offline predicted effect</text>
        <text transform={`translate(14 ${(m.t + H - m.b) / 2}) rotate(-90)`} textAnchor="middle">Online observed effect</text>
        {points.map((p) => (
          <g key={p.id}>
            <circle
              className="hit" cx={x(p.x)} cy={y(p.y)} r={14} tabIndex={0}
              aria-label={`${p.label}: offline ${format(p.x)}, online ${format(p.y)}${p.agrees == null ? '' : p.agrees ? ', direction agrees' : ', direction disagrees'}`}
              onPointerMove={(e) => {
                const box = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect()
                tip.show({
                  x: e.clientX - box.left,
                  y: e.clientY - box.top,
                  body: (<><strong>online {format(p.y)}</strong><span>offline {format(p.x)} · {p.label}</span></>),
                })
              }}
              onPointerLeave={tip.hide}
              onBlur={tip.hide}
            />
            {p.agrees === false ? (
              <path className="pt-x" d={`M${x(p.x) - 5} ${y(p.y) - 5}l10 10M${x(p.x) + 5} ${y(p.y) - 5}l-10 10`} />
            ) : (
              <circle className="pt" cx={x(p.x)} cy={y(p.y)} r={5} />
            )}
            {/* Labels flip to the left of points in the right third so they stay inside the plot. */}
            <text x={x(p.x) > W * 0.66 ? x(p.x) - 9 : x(p.x) + 9} y={y(p.y) - 7}
              textAnchor={x(p.x) > W * 0.66 ? 'end' : 'start'} style={{ fill: 'var(--ink)' }}>{p.label}</text>
          </g>
        ))}
      </svg>
      {tip.node}
    </div>
  )
}
