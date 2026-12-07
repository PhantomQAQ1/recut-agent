import { test, expect } from '@playwright/test'
import { toCsv } from '../src/lib/export'
import type { Shot } from '../src/lib/types'

test('CSV neutralizes formulas before escaping cells', () => {
  const shot = {
    title: '=1+1', duration: '04s', scale: 'normal', lens: '-2', move: 'move',
    description: '\ttext', prompt: ' \t+cmd', runwayPrompt: '@evil',
    palette: 'normal', scene: 'quoted, "text"',
  } as Shot
  const csv = toCsv([shot])
  expect(csv).toContain("'=1+1")
  expect(csv).toContain("'-2")
  expect(csv).toContain("'\ttext")
  expect(csv).toContain("' \t+cmd")
  expect(csv).toContain("'@evil")
  expect(csv).toContain('"quoted, ""text"""')
})
