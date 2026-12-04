import { expect, test } from '@playwright/test'

test('注册入口切换、校验和注册成功后登录', async ({ page }) => {
  let registration: unknown
  await page.route('**/api/v1/auth/me', route => route.fulfill({ status: 401, json: { detail: '未登录' } }))
  await page.route('**/api/v1/auth/bootstrap', route => route.fulfill({ json: { initialized: true } }))
  await page.route('**/api/v1/auth/register', async route => {
    registration = route.request().postDataJSON()
    await route.fulfill({ json: { user: { id: 1, email: 'user@example.com', display_name: '用户', role: 'user' }, expires_at: '2030-01-01T00:00:00Z' } })
  })
  await page.goto('/')
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: '注册账号' }).click()
  await expect(dialog).toHaveAttribute('aria-label', '注册')
  await dialog.getByRole('button', { name: '返回登录' }).click()
  await expect(dialog).toHaveAttribute('aria-label', '登录')
  await dialog.getByRole('button', { name: '注册账号' }).click()
  await dialog.getByLabel('邮箱').fill('user@example.com')
  await dialog.getByLabel('显示名称').fill('用户')
  await dialog.getByLabel('密码', { exact: true }).fill('1234567890')
  await dialog.getByLabel('确认密码').fill('wrong-password')
  await dialog.getByRole('button', { name: '注册并进入' }).click()
  await expect(dialog.getByText('两次输入的密码不一致')).toBeVisible()
  expect(registration).toBeUndefined()
  await dialog.getByLabel('确认密码').fill('1234567890')
  await dialog.getByRole('button', { name: '注册并进入' }).click()
  await expect(dialog).toBeHidden()
  expect(registration).toEqual({ email: 'user@example.com', display_name: '用户', password: '1234567890' })
})
