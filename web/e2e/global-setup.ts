import { join } from 'node:path'
import { API_PORT, WEB_PORT } from '../playwright.config.ts'
import { ADMIN_TOKEN, killAll, readState, REPO, run, start, waitFor, writeState, type StackState } from './stack.ts'

async function isFree(port: number): Promise<boolean> {
  try {
    await fetch(`http://127.0.0.1:${port}/`)
    return false
  } catch {
    return true
  }
}

export default async function globalSetup(): Promise<void> {
  killAll(readState()) // leftovers from an interrupted run
  for (const port of [API_PORT, WEB_PORT]) {
    if (!(await isFree(port))) throw new Error(`port ${port} is busy; set E2E_API_PORT / E2E_WEB_PORT`)
  }
  try {
    run('docker', ['info'])
  } catch {
    throw new Error('Docker must be running for the Playwright suite (it starts a throwaway Postgres).')
  }

  const container = run('docker', ['run', '-d', '--rm', '-e', 'POSTGRES_PASSWORD=e2e', '-e', 'POSTGRES_DB=e2e',
    '-p', '127.0.0.1::5432', 'postgres:17-alpine']).trim()
  const state: StackState = { container, pids: [], databaseUrl: '' }
  writeState(state)
  const port = run('docker', ['port', container, '5432/tcp']).trim().split(':').pop()
  state.databaseUrl = `postgresql://postgres:e2e@127.0.0.1:${port}/e2e`
  writeState(state)

  const deadline = Date.now() + 60_000
  for (;;) {
    try {
      run('docker', ['exec', container, 'pg_isready', '-U', 'postgres', '-d', 'e2e', '-h', '127.0.0.1'])
      break
    } catch {
      if (Date.now() > deadline) throw new Error('Postgres did not start')
      await new Promise((r) => setTimeout(r, 300))
    }
  }

  const api = join(REPO, 'api')
  const dbEnv = { DATABASE_URL: state.databaseUrl }
  run('uv', ['run', 'python', '-m', 'app.migrate'], { cwd: api, env: dbEnv })
  run('uv', ['run', 'python', '-m', 'scripts.seed_demo'], { cwd: api, env: dbEnv })

  const webOrigin = `http://localhost:${WEB_PORT}`
  // The analyst is a deterministic, test-only fake (api/tests/fake_analyst.py): no LLM
  // calls and no keys. It still has to pass the real number-trace and citation checks.
  const uvicorn = start('uv', ['run', 'uvicorn', 'tests.fake_analyst:create_app', '--factory', '--host', '127.0.0.1',
    '--port', String(API_PORT), '--log-level', 'warning'], api, {
    ...dbEnv,
    EXPERIMENTLAB_ADMIN_TOKEN: ADMIN_TOKEN,
    EXPERIMENTLAB_DASHBOARD_ORIGIN: webOrigin,
  })
  const vite = start('npx', ['vite', '--port', String(WEB_PORT), '--strictPort', '--host', 'localhost', '--bypass-lock'], join(REPO, 'web'), {
    VITE_API_URL: `http://127.0.0.1:${API_PORT}`,
  })
  state.pids = [uvicorn.pid!, vite.pid!]
  writeState(state)

  await waitFor(`http://127.0.0.1:${API_PORT}/health`)
  await waitFor(webOrigin)
  process.env.E2E_ADMIN_TOKEN = ADMIN_TOKEN
}
