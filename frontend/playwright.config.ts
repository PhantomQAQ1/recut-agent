import { defineConfig, devices } from '@playwright/test'

/**
 * 响应式冒烟测试。
 *
 * 前置：后端在 127.0.0.1:8000 运行（同时托管 frontend/dist 与 /api），
 * 且 docs/_build/.token.json 已由 docs/_build/mint_session.py 生成。
 *
 * 用本机已安装的 Edge（channel: 'msedge'），避免下载 Playwright 自带浏览器。
 */
export default defineConfig({
  testDir: './tests',
  timeout: 30_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [['list']],
  use: {
    baseURL: 'http://127.0.0.1:8000',
    channel: 'msedge',
    headless: true,
    locale: 'zh-CN',
    timezoneId: 'Asia/Shanghai',
    screenshot: 'only-on-failure',
  },
  projects: [
    {
      name: 'phone-390',
      use: { ...devices['Desktop Edge'], viewport: { width: 390, height: 844 }, isMobile: false, hasTouch: true },
    },
    {
      name: 'phone-360',
      use: { ...devices['Desktop Edge'], viewport: { width: 360, height: 640 }, isMobile: false, hasTouch: true },
    },
    {
      name: 'tablet-768',
      use: { ...devices['Desktop Edge'], viewport: { width: 768, height: 1024 }, isMobile: false, hasTouch: true },
    },
    {
      name: 'desktop-1440',
      use: { ...devices['Desktop Edge'], viewport: { width: 1440, height: 900 }, isMobile: false, hasTouch: false },
    },
  ],
})
