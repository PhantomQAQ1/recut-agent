<script setup lang="ts">
/**
 * H 组：分镜体检 + 连续性账本。
 *
 * 两块内容放在同一张卡片里，是因为它们回答的是同一个问题：
 * 「这条片子现在能不能交给生成模型」。体检看单镜是否可执行，
 * 账本看跨镜的场/色/人是否接得上。
 */
import { computed, ref } from 'vue'
import {
  AlertTriangle,
  ArrowRight,
  Check,
  Copy,
  Info,
  LoaderCircle,
  RefreshCw,
  ShieldCheck,
  Wand2,
} from 'lucide-vue-next'
import type { AuditIssue, AuditReport, ContinuityLedger } from '../lib/types'

const props = defineProps<{
  report: AuditReport | null
  ledger: ContinuityLedger | null
  markdown?: string
  busy?: boolean
  repairing?: boolean
  repairNote?: string
}>()

const emit = defineEmits<{
  refresh: []
  repair: [strategy: 'auto' | 'both']
  locate: [shotId: number]
  copy: [text: string]
}>()

const tab = ref<'audit' | 'ledger'>('audit')
const expanded = ref(false)

const issues = computed<AuditIssue[]>(() => props.report?.issues ?? [])
const blocked = computed(() => Boolean(props.report?.blocked))
const scoreTone = computed(() => {
  if (!props.report) return 'idle'
  if (blocked.value) return 'bad'
  if (props.report.warnings > 0) return 'warn'
  return 'good'
})

const severityIcon = (severity: AuditIssue['severity']) =>
  severity === 'error' ? AlertTriangle : severity === 'warning' ? AlertTriangle : Info

const conflicts = computed(() => props.ledger?.conflicts ?? [])
const sceneRuns = computed(() => props.ledger?.tracks.scenes ?? [])
const paletteRuns = computed(() => props.ledger?.tracks.palettes ?? [])
const characterTracks = computed(() => props.ledger?.tracks.characters ?? [])

/** 冲突默认只露出前 3 条，避免把整块工作台顶下去。 */
const visibleIssues = computed(() => (expanded.value ? issues.value : issues.value.slice(0, 3)))
const hiddenCount = computed(() => Math.max(0, issues.value.length - visibleIssues.value.length))

function paletteShort(value: string): string {
  return value.split(' ').pop()?.replace('to-', '') ?? value
}

function copyMarkdown() {
  if (props.markdown) emit('copy', props.markdown)
}
</script>

