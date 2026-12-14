<script setup lang="ts">
/** 卡片墙容器：网格/列表切换、空态、新增镜头、重排与角色绑定。 */
import { computed } from 'vue'
import { Plus } from 'lucide-vue-next'
import { checkBindings, checkDrift, immutableTokens } from '../lib/consistency'
import type { BindingChip, CharacterLike, PromptLint, Shot } from '../lib/types'
import ShotCard from './ShotCard.vue'

const props = defineProps<{
  shots: Shot[]
  model: string
  anchors: string[]
  viewMode: 'grid' | 'list'
  /** 当前选中的镜头（与画布共享），用于高亮对应卡片。 */
  activeIndex?: number | null
  refiningId?: number | null
  characters?: CharacterLike[]
  lintMap?: Record<number, PromptLint>
  lintLabels?: Record<string, string>
}>()

const emit = defineEmits<{
  copy: [shot: Shot]
  copied: [message: string]
  refine: [payload: { shot: Shot; instruction: string }]
  upload: [shot: Shot]
  removeReference: [shot: Shot]
  remove: [shot: Shot]
  bind: [shot: Shot]
  injectMissing: [shot: Shot]
  move: [payload: { from: number; to: number }]
  locate: [index: number]
  add: []
}>()

function chipsFor(shot: Shot): BindingChip[] {
  const characters = props.characters ?? []
  const issues = checkBindings(shot, characters)
  return (shot.character_ids ?? []).map((id) => {
    const character = characters.find((item) => item.id === id)
    return {
      id,
      name: character?.name ?? `#${id}`,
      missing: issues.some((issue) => issue.characterId === id),
    }
  })
}

/** 本镜将注入的固定外观 token：绑定角色的 immutable 锚点去重汇总。 */
function lockedFor(shot: Shot): string[] {
  const characters = props.characters ?? []
  const ids = new Set(shot.character_ids ?? [])
  const seen = new Set<string>()
  const result: string[] = []
  for (const character of characters) {
    if (!ids.has(character.id)) continue
    for (const token of immutableTokens(character)) {
      const key = token.replace(/\s+/g, '').toLowerCase()
      if (seen.has(key)) continue
      seen.add(key)
      result.push(token)
    }
  }
  return result
}

// 漂移是跨镜头判定，整板算一次再按镜头分发，避免每张卡重复遍历。
const driftByShot = computed(() => {
  const map = new Map<number, string[]>()
  for (const issue of checkDrift(props.shots, props.characters ?? [])) {
    map.set(issue.shotId, [...(map.get(issue.shotId) ?? []), ...issue.missing])
  }
  return map
})
</script>

<template>
  <div :class="props.viewMode === 'grid' ? 'shot-list grid-cols-1 md:grid-cols-2' : 'shot-list list-mode flex-col'">
    <ShotCard
      v-for="(shot, index) in props.shots"
      :key="shot.id"
      :shot="shot"
      :index="index"
      :active="props.activeIndex === index"
      :model="props.model"
      :anchors="props.anchors"
      :refining="props.refiningId === shot.id"
      :bindings="chipsFor(shot)"
      :locked-tokens="lockedFor(shot)"
      :drift-tokens="driftByShot.get(shot.id) ?? []"
      :lint="props.lintMap?.[shot.id] ?? null"
      :lint-labels="props.lintLabels"
      :can-move-up="index > 0"
      :can-move-down="index < props.shots.length - 1"
      @copy="emit('copy', $event)"
      @copied="emit('copied', $event)"
      @refine="emit('refine', $event)"
      @upload="emit('upload', $event)"
      @remove-reference="emit('removeReference', $event)"
      @remove="emit('remove', $event)"
      @bind="emit('bind', $event)"
      @inject-missing="emit('injectMissing', $event)"
      @locate="emit('locate', index)"
      @move-up="emit('move', { from: index, to: index - 1 })"
      @move-down="emit('move', { from: index, to: index + 1 })"
    />
    <button v-if="!props.shots.length" class="add-shot add-shot-empty" type="button" @click="emit('add')">
      <Plus :size="15" /><span class="copy-desktop">还没有镜头，先点左侧「生成分镜脚本」</span><span class="copy-touch">还没有镜头，点底部「打开创作面板」开始生成</span>
    </button>
    <button v-else class="add-shot" type="button" @click="emit('add')">
      <Plus :size="15" />添加镜头
    </button>
  </div>
</template>
