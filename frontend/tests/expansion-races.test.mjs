import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const src = readFileSync(new URL('../src/App.vue', import.meta.url), 'utf8')
test('guards async results and disables editing during expansion', () => {
  assert.match(src, /generation !== expansionGeneration\) return/g)
  assert.match(src, /generation === expansionGeneration\) expanding\.value = false/)
  assert.match(src, /:inert="expanding" v-if="plan"/)
  assert.match(src, /shot\.id === liveId && shot\.prompt === variant\.source/)
})