<template>
  <section class="audit-panel" :class="scoreTone">
    <header class="audit-head">
      <div class="head-left">
        <span class="score" :class="scoreTone">
          {{ report ? report.score : '—' }}
        </span>
        <div class="head-title">
          <b>分镜体检</b>
          <small>RULE AUDIT · CONTINUITY</small>
        </div>
        <span v-if="blocked" class="blocked-badge">
          <AlertTriangle :size="10" />必须处理
        </span>
        <span v-else-if="report && !report.errors && !report.warnings" class="pass-badge">
          <Check :size="10" />可以开拍
        </span>
      </div>
      <div class="head-right">
        <span v-if="report" class="counts">
          <i class="dot error"></i>{{ report.errors }}
          <i class="dot warning"></i>{{ report.warnings }}
          <i class="dot info"></i>{{ report.infos }}
        </span>
        <button type="button" class="ghost-btn" :disabled="busy" title="重新体检" @click="emit('refresh')">
          <LoaderCircle v-if="busy" class="spin" :size="12" />
          <RefreshCw v-else :size="12" />
        </button>
        <button
          type="button"
          class="repair-btn"
          :disabled="repairing || !report || !issues.length"
          title="只做确定性修复：夹时长、补锚点/运镜/画质、补负向词、裁超长"
          @click="emit('repair', 'auto')"
        >
          <LoaderCircle v-if="repairing" class="spin" :size="12" />
          <Wand2 v-else :size="12" />自动修复
        </button>
        <button
          type="button"
          class="repair-btn strong"
          :disabled="repairing || !report || !issues.length"
          title="先跑确定性修复，再让模型定向重写剩下的问题镜"
          @click="emit('repair', 'both')"
        >
          <ShieldCheck :size="12" />连模型一起修
        </button>
      </div>
    </header>

    <p v-if="repairNote" class="repair-note">{{ repairNote }}</p>

    <div class="audit-tabs" role="tablist">
      <button
        type="button"
        role="tab"
        :aria-selected="tab === 'audit'"
        :class="{ active: tab === 'audit' }"
        @click="tab = 'audit'"
      >体检 {{ issues.length ? `· ${issues.length}` : '' }}</button>
      <button
        type="button"
        role="tab"
        :aria-selected="tab === 'ledger'"
        :class="{ active: tab === 'ledger' }"
        @click="tab = 'ledger'"
      >连续性账本 {{ conflicts.length ? `· ${conflicts.length}` : '' }}</button>
    </div>

    <template v-if="tab === 'audit'">
      <p v-if="!report" class="audit-empty">{{ busy ? '正在体检…' : '还没有体检结果' }}</p>
      <p v-else-if="!issues.length" class="audit-empty ok">
        <Check :size="12" />没有发现结构性或连续性问题
      </p>
      <ul v-else class="issue-list">
        <li v-for="issue in visibleIssues" :key="`${issue.code}-${issue.shot_id}`" :class="issue.severity">
          <component :is="severityIcon(issue.severity)" :size="11" class="issue-icon" />
          <span class="issue-code">{{ issue.code }}</span>
          <span class="issue-text">{{ issue.message }}</span>
          <button
            v-if="issue.shot_id"
            type="button"
            class="issue-shot"
            :title="`定位到第 ${issue.shot_id} 镜`"
            @click="emit('locate', issue.shot_id)"
          >#{{ issue.shot_id }}<ArrowRight :size="9" /></button>
          <span class="issue-fix" :class="issue.fix">{{ issue.fix_label }}</span>
          <p class="issue-hint">{{ issue.hint }}</p>
        </li>
      </ul>
      <button
        v-if="hiddenCount"
        type="button"
        class="more-btn"
        @click="expanded = true"
      >还有 {{ hiddenCount }} 条</button>
      <button
        v-else-if="expanded && issues.length > 3"
        type="button"
        class="more-btn"
        @click="expanded = false"
      >收起</button>
    </template>

    <template v-else>
      <p v-if="!ledger" class="audit-empty">{{ busy ? '正在整理账本…' : '还没有账本' }}</p>
      <template v-else>
        <div class="track-row">
          <span class="track-label">场景</span>
          <span v-for="run in sceneRuns" :key="`scene-${run.from}-${run.value}`" class="track-chip">
            {{ run.from }}{{ run.to !== run.from ? `–${run.to}` : '' }} · {{ run.label ?? run.value }}
          </span>
        </div>
        <div class="track-row">
          <span class="track-label">调色</span>
          <span v-for="run in paletteRuns" :key="`palette-${run.from}-${run.value}`" class="track-chip">
            {{ run.from }}{{ run.to !== run.from ? `–${run.to}` : '' }} · {{ paletteShort(run.value) }}
          </span>
        </div>
        <div class="track-row">
          <span class="track-label">角色</span>
          <span v-for="track in characterTracks" :key="`char-${track.id}`" class="track-chip">
            {{ track.name }} → {{ track.shots.join(', ') }}
          </span>
          <span v-if="!characterTracks.length" class="track-empty">这版没有绑定角色</span>
        </div>
        <ul v-if="conflicts.length" class="issue-list compact">
          <li v-for="conflict in conflicts" :key="`${conflict.code}-${conflict.shot_ids.join('-')}`" :class="conflict.severity">
            <AlertTriangle :size="11" class="issue-icon" />
            <span class="issue-code">{{ conflict.code }}</span>
            <span class="issue-text">{{ conflict.message }}</span>
            <button
              v-if="conflict.shot_ids.length"
              type="button"
              class="issue-shot"
              @click="emit('locate', conflict.shot_ids[0])"
            >#{{ conflict.shot_ids.join('/') }}<ArrowRight :size="9" /></button>
          </li>
        </ul>
        <p v-else class="audit-empty ok"><Check :size="12" />场景、调色、角色都接得上</p>
        <button type="button" class="more-btn" :disabled="!markdown" @click="copyMarkdown">
          <Copy :size="11" />复制账本 Markdown
        </button>
      </template>
    </template>
  </section>
</template>

