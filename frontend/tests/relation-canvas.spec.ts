import { test, expect, type Locator, type Page } from '@playwright/test'
import type { RelationCanvasModel } from '../src/lib/relationCanvas'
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
    const state = reactive({
      model: { nodes: [], edges: [], viewport: { x: 30, y: 30, zoom: 1 } } as RelationCanvasModel,
      updates: 0, viewportUpdates: 0, selectedImageNode: '', mode: true,
      shots: [] as any[], activeShotId: null as number | null, focus: null as { shotId: number; nonce: number } | null,
      activatedShot: null as number | null, openedShot: null as number | null, backToBoard: 0,
    })
    ;(window as any).canvasTest = state
    createApp({ render: () => state.mode ? h(Canvas, {
      modelValue: state.model,
      shots: state.shots,
      activeShotId: state.activeShotId,
      focus: state.focus,
      'onUpdate:modelValue': (value: RelationCanvasModel) => { state.updates++; state.model = value },
      onSelectImage: (id: string) => { state.selectedImageNode = id },
      onViewportChange: (viewport: RelationCanvasModel['viewport']) => { state.viewportUpdates++; state.model.viewport = viewport },
      onActivateShot: (id: number) => { state.activatedShot = id; state.activeShotId = id },
      onEditShot: (id: number) => { state.openedShot = id },
      onBackToBoard: () => { state.backToBoard++ },
    }) : h('div', '分镜工作台') }).mount('#app')
  })
})

async function canvasState(page: Page) {
  return page.evaluate(() => {
    const { model, updates, viewportUpdates } = (window as any).canvasTest
    return { model, updates, viewportUpdates } as { model: RelationCanvasModel; updates: number; viewportUpdates: number }
  })
}

async function seedNodes(page: Page) {
  await page.evaluate(() => {
    const state = (window as any).canvasTest
    state.model = {
      nodes: [
        { id: 'shot-7', type: 'shot', shotId: 7, title: '第 1 镜', metadata: '', x: 100, y: 80, image: { uploadId: 42, url: '/image' } },
        { id: 'reference', type: 'reference', title: '参考图', metadata: '', x: 165, y: 220 },
      ],
      edges: [], viewport: { x: 50, y: 45, zoom: 0.8 },
    } satisfies RelationCanvasModel
  })
}

async function center(locator: Locator) {
  await expect(locator).toBeVisible()
  const box = (await locator.boundingBox())!
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 }
}

async function pickUp(page: Page, locator: Locator) {
  const point = await center(locator)
  await page.mouse.move(point.x, point.y)
  await page.mouse.down()
  return point
}

test('从卡片图片、占位内容和标题拖动节点，空白处平移并保留位置', async ({ page }) => {
  await seedNodes(page)
  const canvas = page.getByRole('region', { name: '关系画布' })
  const shot = canvas.locator('.node.shot')
  const reference = canvas.locator('.node.reference')
  const start = await pickUp(page, shot.locator('img'))
  await page.mouse.move(start.x + 2, start.y)
  await expect(shot).toHaveCSS('left', '100px')
  await page.mouse.move(start.x + 48, start.y + 32, { steps: 6 })
  await expect(shot).toHaveCSS('left', '160px')
  expect((await canvasState(page)).updates).toBe(0)
  await page.mouse.up()
  expect((await canvasState(page)).model.nodes[0]).toMatchObject({ id: 'shot-7', x: 160, y: 120 })

  const closeInspector = canvas.getByRole('button', { name: '关闭节点信息' })
  await closeInspector.click()
  const placeholder = await pickUp(page, reference.locator('.node-empty p'))
  await page.mouse.move(placeholder.x + 24, placeholder.y + 16, { steps: 4 })
  await page.mouse.up()
  await closeInspector.click()
  const header = await pickUp(page, reference.locator('header'))
  await page.mouse.move(header.x + 16, header.y + 24, { steps: 4 })
  await page.mouse.up()
  expect((await canvasState(page)).model.nodes[1]).toMatchObject({ x: 215, y: 270 })
  await closeInspector.click()

  const stage = (await canvas.locator('.stage').boundingBox())!
  const blank = { x: stage.x + 80, y: stage.y + 320 }
  await page.mouse.move(blank.x, blank.y)
  await page.mouse.down()
  await page.mouse.move(blank.x + 48, blank.y - 16, { steps: 5 })
  await expect(canvas.locator('.world')).toHaveCSS('transform', 'matrix(0.8, 0, 0, 0.8, 98, 29)')
  expect((await canvasState(page)).viewportUpdates).toBe(0)
  await page.mouse.up()
  const saved = await canvasState(page)
  expect(saved).toMatchObject({ updates: 3, viewportUpdates: 1, model: { viewport: { x: 98, y: 29, zoom: 0.8 } } })
  await page.evaluate(() => { (window as any).canvasTest.mode = false })
  await expect(canvas).toHaveCount(0)
  await page.evaluate(() => { (window as any).canvasTest.mode = true })
  await expect(shot).toHaveCSS('left', '160px')
  await expect(reference).toHaveCSS('top', '270px')
  await expect(canvas.locator('.world')).toHaveCSS('transform', 'matrix(0.8, 0, 0, 0.8, 98, 29)')
})

