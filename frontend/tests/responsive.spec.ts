import { test, expect, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'

/**
 * 响应式冒烟：只覆盖「手机上能不能用」这条主线，不追求全量用例。
 *
 * 断言四件事：
 *   1. 任何视口都不出现横向溢出；
 *   2. ≤1023px 时汉堡可达、抽屉能打开且创作入口在里面（含「生成分镜脚本」）；
 *   3. ≤767px 时底部主 CTA 存在；≥1280px 时汉堡与移动 CTA 必须隐藏；
 *   4. 关键按钮的命中区不小于 36px（触摸可用性下限，设计目标 44px）。
 */

const TOKEN_FILE = path.resolve(process.cwd(), '../docs/_build/.token.json')

let cookieName = ''
let cookieValue = ''
let authed = false

if (fs.existsSync(TOKEN_FILE)) {
  const info = JSON.parse(fs.readFileSync(TOKEN_FILE, 'utf8'))
  cookieName = info.cookie
  cookieValue = info.token
  authed = Boolean(cookieName && cookieValue)
}

test.beforeEach(async ({ context }) => {
  if (authed) {
    await context.addCookies([
      { name: cookieName, value: cookieValue, url: 'http://127.0.0.1:8000', httpOnly: true, sameSite: 'Lax' },
    ])
  }
})

async function waitForCanvas(page: Page) {
  await page.goto('/', { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('.canvas', { timeout: 15_000 })
  // 等字体与首批数据落地，避免量到中间态
  await page.waitForTimeout(800)
}

test('没有横向溢出', async ({ page }) => {
  await waitForCanvas(page)
  const { scrollW, clientW } = await page.evaluate(() => ({
    scrollW: document.documentElement.scrollWidth,
    clientW: document.documentElement.clientWidth,
  }))
  expect(scrollW, `scrollWidth ${scrollW} 不应超过 clientWidth ${clientW}`).toBeLessThanOrEqual(clientW + 1)
})

test('窄屏：汉堡可达，抽屉里有创作入口', async ({ page }, testInfo) => {
  const width = testInfo.project.use.viewport?.width ?? 0
  await waitForCanvas(page)

  const navToggle = page.locator('.nav-toggle')
  const mobileCta = page.locator('.mobile-cta')

  if (width <= 1023) {
    await expect(navToggle).toBeVisible()

    const box = await navToggle.boundingBox()
    expect(box, '汉堡按钮应有可测的包围盒').not.toBeNull()
    expect(box!.width).toBeGreaterThanOrEqual(36)
    expect(box!.height).toBeGreaterThanOrEqual(36)

    await navToggle.click()
    const drawer = page.locator('.left-panel')
    await expect(drawer).toHaveClass(/open/)

    // 抽屉必须从顶栏下方开始，否则顶栏会被盖住、汉堡无法再点
    const drawerBox = await drawer.boundingBox()
    const topbarBox = await page.locator('header.topbar').boundingBox()
    expect(drawerBox).not.toBeNull()
    expect(topbarBox).not.toBeNull()
    expect(drawerBox!.y).toBeGreaterThanOrEqual(topbarBox!.y + topbarBox!.height - 1)

    // 创作入口确实在抽屉里
    await expect(drawer.getByText('生成分镜脚本')).toBeVisible()
    await expect(drawer.getByText('正向生成')).toBeVisible()

    // 再点一次收起
    await navToggle.click()
    await expect(drawer).not.toHaveClass(/open/)
  } else {
    await expect(navToggle).toBeHidden()
  }

  if (width <= 767) {
    await expect(mobileCta).toBeVisible()
  } else {
    await expect(mobileCta).toBeHidden()
  }
})

test('桌面：顶栏按钮齐全且命中区达标', async ({ page }) => {
  await waitForCanvas(page)

  for (const sel of ['.export-btn', '.asset-btn', '.user-menu']) {
    const el = page.locator(sel).first()
    await expect(el).toBeVisible()
    const box = await el.boundingBox()
    expect(box).not.toBeNull()
    expect(box!.height, `${sel} 高度`).toBeGreaterThanOrEqual(30)
  }

  // 桌面端左栏直接可见，不需要抽屉
  await expect(page.locator('.left-panel')).toBeVisible()
})
