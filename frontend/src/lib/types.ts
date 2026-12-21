/** 故事板的共享类型与常量（原先散落在 App.vue 里）。 */

export type SceneKind = 'lantern' | 'curtain' | 'sparks'

export type Shot = {
  id: number
  duration: string
  scale: string
  lens: string
  move: string
  title: string
  description: string
  prompt: string
  runwayPrompt: string
  edit: string
  palette: string
  scene: SceneKind
  /** 参考首帧（uploads.id）；老数据没有这个字段。 */
  reference_image_id?: number | null
  /** F1：绑定的角色资产 id；老数据没有这个字段。 */
  character_ids?: number[]
  /** G2：三家平台版提示词（jimeng / kling / runway），只读副本。 */
  platform_prompts?: Record<string, string>
  /** G2：生成平台版时用的标准提示词，用来判断是否过期。 */
  platform_source?: string
  /** H 组：负向提示词。生成/微调/修复时由后端按镜头条件补全；老数据没有这个字段。 */
  negativePrompt?: string
}

/** G3：结构体检结果（后端 prompt_lint）。 */
export type PromptLint = {
  missing: string[]
  chars: number
  limit: number
  over_limit: boolean
}

/** H2：体检问题的严重度与修复方式，与后端 audit.py 对齐。 */
export type AuditSeverity = 'error' | 'warning' | 'info'
export type AuditFix = 'auto' | 'llm' | 'none'

export type AuditIssue = {
  code: string
  severity: AuditSeverity
  severity_label: string
  message: string
  hint: string
  fix: AuditFix
  fix_label: string
  shot_id: number | null
}

/** H2：整片体检结果。 */
export type AuditReport = {
  status: string
  score: number
  blocked: boolean
  errors: number
  warnings: number
  infos: number
  issues: AuditIssue[]
  severity_labels: Record<string, string>
  fix_labels: Record<string, string>
}

/** H5：自动修复改了哪几镜、走的是哪条路。 */
export type RepairApplied = { shot_id: number; actions: string[] }

export type RepairResult = {
  status: string
  shots: Shot[]
  before: AuditReport
  after: AuditReport
  rounds: number
  llm_calls: number
  mode: 'auto_only' | 'llm' | 'mixed'
  applied: RepairApplied[]
  note: string
}

/** H4：连续性账本里的一条冲突。 */
export type ContinuityConflict = {
  code: string
  severity: AuditSeverity
  message: string
  hint: string
  shot_ids: number[]
}

export type ContinuityEntry = {
  shot_id: number
  scene: string
  scene_label: string
  palette: string
  scale: string
  move: string
  duration: string
  edit: string
  reference_image_id: number | null
  characters: { id: number; name: string }[]
}

export type ContinuityLedger = {
  schema: string
  entries: ContinuityEntry[]
  tracks: {
    scenes: { value: string; label?: string; from: number; to: number; shots: number[] }[]
    palettes: { value: string; from: number; to: number; shots: number[] }[]
    characters: { id: number; name: string; shots: number[] }[]
  }
  conflicts: ContinuityConflict[]
  summary: {
    shots: number
    scenes: string[]
    characters: number
    conflicts: { error: number; warning: number; info: number }
  }
}

/** 平台 key → 界面名。与后端 prompt_builder.PLATFORM_PROFILES 对齐。 */
export const PLATFORM_LABELS: Record<string, string> = {
  jimeng: '即梦',
  kling: '可灵',
  runway: 'Runway',
}

export const PLATFORM_KEYS = ['jimeng', 'kling', 'runway'] as const

/** G1 锚点锁定级别，与后端 presets.TAG_LOCK_LEVELS 一致。 */
export type LockLevel = 'immutable' | 'identity' | 'mutable' | 'style'

/** 一个锚点 token 的来源，界面上用来显示"这个词来自哪个标签"。 */
export type AnchorTokenSource = {
  token: string
  label: string
  lock_level: LockLevel
  tag_id: number | null
}

/** 后端 anchor_kit 编译好的人物锚点。 */
export type CharacterAnchor = {
  character_id: number
  name: string
  immutable: string[]
  identity: string[]
  mutable: string[]
  sources: AnchorTokenSource[]
}

/** 绑定与一致性检查只关心这几个字段。 */
export type CharacterLike = {
  id: number
  name: string
  prompt_anchor: string
  /** 后端编译结果；老接口或老数据可能没有，前端有本地兜底。 */
  anchor?: CharacterAnchor | null
}

/** 卡片上渲染的角色绑定标签。 */
export type BindingChip = { id: number; name: string; missing: boolean }

export const MODELS = ['即梦 Jimeng', '可灵 Kling', 'Runway Gen-3'] as const
export type ModelName = (typeof MODELS)[number]

export const STYLES = ['搞笑反转', '燃向踩点', '黑深残', '日常整活'] as const

export const SCALE_OPTIONS = [
  '大远景 ELS',
  '远景 LS',
  '全景 WS',
  '中景 MS',
  '近景 CU',
  '特写 ECU',
] as const

export const LENS_OPTIONS = ['24mm', '28mm', '35mm', '50mm', '85mm'] as const

export const DURATION_OPTIONS = ['03s', '04s', '05s', '06s'] as const

export const MOVE_OPTIONS = [
  '固定机位 Static',
  '缓慢横移 Truck',
  '手持跟拍 Handheld',
  '环绕跟拍 Orbit',
  '急速推镜 Crash Zoom',
  '低机位升格 Low angle',
  '缓慢拉远 Pull out',
  '横向摇镜 Pan',
  '升降机位 Crane',
] as const

/** B4 阶段一的镜头计划（与后端 ShotPlan 对应）。 */
export type PlannedShot = {
  index: number
  duration: string
  scale: string
  lens: string
  move: string
  purpose: string
  /** 计划阶段就带回来的完整卡片；展开时后端直接复用它。 */
  agent_shot?: Shot | null
}

export type ShotPlan = {
  total_seconds: number
  narrative: string
  shots: PlannedShot[]
}

export function planSeconds(plan: ShotPlan): number {
  return plan.shots.reduce((sum, shot) => sum + shotSeconds(shot.duration), 0)
}

/** 生成请求里用的模型名（与后端 Literal 一致）。 */
export function isRunway(model: string): boolean {
  return model.includes('Runway')
}

export function activePrompt(shot: Shot, model: string): string {
  return isRunway(model) ? shot.runwayPrompt : shot.prompt
}

export function shotSeconds(duration: string): number {
  const parsed = Number.parseInt(duration, 10)
  return Number.isFinite(parsed) ? parsed : 0
}
