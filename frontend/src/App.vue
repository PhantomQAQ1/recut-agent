<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import LoginDialog from './components/LoginDialog.vue'
import UserMenu from './components/UserMenu.vue'
import AssetCenter from './components/AssetCenter.vue'
import CharacterEditor from './components/CharacterEditor.vue'
import ShotBoard from './components/ShotBoard.vue'
import RelationCanvas from './components/RelationCanvas.vue'
import RelationImagePicker from './components/RelationImagePicker.vue'
import type { RelationCanvasModel, RelationFocusRequest, RelationImage, RelationViewport } from './lib/relationCanvas'
import { syncShotNodes } from './lib/canvasSync'
import StoryboardStrip from './components/StoryboardStrip.vue'
import PlanPanel from './components/PlanPanel.vue'
import AuditPanel from './components/AuditPanel.vue'
import RefineDialog from './components/RefineDialog.vue'
import ExportDialog from './components/ExportDialog.vue'
import CharacterPicker from './components/CharacterPicker.vue'
import { ApiError, api } from './api/client'
import { useAuth } from './composables/useAuth'
import { useHistory } from './composables/useHistory'
import { anchorTokens, checkDrift, mergeAnchors, structuredAnchors } from './lib/consistency'
import { downloadBlob, downloadText, safeFilename, toCsv, toMarkdown } from './lib/export'
import type {
  AuditReport,
  ContinuityLedger,
  PromptLint,
  RepairResult,
  Shot,
  ShotPlan,
} from './lib/types'
import {
  useAssets,
  type Character,
  type TagCategory,
  type Tone,
} from './composables/useAssets'
import { ArrowDownToLine, ArrowRight, Check, ChevronDown, Clapperboard, Film, Layers3, LoaderCircle, LockKeyhole, Menu, Package, Plus, ScanLine, ShieldCheck, SlidersHorizontal, Sparkles, Upload, WandSparkles, X } from 'lucide-vue-next'

const models = ['即梦 Jimeng', '可灵 Kling', 'Runway Gen-3']
const model = ref(models[0])
const mode = ref<'forward' | 'reverse'>('forward')
const viewMode = ref<'grid' | 'list'>('grid')
const workspaceMode = ref<'board' | 'canvas'>('board')
const emptyCanvas = (): RelationCanvasModel => ({ nodes: [], edges: [], viewport: { x: 30, y: 30, zoom: 1 } })
const canvasDoc = ref<RelationCanvasModel>(emptyCanvas())
const imageNodeId = ref<string | null>(null)
let imagePickerEpoch = 0
const imagePickerBusy = ref(false)
const project = ref('黑神话：最后一盏灯')
/**
 * 剧情梗概：项目级字段，随 storyboard 一起保存。
 * 早前它只是个组件内变量，从来没进过文档，所以刷新就丢——
 * 现在老项目读出来是空串，靠 placeholder 提示，不会强行塞示例文案。
 */
const idea = ref('')
const ideaEmpty = computed(() => !idea.value.trim())
const ideaWarn = computed(() => {
  const length = idea.value.trim().length
  return length > 0 && (length < 20 || length > 500)
})
const style = ref('燃向踩点')
const styles = ['搞笑反转', '燃向踩点', '黑深残', '日常整活']
// 项目级角色：锚点从角色资产派生，不再让用户手打字符串（避免三处表述不一致）
const projectCharacterIds = ref<number[]>([])
// 项目补充词：画风、镜头语言这类不属于任何角色的词，仍然保留下手位
const extras = ref<string[]>([])
/** 由项目角色 + 补充词合成的锚点，生成/展开/微调都用它。 */
const projectAnchors = computed(() => {
  const tokens: string[] = []
  for (const character of assetCharacters.value) {
    if (projectCharacterIds.value.includes(character.id)) {
      tokens.push(...anchorTokens(character))
    }
  }
  const merged = [...tokens, ...extras.value].map((item) => item.trim()).filter(Boolean)
  return Array.from(new Set(merged))
})
/** 每个锚点在多少个镜头里真的出现了（只做统计与提示，不自动改写）。 */
const anchorStats = computed(() =>
  projectAnchors.value.map((text) => {
    const needle = text.toLowerCase()
    const hits = shots.value.filter((shot) =>
      `${shot.prompt}\n${shot.runwayPrompt}`.toLowerCase().includes(needle),
    ).length
    return { text, hits, total: shots.value.length }
  }),
)
/** G1：项目级结构化锚点，生成/计划/展开/微调都带上它。 */
const projectCharacterAnchors = computed(() =>
  structuredAnchors(assetCharacters.value, projectCharacterIds.value),
)
/** G1 / R1：跨镜头人物突变提示——前一镜还有、这一镜丢了的固定外观。 */
const driftIssues = computed(() => checkDrift(shots.value, assetCharacters.value))
/** 左栏锚点卡要展示的「token ← 来源标签」。 */
const anchorSources = computed(() => {
  const rows: { token: string; label: string; lock: string }[] = []
  const seen = new Set<string>()
  for (const character of assetCharacters.value) {
    if (!projectCharacterIds.value.includes(character.id)) continue
    for (const source of character.anchor?.sources ?? []) {
      const key = `${source.token}|${source.label}`
      if (seen.has(key)) continue
      seen.add(key)
      rows.push({ token: source.token, label: source.label, lock: source.lock_level })
    }
  }
  return rows
})
const loading = ref(false)
const toast = ref('')
const selectedFile = ref<File | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)
const shots = ref<Shot[]>([
  { id: 1, duration: '04s', scale: '特写 ECU', lens: '85mm', move: '急速推镜 Crash Zoom', title: '铜锣无风自鸣，天命人蓦然回首', description: '黄昏余晖落在古旧戏台。沉睡的铜锣突然震颤，近处扬起一层薄灰；天命人停步，眼神从松弛转为警觉。', prompt: 'golden circlet, monkey warrior, brown fur, 夕阳下的古戏台，铜锣无风自鸣，扬起细微尘埃。天命人突然回头，瞳孔映出暖金色余晖。电影级光影，浅景深，胶片颗粒，紧张氛围。', runwayPrompt: 'An 85mm extreme close-up of a bronze gong vibrating in an abandoned Chinese opera stage at golden hour. A monkey warrior with brown fur and a golden circlet suddenly turns back; dust drifts through warm amber light. Crash zoom, shallow depth of field, cinematic film grain, tense atmosphere.', edit: '', palette: 'from-amber-950 via-orange-950 to-slate-950', scene: 'lantern' },
  { id: 2, duration: '06s', scale: '中景 MS', lens: '50mm', move: '环绕跟拍 Orbit', title: '旧戏幕层层掀起，空台上显出一双脚印', description: '褪色戏幕被风般的力量缓缓卷起，镜头绕过天命人肩侧。空荡舞台积尘之上，多出一串湿润的脚印，延向黑暗。', prompt: 'golden circlet, monkey warrior, brown fur, 褪色戏幕无风自启，空旷戏台浮现湿漉漉的脚印。镜头环绕角色肩侧，远处烛火摇曳，冷暖交织的阴森电影感。高反差光影，神秘东方志怪氛围。', runwayPrompt: 'A 50mm medium shot orbiting a monkey warrior with brown fur and a golden circlet as faded opera curtains lift by themselves. Wet footprints appear across the dusty empty stage, leading into darkness. Flickering candlelight, cool-warm contrast, high-contrast cinematic lighting, mysterious folklore mood.', edit: '', palette: 'from-indigo-950 via-slate-900 to-amber-950', scene: 'curtain' },
  { id: 3, duration: '05s', scale: '全景 WS', lens: '28mm', move: '低机位升格 Low angle', title: '鼓点骤然炸响，天命人举棍迎向台上黑影', description: '鼓声切入的瞬间，天命人踏上戏台，金箍棒横扫，火星照亮帷幕后巨大的轮廓。画面定格在棍梢燃起的一点金光。', prompt: 'golden circlet, monkey warrior, brown fur, 天命人跃上古戏台挥动金箍棒，火星四溅，身后帷幕浮现巨大黑色轮廓。低角度升格镜头，金色火光勾勒毛发和盔甲，东方奇幻史诗电影，强烈戏剧张力。', runwayPrompt: 'A 28mm wide low-angle shot in slow motion: a monkey warrior with brown fur and a golden circlet leaps onto an ancient opera stage, staff sweeping as sparks scatter. A towering shadow emerges behind the curtain. Golden rim light, epic eastern fantasy cinema, dramatic tension.', edit: '', palette: 'from-red-950 via-amber-950 to-slate-950', scene: 'sparks' },
])
const activePrompt = (shot: Shot) => model.value.includes('Runway') ? shot.runwayPrompt : shot.prompt
const modelHint = computed(() => model.value.includes('Runway') ? '结构化英文提示词' : '中文自然语言提示词')
const formatSize = (size: number) => size < 1024 * 1024 ? `${(size / 1024).toFixed(1)} KB` : `${(size / (1024 * 1024)).toFixed(2)} MB`
function notify(message: string) { toast.value = message; window.setTimeout(() => toast.value = '', 2200) }
async function copyPrompt(shot: Shot) { try { await navigator.clipboard.writeText(activePrompt(shot)); notify('提示词已复制到剪贴板') } catch { notify('复制失败，请检查浏览器剪贴板权限') } }
async function generate() {
  if (loading.value || !isAuthenticated.value) return
  if (ideaEmpty.value) {
    notify('先写一句剧情梗概，再生成分镜')
    return
  }
  loading.value = true
  const generation = expansionGeneration
  try {
    // B4 阶段一：先出镜头计划，用户确认后再逐镜展开提示词。
    const data = await api.post<{ plan: ShotPlan }>('/api/v1/storyboard/plan', {
      idea: idea.value,
      style: style.value,
      anchors: projectAnchors.value,
      character_anchors: projectCharacterAnchors.value,
      model: model.value,
    })
    if (generation !== expansionGeneration) return
    if (!data.plan?.shots?.length) throw new Error('模型没有返回镜头计划')
    plan.value = data.plan
    resetExpansion()
    platformWarning.value = ''
    expandedShots.value = {}
    expandProgress.value = {}
    // G2：另两家平台版在后台补，不阻塞计划展示；失败也不打断用户
    requestPlatformFill(plan.value)
    const demo = data.plan.narrative?.startsWith('【演示数据')
    notify(
      demo
        ? '未配置模型 Key，以下是固定演示数据'
        : `已生成 ${data.plan.shots.length} 镜的计划，确认后展开提示词`,
    )
  } catch (error) {
    if (generation !== expansionGeneration) return
    const reason = error instanceof Error ? error.message : '未知错误'
    // 生成失败时面板里可能还留着上一次的计划，说明清楚避免误以为是新结果
    notify(
      plan.value
        ? `生成失败：${reason}（下方仍是上次保存的计划）`
        : `生成失败：${reason}`,
    )
  } finally {
    loading.value = false
  }
}
const PLATFORM_KEYS = ['jimeng', 'kling', 'runway'] as const
const platformWarning = ref('')
let expansionGeneration = 0
let platformFill: Promise<void> | null = null
function requestPlatformFill(target: ShotPlan) {
  const previous = platformFill
  const generation = expansionGeneration
  const operation = (async () => {
    if (previous) await previous
    if (generation === expansionGeneration) await fillPlatforms(target)
  })()
  platformFill = operation
  void operation.finally(() => { if (platformFill === operation) platformFill = null })
}
/**
 * G2：后台补齐另外两家平台的提示词。
 *
 * 计划阶段 a3 只产出当前平台的一版；这里异步补齐剩余平台，失败静默——
 * 页签保持"未生成"即可，绝不打断主流程。
 */
