// The peeking warning is a real modal: role="dialog" + aria-modal, focus trapped, Esc
// closes, focus returns to the button that opened it.
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { PlaygroundDay, PlaygroundRun } from '../api/types'
import day2Json from '../test/fixtures/playground-day2.json'
import runJson from '../test/fixtures/playground-run.json'
import { mockApi, renderAt } from '../test/render'

const run = runJson as unknown as PlaygroundRun
const day2 = day2Json as unknown as PlaygroundDay
const SANDBOX = { token: 'v'.repeat(43), expires_at: '2026-12-02T12:00:00Z', max_experiments: 5 }

async function openWarning() {
  localStorage.setItem('experimentlab_sandbox', JSON.stringify(SANDBOX))
  mockApi({
    'GET /health': { status: 'ok', api_revision: 4, database: 'ok', ai: { configured: false, providers: [] } },
    [`GET /playground/runs/${run.id}`]: run,
    [`GET /playground/runs/${run.id}/days/1`]: { ...day2, day: 1 },
    [`GET /playground/runs/${run.id}/days/2`]: day2,
  })
  renderAt(`/app/playground/${run.id}`)
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: 'Next day' }))
  await user.click(screen.getByRole('button', { name: 'Next day' }))
  await waitFor(() => expect(document.querySelector('[data-day]')).toHaveAttribute('data-day', '2'))
  const ship = screen.getByRole('button', { name: 'Ship it' })
  await user.click(ship)
  return { user, ship, dialog: await screen.findByRole('dialog', { name: /you're peeking/ }) }
}

describe('the peeking warning is a real modal', () => {
  it('is a labelled, described, aria-modal dialog with focus on "Keep watching"', async () => {
    const { dialog } = await openWarning()
    expect(dialog).toHaveAttribute('aria-modal', 'true')
    expect(dialog).toHaveAttribute('role', 'dialog')
    expect(dialog).toHaveAccessibleDescription(/You've looked at the results 2 times/)
    expect(within(dialog).getByRole('button', { name: 'Keep watching' })).toHaveFocus()
  })

  it('keeps Tab and Shift+Tab inside the dialog', async () => {
    const { user, dialog } = await openWarning()
    const buttons = within(dialog).getAllByRole('button')
    expect(buttons.at(-1)).toHaveTextContent('Ship it anyway')
    await user.tab()
    expect(buttons.at(-1)).toHaveFocus()
    await user.tab() // past the last: wraps to the first
    expect(dialog.contains(document.activeElement)).toBe(true)
    expect(buttons[0]).toHaveFocus()
    await user.tab({ shift: true }) // before the first: wraps to the last
    expect(buttons.at(-1)).toHaveFocus()
  })

  it('Esc closes it, decides nothing, and returns focus to "Ship it"', async () => {
    const { user, ship } = await openWarning()
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog', { name: /you're peeking/ })).toBeNull())
    expect(ship).toHaveFocus()
    await act(async () => {})
    expect(document.querySelector('dialog.modal')).not.toHaveAttribute('open')
  })
})
