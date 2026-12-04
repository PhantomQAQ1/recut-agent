import { test, expect } from '@playwright/test'
import { createServer, type ViteDevServer } from 'vite'

let server: ViteDevServer
const result = { uncertainty: '需要人工确认', differences: [{ category: '动作', difference: '动作不同', evidence_zh: '走', evidence_en: 'runs', suggestion: '核对动作', uncertainty: '语境不足' }] }

test.beforeAll(async () => {
  server = await createServer({ configFile: false, plugins: [(await import('@vitejs/plugin-vue')).default()], server: { port: 0 } })
  await server.listen()
})
test.afterAll(async () => { await server.close() })

test('语义检查展示证据、过期与重试且不改写提示词', async ({ page }) => {
  const address = server.httpServer!.address()
  if (!address || typeof address === 'string') throw new Error('Vite server address unavailable')
  await page.route('**/semantic-test', route => route.fulfill({ contentType: 'text/html', body: '<div id="app"></div>' }))
  let calls = 0
  const requests: unknown[] = []
  await page.route('**/api/v1/storyboard/visual-semantic-check', async route => {
    calls++
    requests.push(route.request().postDataJSON())
    if (calls === 2) await route.fulfill({ status: 503, body: 'unavailable' })
    else await route.fulfill({ json: result })
  })
  await page.goto(`http://localhost:${address.port}/semantic-test`)
  await page.evaluate(async () => {
    const { createApp, reactive, h } = await import(/* @vite-ignore */ '/node_modules/.vite/deps/vue.js')
    const { default: ShotCard } = await import(/* @vite-ignore */ '/src/components/ShotCard.vue')
    const shot = reactive({ id: 1, duration: '03s', scale: '中景', lens: '35mm', move: '固定', title: '测试', description: '', prompt: '人物走', runwayPrompt: 'person runs', edit: '', palette: '', scene: 'lantern' })
    ;(window as any).semanticShot = shot
    createApp({ render: () => h(ShotCard, { shot, model: '即梦', index: 0, anchors: [] }) }).mount('#app')
  })
  const panel = page.getByRole('region', { name: '出海语义检查' })
  await panel.getByRole('button', { name: '开始检查' }).click()
  await expect(panel).toContainText('中文证据：走')
  await expect(panel).toContainText('英文证据：runs')
  await expect(panel).toContainText('语境不足')
  await expect(panel).toContainText('需要人工确认')
  expect(requests[0]).toEqual({ prompt: '人物走', runwayPrompt: 'person runs' })
  expect(await page.evaluate(() => ({ prompt: (window as any).semanticShot.prompt, runwayPrompt: (window as any).semanticShot.runwayPrompt }))).toEqual({ prompt: '人物走', runwayPrompt: 'person runs' })
  await page.evaluate(() => { (window as any).semanticShot.prompt = '人物慢走' })
  await expect(panel).toContainText('之前的检查已过期')
  await expect(panel).not.toContainText('动作不同')
  await panel.getByRole('button', { name: '重新检查' }).click()
  await expect(panel.getByRole('alert')).toContainText('HTTP 503')
  await panel.getByRole('button', { name: '重新检查' }).click()
  await expect(panel).toContainText('动作不同')
  expect(requests[2]).toEqual({ prompt: '人物慢走', runwayPrompt: 'person runs' })
  expect(await page.evaluate(() => ({ prompt: (window as any).semanticShot.prompt, runwayPrompt: (window as any).semanticShot.runwayPrompt }))).toEqual({ prompt: '人物慢走', runwayPrompt: 'person runs' })
})
