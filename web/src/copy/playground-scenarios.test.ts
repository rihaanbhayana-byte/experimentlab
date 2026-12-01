import { describe, expect, it } from 'vitest'
import scenarios from '../test/fixtures/playground-scenarios.json'
import { SCENARIO_SNAPSHOT } from './playground-scenarios'

describe('built-in scenario snapshot (D-065)', () => {
  it('matches what the API serves, so the instant cards never disagree with the live ones', () => {
    expect(SCENARIO_SNAPSHOT).toEqual(scenarios)
  })
})
