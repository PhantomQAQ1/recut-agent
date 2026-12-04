<script setup lang="ts">
import { ref, watch } from 'vue'
import { api } from '../api/client'

const props = defineProps<{ characterId: number | null; disabled?: boolean }>()
type VersionChange = { previous_version: number; version: number }
const emit = defineEmits<{ changed: [characterId: number, change: VersionChange]; busy: [value: boolean] }>()
type Reference = { upload_id: number; url: string }
const references = ref<Reference[]>([])
const loading = ref(false)
const busy = ref(false)
const error = ref('')
let generation = 0

watch(() => props.characterId, async (id) => {
  const current = ++generation
  references.value = []
  error.value = ''
  busy.value = false
  emit('busy', false)
  if (id === null) { loading.value = false; return }
  loading.value = true
  try {
    const result = await api.get<Reference[]>(`/api/v1/characters/${id}/references`)
    if (current === generation) references.value = result
  } catch (exception) {
    if (current === generation) error.value = exception instanceof Error ? exception.message : '参考图加载失败'
  } finally {
    if (current === generation) loading.value = false
  }
}, { immediate: true })

async function upload(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  const id = props.characterId
  if (!file || id === null || busy.value || references.value.length >= 5) return
  if (!file.type.startsWith('image/')) { error.value = '请选择图片文件'; return }
  const current = generation
  busy.value = true
  emit('busy', true)
  error.value = ''
  try {
    const form = new FormData()
    form.append('file', file)
    const uploaded = await api.upload<{ id: number }>('/api/v1/uploads', form)
    if (current !== generation) return
    const change = await api.post<VersionChange>(`/api/v1/characters/${id}/references`, { upload_id: uploaded.id })
    if (current === generation) emit('changed', id, change)
    const result = await api.get<Reference[]>(`/api/v1/characters/${id}/references`)
    if (current === generation) references.value = result
  } catch (exception) {
    if (current === generation) error.value = exception instanceof Error ? exception.message : '参考图上传失败'
  } finally {
    if (current === generation) { busy.value = false; emit('busy', false) }
  }
}

async function remove(uploadId: number) {
  const id = props.characterId
  if (id === null || busy.value) return
  const current = generation
  busy.value = true
  emit('busy', true)
  error.value = ''
  try {
    const change = await api.delete<VersionChange>(`/api/v1/characters/${id}/references/${uploadId}`)
    if (current === generation) emit('changed', id, change)
    if (current === generation) references.value = references.value.filter((item) => item.upload_id !== uploadId)
  } catch (exception) {
    if (current === generation) error.value = exception instanceof Error ? exception.message : '参考图删除失败'
  } finally {
    if (current === generation) { busy.value = false; emit('busy', false) }
  }
}
</script>

<template>
  <section class="references" aria-label="人物参考图">
    <div class="references-head"><span>人物参考图</span><small>{{ references.length }} / 5</small></div>
    <p v-if="characterId === null" class="hint">请先保存角色，再上传参考图。</p>
    <template v-else>
      <p class="hint">参考图立即生效，最多 5 张；删除不会删除原始上传文件。</p>
      <p v-if="loading" class="hint">正在加载参考图…</p>
      <div v-else class="reference-grid">
        <div v-for="item in references" :key="item.upload_id" class="reference-item">
          <img :src="item.url" alt="人物参考图" />
          <button type="button" :disabled="disabled || busy" :aria-label="`删除参考图 ${item.upload_id}`" @click="remove(item.upload_id)">删除</button>
        </div>
      </div>
      <label class="upload-button" :class="{ disabled: disabled || busy || loading || references.length >= 5 }">
        {{ busy ? '处理中…' : '上传参考图' }}
        <input type="file" accept="image/*" :disabled="disabled || busy || loading || references.length >= 5" @change="upload" />
      </label>
    </template>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
  </section>
</template>

<style scoped>
.references { display: grid; gap: 8px; }
.references-head { display: flex; justify-content: space-between; }
.hint { margin: 0; font-size: 12px; opacity: .7; }
.reference-grid { display: flex; flex-wrap: wrap; gap: 8px; }
.reference-item { display: grid; gap: 4px; width: 88px; }
.reference-item img { width: 88px; height: 88px; border-radius: 8px; object-fit: cover; }
.reference-item button { cursor: pointer; }
.upload-button { width: fit-content; cursor: pointer; border: 1px solid currentColor; border-radius: 6px; padding: 5px 10px; font-size: 12px; }
.upload-button.disabled { opacity: .45; cursor: not-allowed; }
.upload-button input { position: absolute; width: 1px; height: 1px; opacity: 0; }
.error { color: #e66; margin: 0; font-size: 12px; }
</style>
