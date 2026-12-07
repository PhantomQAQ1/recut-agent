import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'
import ts from 'typescript'

const source = readFileSync(new URL('../src/App.vue', import.meta.url), 'utf8')
function functionSource(name) {
  const match = source.match(new RegExp(`(?:async )?function ${name}\\([^]*?\\n} ` .trimEnd()))
  assert.ok(match, `missing ${name}`)
  return match[0]
}
function harness(post, initialShots = []) {
  const context = vm.createContext({
    api: { post }, shots: { value: initialShots }, plan: { value: null },
    expandedShots: { value: {} }, expandProgress: { value: {} }, expanding: { value: false },
    expansionMode: { value: 'replace' }, isAuthenticated: { value: true }, platformWarning: { value: '' },
    idea: { value: '' }, style: { value: '' }, model: { value: '' },
    projectAnchors: { value: [] }, projectCharacterAnchors: { value: [] }, projectCharacterIds: { value: [] },
    window: { confirm: () => true }, notify: () => {},
    PLATFORM_KEYS: ['jimeng', 'kling', 'runway'],
  })
  const code = `let appendBase = []; let appendIds = {}; let expansionStarted = false; let expansionTarget = null; let insertedIndexes = new Set(); let expansionGeneration = 0;\nlet platformFill = null; ${['resetExpansion', 'refreshFromExpansion', 'confirmPlan', 'fillPlatforms', 'requestPlatformFill'].map(functionSource).join('\n')}`
  vm.runInContext(ts.transpile(code, { target: ts.ScriptTarget.ES2022 }), context)
  return context
}
const shot = (id, text) => ({ id, prompt: text, platform_source: text, platform_prompts: { jimeng: 'existing' } })

test('append retries preserve base and stable ids with out-of-order completion', async () => {
  let attempts = 0
  const ctx = harness(async (_url, body) => {
    if (body.index === 1 && attempts++ === 0) throw Error('first failed')
    return { shot: shot(body.index, `s${body.index}`) }
  }, [shot(20, 'base')])
  ctx.plan.value = { shots: [{ index: 1 }, { index: 2 }] }
  await ctx.confirmPlan('append')
  assert.deepEqual(Array.from(ctx.shots.value, s => s.id), [20, 22])
  ctx.shots.value[0].prompt = 'edited base'
  ctx.shots.value[1].prompt = 'edited appended'
  await ctx.confirmPlan('append')
  assert.deepEqual(Array.from(ctx.shots.value, s => s.id), [20, 21, 22])
  assert.equal(ctx.shots.value[0].prompt, 'edited base')
  assert.equal(ctx.shots.value[2].prompt, 'edited appended')
})

test('stale expansion cannot overwrite a switched project or release a newer worker', async () => {
  let resolveShot
  const ctx = harness(() => new Promise(resolve => { resolveShot = resolve }), [shot(20, 'base')])
  ctx.plan.value = { shots: [{ index: 1 }] }
  const old = ctx.confirmPlan('append')
  ctx.resetExpansion()
  ctx.plan.value = { shots: [{ index: 2 }] }
  ctx.shots.value = [shot(99, 'new project')]
  ctx.expanding.value = true
  resolveShot({ shot: shot(1, 'old') })
  await old
  assert.deepEqual(Array.from(ctx.shots.value, s => s.id), [99])
  assert.equal(ctx.expanding.value, true)
})

test('stale platform cache is invalidated and refreshed', async () => {
  let request
  const ctx = harness(async (_url, body) => {
    request = body
    return { variants: [{ shot_id: 1, source: 'new', platform_prompts: { jimeng: 'fresh' } }] }
  })
  const stale = shot(1, 'new')
  stale.platform_source = 'old'
  stale.platform_prompts = { jimeng: 'old', kling: 'old', runway: 'old' }
  const plan = { shots: [{ index: 1, agent_shot: stale }] }
  ctx.plan.value = plan
  await ctx.fillPlatforms(plan)
  assert.deepEqual(Array.from(request.platforms), ['jimeng', 'kling', 'runway'])
  assert.equal(stale.platform_prompts.jimeng, 'fresh')
  assert.equal(stale.platform_prompts.kling, undefined)
  assert.equal(stale.platform_source, 'new')
})

test('platform fill requests missing platforms across shots and merges appended ids', async () => {
  let resolveFill
  let requested
  const ctx = harness(async (url, body) => {
    if (url.endsWith('/platforms')) { if (requested) return { variants: [] }; requested = body; return new Promise(resolve => { resolveFill = resolve }) }
    return { shot: shot(body.index, `s${body.index}`) }
  }, [shot(20, 'base')])
  const a = shot(1, 's1'); a.platform_prompts.kling = 'own'
  const b = shot(2, 's2'); b.platform_prompts.runway = 'own'
  const plan = { shots: [{ index: 1, agent_shot: a }, { index: 2, agent_shot: b }] }
  ctx.plan.value = plan
  const fill = ctx.fillPlatforms(plan)
  assert.deepEqual(Array.from(requested.platforms), ['kling', 'runway'])
  await ctx.confirmPlan('append')
  ctx.shots.value[2].prompt = 'user edited'
  resolveFill({ variants: [{ shot_id: 1, source: 's1', platform_prompts: { kling: 'overwrite', runway: 'filled' } }, { shot_id: 2, source: 's2', platform_prompts: { kling: 'filled' } }], warning: '部分失败' })
  await fill
  assert.equal(a.platform_prompts.kling, 'own')
  assert.equal(ctx.shots.value[1].platform_prompts.runway, 'filled')
  assert.equal(ctx.shots.value[2].platform_prompts.kling, undefined)
  assert.equal(ctx.platformWarning.value, '部分失败')
})
