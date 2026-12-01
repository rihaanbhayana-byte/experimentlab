// A real modal dialog (WAI-ARIA dialog pattern). It uses the native <dialog> with showModal(),
// so the page behind is inert and dimmed by ::backdrop, and adds what the native element
// leaves out: role="dialog" and aria-modal="true" announced explicitly, Tab and Shift+Tab
// kept inside the dialog, Esc and a click on the backdrop closing it through onClose (so
// React state always matches), and focus returned to whatever opened it.
import { useEffect, useRef, type KeyboardEvent, type MouseEvent, type ReactElement, type ReactNode } from 'react'

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

function focusables(root: HTMLElement): HTMLElement[] {
  return [...root.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) => !el.closest('[inert]'))
}

export function Modal({ open, onClose, labelledBy, describedBy, className = '', children }: {
  open: boolean
  onClose: () => void
  labelledBy: string
  describedBy?: string
  className?: string
  children: ReactNode
}): ReactElement {
  const ref = useRef<HTMLDialogElement>(null)
  const opener = useRef<HTMLElement | null>(null)

  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) {
      opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
      d.showModal()
      const first = d.querySelector<HTMLElement>('[data-autofocus]') ?? focusables(d)[0]
      first?.focus()
    } else if (!open && d.open) {
      d.close()
      opener.current?.focus()
    }
  }, [open])

  const onKeyDown = (e: KeyboardEvent<HTMLDialogElement>) => {
    if (e.key === 'Escape') {
      e.preventDefault()
      onClose()
      return
    }
    if (e.key !== 'Tab') return
    const items = focusables(e.currentTarget)
    if (items.length === 0) { e.preventDefault(); return }
    const first = items[0]!
    const last = items[items.length - 1]!
    const active = document.activeElement
    if (e.shiftKey && (active === first || !e.currentTarget.contains(active))) {
      e.preventDefault()
      last.focus()
    } else if (!e.shiftKey && (active === last || !e.currentTarget.contains(active))) {
      e.preventDefault()
      first.focus()
    }
  }

  // A click on the dialog element itself (not its content) is a click on the backdrop.
  const onClick = (e: MouseEvent<HTMLDialogElement>) => {
    if (e.target === e.currentTarget) onClose()
  }

  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- keyboard and pointer handling for the modal pattern
    <dialog ref={ref} role="dialog" aria-modal="true" aria-labelledby={labelledBy} aria-describedby={describedBy}
      className={`modal ${className}`} onKeyDown={onKeyDown} onClick={onClick}
      onCancel={(e) => { e.preventDefault(); onClose() }}>
      {open && <div className="modal-content">{children}</div>}
    </dialog>
  )
}