async function fillPlatforms(target: ShotPlan) {
  const generation = expansionGeneration
  const planned = target.shots
    .map((item) => item.agent_shot)
    .filter((item): item is Shot => Boolean(item))
  if (!planned.length) return

  // 平台版只属于生成它时的标准提示词；来源变化后整组缓存均已过期。
  for (const shot of planned) {
    if (shot.platform_source !== shot.prompt) {
      shot.platform_prompts = {}
      shot.platform_source = shot.prompt
    }
  }
  const wanted = PLATFORM_KEYS.filter((key) => planned.some((shot) => !shot.platform_prompts?.[key]?.trim()))
  if (!wanted.length) return

  try {
    const data = await api.post<{
      variants?: { shot_id: number; platform_prompts: Record<string, string>; source?: string }[]
      warning?: string | null
    }>('/api/v1/storyboard/platforms', {
      shots: planned,
      platforms: wanted,
      style: style.value,
      anchors: projectAnchors.value,
      character_anchors: projectCharacterAnchors.value,
    })
    if (generation !== expansionGeneration) return
    if (plan.value === target || expansionTarget === target) platformWarning.value = data.warning ?? ''
    for (const variant of data.variants ?? []) {
      for (const item of target.shots) {
        const original = item.agent_shot
        if (!original || original.id !== variant.shot_id || original.prompt !== variant.source) continue
        const merge = (shot: Shot) => {
          if (shot.platform_source !== variant.source) {
            shot.platform_prompts = {}
            shot.platform_source = variant.source
          }
          const missing = Object.fromEntries(Object.entries(variant.platform_prompts).filter(
            ([key]) => !shot.platform_prompts?.[key]?.trim(),
          ))
          shot.platform_prompts = { ...(shot.platform_prompts ?? {}), ...missing }
        }
        merge(original)
        if (expansionTarget === target) {
          const expanded = expandedShots.value[item.index]
          if (expanded && expanded.prompt === variant.source) merge(expanded)
          const liveId = expansionMode.value === 'append' ? appendIds[item.index] : (expanded?.id ?? item.index)
          const live = shots.value.find((shot) => shot.id === liveId && shot.prompt === variant.source)
          if (live) merge(live)
        }
      }
    }
  } catch (error) {
    if (generation === expansionGeneration && (plan.value === target || expansionTarget === target)) platformWarning.value = `平台版补齐失败：${error instanceof Error ? error.message : '未知错误'}`
  }
}

// ---- G3：提示词结构体检 ---------------------------------------------------
const lintByShot = ref<Record<number, PromptLint>>({})
const lintLabels = ref<Record<string, string>>({})
const lintSummary = ref({ total: 0, missing_any: 0, over_limit: 0 })
let lintTimer: number | undefined

/** 体检是纯规则计算，便宜；但按键时每字一请求没必要，统一防抖。 */
function scheduleLint() {
  window.clearTimeout(lintTimer)
  lintTimer = window.setTimeout(() => void refreshLint(), 900)
}

async function refreshLint() {
  if (!shots.value.length || !isAuthenticated.value) {
    lintByShot.value = {}
    lintSummary.value = { total: 0, missing_any: 0, over_limit: 0 }
    return
  }
  try {
    const data = await api.post<{
      shots: (PromptLint & { shot_id: number })[]
      summary: { total: number; missing_any: number; over_limit: number }
      labels: Record<string, string>
    }>('/api/v1/storyboard/lint', {
      shots: shots.value,
      anchors: projectAnchors.value,
      character_anchors: projectCharacterAnchors.value,
      platform: model.value,
    })
    const map: Record<number, PromptLint> = {}
    for (const item of data.shots ?? []) map[item.shot_id] = item
    lintByShot.value = map
    lintLabels.value = data.labels ?? {}
    lintSummary.value = data.summary ?? { total: 0, missing_any: 0, over_limit: 0 }
  } catch {
    /* 体检失败不影响编辑 */
  }
}

watch(shots, scheduleLint, { deep: true })

// ---- H 组：整片体检 + 连续性账本 + 自动修复 -------------------------------
const auditReport = ref<AuditReport | null>(null)
const auditLedger = ref<ContinuityLedger | null>(null)
const auditMarkdown = ref('')
const auditBusy = ref(false)
const repairing = ref(false)
const repairNote = ref('')
let auditTimer: number | undefined

/** 体检和账本都是纯规则计算，一起请求：拆成两次串行只会让面板闪两下。 */
function scheduleAudit() {
  window.clearTimeout(auditTimer)
  auditTimer = window.setTimeout(() => void refreshAudit(), 1100)
}

function auditPayload() {
  return {
    shots: shots.value,
    anchors: projectAnchors.value,
    character_anchors: projectCharacterAnchors.value,
  }
}

async function refreshAudit() {
  if (!shots.value.length || !isAuthenticated.value) {
    auditReport.value = null
    auditLedger.value = null
    auditMarkdown.value = ''
    return
  }
  auditBusy.value = true
  try {
    const [report, continuity] = await Promise.all([
      api.post<AuditReport>('/api/v1/storyboard/audit', { ...auditPayload(), platform: model.value }),
      api.post<{ ledger: ContinuityLedger; markdown: string }>('/api/v1/storyboard/continuity', auditPayload()),
    ])
    auditReport.value = report
    auditLedger.value = continuity.ledger ?? null
    auditMarkdown.value = continuity.markdown ?? ''
  } catch {
    /* 体检失败不影响编辑，保留上一次结果 */
  } finally {
    auditBusy.value = false
  }
}

async function runRepair(strategy: 'auto' | 'both') {
  if (repairing.value || !shots.value.length || !isAuthenticated.value) return
  repairing.value = true
  repairNote.value = ''
  try {
    const result = await api.post<RepairResult>('/api/v1/storyboard/repair', {
      ...auditPayload(),
      style: style.value,
      model: model.value,
      strategy,
    })
    shots.value = result.shots
    const touched = result.applied.filter((item) => item.actions.length).length
    const modeLabel =
      result.mode === 'auto_only' ? '仅规则修复' : result.mode === 'llm' ? '仅模型重写' : '规则 + 模型'
    repairNote.value = `改动了 ${touched} 镜（${modeLabel}）${result.note ? ` · ${result.note}` : ''}`
    notify(`修复完成：${touched} 镜有改动`)
    await Promise.all([refreshLint(), refreshAudit()])
  } catch (error) {
    notify(error instanceof ApiError ? error.message : '修复失败，请稍后重试')
  } finally {
    repairing.value = false
  }
}

