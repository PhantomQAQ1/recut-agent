<script setup lang="ts">
/**
 * 单镜卡片：提示词是主体内容，参数压缩为徽标行。
 * F 组：显示绑定角色与一致性提醒；A 组：提供上移/下移重排。
 */
import { computed, ref } from 'vue'
import {
  AlertTriangle,
  Ban,
  ChevronDown,
  ChevronUp,
  Copy,
  Crosshair,
  Focus,
  ImagePlus,
  Link2,
  LoaderCircle,
  LockKeyhole,
  MessageSquareText,
  Send,
  Sparkles,
  Trash2,
  X,
} from 'lucide-vue-next'
import SemanticCheckPanel from './SemanticCheckPanel.vue'
import { paletteBackground, paletteLabel } from '../lib/palettes'
import {
  PLATFORM_LABELS,
  activePrompt,
  isRunway,
  type BindingChip,
  type PromptLint,
  type Shot,
} from '../lib/types'

const props = defineProps<{
  shot: Shot
  index: number
  /** 是否与画布当前选中的镜头对应。 */
  active?: boolean
  model: string
  anchors: string[]
  refining?: boolean
  bindings?: BindingChip[]
  /** G1：本镜将注入的固定外观 token（由绑定角色的 immutable 锚点汇总）。 */
  lockedTokens?: string[]
  /** G1 / R1：本镜相对上一出场镜丢掉的固定外观。 */
  driftTokens?: string[]
  /** G3：结构体检结果（缺哪一段）。 */
  lint?: PromptLint | null
  lintLabels?: Record<string, string>
  canMoveUp?: boolean
  canMoveDown?: boolean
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
  moveUp: []
  moveDown: []
  locate: []
}>()

const label = computed(() => `SHOT ${String(props.index + 1).padStart(2, '0')}`)
const background = computed(() => paletteBackground(props.shot.palette))
const promptText = computed(() => activePrompt(props.shot, props.model))
const hasReference = computed(() => Boolean(props.shot.reference_image_id))
const referenceUrl = computed(() => `/api/v1/uploads/${props.shot.reference_image_id}`)
const chips = computed(() => props.bindings ?? [])

/** 每个锚点是否出现在当前显示的提示词里。 */
const anchorHits = computed(() => {
  const haystack = displayText.value.toLowerCase()
  return props.anchors.map((text) => ({
    text,
    hit: haystack.includes(text.toLowerCase()),
  }))
})
const missingAnchors = computed(() => anchorHits.value.filter((item) => !item.hit))
// 平台提示词是只读副本，补齐操作只修改标准版。
const injectionBlocked = computed(() => activeTab.value !== 'standard')

/** 本镜将被强制注入的固定外观，按是否已出现在提示词里分色。 */
const lockedHits = computed(() => {
  const haystack = displayText.value.toLowerCase()
  return (props.lockedTokens ?? []).map((text) => ({
    text,
    hit: haystack.includes(text.toLowerCase()),
  }))
})
const drift = computed(() => props.driftTokens ?? [])

/** G3：把后端返回的段名翻成中文，悬停时列出缺哪几段。 */
const lintMissing = computed(() =>
  (props.lint?.missing ?? []).map((key) => props.lintLabels?.[key] ?? key),
)

// ---- G2：平台版页签 -------------------------------------------------------
const PLATFORM_ORDER = ['jimeng', 'kling', 'runway']

/** 只展示真正生成过的平台；缺的平台不占位、不报错。 */
const platformTabs = computed(() =>
  PLATFORM_ORDER.filter((key) => Boolean(props.shot.platform_prompts?.[key])).map((key) => ({
    key,
    label: PLATFORM_LABELS[key] ?? key,
    text: props.shot.platform_prompts?.[key] ?? '',
  })),
)

const activeTab = ref<'standard' | string>('standard')

/** 标准提示词被改写（微调 / 手改）后，平台版就过期了。 */
const platformStale = computed(
  () => Boolean(props.shot.platform_source) && props.shot.platform_source !== props.shot.prompt,
)

const displayText = computed(() => {
  if (activeTab.value === 'standard') return promptText.value
  return platformTabs.value.find((tab) => tab.key === activeTab.value)?.text ?? promptText.value
})

const displayLang = computed(() => {
  if (activeTab.value === 'standard') return isRunway(props.model) ? '英文' : '中文'
  return activeTab.value === 'runway' ? '英文' : '中文'
})

