<script setup lang="ts">
import { computed } from 'vue'
import { Plus, Tags } from 'lucide-vue-next'
import {
  CATEGORY_LABELS,
  CATEGORY_ORDER,
  LOCK_LABELS,
  type AssetTag,
  type TagCategory,
} from '../composables/useAssets'

const props = defineProps<{
  tags: AssetTag[]
  selected: number | null
}>()

defineEmits<{
  select: [tagId: number]
  rename: [tag: AssetTag]
  anchor: [tag: AssetTag]
  remove: [tag: AssetTag]
  create: [category: TagCategory]
}>()

const groups = computed(() =>
  CATEGORY_ORDER.map((category) => ({
    category,
    label: CATEGORY_LABELS[category],
    items: props.tags.filter((tag) => tag.category === category),
  })).filter((group) => group.items.length),
)

const pad = (value: number) => String(value).padStart(2, '0')

/** 标签在锚点里的状态：会注入 / 缺 token / 只做筛选。 */
function anchorHint(tag: AssetTag): string {
  if (tag.lock_level === 'style') return '风格标签，不进人物锚点'
  if (!tag.prompt_token.trim()) return '缺英文 token，暂不会进提示词'
  return `${LOCK_LABELS[tag.lock_level]} · 注入「${tag.prompt_token}」`
}

function injects(tag: AssetTag): boolean {
  return tag.anchor_enabled && tag.lock_level !== 'style' && Boolean(tag.prompt_token.trim())
}

function needsToken(tag: AssetTag): boolean {
  return tag.lock_level !== 'style' && !tag.prompt_token.trim()
}
</script>

<template>
  <section class="tag-section">
    <div class="section-title">
      <div>
        <span class="section-icon violet"><Tags :size="14" /></span>
        <b>智能标签云</b>
      </div>
      <span class="subtle">{{ tags.length }} TAGS</span>
    </div>

    <div v-for="group in groups" :key="group.category" class="tag-group">
      <div class="tag-category">
        {{ group.label }} <span class="tag-line"></span>{{ pad(group.items.length) }}
        <button
          class="mini-add"
          type="button"
          :aria-label="`在${group.label}新建标签`"
          @click="$emit('create', group.category)"
        >
          <Plus :size="11" />
        </button>
      </div>

      <div class="cloud">
        <span
          v-for="tag in group.items"
          :key="tag.id"
          class="tag-chip"
          :class="{ active: selected === tag.id, 'no-token': needsToken(tag) }"
          :aria-pressed="selected === tag.id"
          role="button"
          tabindex="0"
          :title="anchorHint(tag)"
          @click="$emit('select', tag.id)"
          @keydown.enter="$emit('select', tag.id)"
        >
          {{ tag.name }}<em v-if="injects(tag)" class="chip-lock">{{ LOCK_LABELS[tag.lock_level] }}</em><em class="chip-count">{{ tag.usage_count }}</em>
          <span class="chip-actions">
            <button type="button" :aria-label="`设置 ${tag.name} 的锚点`" @click.stop="$emit('anchor', tag)">
              ⚑
            </button>
            <button type="button" :aria-label="`重命名 ${tag.name}`" @click.stop="$emit('rename', tag)">
              ✎
            </button>
            <button type="button" :aria-label="`删除 ${tag.name}`" @click.stop="$emit('remove', tag)">
              ×
            </button>
          </span>
        </span>
      </div>
    </div>

    <p v-if="!tags.length" class="asset-empty">还没有标签，点分组右侧的 ＋ 新建</p>
  </section>
</template>
