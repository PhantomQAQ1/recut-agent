import { test, expect } from '@playwright/test'
import { createServer, type ViteDevServer } from 'vite'

let server: ViteDevServer

test.beforeAll(async () => {
  server = await createServer({ configFile: false, server: { port: 0 } })
  await server.listen()
})
test.afterAll(async () => { await server.close() })

test.beforeEach(async ({ page }) => {
  const address = server.httpServer!.address()
  if (!address || typeof address === 'string') throw new Error('Vite server address unavailable')
  await page.clock.install()
  await page.route('**/history-test', route => route.fulfill({ contentType: 'text/html', body: '<div id="app"></div>' }))
  await page.goto(`http://localhost:${address.port}/history-test`)
  await page.evaluate(async () => {
    const { createApp, reactive, nextTick } = await import(/* @vite-ignore */ '/node_modules/.vite/deps/vue.js')
    const { useHistory } = await import(/* @vite-ignore */ '/src/composables/useHistory.ts')
    createApp({ setup() {
      const state = reactive({ shots: [{ title: 'initial' }] })
      const history = useHistory(() => state.shots, shots => { state.shots = shots })
      ;(window as any).historyTest = { state, history, nextTick }
      return () => null
    } }).mount('#app')
  })
})

test('同一事件循环立即撤销，再重做，旧防抖计时器不会产生额外历史', async ({ page }) => {
  const result = await page.evaluate(async () => {
    const { state, history, nextTick } = (window as any).historyTest
    state.shots[0].title = 'edited'
    const undone = history.undo()
    await nextTick()
    return { undone, title: state.shots[0].title, canRedo: history.canRedo.value }
  })
  expect(result).toEqual({ undone: true, title: 'initial', canRedo: true })
  await page.clock.runFor(1)
  expect(await page.evaluate(() => (window as any).historyTest.history.redo())).toBe(true)
  await page.clock.runFor(1000)
  expect(await page.evaluate(() => {
    const { state, history } = (window as any).historyTest
    return { title: state.shots[0].title, canUndo: history.canUndo.value, canRedo: history.canRedo.value }
  })).toEqual({ title: 'edited', canUndo: true, canRedo: false })
})

test('连续编辑在 700ms 停顿后合并为一个撤销步骤', async ({ page }) => {
  await page.evaluate(async () => {
    const { state, nextTick } = (window as any).historyTest
    state.shots[0].title = 'first'
    await nextTick()
  })
  expect(await page.evaluate(() => (window as any).historyTest.history.canUndo.value)).toBe(true)
  await page.clock.runFor(400)
  await page.evaluate(async () => {
    const { state, nextTick } = (window as any).historyTest
    state.shots[0].title = 'second'
    await nextTick()
  })
  await page.clock.runFor(700)
  expect(await page.evaluate(() => {
    const { state, history } = (window as any).historyTest
    const first = history.undo()
    return { first, title: state.shots[0].title, second: history.undo() }
  })).toEqual({ first: true, title: 'initial', second: false })
})

test('撤销后新编辑立即重做应拒绝旧分支，且保留新编辑', async ({ page }) => {
  await page.evaluate(async () => {
    const { state, history, nextTick } = (window as any).historyTest
    state.shots[0].title = 'old branch'
    await nextTick()
    history.undo()
    await nextTick()
  })
  await page.clock.runFor(1)
  const result = await page.evaluate(async () => {
    const { state, history, nextTick } = (window as any).historyTest
    state.shots[0].title = 'new branch'
    await nextTick()
    return { canRedo: history.canRedo.value, redone: history.redo(), title: state.shots[0].title }
  })
  expect(result).toEqual({ canRedo: false, redone: false, title: 'new branch' })
})

test('撤销后立即再次编辑仍可撤销', async ({ page }) => {
  const result = await page.evaluate(async () => {
    const { state, history, nextTick } = (window as any).historyTest
    state.shots[0].title = 'first'
    history.undo()
    await nextTick()
    state.shots[0].title = 'second'
    await nextTick()
    return { canUndo: history.canUndo.value, undone: history.undo(), title: state.shots[0].title }
  })
  expect(result).toEqual({ canUndo: true, undone: true, title: 'initial' })
})
