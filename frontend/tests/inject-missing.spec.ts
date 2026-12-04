import { test, expect } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { runInNewContext } from 'node:vm'
import ts from 'typescript'

test('标准中英文分别补齐，且不重复添加另一版本已有的锚点', () => {
  const source = readFileSync('src/App.vue', 'utf8')
  const script = source.match(/<script setup lang="ts">([\s\S]*?)<\/script>/)?.[1]
  if (!script) throw new Error('App script not found')
  const parsed = ts.createSourceFile('App.ts', script, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
  const fn = parsed.statements.find((node): node is ts.FunctionDeclaration => ts.isFunctionDeclaration(node) && node.name?.text === 'injectMissing')
  if (!fn) throw new Error('injectMissing not found')
  const js = ts.transpile(fn.getText(parsed), { target: ts.ScriptTarget.ES2022 })
  const notifications: string[] = []
  const inject = runInNewContext(`(${js})`, {
    mergeAnchors: () => ['red coat', 'blue hat'], projectAnchors: { value: [] },
    assetCharacters: { value: [] }, notify: (message: string) => notifications.push(message),
  })
  const shot = { prompt: 'RED COAT', runwayPrompt: 'BLUE HAT' }
  inject(shot)
  expect(shot.prompt).toBe('blue hat, RED COAT')
  expect(shot.runwayPrompt).toBe('red coat, BLUE HAT')
  inject(shot)
  expect(shot.prompt).toBe('blue hat, RED COAT')
  expect(shot.runwayPrompt).toBe('red coat, BLUE HAT')
  expect(notifications.at(-1)).toBe('提示词里已经包含这些锚点')
})
