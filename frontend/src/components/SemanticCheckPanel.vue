<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'

const props = defineProps<{ prompt: string; runwayPrompt: string }>()
type Issue = { category: string; difference: string; evidence_zh: string; evidence_en: string; suggestion: string; uncertainty: string }
type Result = { uncertainty: string; differences: Issue[] }
const result = ref<Result | null>(null)
const loading = ref(false)
const error = ref('')
const stale = ref(false)
let controller: AbortController | null = null
let generation = 0

function invalidate() {
  generation++
  controller?.abort()
  controller = null
  if (loading.value || result.value) stale.value = true
  loading.value = false
  result.value = null
  error.value = ''
}
watch(() => [props.prompt, props.runwayPrompt], invalidate, { flush: 'sync' })
onBeforeUnmount(invalidate)

async function check() {
  if (!props.prompt.trim() || !props.runwayPrompt.trim()) return
  controller?.abort()
  const current = ++generation
  const request = new AbortController()
  controller = request
  loading.value = true
  error.value = ''
  result.value = null
  stale.value = false
  let timedOut = false
  const timer = setTimeout(() => { timedOut = true; request.abort() }, 30000)
  try {
    const response = await fetch('/api/v1/storyboard/visual-semantic-check', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ prompt: props.prompt, runwayPrompt: props.runwayPrompt }), signal: request.signal,
    })
    if (!response.ok) throw new Error(`请求失败（HTTP ${response.status}）`)
    const data: unknown = await response.json()
    if (!data || typeof data !== 'object' || !Array.isArray((data as Result).differences)) throw new Error('检查结果格式不正确')
    const parsed = data as Result
    if (typeof parsed.uncertainty !== 'string' || parsed.differences.some((issue) => !issue || typeof issue !== 'object' || ['category', 'difference', 'evidence_zh', 'evidence_en', 'suggestion', 'uncertainty'].some((key) => typeof (issue as unknown as Record<string, unknown>)[key] !== 'string'))) throw new Error('检查结果格式不正确')
    if (current === generation && !request.signal.aborted) result.value = parsed
  } catch (err) {
    if (current === generation) error.value = timedOut ? '检查超时，请重试。' : request.signal.aborted ? '' : err instanceof Error ? err.message : '检查失败，请重试。'
  } finally {
    clearTimeout(timer)
    if (current === generation) { loading.value = false; controller = null }
  }
}
const categoryLabels: Record<string, string> = { subject: '主体', action: '动作', environment: '环境', camera: '镜头', lighting: '光线', style: '风格', other: '其他' }
</script>

<template>
  <section class="semantic-check" aria-label="出海语义检查">
    <div class="semantic-heading">
      <div><strong>出海语义检查</strong><small>提示词将发送至配置的模型服务，请勿包含敏感信息；建议仅供人工判断，不会自动修改提示词</small></div>
      <button type="button" :disabled="loading || !prompt.trim() || !runwayPrompt.trim()" @click="check">{{ loading ? '检查中…' : result || error || stale ? '重新检查' : '开始检查' }}</button>
    </div>
    <p v-if="!prompt.trim() || !runwayPrompt.trim()">请先填写中文和英文提示词，才能进行对比。</p>
    <p v-if="loading" role="status">正在检查中…</p>
    <p v-else-if="stale" role="status">提示词已变化，之前的检查已过期，请重新检查。</p>
    <p v-if="error" class="semantic-error" role="alert">{{ error }}</p>
    <div v-if="result" class="semantic-result" aria-live="polite">
      <p><b>整体不确定性：</b>{{ result.uncertainty || '未提供，请人工复核' }}</p>
      <p v-if="!result.differences.length">未发现需提示的问题；这不代表不存在风险。</p>
      <ul v-else>
        <li v-for="(issue, index) in result.differences" :key="index">
          <b>{{ categoryLabels[issue.category] || issue.category || '语义提示' }}</b>
          <p>{{ issue.difference }}</p>
          <p><b>中文证据：</b>{{ issue.evidence_zh || '未提供' }}</p>
          <p><b>英文证据：</b>{{ issue.evidence_en || '未提供' }}</p>
          <p><b>建议：</b>{{ issue.suggestion || '未提供' }}</p>
          <p><b>不确定性：</b>{{ issue.uncertainty || '未提供，请人工复核' }}</p>
        </li>
      </ul>
    </div>
  </section>
</template>

<style scoped>
.semantic-check { margin: 0 16px 12px; padding: 12px; border: 1px solid #ddd5c7; border-radius: 10px; font-size: 12px; }
.semantic-heading { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.semantic-heading strong, .semantic-heading small { display: block; }
.semantic-heading small { margin-top: 3px; opacity: .7; }
.semantic-heading button { border: 1px solid #a98b64; border-radius: 6px; padding: 5px 8px; background: transparent; color: inherit; cursor: pointer; white-space: nowrap; }
.semantic-heading button:disabled { opacity: .5; cursor: not-allowed; }
.semantic-result ul { padding-left: 18px; margin: 8px 0 0; }
.semantic-result li + li { margin-top: 10px; }
.semantic-result p, .semantic-check > p { margin: 6px 0 0; overflow-wrap: anywhere; }
.semantic-error { color: #b42318; }
</style>
