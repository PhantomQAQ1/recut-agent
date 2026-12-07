<script setup lang="ts">
/** 单图选择器：上传或选择角色资产中已绑定的参考图。宿主负责保存选择结果。 */
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { api } from '../api/client'
import type { RelationImage } from '../lib/relationCanvas'

const props = withDefaults(defineProps<{ title?: string; disabled?: boolean }>(), {
  title: '选择图片',
  disabled: false,
})
const emit = defineEmits<{ select: [image: RelationImage]; close: []; busy: [value: boolean] }>()
type Character = { id: number; name: string }
type Reference = { upload_id: number }
type Asset = { uploadId: number; characterId: number; characterName: string }
const assets = ref<Asset[]>([])
const loading = ref(false)
const busy = ref(false)
const error = ref('')
let generation = 0
let alive = true

async function loadAssets() {
  const current = ++generation
  loading.value = true
  error.value = ''
  try {
    const characters = await api.get<Character[]>('/api/v1/characters')
    const results = await Promise.allSettled(characters.map(async (character) => ({
      character,
      references: await api.get<Reference[]>(`/api/v1/characters/${character.id}/references`),
    })))
    if (!alive || current !== generation) return
    assets.value = results.flatMap((result) => result.status === 'fulfilled'
      ? result.value.references.filter((item) => Number.isSafeInteger(item.upload_id) && item.upload_id > 0)
        .map((item) => ({ uploadId: item.upload_id, characterId: result.value.character.id, characterName: result.value.character.name }))
      : [])
    if (results.some((result) => result.status === 'rejected')) error.value = '部分角色参考图加载失败，请重试。'
  } catch (exception) {
    if (alive && current === generation) error.value = exception instanceof Error ? exception.message : '资产加载失败'
  } finally {
    if (alive && current === generation) loading.value = false
  }
}

function choose(uploadId: number) {
  if (props.disabled || busy.value) return
  // 不使用服务端返回的任意 URL，图片始终通过同源鉴权接口访问。
  emit('select', { uploadId, url: `/api/v1/uploads/${uploadId}` })
}

async function upload(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || props.disabled || busy.value) return
  if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) { error.value = '只支持 PNG / JPEG / WEBP 图片'; return }
  if (!file.size || file.size > 5 * 1024 * 1024) { error.value = '图片不能为空且不能超过 5MB'; return }
  busy.value = true
  emit('busy', true)
  error.value = ''
  try {
    const form = new FormData()
    form.append('file', file)
    const result = await api.upload<{ id: number }>('/api/v1/uploads', form)
    if (alive && Number.isSafeInteger(result.id) && result.id > 0) {
      emit('select', { uploadId: result.id, url: `/api/v1/uploads/${result.id}` })
    } else if (alive) error.value = '上传返回的图片 ID 无效'
  } catch (exception) {
    if (alive) error.value = exception instanceof Error ? exception.message : '图片上传失败'
  } finally {
    if (alive) { busy.value = false; emit('busy', false) }
  }
}

onMounted(() => { void loadAssets() })
onBeforeUnmount(() => { alive = false; generation++ })
</script>

<template>
  <section class="relation-image-picker" :aria-label="title">
    <header><strong>{{ title }}</strong><button type="button" aria-label="关闭图片选择器" :disabled="busy" @click="emit('close')">关闭</button></header>
    <p>选择一张完整图片；三视图请上传或选择合并后的单张图片。</p>
    <label class="upload" :class="{ disabled: disabled || busy }">
      {{ busy ? '上传中…' : '上传图片' }}
      <input type="file" accept="image/png,image/jpeg,image/webp" :disabled="disabled || busy" @change="upload" />
    </label>
    <small>PNG、JPEG 或 WEBP，最大 5MB。</small>
    <div class="assets-head"><strong>角色资产参考图</strong><button type="button" :disabled="loading || busy" @click="loadAssets">刷新</button></div>
    <p v-if="loading">正在加载参考图…</p>
    <div v-else-if="assets.length" class="assets">
      <button v-for="item in assets" :key="`${item.characterId}-${item.uploadId}`" type="button" :disabled="disabled || busy" :aria-label="`选择 ${item.characterName} 的参考图 ${item.uploadId}`" @click="choose(item.uploadId)">
        <img :src="`/api/v1/uploads/${item.uploadId}`" :alt="`${item.characterName} 的参考图`" loading="lazy" />
        <span>{{ item.characterName }}</span>
      </button>
    </div>
    <p v-else-if="!error">角色资产中尚无参考图。</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
  </section>
</template>

<style scoped>
.relation-image-picker { position: fixed; z-index: 100; top: 50%; left: 50%; transform: translate(-50%, -50%); width: min(560px, calc(100vw - 32px)); max-height: calc(100vh - 32px); max-height: calc(100dvh - 32px); overflow: auto; overscroll-behavior: contain; box-sizing: border-box; display: grid; gap: 10px; padding: 16px; background: var(--ui-surface-raised); color: var(--ui-text); border: 1px solid var(--ui-border); box-shadow: var(--ui-shadow-panel), 0 0 0 100vmax #0009; border-radius: var(--ui-radius-panel); }
header, .assets-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
p, small { margin: 0; font-size: 12px; opacity: .8; }
button, .upload { cursor: pointer; }
button:disabled, .upload.disabled { opacity: .5; cursor: not-allowed; }
header button, .assets-head button, .upload { border: 1px solid var(--ui-border); border-radius: var(--ui-radius-field); padding: 6px 10px; background: var(--ui-surface-field); color: inherit; font-size: 12px; }
.upload { width: fit-content; }
.upload:focus-within { outline: 2px solid var(--ui-focus); outline-offset: 2px; }
.upload input { position: absolute; width: 1px; height: 1px; opacity: 0; }
.assets { display: grid; grid-template-columns: repeat(auto-fill, minmax(90px, 1fr)); gap: 8px; max-height: 260px; overflow: auto; padding: 4px; }
.assets button { display: grid; gap: 4px; min-width: 0; padding: 4px; border: 1px solid var(--ui-border); border-radius: var(--ui-radius-field); background: var(--ui-surface-field); color: inherit; }
.assets img { width: 100%; height: 90px; object-fit: contain; }
.assets span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.error { color: #ef7777; opacity: 1; }
</style>