test('拖动输出端口预览连线，忽略无效释放并保留键盘连线', async ({ page }) => {
  await seedNodes(page)
  const canvas = page.getByRole('region', { name: '关系画布' })
  const shotOutput = canvas.getByRole('button', { name: '第 1 镜 输出端口' })
  const shotInput = canvas.getByRole('button', { name: '第 1 镜 输入端口' })
  const refOutput = canvas.getByRole('button', { name: '参考图 输出端口' })
  const refInput = canvas.getByRole('button', { name: '参考图 输入端口' })
  const preview = canvas.locator('.edge-preview')
  const path = canvas.locator('.edge-path')
  const input = await center(refInput)
  const output = await pickUp(page, shotOutput)
  await page.mouse.move(output.x + 20, output.y + 12, { steps: 5 })
  await expect(preview).toBeVisible()
  const floating = await preview.getAttribute('d')
  await page.mouse.move(input.x, input.y, { steps: 4 })
  await expect(refInput).toHaveClass(/drop-target/)
  await expect(preview).not.toHaveAttribute('d', floating!)
  await expect(path).toHaveCount(0)
  expect((await canvasState(page)).updates).toBe(0)
  await page.mouse.up()
  await expect(preview).toHaveCount(0)
  await expect(path).toHaveCount(1)
  expect(await canvasState(page)).toMatchObject({ updates: 1, model: { edges: [{ source: 'shot-7', target: 'reference' }] } })

  const self = await center(shotInput)
  for (const drop of [input, self, { x: input.x + 20, y: input.y + 140 }]) {
    await pickUp(page, shotOutput)
    await page.mouse.move(drop.x, drop.y, { steps: 5 })
    await expect(preview).toHaveCount(1)
    await expect(canvas.locator('.drop-target')).toHaveCount(0)
    await page.mouse.up()
    await expect(preview).toHaveCount(0)
  }
  await pickUp(page, refOutput)
  await page.mouse.move(self.x, self.y, { steps: 5 })
  await expect(shotInput).toHaveClass(/drop-target/)
  await page.keyboard.press('Escape')
  await page.mouse.up()
  await expect(preview).toHaveCount(0)
  expect((await canvasState(page)).updates).toBe(1)

  await refOutput.press('Space')
  await expect(refOutput).toHaveAttribute('aria-pressed', 'true')
  await shotInput.press('Enter')
  await expect(path).toHaveCount(2)
  expect((await canvasState(page)).model.edges[1]).toMatchObject({ source: 'reference', target: 'shot-7' })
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
  await expect(canvas.locator('.edges path')).toHaveCount(1)
  await canvas.locator('.edge-delete').click({ force: true })
  await expect(canvas.locator('.edges path')).toHaveCount(0)
  await nodes.nth(0).getByRole('button', { name: '连线' }).click()
  await nodes.nth(1).getByRole('button', { name: '连线' }).click()
  await nodes.nth(1).getByRole('button', { name: '删除' }).click()
  await expect(nodes).toHaveCount(1)
  await expect(canvas.locator('.edges path')).toHaveCount(0)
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

test('分镜卡片在画布中呈现镜号与参数，支持顺序线、只看分镜、聚焦和按序重排', async ({ page }) => {
  const canvas = page.getByRole('region', { name: '关系画布' })
  await page.evaluate(() => {
    const state = (window as any).canvasTest
    state.shots = [
      { id: 7, title: '云海日出', duration: '4s', scale: '中景', lens: '35mm', palette: 'from-amber-950 via-orange-950 to-slate-950', scene: '山巅', description: '', prompt: '', runwayPrompt: '', edit: '', move: '推' },
      { id: 9, title: '古道追光', duration: '6s', scale: '全景', lens: '24mm', palette: 'from-teal-950 via-emerald-950 to-slate-950', scene: '古道', description: '', prompt: '', runwayPrompt: '', edit: '', move: '移' },
    ]
    state.model = {
      nodes: [
        { id: 'shot-7', type: 'shot', shotId: 7, title: '第 1 镜', metadata: '', x: 100, y: 80 },
        { id: 'shot-9', type: 'shot', shotId: 9, title: '第 2 镜', metadata: '', x: 420, y: 80 },
        { id: 'reference', type: 'reference', title: '参考图', metadata: '', x: 180, y: 330 },
      ],
      edges: [],
      viewport: { x: 0, y: 0, zoom: 1 },
    }
    state.activeShotId = 7
  })
  const shotNodes = canvas.locator('.node.shot')
  await expect(shotNodes).toHaveCount(2)
  await expect(shotNodes.nth(0)).toContainText('第 1 镜')
  await expect(shotNodes.nth(0)).toContainText('SHOT 01')
  await expect(shotNodes.nth(0)).toContainText('云海日出')
  await expect(shotNodes.nth(0)).toContainText('待补首帧')
  await expect(shotNodes.nth(0)).toContainText('4s')
  await expect(canvas.locator('.sequence-path')).toHaveCount(1)

  await canvas.getByRole('button', { name: '只看分镜' }).click()
  await expect(canvas.locator('.node')).toHaveCount(2)
  await canvas.getByRole('button', { name: '显示全部节点' }).click()
  await expect(canvas.locator('.node')).toHaveCount(3)

  await page.evaluate(() => { (window as any).canvasTest.focus = { shotId: 9, nonce: 1 } })
  await expect(shotNodes.nth(1)).toHaveClass(/pulse/)
  await expect(shotNodes.nth(1)).toHaveClass(/shot-active/)
  const stageBox = (await canvas.locator('.stage').boundingBox())!
  const nodeBox = (await shotNodes.nth(1).boundingBox())!
  expect(Math.abs(nodeBox.x + nodeBox.width / 2 - (stageBox.x + stageBox.width / 2))).toBeLessThan(60)
  expect(Math.abs(nodeBox.y + nodeBox.height / 2 - (stageBox.y + stageBox.height / 2))).toBeLessThan(60)

  await shotNodes.nth(1).locator('header').click()
  expect(await page.evaluate(() => (window as any).canvasTest.activatedShot)).toBe(9)
  await shotNodes.nth(1).locator('header').dblclick()
  expect(await page.evaluate(() => (window as any).canvasTest.openedShot)).toBe(9)

  await canvas.getByRole('button', { name: '按分镜顺序重排' }).click()
  const positions = await page.evaluate(() =>
    (window as any).canvasTest.model.nodes
      .filter((node: any) => node.type === 'shot')
      .map((node: any) => [node.shotId, node.x, node.y]),
  )
  expect(positions).toEqual([[7, 0, 0], [9, 250, 0]])
})
