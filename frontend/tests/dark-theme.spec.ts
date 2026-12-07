import { expect, test } from '@playwright/test'
import { createServer, type ViteDevServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { resolve } from 'node:path'

let server: ViteDevServer
const baseline = process.env.RECUT_THEME_BASELINE === '1'
const imageDir = process.env.RECUT_THEME_SCREENSHOTS

const shots = Array.from({ length: 24 }, (_, index) => ({
  id: index + 1, duration: '04s', scale: '特写', lens: '85mm', move: '推镜',
  title: `雨夜分镜 ${index + 1}`, description: '雨水沿着屋檐落下，灯光映在石板路上。',
  prompt: '', runwayPrompt: '', edit: '', palette: '', scene: 'lantern',
}))
const tags = ['amber', 'violet', 'rose'].map((tone, index) => ({
  id: index + 1, name: `设定 ${index + 1}`, category: 'appearance', tone,
  prompt_token: 'traveler', lock_level: 'identity', anchor_enabled: index === 0, usage_count: 1,
}))
const characters = Array.from({ length: 24 }, (_, index) => ({
  id: index + 1, name: `角色 ${index + 1}`, role_label: '旅人', description: '雨夜故事中的角色',
  consistency: null, prompt_anchor: '', tone: 'neutral', version: 1, tags: index === 0 ? tags : [], created_at: '', updated_at: '',
}))

test.use({ launchOptions: { ignoreDefaultArgs: ['--hide-scrollbars'] } })

test.beforeAll(async () => {
  server = await createServer({
    configFile: false,
    plugins: [vue(), {
      name: 'dark-theme-comparison',
      enforce: 'pre',
      transform(code, id) {
        if (baseline && id.endsWith('/src/main.ts')) return code.replace("import './dark-theme.css'", '')
      },
    }],
    server: { host: '127.0.0.1', port: 0 },
  })
  await server.listen()
})

test.afterAll(async () => { await server?.close() })

test('溢出内容使用暗色主题，打开和关闭资产中心保持布局', async ({ page }, testInfo) => {
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/v1/auth/me') return route.fulfill({ json: { user: { id: 1, email: 'test@example.com', display_name: '测试', role: 'admin' } } })
    if (path === '/api/v1/projects') return route.fulfill({ json: { projects: Array.from({ length: 24 }, (_, index) => ({ id: index + 1, name: index ? `分镜项目 ${index + 1}` : '雨夜分镜', version: 1 })) } })
    if (path === '/api/v1/projects/1') return route.fulfill({ json: { id: 1, name: '雨夜分镜', version: 1, storyboard: { shots, style: '燃向踩点', model: '即梦 Jimeng', idea: '雨夜中的灯火，沿着街巷一路延伸。\n'.repeat(24), character_ids: [], extras: [], canvas: { nodes: [{ id: 'reference-1', type: 'reference', x: 22, y: 60, title: '雨夜参考图', metadata: '' }, ...shots.map((shot, index) => ({ id: `shot-${shot.id}`, type: 'shot', shotId: shot.id, x: 600 + (index % 4) * 250, y: Math.floor(index / 4) * 200, title: `第 ${shot.id} 镜`, metadata: '' }))], edges: [], viewport: { x: 0, y: 0, zoom: 1 } } } } })
    if (path === '/api/v1/characters') return route.fulfill({ json: characters })
    if (path === '/api/v1/tags') return route.fulfill({ json: tags })
    if (path.endsWith('/references')) {
      const id = Number(path.split('/')[4])
      return route.fulfill({ json: Array.from({ length: 2 }, (_, index) => ({ upload_id: id * 2 + index })) })
    }
    if (path.startsWith('/api/v1/uploads/')) {
      return route.fulfill({ contentType: 'image/png', body: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aXcAAAAASUVORK5CYII=', 'base64') })
    }
    return route.fulfill({ status: 404, json: { detail: path } })
  })
  const address = server.httpServer!.address()
  if (!address || typeof address === 'string') throw new Error('Vite server address unavailable')
  await page.goto(`http://127.0.0.1:${address.port}/`)
  await expect(page.getByLabel('项目标题')).toHaveValue('雨夜分镜')

  if (!baseline) {
    const switches = page.getByRole('group', { name: '工作区视图' })
    for (const name of ['分镜工作台', '关系画布', '卡片', '列表']) {
      const button = switches.getByRole('button', { name, exact: true })
      await expect(button).toBeInViewport()
      await expect(button).toHaveCSS('white-space', 'nowrap')
      await expect(button).toHaveCSS('min-height', '32px')
    }
    await switches.getByRole('button', { name: '列表', exact: true }).click()
    await expect(switches.getByRole('button', { name: '列表', pressed: true })).toBeVisible()
    await switches.getByRole('button', { name: '卡片', exact: true }).click()
  }

  const strip = page.getByRole('navigation', { name: '镜头导航' })
  await expect.poll(() => strip.evaluate(el => el.scrollWidth - el.clientWidth)).toBeGreaterThan(0)
  if (!baseline) {
    await expect(strip).toHaveCSS('color-scheme', 'dark')
    await strip.evaluate(el => { el.scrollLeft = el.scrollWidth })
    await expect.poll(() => strip.evaluate(el => el.scrollLeft)).toBeGreaterThan(0)
    await strip.evaluate(el => { el.scrollLeft = 0 })
  }

  await page.getByRole('button', { name: '切换项目' }).click()
  const menu = page.locator('.project-menu')
  await expect(menu).toBeVisible()
  if (!baseline) {
    await expect.poll(() => menu.evaluate(el => el.scrollHeight - el.clientHeight)).toBeGreaterThan(0)
    await expect(menu.getByRole('button', { name: '新建项目' })).toHaveText('+ 新建项目')
  }
  await page.getByRole('button', { name: '切换项目' }).click()

  const topbar = page.locator('.topbar')
  const before = await topbar.boundingBox()
  await page.getByRole('button', { name: '资产与灵感' }).click()
  const center = page.getByRole('dialog', { name: '资产与灵感' })
  if (!baseline) {
    const cloud = center.locator('.tag-section .tag-chip')
    const card = center.locator('.character-tags .tag-chip')
    for (const chips of [cloud, card]) {
      await expect(chips).toHaveCount(3)
      for (const chip of await chips.all()) {
        await expect(chip).toHaveCSS('background-color', 'rgb(23, 32, 46)')
        await expect(chip).toHaveCSS('color', 'rgb(203, 213, 225)')
      }
    }
    const tag = cloud.first()
    await tag.press('Enter')
    await expect(tag).toHaveAttribute('aria-pressed', 'true')
    await expect(tag).toHaveCSS('background-color', 'rgb(51, 65, 85)')
    await tag.press('Enter')
    await expect(tag).toHaveAttribute('aria-pressed', 'false')
    await page.mouse.move(0, 0)
  }
  const list = center.locator('.asset-center-body')
  await expect.poll(() => list.evaluate(el => el.scrollHeight - el.clientHeight)).toBeGreaterThan(0)
  if (imageDir) {
    await page.screenshot({ path: resolve(imageDir, `${testInfo.project.name}-${baseline ? 'before' : 'after'}.png`), animations: 'disabled' })
  }
  if (!baseline) {
    const during = await topbar.boundingBox()
    expect(during?.x).toBe(before?.x)
    expect(during?.width).toBe(before?.width)
    await expect(list).toHaveCSS('color-scheme', 'dark')
    if (testInfo.project.name.startsWith('desktop')) {
      expect(await list.evaluate(el => getComputedStyle(el, '::-webkit-scrollbar-thumb').backgroundColor)).toBe('rgb(96, 103, 117)')
    }
    await list.evaluate(el => { el.scrollTop = el.scrollHeight })
    await expect.poll(() => list.evaluate(el => el.scrollTop)).toBeGreaterThan(0)
    await expect(center.locator('.asset-center-foot')).toBeInViewport()
  }
  await center.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(center).toHaveCount(0)
  if (baseline) return

  const mobileToggle = page.locator('.nav-toggle')
  if (await mobileToggle.isVisible()) {
    await mobileToggle.click()
    const drawer = page.locator('.left-panel')
    await expect(drawer).toHaveClass(/\bopen\b/)
    await expect(drawer.locator('textarea')).toHaveCSS('color-scheme', 'dark')
    await expect.poll(() => drawer.locator('textarea').evaluate(el => el.scrollHeight - el.clientHeight)).toBeGreaterThan(0)
    await mobileToggle.click()
  }

  await page.getByRole('button', { name: '关系画布', exact: true }).click()
  const canvas = page.getByRole('region', { name: '关系画布' })
  const reference = canvas.locator('.node.reference').filter({ hasText: '雨夜参考图' })
  const header = reference.locator('header')
  await header.hover()
  const start = await header.boundingBox()
  if (!start) throw new Error('Reference node header unavailable')
  const dragX = start.x + start.width / 2
  const dragY = start.y + start.height / 2
  await page.mouse.move(dragX, dragY)
  await page.mouse.down()
  await page.mouse.move(dragX + 24, dragY + 8, { steps: 4 })
  await page.mouse.up()
  await expect.poll(async () => (await header.boundingBox())?.x ?? 0).toBeGreaterThan(start.x + 10)

  const inspector = canvas.getByRole('complementary', { name: '节点信息' })
  await inspector.getByRole('button', { name: '选择图片…' }).click()
  const picker = page.getByRole('region', { name: '选择图片' })
  const assets = picker.locator('.assets')
  await expect.poll(() => assets.evaluate(el => el.scrollHeight - el.clientHeight)).toBeGreaterThan(0)
  expect(await picker.evaluate(el => getComputedStyle(el).backgroundColor)).toBe(await inspector.evaluate(el => getComputedStyle(el).backgroundColor))
  await assets.getByRole('button', { name: '选择 角色 24 的参考图 49' }).click()
  await expect(reference.locator('img')).toHaveAttribute('src', '/api/v1/uploads/49')
  await canvas.getByRole('button', { name: '关闭节点信息' }).click()
  const zoom = canvas.locator('.zoom-value')
  await expect(zoom).toHaveText('100%')
  await canvas.getByRole('button', { name: '放大', exact: true }).click()
  await expect(zoom).toHaveText('120%')
})
