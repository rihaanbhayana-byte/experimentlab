// Who can change what (D-050). The API enforces this (app/main.py writable_key); the
// dashboard only uses it to show the right buttons and notes.
import type { WriteMode } from './api/client'
import { useAdminToken } from './components/Layout'

export function useWriteMode(): WriteMode {
  return useAdminToken() ? 'admin' : 'sandbox'
}

interface Owned { is_sandbox?: boolean }

/** Creating (no experiment yet) always works: admin creates real experiments, sandbox mode
 *  creates sandbox ones. Existing ones: admin changes shared experiments, sandbox mode its own. */
export function canWrite(mode: WriteMode, exp?: Owned | null): boolean {
  if (!exp) return true
  return mode === 'admin' ? !exp.is_sandbox : !!exp.is_sandbox
}

/** Why an experiment is read-only, in one sentence. */
export function readOnlyReason(mode: WriteMode): string {
  return mode === 'admin'
    ? 'Read-only: this experiment is in a personal sandbox, so only the browser that made it can change it.'
    : 'Read-only: this is a shared example. Create your own experiment and it saves to your sandbox. To change real experiments, add the admin token in Settings.'
}

export const SANDBOX_NOTE =
  'Sandbox: this saves to your personal sandbox in this browser, with no admin token needed. ' +
  'Sandbox experiments are labeled Simulated, receive no real traffic, and expire after 24 hours. ' +
  'For a real experiment, add the admin token in Settings.'

export const AI_NEEDS_ADMIN = "The AI reviewer needs the admin token (Settings); it isn't available in sandboxes yet."
