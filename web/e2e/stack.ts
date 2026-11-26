import { spawn, execFileSync, type ChildProcess } from 'node:child_process'
import { existsSync, readFileSync, writeFileSync, rmSync } from 'node:fs'
import { join, resolve } from 'node:path'

export const REPO = resolve(import.meta.dirname, '../..')
export const STATE_FILE = join(import.meta.dirname, '.stack.json')
// Test-only token for a throwaway database; never used anywhere else.
export const ADMIN_TOKEN = 'e2e-admin-token-' + 'x'.repeat(32)

export interface StackState {
  container: string
  pids: number[]
  databaseUrl: string
}

export function readState(): StackState | null {
  return existsSync(STATE_FILE) ? (JSON.parse(readFileSync(STATE_FILE, 'utf8')) as StackState) : null
}

export function writeState(s: StackState): void {
  writeFileSync(STATE_FILE, JSON.stringify(s))
}

export function clearState(): void {
  rmSync(STATE_FILE, { force: true })
}

export function run(cmd: string, args: string[], opts: { cwd?: string; env?: NodeJS.ProcessEnv } = {}): string {
  return execFileSync(cmd, args, { cwd: opts.cwd, env: { ...process.env, ...opts.env }, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] })
}

export function start(cmd: string, args: string[], cwd: string, env: NodeJS.ProcessEnv): ChildProcess {
  const child = spawn(cmd, args, { cwd, env: { ...process.env, ...env }, detached: true, stdio: ['ignore', 'pipe', 'pipe'] })
  let log = ''
  child.stdout?.on('data', (d: Buffer) => { log += d.toString() })
  child.stderr?.on('data', (d: Buffer) => { log += d.toString() })
  child.on('exit', (code) => {
    if (code) console.error(`[e2e] ${cmd} exited with ${code}:\n${log.slice(-3000)}`)
  })
  child.unref()
  return child
}

export async function waitFor(url: string, timeoutMs = 90_000): Promise<void> {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    try {
      const r = await fetch(url)
      if (r.ok) return
    } catch {
      /* not up yet */
    }
    await new Promise((r) => setTimeout(r, 300))
  }
  throw new Error(`${url} did not become ready within ${timeoutMs} ms`)
}

function alive(pid: number): boolean {
  try {
    process.kill(-pid, 0)
    return true
  } catch {
    return false
  }
}

export function killAll(state: StackState | null): void {
  if (!state) return
  for (const pid of state.pids) {
    try {
      process.kill(-pid, 'SIGTERM') // the whole process group (uv -> uvicorn, npx -> vite)
    } catch {
      /* already gone */
    }
  }
  // Let the servers exit (finishing in-flight requests) before the database disappears.
  const deadline = Date.now() + 10_000
  while (state.pids.some(alive) && Date.now() < deadline) execFileSync('sleep', ['0.2'])
  if (state.container) {
    try {
      run('docker', ['rm', '-f', state.container])
    } catch {
      /* already gone */
    }
  }
}