/** 从体检结论跳回具体那一镜：先切回工作台，再等一帧滚动。 */
function locateAuditShot(shotId: number) {
  const index = shots.value.findIndex((shot) => shot.id === shotId)
  if (index < 0) return
  if (workspaceMode.value !== 'board') workspaceMode.value = 'board'
  void nextTick(() => scrollToShot(index))
}

async function copyText(text: string) {
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    notify('已复制到剪贴板')
  } catch {
    notify('复制失败，请检查浏览器剪贴板权限')
  }
}

watch(shots, scheduleAudit, { deep: true })

function acceptFile(file?: File) { if (!file) return; selectedFile.value = file; notify(`已选择素材：${file.name}`) }function onFileChange(event: Event) { acceptFile((event.target as HTMLInputElement).files?.[0]) }
function onDrop(event: DragEvent) { acceptFile(event.dataTransfer?.files?.[0]) }
async function reverse() {
  if (loading.value || !isAuthenticated.value) return
  if (!selectedFile.value) { notify('请先上传视频或图片素材'); return }
  loading.value = true
  try {
    const body = new FormData()
    body.append('file', selectedFile.value)
    body.append('model', model.value)
    body.append('anchors', projectAnchors.value.join(','))
    const data = await api.upload<{ shots?: Shot[] }>('/api/v1/storyboard/reverse', body)
    const next = data.shots ?? []
    if (!next.length) throw new Error('没有解析出镜头，请更换素材后重试')
    shots.value = next
    notify(`已解析 ${next.length} 个镜头`)
  } catch (error) {
    notify(`解析失败：${error instanceof Error ? error.message : '未知错误'}`)
  } finally {
    loading.value = false
  }
}
async function refineShot(payload: { shot: Shot; instruction: string }) {
  if (refiningId.value !== null || !isAuthenticated.value) return
  refiningId.value = payload.shot.id
  try {
    // B1：真正调用模型，返回候选后由用户确认，不直接覆盖。
    const data = await api.post<{ shot: Shot }>('/api/v1/storyboard/refine', {
      shot: payload.shot,
      instruction: payload.instruction,
      model: model.value,
      // F1：把该镜绑定的角色锚点并入本次微调请求
      anchors: mergeAnchors(projectAnchors.value, payload.shot, assetCharacters.value),
      // G1：结构化锚点让后端按锁级区分"固定外观不能改 / 可变状态可以改"
      character_anchors: structuredAnchors(
        assetCharacters.value,
        payload.shot.character_ids ?? projectCharacterIds.value,
      ),
    })
    refineCandidate.value = {
      before: { ...payload.shot },
      after: data.shot,
      instruction: payload.instruction,
    }
  } catch (error) {
    notify(`微调失败：${error instanceof Error ? error.message : '未知错误'}`)
  } finally {
    refiningId.value = null
  }
}
function toggleProjectCharacter(id: number) {
  projectCharacterIds.value = projectCharacterIds.value.includes(id)
    ? projectCharacterIds.value.filter((item) => item !== id)
    : [...projectCharacterIds.value, id]
}

function addExtra() {
  const value = window.prompt('添加项目补充词（画风 / 镜头语言等）')
  const text = value?.trim()
  if (!text) return
  if (projectAnchors.value.includes(text)) {
    notify('这个锚点已经在列表里了')
    return
  }
  extras.value = [...extras.value, text]
}

function removeExtra(text: string) {
  extras.value = extras.value.filter((item) => item !== text)
}

function addShot() { const previous = shots.value[shots.value.length - 1]; shots.value.push({ ...previous, id: Date.now(), title: '新镜头：点击此处开始创作', description: '为这个镜头补充核心剧情与画面描述……', prompt: `${projectAnchors.value.join(', ')}, 新镜头画面描述，电影级光影，细腻质感。`, runwayPrompt: `Cinematic shot, ${projectAnchors.value.join(', ')}, describe the new scene, cinematic lighting.`, edit: '' }) }

function removeShot(shot: Shot) {
  const index = shots.value.findIndex((item) => item.id === shot.id)
  if (index === -1) return
  if (!window.confirm(`删除「${shot.title || '该镜头'}」？此操作不可恢复。`)) return
  history.commit()
  const removed = shots.value[index]
  const currentCanvas = canvasModel.value
  const removedNodes = new Set(currentCanvas.nodes.filter(node => node.type === 'shot' && node.shotId === shot.id).map(node => node.id))
  canvasDoc.value = { ...currentCanvas, nodes: currentCanvas.nodes.filter(node => !removedNodes.has(node.id)), edges: currentCanvas.edges.filter(edge => !removedNodes.has(edge.source) && !removedNodes.has(edge.target)) }
  shots.value.splice(index, 1)
  history.commit()
  // 共享选中索引跟随删除位置校正，避免高亮跳到相邻卡片
  if (activeShotIndex.value === index) activeShotIndex.value = null
  else if (activeShotIndex.value !== null && activeShotIndex.value > index) activeShotIndex.value -= 1
  // 清理可能残留的"删除中"微调状态
  if (refineCandidate.value?.after.id === shot.id) refineCandidate.value = null
  if (refiningId.value === shot.id) refiningId.value = null
  notify(`已删除「${removed?.title || '该镜头'}」`)
}

// ---- A1：重排 ----

function moveShot({ from, to }: { from: number; to: number }) {
  if (to < 0 || to >= shots.value.length || from === to) return
  const next = [...shots.value]
  const [moved] = next.splice(from, 1)
  if (!moved) return
  next.splice(to, 0, moved)
  shots.value = next
  activeShotIndex.value = to
}

// ---- F1 / F2：角色绑定与一致性 ----

const bindingShot = ref<Shot | null>(null)

function openBinding(shot: Shot) {
  bindingShot.value = shot
}

function applyBinding(ids: number[]) {
  if (!bindingShot.value) return
  bindingShot.value.character_ids = ids
  bindingShot.value = null
  notify(ids.length ? `已绑定 ${ids.length} 个角色` : '已解除全部角色绑定')
}

/** 把缺失的锚点补到提示词开头（项目锚点 + 该镜绑定角色的锚点）。 */
function injectMissing(shot: Shot) {
  const tokens = mergeAnchors(projectAnchors.value, shot, assetCharacters.value)
  if (!tokens.length) {
    notify('还没有可注入的锚点：先在左侧选择角色')
    return
  }
  const missingFor = (prompt: string) => tokens.filter((token) => !prompt.toLowerCase().includes(token.toLowerCase()))
  const missingChinese = missingFor(shot.prompt)
  const missingEnglish = missingFor(shot.runwayPrompt)
  if (!missingChinese.length && !missingEnglish.length) {
    notify('提示词里已经包含这些锚点')
    return
  }
  if (missingChinese.length) shot.prompt = `${missingChinese.join(', ')}, ${shot.prompt}`.trim()
  if (missingEnglish.length) shot.runwayPrompt = `${missingEnglish.join(', ')}, ${shot.runwayPrompt}`.trim()
  notify(`已补齐 ${new Set([...missingChinese, ...missingEnglish]).size} 个锚点`)
}

// ---- A2：撤销 / 重做 ----

const history = useHistory(
  () => ({ shots: shots.value, nodes: canvasDoc.value.nodes, edges: canvasDoc.value.edges }),
  (next) => {
    shots.value = next.shots
    canvasDoc.value = { ...canvasDoc.value, nodes: next.nodes, edges: next.edges }
  },
)

// ---- A3：快捷键 ----

function isTypingTarget(target: EventTarget | null): boolean {
  const element = target as HTMLElement | null
  if (!element || !element.tagName) return false
  return (
    ['INPUT', 'TEXTAREA', 'SELECT'].includes(element.tagName) || element.isContentEditable === true
  )
}

function onKeydown(event: KeyboardEvent) {
  if (event.isComposing) return
  // 任何弹层打开时都不触发故事板快捷键，否则 Delete 会误删弹层背后的镜头
  if (
    assetCenterOpen.value ||
    editorOpen.value ||
    exportOpen.value ||
    bindingShot.value !== null ||
    refineCandidate.value !== null ||
    imageNodeId.value !== null
  ) {
    return
  }
  const meta = event.ctrlKey || event.metaKey
  const key = event.key.toLowerCase()

  if (meta && key === 's') {
    event.preventDefault()
    void manualSave()
    return
  }
  if (workspaceMode.value === 'canvas' && isTypingTarget(event.target) && meta && (key === 'z' || key === 'y')) return
  if (meta && key === 'z') {
    event.preventDefault()
    if (event.shiftKey) history.redo()
    else history.undo()
    return
  }
  if (meta && key === 'y') {
    event.preventDefault()
    history.redo()
    return
  }
  if (meta && event.key === 'Enter') {
    event.preventDefault()
    if (!loading.value && !plan.value) void generate()
    return
  }

  // 在输入框里打字时不要吃掉方向键/删除键
  if (isTypingTarget(event.target)) return

  if (workspaceMode.value === 'canvas') return
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    if (!shots.value.length) return
    event.preventDefault()
    const current = activeShotIndex.value ?? 0
    const next =
      event.key === 'ArrowDown'
        ? Math.min(shots.value.length - 1, current + 1)
        : Math.max(0, current - 1)
    scrollToShot(next)
    return
  }

  if (event.key === 'Delete' || event.key === 'Backspace') {
    const index = activeShotIndex.value
    const shot = index === null ? undefined : shots.value[index]
    if (!shot) return
    event.preventDefault()
    removeShot(shot)
  }
}

