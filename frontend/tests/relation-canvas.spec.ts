import { test, expect } from '@playwright/test'
import { createServer, type ViteDevServer } from 'vite'

let server: ViteDevServer

test.beforeAll(async () => {
  server = await createServer({ configFile: false, plugins: [(await import('@vitejs/plugin-vue')).default()], server: { port: 0 } })
  await server.listen()
})
test.afterAll(async () => { await server?.close() })

test.beforeEach(async ({ page }) => {
  const address = server.httpServer!.address()
  if (!address || typeof address === 'string') throw new Error('Vite server address unavailable')
  await page.route('**/relation-canvas-test', route => route.fulfill({ contentType: 'text/html', body: '<div id="app"></div>' }))
  await page.goto(`http://localhost:${address.port}/relation-canvas-test`)
  await page.evaluate(async () => {
    const { createApp, reactive, h } = await import(/* @vite-ignore */ '/node_modules/.vite/deps/vue.js')
    const { default: Canvas } = await import(/* @vite-ignore */ '/src/components/RelationCanvas.vue')
    const state = reactive({ model: { nodes: [], edges: [], viewport: { x: 30, y: 30, zoom: 1 } }, selectedImageNode: '', mode: true })
    ;(window as any).canvasTest = state
    createApp({ render: () => state.mode ? h(Canvas, { modelValue: state.model, 'onUpdate:modelValue': (value: any) => { state.model = value }, onSelectImage: (id: string) => { state.selectedImageNode = id }, onViewportChange: (viewport: any) => { state.model.viewport = viewport } }) : h('div', '分镜工作台') }).mount('#app')
  })
})

test('新增节点、连线、删除连线及删除节点清理关联边', async ({ page }) => {
  const canvas = page.getByRole('region', { name: '关系画布' })
  await canvas.getByRole('button', { name: '＋首帧' }).click()
  await canvas.getByRole('button', { name: '＋参考图' }).click()
  await canvas.getByRole('button', { name: '自动整理' }).click()
  const nodes = canvas.locator('.node')
  await expect(nodes).toHaveCount(2)
  await nodes.nth(0).getByRole('button', { name: '连线' }).click()
  await nodes.nth(1).getByRole('button', { name: '连线' }).click()
  await expect(canvas.locator('.edges line')).toHaveCount(1)
  await canvas.locator('.edge-delete').click({ force: true })
  await expect(canvas.locator('.edges line')).toHaveCount(0)
  await nodes.nth(0).getByRole('button', { name: '连线' }).click()
  await nodes.nth(1).getByRole('button', { name: '连线' }).click()
  await nodes.nth(1).getByRole('button', { name: '删除' }).click()
  await expect(nodes).toHaveCount(1)
  await expect(canvas.locator('.edges line')).toHaveCount(0)
})

test('选择图片事件传递节点 ID，宿主更新后切换画布仍保留图片', async ({ page }) => {
  const canvas = page.getByRole('region', { name: '关系画布' })
  await canvas.getByRole('button', { name: '＋参考图' }).click()
  await canvas.locator('.node header').click()
  await canvas.getByRole('button', { name: '选择图片…' }).click()
  const selected = await page.evaluate(() => (window as any).canvasTest.selectedImageNode)
  expect(selected).toBeTruthy()
  await page.evaluate((id) => {
    const state = (window as any).canvasTest
    state.model.nodes = state.model.nodes.map((n: any) => n.id === id ? { ...n, image: { uploadId: 42, url: '/test-image.png' } } : n)
    state.mode = false
  }, selected)
  await expect(canvas).toHaveCount(0)
  await page.evaluate(() => { (window as any).canvasTest.mode = true })
  await expect(canvas.locator('img')).toHaveAttribute('src', '/api/v1/uploads/42')
})
