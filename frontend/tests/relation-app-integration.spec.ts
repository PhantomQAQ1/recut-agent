import { test, expect } from '@playwright/test'
import { createServer, type ViteDevServer } from 'vite'
import vue from '@vitejs/plugin-vue'

let server: ViteDevServer

test.beforeAll(async () => {
  server = await createServer({ configFile: false, plugins: [vue()], server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
})
test.afterAll(async () => { await server?.close() })

test('真实 App：模式切换、角色三视图素材、自动保存刷新恢复和撤销', async ({ page }) => {
  let version = 1
  let storyboard: any = { shots: [{ id: 1, duration: '04s', scale: '特写', lens: '85mm', move: '推镜', title: '测试镜头', description: '测试画面', prompt: 'test', runwayPrompt: 'test', edit: '', palette: '', scene: 'lantern' }], style: '燃向踩点', model: '即梦 Jimeng', idea: '', character_ids: [], extras: [] }
  const saves: any[] = []
  const character = { id: 7, name: '天命人', role_label: '', description: '', consistency: null, prompt_anchor: '', tone: 'neutral', version: 1, tags: [], created_at: '', updated_at: '' }
  await page.route('**/api/v1/**', async route => {
    const url = new URL(route.request().url())
    const path = url.pathname
    const method = route.request().method()
    let body: any
    if (path === '/api/v1/auth/me') body = { user: { id: 1, email: 'test@example.com', display_name: '测试', role: 'admin' } }
    else if (path === '/api/v1/projects' && method === 'GET') body = { projects: [{ id: 1, name: '集成测试', version }] }
    else if (path === '/api/v1/projects/1' && method === 'GET') body = { id: 1, name: '集成测试', version, storyboard }
    else if (path === '/api/v1/projects/1' && method === 'PUT') {
      const payload = route.request().postDataJSON()
      expect(payload.expected_version).toBe(version)
      storyboard = structuredClone(payload.storyboard)
      saves.push(structuredClone(storyboard))
      body = { version: ++version }
    } else if (path === '/api/v1/characters') body = [character]
    else if (path === '/api/v1/tags') body = []
    else if (path === '/api/v1/characters/7/references') body = [{ upload_id: 42 }]
    else if (path === '/api/v1/uploads/42') {
      await route.fulfill({ status: 200, contentType: 'image/png', body: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aXcAAAAASUVORK5CYII=', 'base64') })
      return
    } else { await route.fulfill({ status: 404, json: { detail: `unexpected ${method} ${path}` } }); return }
    await route.fulfill({ status: 200, json: body })
  })
  const address = server.httpServer!.address()
  if (!address || typeof address === 'string') throw new Error('Vite server address unavailable')
  await page.goto(`http://127.0.0.1:${address.port}/`)
  await expect(page.getByLabel('项目标题')).toHaveValue('集成测试')
  await page.getByRole('button', { name: '关系画布', exact: true }).click()
  const canvas = page.getByRole('region', { name: '关系画布' })
  await canvas.getByRole('button', { name: '＋人物三视图' }).click()
  const node = canvas.locator('.node').filter({ hasText: '人物三视图' })
  await expect(node).toHaveCount(1)
  await node.locator('header').click()
  const characterSelect = canvas.getByRole('combobox', { name: /^角色/ })
  await characterSelect.selectOption('7')
  await canvas.getByRole('button', { name: '选择图片…' }).click()
  const picker = page.getByRole('region', { name: '选择图片' })
  await expect(picker.getByText('选择一张完整图片；三视图请上传或选择合并后的单张图片。')).toBeVisible()
  await picker.getByRole('button', { name: '选择 天命人 的参考图 42' }).click()
  await expect(node.locator('img')).toHaveAttribute('src', '/api/v1/uploads/42')
  await page.getByRole('button', { name: '分镜工作台', exact: true }).click()
  await expect(canvas).toHaveCount(0)
  await page.getByRole('button', { name: '关系画布', exact: true }).click()
  await expect(node.locator('img')).toHaveAttribute('src', '/api/v1/uploads/42')
  // 工作台卡片「在画布中定位」→ 画布聚焦同一镜头；返回工作台后卡片保持选中。
  await page.getByRole('button', { name: '分镜工作台', exact: true }).click()
  const card = page.locator('#shot-card-0')
  await card.getByRole('button', { name: '在画布中定位' }).click()
  await expect(canvas).toBeVisible()
  await expect(canvas.locator('.node.shot')).toHaveClass(/shot-active/)
  await expect(canvas.locator('.node.shot')).toContainText('第 1 镜')
  await page.getByRole('button', { name: '分镜工作台', exact: true }).click()
  await expect(page.locator('.shot-card.active')).toHaveCount(1)
  await page.getByRole('button', { name: '关系画布', exact: true }).click()
  await expect(canvas).toBeVisible()
  await expect.poll(() => saves.some(doc => doc.canvas?.nodes.some((n: any) => n.type === 'character-views' && n.characterId === 7 && n.image?.uploadId === 42 && n.image?.url === '/api/v1/uploads/42'))).toBe(true)
  await page.reload()
  await expect(page.getByLabel('项目标题')).toHaveValue('集成测试')
  await page.getByRole('button', { name: '关系画布', exact: true }).click()
  await expect(node.locator('img')).toHaveAttribute('src', '/api/v1/uploads/42')
  await node.locator('header').click()
  await expect(characterSelect).toHaveValue('7')
  // 删除为新的独立编辑；撤销应恢复刷新后载入的节点和图片。
  // 聚焦镜头后视口会保存到居中位置，角色节点可能落在右侧检查器下方，先关闭检查器。
  await canvas.getByRole('button', { name: '关闭节点信息' }).click()
  await node.getByRole('button', { name: '删除' }).click()
  await expect(node).toHaveCount(0)
  await page.keyboard.press('Control+z')
  await expect(node.locator('img')).toHaveAttribute('src', '/api/v1/uploads/42')

  // 将实际镜头连到已有素材；删除镜头再撤销要恢复边。
  await canvas.getByRole('button', { name: '自动整理' }).click()
  const shotNode = canvas.locator('.node').filter({ hasText: '第 1 镜' })
  await expect(shotNode).toHaveCount(1)
  await shotNode.locator('.node-card').hover()
  const output = await shotNode.locator('.port-output').boundingBox()
  const input = await node.locator('.port-input').boundingBox()
  if (!output || !input) throw new Error('Canvas ports unavailable')
  await page.mouse.move(output.x + output.width / 2, output.y + output.height / 2)
  await page.mouse.down()
  await page.mouse.move(input.x + input.width / 2, input.y + input.height / 2, { steps: 10 })
  await page.mouse.up()
  await expect(canvas.locator('.edges .edge-path')).toHaveCount(1)
  await expect.poll(() => saves.some(doc => doc.canvas?.edges.some((edge: any) => edge.source === 'shot-1'))).toBe(true)
  await page.reload()
  await expect(page.getByLabel('项目标题')).toHaveValue('集成测试')
  await page.getByRole('button', { name: '关系画布', exact: true }).click()
  await expect(canvas.locator('.edges .edge-path')).toHaveCount(1)
  await page.getByRole('button', { name: '分镜工作台', exact: true }).click()
  page.once('dialog', dialog => dialog.accept())
  await page.getByRole('button', { name: '删除镜头' }).click()
  await page.getByRole('button', { name: '关系画布', exact: true }).click()
  await expect(shotNode).toHaveCount(0)
  await expect(canvas.locator('.edges path')).toHaveCount(0)
  await page.keyboard.press('Control+z')
  await expect(shotNode).toHaveCount(1)
  await expect(canvas.locator('.edges path')).toHaveCount(1)
})