// --------------------------------------------------------------------------- //
// 故事板：镜头计划（B4）、单镜微调（B1）、参考首帧（C1）、导出（E1/E3）
// --------------------------------------------------------------------------- //

const plan = ref<ShotPlan | null>(null)
/** 本次计划已展开的镜头，按 plan index 存放；避免和已有 shots 的 id 混淆。 */
const expandedShots = ref<Record<number, Shot>>({})
const expandProgress = ref<Record<number, 'pending' | 'done' | 'error'>>({})
const expanding = ref(false)
/** 展开结果如何落到故事板：替换现有卡片，或追加到末尾。 */
const expansionMode = ref<'replace' | 'append'>('replace')
/** 追加模式下，展开前的故事板快照与起始 id。 */
let appendBase: Shot[] = []
let appendIds: Record<number, number> = {}
let expansionStarted = false
let expansionTarget: ShotPlan | null = null
let insertedIndexes = new Set<number>()

function resetExpansion() {
  expansionGeneration++
  expanding.value = false
  appendBase = []
  appendIds = {}
  expansionStarted = false
  expansionTarget = null
  insertedIndexes = new Set()
}
const refiningId = ref<number | null>(null)
const refineCandidate = ref<{ before: Shot; after: Shot; instruction: string } | null>(null)
const exportOpen = ref(false)
const exporting = ref(false)
const activeShotIndex = ref<number | null>(null)
const uploadTarget = ref<Shot | null>(null)
const referenceInput = ref<HTMLInputElement | null>(null)

function updatePlan(next: ShotPlan) {
  plan.value = next
  expandedShots.value = {}
  expandProgress.value = {}
  resetExpansion()
}

function cancelPlan() {
  if (expanding.value) return
  plan.value = null
  expandedShots.value = {}
  expandProgress.value = {}
  platformWarning.value = ''
  resetExpansion()
}

function refreshFromExpansion(current: ShotPlan) {
  const ordered = current.shots
    .map((item) => expandedShots.value[item.index])
    .filter((shot): shot is Shot => Boolean(shot))
  if (!ordered.length) return

  if (expansionMode.value === 'append') {
    // 每个计划索引预分配 ID，完成顺序或重试都不会改变已显示卡片的身份。
    for (const item of current.shots) {
      const expanded = expandedShots.value[item.index]
      if (!expanded || insertedIndexes.has(item.index)) continue
      const id = appendIds[item.index]!
      const position = current.shots.findIndex((other) =>
        insertedIndexes.has(other.index) && other.index !== item.index &&
        current.shots.indexOf(other) > current.shots.indexOf(item) &&
        shots.value.some((shot) => shot.id === appendIds[other.index]),
      )
      const nextId = position < 0 ? undefined : appendIds[current.shots[position]!.index]
      const livePosition = nextId === undefined ? -1 : shots.value.findIndex((shot) => shot.id === nextId)
      shots.value.splice(livePosition < 0 ? shots.value.length : livePosition, 0, { ...expanded, id })
      insertedIndexes.add(item.index)
    }
    return
  }
  for (const item of current.shots) {
    const expanded = expandedShots.value[item.index]
    if (!expanded || insertedIndexes.has(item.index)) continue
    if (!insertedIndexes.size) shots.value = []
    const later = current.shots.slice(current.shots.indexOf(item) + 1).find((other) => insertedIndexes.has(other.index) && shots.value.some((shot) => shot.id === expandedShots.value[other.index]?.id))
    const position = later ? shots.value.findIndex((shot) => shot.id === expandedShots.value[later.index]?.id) : -1
    shots.value.splice(position < 0 ? shots.value.length : position, 0, expanded)
    insertedIndexes.add(item.index)
  }
}

/** B4 阶段二：逐镜并发展开；已完成的镜头不会重复请求，失败可单独重试。 */
async function confirmPlan(mode: 'replace' | 'append' = 'replace') {
  const current = plan.value
  if (!current || expanding.value || !isAuthenticated.value) return
  const generation = expansionGeneration

  // 覆盖确认：故事板上已有卡片时，替不替换由用户明确选择，不能静默清空
  if (!expansionStarted && mode === 'replace' && shots.value.length) {
    const confirmed = window.confirm(
      `展开后会替换故事板上现有的 ${shots.value.length} 张卡片。\n原内容可以用 Ctrl+Z 撤销，继续？`,
    )
    if (!confirmed) return
  }

  if (!expansionStarted) {
    expansionStarted = true
    expansionTarget = current
    expansionMode.value = mode
    if (mode === 'append') {
      appendBase = shots.value.map((shot) => ({ ...shot }))
      const start = Math.max(0, ...appendBase.map((shot) => shot.id)) + 1
      appendIds = Object.fromEntries(current.shots.map((item, offset) => [item.index, start + offset]))
    } else {
      appendBase = []
    }
  }

  expanding.value = true
  try {
    const pending = current.shots.filter((item) => !expandedShots.value[item.index])
    if (!pending.length) {
      plan.value = null
      return
    }

    expandProgress.value = {
      ...expandProgress.value,
      ...Object.fromEntries(pending.map((item) => [item.index, 'pending' as const])),
    }

    const queue = [...pending]
    const worker = async () => {
      while (queue.length) {
        const item = queue.shift()
        if (!item) return
        try {
          const data = await api.post<{ shot: Shot }>('/api/v1/storyboard/shot', {
            idea: idea.value,
            style: style.value,
            anchors: projectAnchors.value,
            character_anchors: projectCharacterAnchors.value,
            // G1：展开阶段还没有这一镜的绑定，沿用项目级角色；
            // 后端据此做镜头级过滤，避免混入未出场角色。
            character_ids: projectCharacterIds.value,
            model: model.value,
            plan: current,
            index: item.index,
          })
          if (generation !== expansionGeneration) return
          if (item.agent_shot && data.shot.platform_source === item.agent_shot.prompt) {
            data.shot.platform_prompts = {
              ...item.agent_shot.platform_prompts,
              ...data.shot.platform_prompts,
            }
          }
          expandedShots.value = { ...expandedShots.value, [item.index]: data.shot }
          expandProgress.value = { ...expandProgress.value, [item.index]: 'done' }
          refreshFromExpansion(current)
        } catch {
          if (generation !== expansionGeneration) return
          expandProgress.value = { ...expandProgress.value, [item.index]: 'error' }
        }
      }
    }

    // 并发 3 路：够快，也不会把模型服务打满
    await Promise.all(Array.from({ length: Math.min(3, pending.length) }, worker))

    if (generation !== expansionGeneration) return
    // 展开可能因编辑计划而重新生成提示词；针对实际成品再补一次。
    for (const item of current.shots) {
      const expanded = expandedShots.value[item.index]
      if (expanded) item.agent_shot = expanded
    }
    if (current.shots.some((item) => {
      const shot = expandedShots.value[item.index]
      return shot && (shot.platform_source !== shot.prompt || PLATFORM_KEYS.some((key) => !shot.platform_prompts?.[key]?.trim()))
    })) requestPlatformFill(current)
    const failed = current.shots.filter((item) => !expandedShots.value[item.index])
    if (failed.length) {
      notify(`${failed.length} 镜展开失败，可再点一次「确认并展开」只重试失败的镜头`)
    } else {
      refreshFromExpansion(current)
      plan.value = null
      expandedShots.value = {}
      expandProgress.value = {}
      notify(`已展开 ${current.shots.length} 个镜头`)
    }
  } finally {
    if (generation === expansionGeneration) expanding.value = false
  }
}

function applyRefine() {
  const candidate = refineCandidate.value
  if (!candidate) return
  const target = shots.value.find((shot) => shot.id === candidate.after.id)
  if (target) {
    target.title = candidate.after.title
    target.description = candidate.after.description
    target.prompt = candidate.after.prompt
    target.runwayPrompt = candidate.after.runwayPrompt
    target.duration = candidate.after.duration
    target.scale = candidate.after.scale
    target.lens = candidate.after.lens
    target.move = candidate.after.move
    target.palette = candidate.after.palette
    target.scene = candidate.after.scene
    target.edit = ''
  }
  refineCandidate.value = null
  notify('已采用这次修改')
}

function cancelRefine() {
  refineCandidate.value = null
}

// ---- C1：参考首帧 ----

