// WCAG AA for every text/background token pair the UI uses, in both themes (docs/design.md §2.5).
/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

// Vitest runs from web/.
const css = readFileSync(join(process.cwd(), 'src/styles/tokens.css'), 'utf8')

function block(selector: string): Record<string, string> {
  const start = css.indexOf(selector)
  const body = css.slice(css.indexOf('{', start) + 1, css.indexOf('}', start))
  const out: Record<string, string> = {}
  for (const m of body.matchAll(/--([\w-]+):\s*([^;]+);/g)) out[m[1]!] = m[2]!.trim()
  return out
}

const light = block(':root {')
const dark = { ...light, ...block(":root[data-theme='dark']") }

function resolve(vars: Record<string, string>, name: string): string {
  let v = vars[name]!
  for (let i = 0; i < 5 && v.startsWith('var('); i++) v = vars[v.slice(6, -1)]!
  return v
}

function luminance(hex: string): number {
  const n = parseInt(hex.slice(1), 16)
  const ch = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((c) => {
    const s = c / 255
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * ch[0]! + 0.7152 * ch[1]! + 0.0722 * ch[2]!
}

function contrast(a: string, b: string): number {
  const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p)
  return (x! + 0.05) / (y! + 0.05)
}

const PAIRS: [string, string][] = [
  ...['ink', 'ink-2', 'ink-3', 'accent', 'launch', 'iterate', 'kill', 'collect'].flatMap((fg) =>
    ['surface', 'page', 'surface-2', 'surface-sunk'].map((bg): [string, string] => [fg, bg])),
  ['accent-ink', 'accent'],
  ['ink', 'accent-soft'],
  ['launch', 'launch-bg'],
  ['iterate', 'iterate-bg'],
  ['kill', 'kill-bg'],
  ['collect', 'collect-bg'],
  ['neutral', 'neutral-bg'],
  ['sim', 'sim-bg'],
  ['ink-2', 'launch-bg'],
]

describe.each([['light', light], ['dark', dark]] as const)('%s theme', (_name, vars) => {
  it.each(PAIRS)('%s on %s meets AA (4.5:1)', (fg, bg) => {
    expect(contrast(resolve(vars, fg), resolve(vars, bg))).toBeGreaterThanOrEqual(4.5)
  })
})