async function copyCurrent() {
  const text = displayText.value
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    emit('copied', `已复制${activeTab.value === 'standard' ? '标准版' : '平台版'}提示词`)
  } catch {
    emit('copied', '复制失败，请检查浏览器剪贴板权限')
  }
}

function submitRefine() {
  const instruction = props.shot.edit.trim()
  if (!instruction || props.refining) return
  emit('refine', { shot: props.shot, instruction })
}

/** H1：负向词单独成块，避免和正向提示词一起被复制走。 */
async function copyNegative() {
  const text = props.shot.negativePrompt ?? ''
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    emit('copied', '负向提示词已复制')
  } catch {
    emit('copied', '复制失败，请检查浏览器剪贴板权限')
  }
}
</script>

<template>
  <article class="shot-card" :class="{ active: props.active }" :id="`shot-card-${index}`" :data-shot-index="index" :aria-current="props.active ? 'true' : undefined">
    <div class="shot-top">
      <div class="shot-index">
        <span class="index-num">{{ String(index + 1).padStart(2, '0') }}</span>
        <div>
          <b>{{ label }}</b>
          <small>{{ paletteLabel(shot.palette) }}</small>
        </div>
      </div>
      <div class="shot-top-right">
        <span class="move-badge"><Focus :size="11" />{{ shot.move }}</span>
        <div class="shot-move-group">
          <button
            class="shot-move"
            type="button"
            aria-label="上移镜头"
            :disabled="!props.canMoveUp"
            @click="emit('moveUp')"
          >
            <ChevronUp :size="13" />
          </button>
          <button
            class="shot-move"
            type="button"
            aria-label="下移镜头"
            :disabled="!props.canMoveDown"
            @click="emit('moveDown')"
          >
            <ChevronDown :size="13" />
          </button>
        </div>
        <button
          class="shot-locate"
          type="button"
          aria-label="在画布中定位"
          title="在画布中定位这张卡片"
          @click="emit('locate')"
        >
          <Crosshair :size="13" />
        </button>
        <button
          class="shot-delete"
          type="button"
          aria-label="删除镜头"
          @click="emit('remove', shot)"
        >
          <Trash2 :size="13" />
        </button>
      </div>
    </div>

    <div class="scene-art" :style="{ backgroundImage: background }">
      <img v-if="hasReference" class="scene-reference" :src="referenceUrl" :alt="`${shot.title} 参考首帧`" />
      <div v-else class="scene-placeholder">
        <ImagePlus :size="16" />
        <span>待补首帧</span>
      </div>
      <div class="scene-caption">
        <span>SCENE {{ String(index + 1).padStart(2, '0') }}</span>
        <span>{{ hasReference ? '参考首帧' : '待补首帧' }}</span>
      </div>
      <div class="scene-actions">
        <button type="button" :aria-label="hasReference ? '替换首帧' : '上传首帧'" @click="emit('upload', shot)">
          <ImagePlus :size="12" />
        </button>
        <button v-if="hasReference" type="button" aria-label="移除首帧" @click="emit('removeReference', shot)">
          <X :size="12" />
        </button>
      </div>
    </div>

    <div class="shot-copy">
      <input v-model="shot.title" :aria-label="`镜头 ${index + 1} 标题`" />
      <div class="shot-meta">
        <span>{{ shot.duration }}</span>
        <span>{{ shot.scale }}</span>
        <span>{{ shot.lens }}</span>
      </div>

      <div class="shot-bindings">
        <span
          v-for="chip in chips"
          :key="chip.id"
          class="binding-chip"
          :class="{ missing: chip.missing }"
          :title="chip.missing ? `「${chip.name}」的锚点没有出现在这条提示词里` : `已绑定「${chip.name}」`"
        >
          <AlertTriangle v-if="chip.missing" :size="9" />
          {{ chip.name }}
        </span>
        <button class="binding-add" type="button" @click="emit('bind', shot)">
          <Link2 :size="10" />{{ chips.length ? '调整角色' : '绑定角色' }}
        </button>
      </div>

      <div v-if="lockedHits.length" class="shot-locked">
        <span class="locked-title"><LockKeyhole :size="9" />固定外观</span>
        <span
          v-for="item in lockedHits"
          :key="item.text"
          class="locked-pill"
          :class="{ miss: !item.hit }"
          :title="item.hit ? '已在本镜提示词中出现' : '本镜提示词里缺这个固定外观'"
        >{{ item.text }}</span>
      </div>

      <p v-if="drift.length" class="shot-drift">
        <AlertTriangle :size="10" />
        人物突变：上一镜还有「{{ drift.join(', ') }}」，本镜没有了
      </p>

      <textarea v-model="shot.description" rows="2" aria-label="画面描述"></textarea>
    </div>

    <div class="prompt-block">
      <div class="prompt-head">
        <span>
          <Sparkles :size="12" /> AI PROMPT · {{ model }}
          <span
            v-if="props.lint"
            class="lint-badge"
            :class="{ ok: !lintMissing.length }"
            :title="lintMissing.length ? `缺少：${lintMissing.join('、')}` : '六段结构齐全'"
          >{{ lintMissing.length ? `缺 ${lintMissing.join('·')}` : '结构完整' }}</span>
        </span>
        <button class="copy-btn" type="button" @click="copyCurrent">
          <Copy :size="12" />一键复制
        </button>
      </div>

      <div v-if="platformTabs.length" class="prompt-tabs">
        <button
          type="button"
          class="prompt-tab"
          :class="{ active: activeTab === 'standard' }"
          @click="activeTab = 'standard'"
        >标准</button>
        <button
          v-for="tab in platformTabs"
          :key="tab.key"
          type="button"
          class="prompt-tab"
          :class="{ active: activeTab === tab.key }"
          @click="activeTab = tab.key"
        >{{ tab.label }}</button>
        <span
          v-if="platformStale"
          class="prompt-stale"
          title="标准提示词已修改，平台版可能和当前内容不一致"
        >平台版已过期</span>
      </div>

      <div class="prompt-text">{{ displayText || '尚未生成提示词' }}</div>
      <div class="prompt-foot">
        <span class="anchor-status">
          <template v-if="anchorHits.length">
            <span
              v-for="item in anchorHits"
              :key="item.text"
              class="anchor-pill"
              :class="{ miss: !item.hit }"
              :title="item.hit ? '已在提示词中出现' : '这条提示词里没有这个锚点'"
            >
              <AlertTriangle v-if="!item.hit" :size="8" />{{ item.text }}
            </span>
          </template>
          <b v-else>未设置角色锚点</b>
        </span>
        <span class="prompt-foot-right">
          <button
            v-if="missingAnchors.length"
            class="anchor-fix"
            type="button"
            :disabled="injectionBlocked"
            :title="injectionBlocked ? '平台版为只读，请切换标准版补齐' : `把缺失的 ${missingAnchors.length} 个锚点补到提示词开头`"
            @click="emit('injectMissing', shot)"
          >
            补齐 {{ missingAnchors.length }} 个
          </button>
          <span>{{ displayText.length }} 字符 · {{ displayLang }}</span>
        </span>
      </div>
    </div>

    <div v-if="shot.negativePrompt" class="negative-block">
      <div class="negative-head">
        <span><Ban :size="11" /> NEGATIVE · 负向提示词</span>
        <button type="button" @click="copyNegative"><Copy :size="11" />复制</button>
      </div>
      <p class="negative-text">{{ shot.negativePrompt }}</p>
    </div>

    <SemanticCheckPanel :key="shot.id" :prompt="shot.prompt" :runway-prompt="shot.runwayPrompt" />

    <div class="tweak-row">
      <MessageSquareText :size="14" />
      <input
        v-model="shot.edit"
        placeholder="输入单镜微调要求，例如：改为赛博朋克霓虹灯"
        @keydown.enter="submitRefine"
      />
      <button :disabled="!shot.edit.trim() || refining" aria-label="发送镜头微调" @click="submitRefine">
        <LoaderCircle v-if="refining" class="spin" :size="14" />
        <Send v-else :size="14" />
      </button>
    </div>
  </article>
</template>

<style scoped>
.negative-block {
  margin: 0 0 10px;
  padding: 7px 9px;
  border: 1px dashed #4b2a30;
  border-radius: 6px;
  background: #140b0d;
}
.negative-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 9px;
  color: #c084a0;
  letter-spacing: 0.04em;
}
.negative-head span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.negative-head button {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  border: 1px solid #4b2a30;
  border-radius: 4px;
  background: #1c1013;
  color: #d8a7b6;
  font-size: 9px;
  padding: 1px 5px;
}
.negative-text {
  margin: 5px 0 0;
  font-size: 10px;
  line-height: 1.5;
  color: #b9a3ab;
  word-break: break-word;
}
</style>