function requestUpload(shot: Shot) {
  uploadTarget.value = shot
  referenceInput.value?.click()
}

/** 大图先在本地压到 1280px，省流量也避免撞上后端 5MB 限制。 */
async function compressImage(file: File, maxEdge = 1280): Promise<File> {
  if (file.size <= 400 * 1024) return file
  try {
    const bitmap = await createImageBitmap(file)
    const scale = Math.min(1, maxEdge / Math.max(bitmap.width, bitmap.height))
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(bitmap.width * scale))
    canvas.height = Math.max(1, Math.round(bitmap.height * scale))
    const context = canvas.getContext('2d')
    if (!context) return file
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    const blob = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob(resolve, 'image/jpeg', 0.85),
    )
    if (!blob) return file
    return new File([blob], `${file.name.replace(/\.[^.]+$/, '')}.jpg`, { type: 'image/jpeg' })
  } catch {
    return file
  }
}

async function onReferenceSelected(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  const target = uploadTarget.value
  input.value = ''
  uploadTarget.value = null
  if (!file || !target) return
  try {
    const prepared = await compressImage(file)
    const form = new FormData()
    form.append('file', prepared, prepared.name)
    const data = await api.upload<{ id: number }>('/api/v1/uploads', form)
    target.reference_image_id = data.id
    notify('已设置参考首帧')
  } catch (error) {
    notify(`首帧上传失败：${error instanceof Error ? error.message : '未知错误'}`)
  }
}

function removeReference(shot: Shot) {
  shot.reference_image_id = null
  notify('已移除参考首帧')
}

// ---- E1 / E3：导出 ----

function openExport() {
  if (!shots.value.length) {
    notify('还没有镜头可以导出')
    return
  }
  exportOpen.value = true
}

async function runExport(format: 'md' | 'csv' | 'jianying' | 'overseas') {
  if (exporting.value) return
  exporting.value = true
  try {
    const exportId = projectId.value
    const exportEpoch = projectEpoch
    const base = safeFilename(project.value)
    if (format === 'md') {
      downloadText(
        `${base}.md`,
        toMarkdown(project.value, shots.value, model.value),
        'text/markdown;charset=utf-8',
      )
    } else if (format === 'csv') {
      downloadText(`${base}.csv`, toCsv(shots.value), 'text/csv;charset=utf-8')
    } else {
      if (exportId === null) throw new Error('项目尚未保存，请稍后再试')
      if (!(await flushSave()) || projectEpoch !== exportEpoch || projectId.value !== exportId) {
        throw new Error('保存未完成或项目已切换，请检查保存状态后重试')
      }
      const version = projectVersion.value
      const endpoint = format === 'overseas' ? 'overseas' : 'jianying'
      const response = await fetch(`/api/v1/projects/${exportId}/export/${endpoint}?expected_version=${version}`, {
        credentials: 'include',
      })
      if (!response.ok) {
        const detail = (await response.json().catch(() => ({}))) as { detail?: string }
        throw new Error(detail.detail ?? `HTTP ${response.status}`)
      }
      downloadBlob(`${base}-${format === 'overseas' ? 'overseas-assets' : 'jianying-draft'}.zip`, await response.blob())
    }
    exportOpen.value = false
    notify('导出已开始')
  } catch (error) {
    notify(`导出失败：${error instanceof Error ? error.message : '未知错误'}`)
  } finally {
    exporting.value = false
  }
}

// ---- C3：缩略导航 ----

