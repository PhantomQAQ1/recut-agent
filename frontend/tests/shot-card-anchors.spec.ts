import { test, expect } from '@playwright/test'
import { createServer, type ViteDevServer } from 'vite'

let server: ViteDevServer

test.beforeAll(async () => {
  server = await createServer({ configFile: false, plugins: [(await import('@vitejs/plugin-vue')).default()], server: { port: 0 } })
  await server.listen()
})

test.afterAll(async () => { await server.close() })

test('锚点与固定外观跟随当前标准或平台提示词', async ({ page }) => {
  const address = server.httpServer!.address()
  if (!address || typeof address === 'string') throw new Error('Vite server address unavailable')
  await page.route('**/shot-card-test', route => route.fulfill({ contentType: 'text/html', body: '<div id="app"></div>' }))
  await page.goto(`http://localhost:${address.port}/shot-card-test`)
  await page.evaluate(async () => {
    // Vite 在浏览器中编译组件；通过动态导入避免测试依赖额外组件测试框架。
    const { createApp, reactive, h } = await import(/* @vite-ignore */ '/node_modules/.vite/deps/vue.js')
    const { default: ShotCard } = await import(/* @vite-ignore */ '/src/components/ShotCard.vue')
    const state = reactive({ model: '即梦 Jimeng', shot: {
      id: 1, duration: '03s', scale: '中景', lens: '35mm', move: '固定', title: '测试', description: '',
      prompt: 'Red coat', runwayPrompt: 'blue hat', edit: '', palette: '', scene: 'lantern',
      platform_prompts: { jimeng: 'BLUE HAT', kling: 'red coat blue hat' },
    } })
    ;(window as any).shotState = state
    createApp({ render() { return h(ShotCard, { shot: state.shot, model: state.model, index: 0, anchors: ['red coat', 'blue hat'], lockedTokens: ['red coat', 'blue hat'] }) } }).mount('#app')
  })
  const pills = page.locator('.anchor-pill')
  const locked = page.locator('.locked-pill')
  await expect(pills.nth(0)).not.toHaveClass(/miss/)
  await expect(pills.nth(1)).toHaveClass(/miss/)
  await expect(locked.nth(1)).toHaveClass(/miss/)
  await expect(page.locator('.anchor-fix')).toBeEnabled()
  await page.getByRole('button', { name: '即梦', exact: true }).click()
  await expect(pills.nth(0)).toHaveClass(/miss/)
  await expect(pills.nth(1)).not.toHaveClass(/miss/)
  await expect(locked.nth(0)).toHaveClass(/miss/)
  await expect(page.locator('.anchor-fix')).toBeDisabled()
  await page.getByRole('button', { name: '可灵', exact: true }).click()
  await expect(page.locator('.anchor-pill.miss')).toHaveCount(0)
  await expect(page.locator('.locked-pill.miss')).toHaveCount(0)
  await page.getByRole('button', { name: '标准', exact: true }).click()
  await page.evaluate(() => { (window as any).shotState.model = 'Runway Gen-3' })
  await expect(pills.nth(0)).toHaveClass(/miss/)
  await expect(pills.nth(1)).not.toHaveClass(/miss/)
  await page.evaluate(() => { (window as any).shotState.shot.runwayPrompt = 'nothing' })
  await expect(pills.nth(1)).toHaveClass(/miss/)
  await expect(page.locator('.anchor-fix')).toBeEnabled()
  await page.evaluate(() => { (window as any).shotState.shot.prompt = 'nothing' })
  await expect(page.locator('.anchor-fix')).toBeEnabled()
  await page.getByRole('button', { name: '即梦', exact: true }).click()
  await page.evaluate(() => { delete (window as any).shotState.shot.platform_prompts.jimeng })
  await expect(page.locator('.prompt-text')).toHaveText('nothing')
  await expect(page.locator('.anchor-pill.miss')).toHaveCount(2)
})