<style scoped>
.audit-panel {
  margin-bottom: 14px;
  padding: 12px 14px;
  border: 1px solid #1b2739;
  border-radius: 10px;
  background: #080e18;
}
.audit-panel.bad {
  border-color: #5b2130;
}
.audit-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.head-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.score {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 8px;
  font-size: 14px;
  font-weight: 700;
  background: #101a2b;
  color: #e2e8f0;
}
.score.good {
  background: #0d201a;
  color: #6fca9a;
}
.score.warn {
  background: #2a1f0a;
  color: #fbbf24;
}
.score.bad {
  background: #2a1116;
  color: #fda4af;
}
.head-title b {
  display: block;
  font-size: 12px;
  color: #e2e8f0;
}
.head-title small {
  font-size: 8px;
  letter-spacing: 0.08em;
  color: #64748b;
}
.blocked-badge,
.pass-badge {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 9px;
}
.blocked-badge {
  border: 1px solid #5b2130;
  background: #2a1116;
  color: #fda4af;
}
.pass-badge {
  border: 1px solid #1f4d3a;
  background: #0d201a;
  color: #6fca9a;
}
.head-right {
  display: flex;
  align-items: center;
  gap: 6px;
}
.counts {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-right: 4px;
  font-size: 10px;
  color: #94a3b8;
}
.dot {
  width: 6px;
  height: 6px;
  border-radius: 999px;
  margin-left: 4px;
}
.dot.error {
  background: #fda4af;
}
.dot.warning {
  background: #fbbf24;
}
.dot.info {
  background: #7dd3fc;
}
.ghost-btn,
.repair-btn,
.more-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border: 1px solid #26364d;
  border-radius: 5px;
  background: #0d1626;
  color: #cbd5e1;
  font-size: 10px;
  padding: 4px 8px;
  cursor: pointer;
}
.repair-btn.strong {
  border-color: #7f5f18;
  background: #2a1f0a;
  color: #fbbf24;
}
.ghost-btn:disabled,
.repair-btn:disabled,
.more-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.repair-note {
  margin: 8px 0 0;
  font-size: 10px;
  color: #7dd3fc;
}
.audit-tabs {
  display: flex;
  gap: 6px;
  margin: 10px 0 8px;
}
.audit-tabs button {
  border: 1px solid transparent;
  border-radius: 5px;
  background: transparent;
  color: #64748b;
  font-size: 10px;
  padding: 3px 8px;
  cursor: pointer;
}
.audit-tabs button.active {
  border-color: #26364d;
  background: #0d1626;
  color: #e2e8f0;
}
.audit-empty {
  margin: 2px 0;
  font-size: 10px;
  color: #64748b;
  display: flex;
  align-items: center;
  gap: 4px;
}
.audit-empty.ok {
  color: #6fca9a;
}
.issue-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 6px;
}
.issue-list li {
  display: grid;
  grid-template-columns: auto auto 1fr auto auto;
  align-items: baseline;
  gap: 6px;
  padding: 5px 7px;
  border-left: 2px solid #26364d;
  border-radius: 4px;
  background: #0b1220;
}
.issue-list li.error {
  border-left-color: #fda4af;
}
.issue-list li.warning {
  border-left-color: #fbbf24;
}
.issue-list li.info {
  border-left-color: #7dd3fc;
}
.issue-icon {
  align-self: center;
}
.issue-list li.error .issue-icon {
  color: #fda4af;
}
.issue-list li.warning .issue-icon {
  color: #fbbf24;
}
.issue-list li.info .issue-icon {
  color: #7dd3fc;
}
.issue-code {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 8px;
  color: #64748b;
}
.issue-text {
  font-size: 10px;
  color: #cbd5e1;
  min-width: 0;
}
.issue-shot {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  border: 1px solid #26364d;
  border-radius: 4px;
  background: #0d1626;
  color: #94a3b8;
  font-size: 9px;
  padding: 1px 4px;
  cursor: pointer;
}
.issue-fix {
  font-size: 8px;
  color: #64748b;
}
.issue-fix.auto {
  color: #6fca9a;
}
.issue-mini {
  font-size: 8px;
}
.issue-hint {
  grid-column: 3 / -1;
  margin: 2px 0 0;
  font-size: 9px;
  color: #64748b;
}
.more-btn {
  margin-top: 8px;
  font-size: 9px;
}
.track-row {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
  margin-bottom: 5px;
}
.track-label {
  width: 30px;
  font-size: 9px;
  color: #64748b;
}
.track-chip {
  padding: 1px 6px;
  border: 1px solid #26364d;
  border-radius: 999px;
  background: #0d1626;
  font-size: 9px;
  color: #cbd5e1;
}
.track-empty {
  font-size: 9px;
  color: #64748b;
}
.spin {
  animation: spin 1s linear infinite;
}
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