function scrollToShot(index: number) {
  activeShotIndex.value = index
  document
    .getElementById(`shot-card-${index}`)
    ?.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

/** 滚动时高亮离视口顶部最近的卡片（缩略条跟随）。 */
function onViewportScroll() {
  if (!shots.value.length) return
  let bestIndex: number | null = null
  let bestDistance = Number.POSITIVE_INFINITY
  document.querySelectorAll<HTMLElement>('[data-shot-index]').forEach((element) => {
    const distance = Math.abs(element.getBoundingClientRect().top - 140)
    if (distance < bestDistance) {
      bestDistance = distance
      bestIndex = Number(element.dataset.shotIndex)
    }
  })
  if (bestIndex !== null) activeShotIndex.value = bestIndex
}

// --------------------------------------------------------------------------- //
// 认证 + 项目持久化
// --------------------------------------------------------------------------- //

const { user, isAuthenticated, bootstrapping, bootstrap } = useAuth()

type ProjectSummary = { id: number; name: string; updated_at: string }
type StoryboardDoc = {
  shots: Shot[]
  style: string
  model: string
  /** 剧情梗概（项目级） */
  idea: string
  /** 项目级角色（锚点由角色资产派生） */
  character_ids: number[]
  /** 项目补充词（画风 / 镜头语言） */
  extras: string[]
  plan?: ShotPlan | null
  canvas?: RelationCanvasModel
  /** 旧版本字段：只在读取历史项目时兼容，不再写入 */
  anchors?: string[]
}

const projectId = ref<number | null>(null)
/** 当前项目的乐观锁版本号；保存时带回去，防止两个标签页互相覆盖。 */
const projectVersion = ref<number>(1)
const projectList = ref<ProjectSummary[]>([])
const projectMenuOpen = ref(false)
const saveState = ref<'idle' | 'saving' | 'saved' | 'error' | 'conflict'>('idle')
const saveMessage = ref('')
// 载入项目期间不要触发自动保存，否则会用旧数据覆盖刚打开的项目。
let hydrating = false
let saveTimer: number | undefined
let projectEpoch = 0
let editRevision = 0
let savedRevision = 0
let saveInFlight: Promise<boolean> | null = null
const projectTransition = ref(false)

const canvasModel = computed<RelationCanvasModel>(() => syncShotNodes(canvasDoc.value, shots.value))
function updateCanvas(value: RelationCanvasModel) { canvasDoc.value = value }
function updateViewport(viewport: RelationViewport) { canvasDoc.value = { ...canvasDoc.value, viewport } }
/**
 * 从分镜卡片跳到画布：记录焦点请求，画布挂载后会居中并高亮对应卡片。
 * nonce 递增，保证连续点同一张卡片也会重新聚焦。
 */
const canvasFocus = ref<RelationFocusRequest | null>(null)
let canvasFocusNonce = 0
function focusShotOnCanvas(shotId: number) {
  canvasFocus.value = { shotId, nonce: ++canvasFocusNonce }
}
function locateShotInCanvas(index: number) {
  const shot = shots.value[index]
  if (!shot) return
  activeShotIndex.value = index
  workspaceMode.value = 'canvas'
  focusShotOnCanvas(shot.id)
}
function onCanvasActivate(shotId: number) {
  const index = shots.value.findIndex(shot => shot.id === shotId)
  if (index >= 0) activeShotIndex.value = index
}
function backToBoard() {
  workspaceMode.value = 'board'
  const index = activeShotIndex.value
  if (index != null) void nextTick(() => scrollToShot(index))
}
// 切到画布时自动聚焦当前选中的镜头；没有选中则保持原视口。
watch(workspaceMode, (next) => {
  if (next !== 'canvas') return
  const index = activeShotIndex.value
  const shot = index != null ? shots.value[index] : null
  if (shot) focusShotOnCanvas(shot.id)
})
function openCanvasShot(id: number) {
  const index = shots.value.findIndex(shot => shot.id === id)
  if (index < 0) return
  workspaceMode.value = 'board'
  void nextTick(() => scrollToShot(index))
}
function chooseCanvasImage(nodeId: string) { imagePickerEpoch = projectEpoch; imageNodeId.value = nodeId }
function applyCanvasImage(image: RelationImage) {
  if (imagePickerEpoch === projectEpoch && imageNodeId.value) {
    const node = canvasModel.value.nodes.find(item => item.id === imageNodeId.value)
    if (node && node.type !== 'shot') updateCanvas({ ...canvasModel.value, nodes: canvasModel.value.nodes.map(item => item.id === node.id ? { ...item, image } : item) })
  }
  imageNodeId.value = null
  imagePickerBusy.value = false
}

function storyboardDoc(): StoryboardDoc {
  return {
    shots: shots.value,
    style: style.value,
    model: model.value,
    idea: idea.value,
    character_ids: projectCharacterIds.value,
    extras: extras.value,
    plan: plan.value,
    canvas: canvasModel.value,
  }
}

function applyStoryboard(doc: Partial<StoryboardDoc> | undefined) {
  if (!doc) return
  imageNodeId.value = null
  imagePickerBusy.value = false
  canvasDoc.value = doc.canvas && Array.isArray(doc.canvas.nodes) && Array.isArray(doc.canvas.edges) && doc.canvas.viewport ? doc.canvas : emptyCanvas()
  if (Array.isArray(doc.shots)) shots.value = doc.shots as Shot[]
  if (typeof doc.style === 'string') style.value = doc.style
  if (typeof doc.model === 'string') model.value = doc.model
  // 老项目没有 idea 字段：给空串，靠 placeholder 提示，不覆盖成示例文案
  idea.value = typeof doc.idea === 'string' ? doc.idea : ''

  projectCharacterIds.value = Array.isArray(doc.character_ids)
    ? (doc.character_ids as number[])
    : []
  if (Array.isArray(doc.extras)) {
    extras.value = doc.extras as string[]
  } else if (Array.isArray(doc.anchors)) {
    // 老项目没有 extras：把原来的自由锚点降级成"项目补充词"，
    // 提示词里的注入行为不变，用户再逐步改成按角色选择。
    extras.value = doc.anchors as string[]
  } else {
    extras.value = []
  }

  // 计划也随项目保存，刷新后可以继续展开未完成的镜头。
  plan.value = (doc.plan as ShotPlan | null | undefined) ?? null
  expandedShots.value = {}
  resetExpansion()
  platformWarning.value = ''
  expandProgress.value = {}
  // 换项目后清空撤销栈，避免撤销到上一个项目的内容
  history.reset()
}

async function refreshProjects() {
  try {
    const data = await api.get<{ projects: ProjectSummary[] }>('/api/v1/projects')
    projectList.value = data.projects
  } catch {
    /* 列表拉取失败不影响继续编辑 */
  }
}

async function openProject(id: number) {
  const epoch = ++projectEpoch
  resetExpansion()
  window.clearTimeout(saveTimer)
  saveTimer = undefined
  hydrating = true
  try {
    const data = await api.get<{
      id: number
      name: string
      version: number
      storyboard: Partial<StoryboardDoc>
    }>(`/api/v1/projects/${id}`)
    if (epoch !== projectEpoch) return
    projectId.value = data.id
    projectVersion.value = data.version ?? 1
    editRevision = 0
    savedRevision = 0
    project.value = data.name
    applyStoryboard(data.storyboard)
    saveState.value = 'saved'
    saveMessage.value = '刚刚'
  } catch (error) {
    notify(error instanceof Error ? `打开项目失败：${error.message}` : '打开项目失败')
  } finally {
    projectMenuOpen.value = false
    if (epoch === projectEpoch) hydrating = false
  }
}

async function createProject() {
  // 先把手头未保存的改动落盘，否则新建项目会把它们丢掉
  if (projectTransition.value || exporting.value) return
  projectTransition.value = true
  try {
    if (!(await flushSave())) { notify('保存未完成，无法新建项目'); return }
    const data = await api.post<{ id: number }>('/api/v1/projects', {
      name: '未命名项目',
      storyboard: {
        shots: [],
        style: style.value,
        model: model.value,
        // 新建项目刻意留空，让用户自己写；示例文案只放在 placeholder 里
        idea: '',
        character_ids: projectCharacterIds.value,
        extras: extras.value,
      },
    })
    await refreshProjects()
    await openProject(data.id)
    notify('已创建新项目')
  } catch (error) {
    notify(error instanceof Error ? `新建项目失败：${error.message}` : '新建项目失败')
  } finally {
    projectTransition.value = false
  }
}

async function switchProject(id: number) {
  if (id === projectId.value) {
    projectMenuOpen.value = false
    return
  }
  if (projectTransition.value || exporting.value) return
  projectTransition.value = true
  try {
    if (!(await flushSave())) { notify('保存未完成，无法切换项目'); return }
    await openProject(id)
  } finally {
    projectTransition.value = false
  }
}

/** 立即把待保存的改动写库（绕过 1.2s 防抖）。 */
async function flushSave(): Promise<boolean> {
  if (projectId.value === null || !isAuthenticated.value) return false
  window.clearTimeout(saveTimer)
  saveTimer = undefined
  if (saveState.value === 'conflict') return false
  return persistProject()
}

/** Ctrl/⌘+S：立即落盘（绕过防抖）。 */
async function manualSave() {
  if (projectId.value === null) {
    notify('项目还没保存过，稍后再试')
    return
  }
  if (saveState.value === 'conflict') {
    notify('有保存冲突，请先点「加载最新版本」')
    return
  }
  window.clearTimeout(saveTimer)
  saveTimer = undefined
  await persistProject()
  notify(saveState.value === 'saved' ? '已保存' : '保存失败，请检查网络')
}

/** 冲突后放弃本地改动，拉取服务器上的最新版本。 */
async function reloadProject() {
  if (projectId.value === null) return
  if (projectTransition.value || exporting.value) return
  projectTransition.value = true
  try {
    if (saveInFlight) await saveInFlight
    if (projectId.value === null) return
    await openProject(projectId.value)
    if (saveState.value === 'saved') notify('已载入服务器上的最新版本')
  } finally {
    projectTransition.value = false
  }
}

/** 还有没写完的保存时，关页面前提醒一下。 */
function onBeforeUnload(event: BeforeUnloadEvent) {
  if (editRevision === savedRevision && !saveInFlight) return
  event.preventDefault()
  event.returnValue = ''
}

function scheduleSave() {
  if (!isAuthenticated.value || hydrating || projectId.value === null) return
  editRevision++
  if (saveState.value === 'conflict') return
  window.clearTimeout(saveTimer)
  saveState.value = 'saving'
  saveTimer = window.setTimeout(() => { saveTimer = undefined; void persistProject() }, 1200)
}

async function persistProject(): Promise<boolean> {
  if (saveInFlight) return saveInFlight
  const id = projectId.value
  const epoch = projectEpoch
  if (id === null || !isAuthenticated.value || saveState.value === 'conflict') return false
  const operation = (async (): Promise<boolean> => {
    while (savedRevision < editRevision) {
      const revision = editRevision
      const version = projectVersion.value
      // API serializes synchronously, freezing this revision before awaiting the response.
      try {
        saveState.value = 'saving'
        const updated = await api.put<{ version: number }>(`/api/v1/projects/${id}`, {
          name: project.value.trim() || '未命名项目',
          storyboard: storyboardDoc(),
          expected_version: version,
        })
        if (epoch !== projectEpoch || projectId.value !== id || !isAuthenticated.value) return false
        projectVersion.value = updated.version ?? version + 1
        savedRevision = revision
      } catch (error) {
        if (epoch !== projectEpoch || projectId.value !== id) return false
        if (error instanceof ApiError && error.status === 409) {
          const current = error.data.current_version
          saveState.value = 'conflict'
          saveMessage.value = typeof current === 'number' ? `服务器已是 v${current}` : '已被其他窗口修改'
          notify('该项目已被其他窗口修改，自动保存已暂停')
        } else {
          saveState.value = 'error'
          saveMessage.value = error instanceof Error ? error.message : '保存失败'
        }
        return false
      }
    }
    if (epoch !== projectEpoch || projectId.value !== id) return false
    window.clearTimeout(saveTimer)
    saveTimer = undefined
    saveState.value = 'saved'
    saveMessage.value = '刚刚'
    return true
  })()
  saveInFlight = operation
  try { return await operation } finally { if (saveInFlight === operation) saveInFlight = null }
}

const saveLabel = computed(() => {
  if (!isAuthenticated.value) return '未登录 · 改动不会保存'
  if (saveState.value === 'conflict') return `保存冲突：${saveMessage.value}`
  if (saveState.value === 'saving') return '保存中…'
  if (saveState.value === 'error') return `保存失败：${saveMessage.value}`
  return `已保存 · ${saveMessage.value || '刚刚'}`
})

/** 登录后载入项目；退出登录时保留画面内容，不清空故事板。 */
async function syncProjects() {
  if (!isAuthenticated.value) {
    projectList.value = []
    projectId.value = null
    return
  }
  await refreshProjects()
  if (!projectList.value.length) {
    // 第一次登录：把当前（演示）故事板存成第一个项目，避免空白页。
    const created = await api.post<{ id: number }>('/api/v1/projects', {
      name: project.value.trim() || '未命名项目',
      storyboard: storyboardDoc(),
    })
    await refreshProjects()
    projectId.value = created.id
    projectVersion.value = 1
    saveState.value = 'saved'
    saveMessage.value = '刚刚'
  } else if (projectId.value === null) {
    await openProject(projectList.value[0]!.id)
  }
}

// --------------------------------------------------------------------------- //
// 角色资产与标签
// --------------------------------------------------------------------------- //

const {
  characters: assetCharacters,
  tags: assetTags,
  ensureLoaded: ensureAssetsLoaded,
  refresh: refreshAssets,
  reset: resetAssets,
  createCharacter,
  updateCharacter,
  deleteCharacter,
  createTag: createAssetTag,
} = useAssets()

const editorOpen = ref(false)
const editingCharacter = ref<Character | null>(null)
const savingCharacter = ref(false)
function onReferencesChanged(id: number, change: { previous_version: number; version: number }) {
  const current = editingCharacter.value
  // Only advance across our own atomic mutation; a gap means another client changed it.
  if (current?.id === id && current.version === change.previous_version) {
    current.version = change.version
  }
  void refreshAssets().catch(() => { /* list refresh must not change the editor's base version */ })
}
const editorError = ref('')
const assetCenterOpen = ref(false)
const drawerOpen = ref(false)

// 手机上从抽屉发起生成后，一旦有新镜头落盘就自动收起抽屉，直接让用户看到结果
watch(
  () => shots.value.length,
  () => {
    drawerOpen.value = false
  },
)

const errorText = (error: unknown, fallback: string) =>
  error instanceof Error ? error.message : fallback

function openEditor(character: Character | null) {
  editingCharacter.value = character ? { ...character, tags: [...character.tags] } : null
  editorError.value = ''
  editorOpen.value = true
}

function closeEditor() {
  editorOpen.value = false
  editingCharacter.value = null
  editorError.value = ''
}

async function saveCharacter(payload: {
  fields: Record<string, string | Tone>
  tagIds: number[]
}) {
  savingCharacter.value = true
  editorError.value = ''
  const fields = payload.fields
  const body = {
    name: String(fields.name ?? ''),
    role_label: String(fields.role_label ?? ''),
    description: String(fields.description ?? ''),
    prompt_anchor: String(fields.prompt_anchor ?? ''),
    tone: fields.tone as Tone,
  }
  try {
    if (editingCharacter.value) {
      const current = editingCharacter.value
      await updateCharacter(current.id, {
        ...body,
        expected_version: current.version,
        tag_ids: payload.tagIds,
      })
      notify(`已更新角色「${body.name}」`)
    } else {
      await createCharacter({ ...body, tag_ids: payload.tagIds })
      notify(`已创建角色「${body.name}」`)
    }
    closeEditor()
  } catch (error) {
    editorError.value = errorText(error, '保存失败')
  } finally {
    savingCharacter.value = false
  }
}

async function removeCharacter(character: Character) {
  if (!window.confirm(`删除角色「${character.name}」？此操作不可恢复。`)) return
  try {
    await deleteCharacter(character.id)
    // 顺手清理故事板里对该角色的悬空绑定，否则镜头卡会一直显示「角色已被删除」
    const cleaned = cleanupCharacterBindings(character.id)
    notify(
      cleaned
        ? `已删除角色「${character.name}」，并清理了 ${cleaned} 个镜头上的绑定`
        : `已删除角色「${character.name}」`,
    )
  } catch (error) {
    notify(`删除失败：${errorText(error, '未知错误')}`)
  }
}

/** 从所有镜头上摘掉某个角色的绑定，返回受影响的镜头数。 */
function cleanupCharacterBindings(characterId: number): number {
  let touched = 0
  for (const shot of shots.value) {
    const ids = shot.character_ids ?? []
    if (!ids.includes(characterId)) continue
    shot.character_ids = ids.filter((id) => id !== characterId)
    touched += 1
  }
  return touched
}

async function createTagFromEditor(payload: {
  name: string
  category: TagCategory
  tone: Tone
}) {
  const result = await createAssetTag(payload)
  if (!result.created) notify(`标签「${result.tag.name}」已存在，已复用`)
  return result.tag
}

onMounted(async () => {
  window.addEventListener('scroll', onViewportScroll, { passive: true })
  window.addEventListener('keydown', onKeydown)
  window.addEventListener('beforeunload', onBeforeUnload)
  await bootstrap()
  try {
    await syncProjects()
  } catch (error) {
    // 项目初始化失败不影响继续编辑（可能是离线或后端刚重启）。
    notify(error instanceof Error ? `项目初始化失败：${error.message}` : '项目初始化失败')
  }
  if (isAuthenticated.value) await ensureAssetsLoaded()
})

watch([project, style, model, idea, projectCharacterIds, extras, shots, plan, canvasDoc], scheduleSave, { deep: true, flush: 'sync' })

watch(user, async (current, previous) => {
  if (current && !previous) {
    try {
      await syncProjects()
      await ensureAssetsLoaded()
    } catch (error) {
      notify(error instanceof Error ? `初始化失败：${error.message}` : '初始化失败')
    }
  }
  if (!current) {
    projectEpoch++
    resetExpansion()
    window.clearTimeout(saveTimer)
    saveTimer = undefined
    saveInFlight = null
    projectMenuOpen.value = false
    // 换账号后必须清空项目指针，否则会把下一位用户的项目 id 当自己的用。
    projectId.value = null
    // 资产中心持有的是上一位用户的数据，直接关掉避免看到残留
    assetCenterOpen.value = false
    resetAssets()
  }
})

onBeforeUnmount(() => {
  window.clearTimeout(saveTimer)
  window.removeEventListener('scroll', onViewportScroll)
  window.removeEventListener('keydown', onKeydown)
  window.removeEventListener('beforeunload', onBeforeUnload)
})

</script>

<template>
  <div class="app-shell min-h-screen bg-slate-950 text-slate-100" :inert="projectTransition || exporting">
    <header class="topbar flex h-[66px] items-center justify-between border-b border-slate-800/80 px-7">
      <div class="flex min-w-0 items-center gap-7"><button class="nav-toggle" type="button" aria-label="打开创作面板" :aria-expanded="drawerOpen" @click="drawerOpen = !drawerOpen"><Menu :size="18" /></button><a class="brand flex items-center gap-2.5" href="#"><span class="brand-icon"><Clapperboard :size="19" /></span><span>ReCut <i>Agent</i></span></a><div class="h-6 w-px bg-slate-800"></div><div class="project-name flex items-center gap-2"><span>PROJECT</span><input v-model="project" aria-label="项目标题" :disabled="!isAuthenticated" /><button class="project-toggle" type="button" aria-label="切换项目" @click="projectMenuOpen = !projectMenuOpen"><ChevronDown :size="14" /></button><div v-if="projectMenuOpen" class="project-menu"><button v-for="item in projectList" :key="item.id" type="button" :class="{ current: item.id === projectId }" @click="switchProject(item.id)">{{ item.name }}</button><button class="new-project" type="button" @click="createProject">+ 新建项目</button></div></div></div>
      <div class="flex items-center gap-3"><span class="hidden text-[11px] text-slate-500 md:block">生成模型</span><div class="select-wrap"><select v-model="model" aria-label="选择生成模型"><option v-for="item in models" :key="item">{{ item }}</option></select><ChevronDown :size="14" /></div><button class="export-btn" @click="openExport"><ArrowDownToLine :size="15" />导出剪映草稿</button><button class="asset-btn" type="button" :aria-expanded="assetCenterOpen" @click="assetCenterOpen = true"><Package :size="15" />资产与灵感</button><UserMenu v-if="isAuthenticated" /></div>
    </header>
    <div class="workspace">
      <div class="drawer-backdrop" :class="{ show: drawerOpen }" @click="drawerOpen = false" aria-hidden="true"></div>
      <aside class="left-panel" :class="{ open: drawerOpen }"><div class="panel-heading"><div><p class="eyebrow">WORKSPACE</p><h2>创作工作台</h2></div><button class="icon-button"><SlidersHorizontal :size="16" /></button></div>
        <div class="mode-switch"><button :class="{ active: mode === 'forward' }" @click="mode = 'forward'"><Sparkles :size="14" />正向生成</button><button :class="{ active: mode === 'reverse' }" @click="mode = 'reverse'"><ScanLine :size="14" />逆向拆解</button></div>
        <template v-if="mode === 'forward'"><div class="field-label"><span>剧情梗概</span><span class="muted" :class="{ 'idea-warn': ideaWarn }">{{ idea.length }} 字 · 建议 20-500</span></div><textarea v-model="idea" class="idea-input" rows="5" placeholder="写下这个故事：人物、场景、冲突、结局……例如：黄昏时分，天命人走进一座被遗忘的戏台，台上空无一人，锣鼓却自己响了起来。"></textarea><div class="field-label style-heading"><span>二创风格</span><span class="muted">选择一种叙事基调</span></div><div class="style-grid"><button v-for="item in styles" :key="item" :class="{ chosen: style === item }" @click="style = item">{{ item }}</button></div></template>
        <template v-else><div class="field-label"><span>参考素材</span><span class="muted">5–15 秒为佳</span></div><input ref="fileInput" class="hidden-file" type="file" accept="video/*,image/*" @change="onFileChange" /><div class="upload-box" role="button" tabindex="0" @click="fileInput?.click()" @keydown.enter="fileInput?.click()" @dragover.prevent @drop.prevent="onDrop"><Upload :size="21" /><b>拖拽视频或漫画切片至此</b><span>支持 MP4、MOV、PNG、JPG</span><template v-if="selectedFile"><strong>{{ selectedFile.name }}</strong><span>{{ formatSize(selectedFile.size) }}</span></template></div><button class="generate-btn mt-4" :disabled="loading" @click="reverse"><LoaderCircle v-if="loading" class="spin" :size="16" /><ScanLine v-else :size="16" />{{ loading ? '正在解析视听语言…' : '一键解析视听语言' }}<ArrowRight :size="15" /></button></template>
        <section class="anchor-card"><div class="anchor-head"><span class="anchor-symbol"><LockKeyhole :size="15" /></span><div><b>角色一致性锚点</b><small>CHARACTER ANCHORS</small></div><button class="mini-add" title="添加项目补充词" @click="addExtra"><Plus :size="15" /></button></div><p class="anchor-label">项目角色 <span class="muted">锚点由角色资产派生</span></p><div class="anchor-tags"><button v-for="character in assetCharacters" :key="character.id" class="anchor-char" :class="{ chosen: projectCharacterIds.includes(character.id) }" @click="toggleProjectCharacter(character.id)">{{ character.name }}</button><span v-if="!assetCharacters.length" class="anchor-note">右侧资产库还没有角色</span></div><template v-if="anchorSources.length"><p class="anchor-label">锚点来源 <span class="muted">标签 → token</span></p><ul class="anchor-sources"><li v-for="row in anchorSources" :key="`${row.token}|${row.label}`" :title="`${row.label} → ${row.token}`"><span class="src-lock" :class="row.lock">{{ row.lock === 'immutable' ? '固' : row.lock === 'identity' ? '身' : row.lock === 'mutable' ? '变' : '风' }}</span><span class="src-label">{{ row.label }}</span><span class="src-token">{{ row.token }}</span></li></ul></template><template v-if="anchorStats.length"><p class="anchor-label">锚点命中</p><ul class="anchor-stats"><li v-for="stat in anchorStats" :key="stat.text" :class="{ miss: stat.hits < stat.total }"><span class="anchor-text">{{ stat.text }}</span><span class="anchor-hit">{{ stat.hits }}/{{ stat.total }}</span></li></ul></template><template v-if="driftIssues.length"><p class="anchor-label">人物突变提示 <span class="muted">{{ driftIssues.length }} 处</span></p><ul class="drift-list"><li v-for="issue in driftIssues" :key="`${issue.characterId}-${issue.shotId}`"><b>{{ issue.name }}</b>：第 {{ issue.shotId }} 镜丢了「{{ issue.missing.join(', ') }}」（上一镜还在）</li></ul></template><template v-if="extras.length"><p class="anchor-label">项目补充词</p><div class="anchor-tags"><button v-for="extra in extras" :key="extra" class="anchor-tag" @click="removeExtra(extra)">{{ extra }} <X :size="10" /></button></div></template><p class="anchor-note">生成 / 展开 / 微调都会注入；缺失只在卡片上提示，不自动改写</p><p v-if="lintSummary.total" class="lint-summary" :class="{ warn: lintSummary.missing_any > 0 }"><ShieldCheck :size="11" />结构完整 {{ lintSummary.total - lintSummary.missing_any }}/{{ lintSummary.total }}<span v-if="lintSummary.over_limit">· {{ lintSummary.over_limit }} 镜超长</span></p></section><div class="drawer-model"><span>生成模型</span><span class="muted">决定分镜文案的基座</span></div><div class="select-wrap drawer-select"><select v-model="model" aria-label="选择生成模型"><option v-for="item in models" :key="item">{{ item }}</option></select><ChevronDown :size="14" /></div><button class="generate-btn" :disabled="loading || ideaEmpty" :title="ideaEmpty ? '先写一句剧情梗概' : ''" @click="generate"><WandSparkles :size="16" />生成分镜脚本<ArrowRight :size="15" /></button><div class="sidebar-footer">AI 创作引擎已就绪 <span>v1.2.0</span></div>
      </aside>
      <main class="canvas"><div class="canvas-top"><div><div class="breadcrumb">项目 <span>/</span> {{ project }}</div><div class="canvas-title"><h1>故事板</h1><span class="shot-count">{{ shots.length }} SHOTS</span></div></div><div class="collab-pill"><span></span>人机协同 · 等待你的灵感</div></div>
        <div class="board-toolbar">
          <div class="toolbar-label"><Film :size="14" /><span>镜头序列</span><span class="toolbar-divider"></span><span class="subtle">{{ modelHint }}</span></div>
          <div class="view-switch" role="group" aria-label="工作区视图">
            <button type="button" :class="{ selected: workspaceMode === 'board' }" :aria-pressed="workspaceMode === 'board'" @click="workspaceMode = 'board'">分镜工作台</button>
            <button type="button" :class="{ selected: workspaceMode === 'canvas' }" :aria-pressed="workspaceMode === 'canvas'" @click="workspaceMode = 'canvas'">关系画布</button>
            <button v-if="workspaceMode === 'board'" type="button" :class="{ selected: viewMode === 'grid' }" :aria-pressed="viewMode === 'grid'" @click="viewMode = 'grid'"><Layers3 :size="13" aria-hidden="true" />卡片</button>
            <button v-if="workspaceMode === 'board'" type="button" :class="{ selected: viewMode === 'list' }" :aria-pressed="viewMode === 'list'" @click="viewMode = 'list'"><span aria-hidden="true">☷</span>列表</button>
          </div>
        </div>
        <div v-if="loading" class="skeleton-list"><div v-for="i in 3" :key="i" class="skeleton-card"><div class="skeleton-line w-1/3"></div><div class="skeleton-image"></div><div class="skeleton-line w-3/4"></div></div></div>
        <template v-else>
  <p v-if="platformWarning" role="status" class="plan-error">{{ platformWarning }}</p>
  <div :inert="expanding" v-if="plan">
  <PlanPanel :plan="plan" :busy="expanding" :progress="expandProgress" :existing-shots="shots.length" @confirm="confirmPlan" @cancel="cancelPlan" @update="updatePlan" />
  </div>
  <template v-else>
    <RelationCanvas v-if="workspaceMode === 'canvas'" :key="projectId ?? 'none'" :model-value="canvasModel" :characters="assetCharacters" :shots="shots" :active-shot-id="activeShotIndex != null ? shots[activeShotIndex]?.id ?? null : null" :focus="canvasFocus" @update:model-value="updateCanvas" @viewport-change="updateViewport" @edit-shot="openCanvasShot" @select-image="chooseCanvasImage" @activate-shot="onCanvasActivate" @back-to-board="backToBoard" />
    <template v-else>
    <AuditPanel
      v-if="shots.length"
      :report="auditReport"
      :ledger="auditLedger"
      :markdown="auditMarkdown"
      :busy="auditBusy"
      :repairing="repairing"
      :repair-note="repairNote"
      @refresh="refreshAudit"
      @repair="runRepair"
      @locate="locateAuditShot"
      @copy="copyText"
    />
    <ShotBoard :shots="shots" :model="model" :anchors="projectAnchors" :view-mode="viewMode" :active-index="activeShotIndex" :refining-id="refiningId" :characters="assetCharacters" :lint-map="lintByShot" :lint-labels="lintLabels" @copy="copyPrompt" @copied="notify" @refine="refineShot" @upload="requestUpload" @remove-reference="removeReference" @remove="removeShot" @bind="openBinding" @inject-missing="injectMissing" @move="moveShot" @add="addShot" @locate="locateShotInCanvas" />
    <StoryboardStrip :shots="shots" :active-index="activeShotIndex" @select="scrollToShot" />
    </template>
  </template>
</template>
<footer class="canvas-footer"><span>{{ saveLabel }}</span><button v-if="saveState === 'conflict'" class="conflict-reload" type="button" @click="reloadProject">加载最新版本</button><span v-else>所有更改均已同步 <Check :size="12" /></span></footer>
        <div class="mobile-cta">          <button type="button" class="mobile-cta-btn" :aria-expanded="drawerOpen" @click="drawerOpen = true">            <Sparkles :size="16" />打开创作面板          </button>        </div>
      </main>
    </div><RelationImagePicker v-if="imageNodeId" :disabled="imagePickerBusy" @select="applyCanvasImage" @close="imageNodeId = null" @busy="imagePickerBusy = $event" /><AssetCenter v-if="assetCenterOpen" @close="assetCenterOpen = false" @create="openEditor(null)" @edit="openEditor" @remove="removeCharacter" /><CharacterPicker v-if="bindingShot" :characters="assetCharacters" :selected="bindingShot.character_ids ?? []" :prompt="`${bindingShot.prompt}\n${bindingShot.runwayPrompt}`" @apply="applyBinding" @close="bindingShot = null" /><CharacterEditor v-if="editorOpen" :character="editingCharacter" :tags="assetTags" :saving="savingCharacter" :error="editorError" :create-tag="createTagFromEditor" @close="closeEditor" @save="saveCharacter" @references-changed="onReferencesChanged" /><RefineDialog v-if="refineCandidate" :before="refineCandidate.before" :after="refineCandidate.after" :instruction="refineCandidate.instruction" @apply="applyRefine" @cancel="cancelRefine" /><ExportDialog v-if="exportOpen" :shots="shots" :project-name="project" :model="model" :busy="exporting" :lint-summary="lintSummary" @close="exportOpen = false" @export="runExport" /><input ref="referenceInput" class="hidden-file" type="file" accept="image/png,image/jpeg,image/webp" @change="onReferenceSelected" /><LoginDialog v-if="!user && !bootstrapping" /><Transition><div v-if="toast" class="toast"><span><Check :size="14" /></span>{{ toast }}</div></Transition>
  </div>
</template>
