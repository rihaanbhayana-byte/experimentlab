import { clearState, killAll, readState } from './stack.ts'

export default function globalTeardown(): void {
  killAll(readState())
  clearState()
}
