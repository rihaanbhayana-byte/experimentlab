import { cloneElement, useId, useState, type ReactElement, type ReactNode } from 'react'
import type { TermId } from '../copy/glossary'
import { Term } from './Help'

type Control = ReactElement<{ id?: string; 'aria-describedby'?: string }>

/**
 * Label above, the control, then helper text with an example below (docs/design.md §3.2).
 * The glossary "?" sits beside the label, outside it, so it never captures the label's click.
 */
export function Field({
  label,
  hint,
  term,
  children,
  tag,
}: {
  label: string
  hint?: ReactNode
  term?: TermId
  children: Control
  /** e.g. "Recommended" next to a default. */
  tag?: ReactNode
}): ReactElement {
  const id = useId()
  const hintId = `${id}-hint`
  return (
    <div className="field">
      <span className="field-head">
        <label className="field-label" htmlFor={id}>{label}</label>
        {term && <Term id={term} />}
        {tag}
      </span>
      {cloneElement(children, { id, 'aria-describedby': hint ? hintId : undefined })}
      {hint ? <span className="hint" id={hintId}>{hint}</span> : null}
    </div>
  )
}

/**
 * A number input shown in friendlier units than the API's: percent for rates and splits.
 * Keeps what the user typed ("10.") while sending the parsed value in API units.
 */
export function ScaledInput({
  value,
  scale,
  round = false,
  onChange,
  ...rest
}: {
  value: string
  scale: number
  round?: boolean
  onChange: (apiValue: string) => void
} & Omit<React.InputHTMLAttributes<HTMLInputElement>, 'value' | 'onChange'>): ReactElement {
  const ok = (t: string) => t.trim() !== '' && Number.isFinite(Number(t))
  const toDisplay = (v: string) => (ok(v) ? String(Number((Number(v) * scale).toPrecision(10))) : v)
  const fromDisplay = (t: string) => {
    if (!ok(t)) return t
    const v = Number(t) / scale
    return String(round ? Math.round(v) : Number(v.toPrecision(10)))
  }
  const [text, setText] = useState(() => toDisplay(value))
  const [prev, setPrev] = useState(value)
  if (value !== prev) {
    // Changed from outside (reset, load): show it, unless it's what the text already means.
    setPrev(value)
    if (fromDisplay(text) !== value) setText(toDisplay(value))
  }
  return (
    <input {...rest} inputMode="decimal" value={text}
      onChange={(e) => {
        const t = e.target.value
        const v = fromDisplay(t)
        setText(t)
        setPrev(v)
        onChange(v)
      }} />
  )
}
