<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { RelationCanvasModel, RelationCharacter, RelationFocusRequest, RelationNode, RelationNodeType } from '../lib/relationCanvas'
import type { Shot } from '../lib/types'
import { paletteBackground } from '../lib/palettes'

const props = withDefaults(defineProps<{
  modelValue: RelationCanvasModel
  characters?: RelationCharacter[]
  /** 分镜工作台的数据源；只用于把 shot 节点渲染成带缩略图的卡片。 */
  shots?: Shot[]
  /** 当前选中的镜头 id（与工作台共享）。 */
  activeShotId?: number | null
  /** 外部请求聚焦某个镜头卡片；nonce 变化即重新触发。 */
  focus?: RelationFocusRequest | null
}>(), { characters: () => [], shots: () => [], activeShotId: null, focus: null })
const emit = defineEmits<{
  'update:modelValue': [value: RelationCanvasModel]
  'edit-shot': [shotId: number]
  'select-image': [nodeId: string]
  'viewport-change': [viewport: RelationCanvasModel['viewport']]
  'activate-shot': [shotId: number]
  'back-to-board': []
}>()
const clone = (value: RelationCanvasModel): RelationCanvasModel => ({ nodes: value.nodes.map(n => ({ ...n, image: n.image ? { ...n.image } : n.image })), edges: value.edges.map(e => ({ ...e })), viewport: { ...value.viewport } })
const state = ref(clone(props.modelValue))
watch(() => props.modelValue, value => { if (!gesture) state.value = clone(value) }, { deep: true })
const stage = ref<HTMLElement | null>(null)
const selected = ref<string | null>(null)
const connecting = ref<string | null>(null)
const labels: Record<RelationNodeType, string> = { shot: '分镜', 'first-frame': '首帧', 'last-frame': '尾帧', 'key-frame': '关键帧', reference: '参考图', 'character-views': '人物三视图' }
const active = computed(() => state.value.nodes.find(n => n.id === selected.value))
const width = 200, height = 150, labelHeight = 28
const nodeById = (id: string) => state.value.nodes.find(n => n.id === id)
const publish = () => emit('update:modelValue', clone(state.value))
const uid = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
const zoomPercent = computed(() => Math.round(state.value.viewport.zoom * 100))

// ---- 分镜卡片投影 ---------------------------------------------------------
// 画布只存节点；镜头标题/参数/首帧从工作台实时读取，避免两边各存一份后漂移。
const shotEntries = computed(
  () => new Map((props.shots ?? []).map((shot, index) => [shot.id, { shot, index }] as const)),
)
function shotEntry(node: RelationNode) {
  if (node.type !== 'shot' || node.shotId == null) return undefined
  return shotEntries.value.get(node.shotId)
}
/** 镜号永远跟随工作台顺序；没有 shots 数据时退回节点自带标题。 */
function nodeTitle(node: RelationNode) {
  const entry = shotEntry(node)
  return entry ? `第 ${entry.index + 1} 镜` : node.title
}
function shotCardTitle(node: RelationNode) {
  return shotEntry(node)?.shot.title?.trim() || node.title
}
function thumbFor(node: RelationNode): string {
  const reference = shotEntry(node)?.shot.reference_image_id
  if (reference) return `/api/v1/uploads/${reference}`
  const uploadId = node.image?.uploadId
  if (uploadId == null || !Number.isSafeInteger(uploadId) || uploadId <= 0) return ''
  return `/api/v1/uploads/${uploadId}`
}
function gradientFor(node: RelationNode) {
  return paletteBackground(shotEntry(node)?.shot.palette ?? '')
}
function metaFor(node: RelationNode): string[] {
  const shot = shotEntry(node)?.shot
  return shot ? [shot.duration, shot.scale, shot.lens].filter(Boolean) : []
}
const shotCount = computed(() => (props.shots ?? []).length)

// ---- 只看分镜 / 聚焦 / 顺序连线 -------------------------------------------
const onlyShots = ref(false)
const visibleNodes = computed(() =>
  onlyShots.value ? state.value.nodes.filter((node) => node.type === 'shot') : state.value.nodes,
)
const visibleIds = computed(() => new Set(visibleNodes.value.map((node) => node.id)))
const visibleEdges = computed(() =>
  state.value.edges.filter((edge) => visibleIds.value.has(edge.source) && visibleIds.value.has(edge.target)),
)
const pulseId = ref<string | null>(null)
let pulseTimer: number | undefined
function centerNode(node: RelationNode) {
  const rect = stage.value?.getBoundingClientRect()
  const zoom = Math.max(0.8, Math.min(1.15, state.value.viewport.zoom))
  if (rect) {
    state.value.viewport = {
      x: rect.width / 2 - (node.x + width / 2) * zoom,
      y: rect.height / 2 - (node.y + labelHeight + height / 2) * zoom,
      zoom,
    }
    emit('viewport-change', { ...state.value.viewport })
  }
  selected.value = node.id
  pulseId.value = node.id
  if (node.type === 'shot' && node.shotId != null) emit('activate-shot', node.shotId)
  window.clearTimeout(pulseTimer)
  pulseTimer = window.setTimeout(() => { pulseId.value = null }, 1800)
}
function focusShot(shotId: number) {
  const node = state.value.nodes.find((item) => item.type === 'shot' && item.shotId === shotId)
  if (node) centerNode(node)
}
watch(() => props.focus, (request) => {
  if (!request) return
  void nextTick(() => {
    window.requestAnimationFrame(() => focusShot(request.shotId))
  })
}, { immediate: true })

/** 相邻镜头之间的顺序提示线；与用户手连的关系线分开渲染。 */
const sequencePairs = computed(() => {
  if (!props.shots?.length) return [] as Array<[RelationNode, RelationNode]>
  const nodes = new Map(
    state.value.nodes.filter((node) => node.type === 'shot' && node.shotId != null).map((node) => [node.shotId, node]),
  )
  const ordered = props.shots
    .map((shot) => nodes.get(shot.id))
    .filter((node): node is RelationNode => Boolean(node))
  return ordered.slice(1).map((node, index) => [ordered[index]!, node] as [RelationNode, RelationNode])
})
function sequencePath([from, to]: [RelationNode, RelationNode]) {
  const x1 = from.x + width / 2
  const y1 = from.y + labelHeight + height
  const x2 = to.x + width / 2
  const y2 = to.y
  const bend = Math.max(36, Math.abs(y2 - y1) / 2)
  return `M${x1},${y1} C${x1},${y1 + bend} ${x2},${y2 - bend} ${x2},${y2}`
}

/** 画布用的线性图标，避免为单个组件引入图标库依赖。 */
const ICONS: Record<string, string[]> = {
  text: ['M6 5h12', 'M12 5v14'],
  image: ['M5 5h14v14H5z', 'M9.4 9.2a1.6 1.6 0 1 0 .1 3.2 1.6 1.6 0 0 0-.1-3.2z', 'M5 16.4 9 12.4l3.4 3.4L15 13.2l4 4'],
  video: ['M4 6h16v12H4z', 'M10.8 10.2v4.6l3.8-2.3z'],
  audio: ['M6 10v4', 'M10 7v10', 'M14 9v6', 'M18 11v2'],
  folder: ['M4 7h5l2 2h9v9a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z'],
  box: ['M12 4l7 4v8l-7 4-7-4V8z', 'M5 8l7 4 7-4', 'M12 12v8'],
  upload: ['M12 16V5', 'M8 9l4-4 4 4', 'M5 16v2a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-2'],
  plus: ['M12 6v12', 'M6 12h12'],
  link: ['M10.2 14a3.6 3.6 0 0 0 5.1 0l2.4-2.4a3.6 3.6 0 0 0-5.1-5.1l-1.2 1.2', 'M13.8 10a3.6 3.6 0 0 0-5.1 0l-2.4 2.4a3.6 3.6 0 0 0 5.1 5.1l1.2-1.2'],
  trash: ['M5 7h14', 'M9 7V5h6v2', 'M7 7l1 12h8l1-12'],
  grid: ['M4 4h7v7H4z', 'M13 4h7v7h-7z', 'M4 13h7v7H4z', 'M13 13h7v7h-7z'],
  fit: ['M4 9V4h5', 'M20 15v5h-5', 'M15 4h5v5', 'M9 20H4v-5'],
  reset: ['M4 12a8 8 0 1 0 3.2-6.4', 'M4 5v5h5'],
  zoomIn: ['M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14z', 'M20 20l-4-4', 'M11 8v6', 'M8 11h6'],
  zoomOut: ['M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14z', 'M20 20l-4-4', 'M8 11h6'],
  close: ['M6 6l12 12', 'M18 6L6 18'],
  film: ['M4 6h16v13H4z', 'M4 10h16', 'M8 6l1.5-3', 'M14 6l1.5-3'],
  board: ['M4 5h16v14H4z', 'M4 10h16', 'M9 5v14'],
  first: ['M4 5v14', 'M8 7h12v10H8z'],
  last: ['M8 7h12v10H8z', 'M20 5v14'],
  sparkle: ['M12 3.5l1.9 5.1 5.1 1.9-5.1 1.9L12 17.5l-1.9-5.1L5 10.5l5.1-1.9z'],
  user: ['M12 8.4a3.4 3.4 0 1 0 0 6.8 3.4 3.4 0 0 0 0-6.8z', 'M5 20c0-3.6 3.1-5.6 7-5.6s7 2 7 5.6'],
}
const NODE_ICON: Record<RelationNodeType, string> = { shot: 'film', 'first-frame': 'first', 'last-frame': 'last', 'key-frame': 'sparkle', reference: 'image', 'character-views': 'user' }
const addTypes: RelationNodeType[] = ['first-frame', 'last-frame', 'key-frame', 'reference', 'character-views']

type Gesture = { pointer: number; startX: number; startY: number; moved: boolean } & (
  | { kind: 'node'; id: string; x: number; y: number; zoom: number }
  | { kind: 'pan'; x: number; y: number }
  | { kind: 'link'; id: string }
)
let gesture: Gesture | null = null
let suppressClick = false
const linkPreview = ref<{ source: string; x: number; y: number; target: string | null } | null>(null)
function add(type: RelationNodeType) {
  const rect = stage.value?.getBoundingClientRect()
  const v = state.value.viewport
  state.value.nodes.push({ id: uid(), type, x: ((rect?.width ?? 500) / 2 - v.x) / v.zoom - width / 2, y: ((rect?.height ?? 400) / 2 - v.y) / v.zoom - (labelHeight + height) / 2, title: labels[type], metadata: '' })
  publish()
}
function begin(event: PointerEvent, kind: 'pan'): void
function begin(event: PointerEvent, kind: 'node' | 'link', node: RelationNode): void
function begin(event: PointerEvent, kind: Gesture['kind'], node?: RelationNode) {
  if (event.button !== 0 || !event.isPrimary || gesture) return
  const start = { pointer: event.pointerId, startX: event.clientX, startY: event.clientY, moved: false }
  const { x, y, zoom } = state.value.viewport
  if (kind === 'pan') gesture = { ...start, kind, x, y }
  else if (node) gesture = kind === 'node'
    ? { ...start, kind, id: node.id, x: node.x, y: node.y, zoom }
    : { ...start, kind, id: node.id }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', end)
  window.addEventListener('pointercancel', cancelPointer)
  window.addEventListener('blur', cancelGesture)
}
function canConnect(source: string, target: string): boolean {
  return source !== target && !!nodeById(source) && !!nodeById(target)
    && !state.value.edges.some(e => e.source === source && e.target === target)
}
function inputAt(event: PointerEvent, source: string) {
  // Pointer capture keeps the gesture on the canvas. Hit-test the actual drop coordinates.
  const port = document.elementFromPoint(event.clientX, event.clientY)?.closest<HTMLElement>('[data-input-for]')
  const id = port?.dataset.inputFor
  return port && stage.value?.contains(port) && id && canConnect(source, id) ? id : null
}
function move(event: PointerEvent) {
  const current = gesture
  if (!current || event.pointerId !== current.pointer) return
  const dx = event.clientX - current.startX, dy = event.clientY - current.startY
  if (!current.moved) {
    if (Math.hypot(dx, dy) <= 4) return
    current.moved = true
    stage.value?.setPointerCapture(event.pointerId)
    if (current.kind === 'link') connecting.value = null
  }
  if (current.kind === 'pan') {
    state.value.viewport.x = current.x + dx
    state.value.viewport.y = current.y + dy
  } else if (current.kind === 'node') {
    const node = nodeById(current.id)
    if (node) {
      node.x = current.x + dx / current.zoom
      node.y = current.y + dy / current.zoom
    }
  } else {
    const rect = stage.value?.getBoundingClientRect()
    if (!rect) return
    const { x, y, zoom } = state.value.viewport
    linkPreview.value = {
      source: current.id,
      x: (event.clientX - rect.left - x) / zoom,
      y: (event.clientY - rect.top - y) / zoom,
      target: inputAt(event, current.id),
    }
  }
}
function clearGesture() {
  const previous = gesture
  gesture = null
  linkPreview.value = null
  window.removeEventListener('pointermove', move)
  window.removeEventListener('pointerup', end)
  window.removeEventListener('pointercancel', cancelPointer)
  window.removeEventListener('blur', cancelGesture)
  if (previous && stage.value?.hasPointerCapture(previous.pointer)) stage.value.releasePointerCapture(previous.pointer)
}
function end(event: PointerEvent) {
  const previous = gesture
  if (!previous || event.pointerId !== previous.pointer) return
  if (previous.moved) move(event)
  const viewport = { ...state.value.viewport }
  const position = previous.kind === 'node' ? nodeById(previous.id) : undefined
  const target = previous.kind === 'link' ? linkPreview.value?.target : null
  clearGesture()
  state.value = clone(props.modelValue)
  if (!previous.moved) {
    if (previous.kind === 'pan') { selected.value = null; connecting.value = null }
    return
  }
  suppressClick = true
  if (previous.kind === 'pan') {
    state.value.viewport = viewport
    emit('viewport-change', viewport)
  } else if (previous.kind === 'node') {
    const node = nodeById(previous.id)
    if (node && position) {
      selected.value = node.id
      if (node.x !== position.x || node.y !== position.y) {
        node.x = position.x
        node.y = position.y
        publish()
      }
    }
  } else if (target) addEdge(previous.id, target)
}
function cancelGesture() {
  if (!gesture) return
  suppressClick = gesture.moved
  clearGesture()
  state.value = clone(props.modelValue)
}
function cancelPointer(event: PointerEvent) {
  if (event.pointerId === gesture?.pointer) cancelGesture()
}
function guardClick(event: MouseEvent) {
  if (!suppressClick || event.detail === 0) return
  event.preventDefault()
  event.stopPropagation()
}
onBeforeUnmount(() => { clearGesture(); window.clearTimeout(pulseTimer); window.removeEventListener('keydown', onKey) })
onMounted(() => window.addEventListener('keydown', onKey))
function onKey(event: KeyboardEvent) {
  if (event.key !== 'Escape') return
  cancelGesture()
  connecting.value = null
}
function addEdge(source: string, target: string) {
  if (!canConnect(source, target)) return
  state.value.edges.push({ id: uid(), source, target })
  publish()
}
function armLink(id: string) { connecting.value = connecting.value === id ? null : id }
function finishLink(id: string) {
  const source = connecting.value
  if (!source || source === id) return
  connecting.value = null
  addEdge(source, id)
}
function onNodeClick(node: RelationNode) {
  selected.value = node.id
  finishLink(node.id)
  if (node.type === 'shot' && node.shotId != null) emit('activate-shot', node.shotId)
}
function onNodeDoubleClick(node: RelationNode) {
  if (node.type === 'shot' && node.shotId != null) emit('edit-shot', node.shotId)
}
/** 按工作台当前顺序重排 shot 节点，自由节点保持不动。 */
function arrangeShots() {
  const order = new Map((props.shots ?? []).map((shot, index) => [shot.id, index]))
  const nodes = state.value.nodes
    .filter((node) => node.type === 'shot' && node.shotId != null && order.has(node.shotId))
    .sort((a, b) => (order.get(a.shotId!) ?? 0) - (order.get(b.shotId!) ?? 0))
  if (!nodes.length) { arrange(); return }
  nodes.forEach((node, index) => {
    node.x = (index % 4) * 250
    node.y = Math.floor(index / 4) * 200
  })
  publish()
  fit()
}
function useLinkButton(id: string) {
  if (connecting.value && connecting.value !== id) finishLink(id)
  else armLink(id)
}
function removeNode(id: string) { state.value.nodes = state.value.nodes.filter(n => n.id !== id); state.value.edges = state.value.edges.filter(e => e.source !== id && e.target !== id); if (selected.value === id) selected.value = null; if (connecting.value === id) connecting.value = null; publish() }
function removeEdge(id: string) { state.value.edges = state.value.edges.filter(e => e.id !== id); publish() }
function zoomAt(factor: number, x: number, y: number) { const v = state.value.viewport; const next = Math.max(.2, Math.min(2, v.zoom * factor)); v.x = x - (x - v.x) * next / v.zoom; v.y = y - (y - v.y) * next / v.zoom; v.zoom = next; emit('viewport-change', { ...v }) }
function wheel(event: WheelEvent) {
  if (gesture) return
  const rect = stage.value?.getBoundingClientRect()
  if (rect) zoomAt(event.deltaY < 0 ? 1.1 : 1 / 1.1, event.clientX - rect.left, event.clientY - rect.top)
}
function fit() {
  const nodes = state.value.nodes, rect = stage.value?.getBoundingClientRect(); if (!nodes.length || !rect) return
  const minX = Math.min(...nodes.map(n => n.x)), minY = Math.min(...nodes.map(n => n.y)), maxX = Math.max(...nodes.map(n => n.x + width)), maxY = Math.max(...nodes.map(n => n.y + labelHeight + height))
  const zoom = Math.max(.2, Math.min(2, (rect.width - 80) / (maxX - minX), (rect.height - 80) / (maxY - minY)))
  state.value.viewport = { x: (rect.width - (maxX - minX) * zoom) / 2 - minX * zoom, y: (rect.height - (maxY - minY) * zoom) / 2 - minY * zoom, zoom }; emit('viewport-change', { ...state.value.viewport })
}
function arrange() { state.value.nodes.forEach((node, i) => { node.x = (i % 4) * 250; node.y = Math.floor(i / 4) * 200 }); publish(); fit() }
function zoomButton(factor: number) { const rect = stage.value?.getBoundingClientRect(); if (rect) zoomAt(factor, rect.width / 2, rect.height / 2) }
function resetView() { state.value.viewport = { x: 0, y: 0, zoom: 1 }; emit('viewport-change', { ...state.value.viewport }) }

/** 源节点右缘到目标节点左缘的三次贝塞尔曲线。 */
function curve(source: RelationNode, x2: number, y2: number) {
  const x1 = source.x + width, y1 = source.y + labelHeight + height / 2
  const bend = Math.max(50, Math.abs(x2 - x1) / 2)
  return { x1, y1, x2, y2, c1x: x1 + bend, c1y: y1, c2x: x2 - bend, c2y: y2 }
}
function anchors(edge: { source: string; target: string }) {
  const source = nodeById(edge.source), target = nodeById(edge.target)
  return source && target ? curve(source, target.x, target.y + labelHeight + height / 2) : null
}
function pathData(a: ReturnType<typeof anchors>) {
  return a ? `M${a.x1},${a.y1} C${a.c1x},${a.c1y} ${a.c2x},${a.c2y} ${a.x2},${a.y2}` : ''
}
const previewPath = computed(() => {
  const preview = linkPreview.value
  if (!preview) return ''
  if (preview.target) return pathData(anchors({ source: preview.source, target: preview.target }))
  const source = nodeById(preview.source)
  return source ? pathData(curve(source, preview.x, preview.y)) : ''
})
function edgeMid(edge: { source: string; target: string }) {
  const a = anchors(edge); if (!a) return { x: 0, y: 0 }
  return { x: (a.x1 + 3 * a.c1x + 3 * a.c2x + a.x2) / 8, y: (a.y1 + 3 * a.c1y + 3 * a.c2y + a.y2) / 8 }
}
</script>

<template>
  <section class="relation-canvas" aria-label="关系画布" @pointerdown.capture="suppressClick = false" @click.capture="guardClick">
    <div ref="stage" class="stage" @pointerdown="begin($event, 'pan')" @lostpointercapture.self="cancelPointer" @wheel.prevent="wheel">
      <div class="world" :style="{ transform: `translate(${state.viewport.x}px, ${state.viewport.y}px) scale(${state.viewport.zoom})` }">
        <svg class="sequence-edges" aria-hidden="true">
          <path v-for="(pair, index) in sequencePairs" :key="`seq-${index}`" class="sequence-path" :d="sequencePath(pair)" />
        </svg>
        <svg class="edges" aria-label="连线">
          <g v-for="edge in visibleEdges" :key="edge.id" class="edge-group" :class="{ active: selected === edge.source || selected === edge.target }">
            <template v-if="anchors(edge)">
              <path class="edge-path" :d="pathData(anchors(edge))" />
              <text class="edge-delete" :x="edgeMid(edge).x" :y="edgeMid(edge).y" @pointerdown.stop @click.stop="removeEdge(edge.id)">×</text>
            </template>
          </g>
          <path v-if="previewPath" class="edge-preview" :d="previewPath" aria-hidden="true" />
        </svg>
        <article
          v-for="node in visibleNodes" :key="node.id" class="node"
          :class="[node.type, { selected: selected === node.id, armed: connecting && connecting !== node.id, linking: connecting === node.id || linkPreview?.source === node.id, 'shot-active': node.type === 'shot' && node.shotId === activeShotId, pulse: pulseId === node.id }]"
          :style="{ left: `${node.x}px`, top: `${node.y}px` }"
          @pointerdown.stop="begin($event, 'node', node)" @click.stop="onNodeClick(node)" @dblclick.stop="onNodeDoubleClick(node)"
        >
          <header class="node-label" :title="`${labels[node.type]}：${nodeTitle(node)}`">
            <span class="node-kind"><svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path v-for="(d, i) in ICONS[NODE_ICON[node.type]]" :key="i" :d="d" /></svg></span>
            <span class="node-title">{{ nodeTitle(node) }}</span>
            <span class="node-type">{{ labels[node.type] }}</span>
          </header>
          <div class="node-card">
            <template v-if="node.type === 'shot'">
              <div class="node-shot">
                <img v-if="thumbFor(node)" :src="thumbFor(node)" :alt="shotCardTitle(node)" draggable="false" />
                <div v-else class="node-shot-art" :style="{ backgroundImage: gradientFor(node) }">
                  <svg class="icon placeholder" viewBox="0 0 24 24" aria-hidden="true"><path v-for="(d, i) in ICONS.film" :key="i" :d="d" /></svg>
                  <span class="node-shot-scene">{{ shotEntry(node)?.shot.description || '待补首帧' }}</span>
                </div>
                <div class="node-shot-scrim"></div>
                <div class="node-shot-info">
                  <span class="node-shot-no">SHOT {{ String((shotEntry(node)?.index ?? 0) + 1).padStart(2, '0') }}</span>
                  <strong class="node-shot-title">{{ shotCardTitle(node) }}</strong>
                  <div class="node-shot-meta">
                    <span v-for="item in metaFor(node)" :key="item">{{ item }}</span>
                    <span v-if="!metaFor(node).length">待补充参数</span>
                  </div>
                </div>
                <span class="node-shot-badge">{{ thumbFor(node) ? '参考首帧' : '待补首帧' }}</span>
              </div>
            </template>
            <template v-else>
              <img v-if="node.image && Number.isSafeInteger(node.image.uploadId) && node.image.uploadId > 0" :src="`/api/v1/uploads/${node.image.uploadId}`" :alt="node.title" draggable="false" />
              <div v-else class="node-empty">
                <svg class="icon placeholder" viewBox="0 0 24 24" aria-hidden="true"><path v-for="(d, i) in ICONS[NODE_ICON[node.type]]" :key="i" :d="d" /></svg>
                <p>{{ node.metadata || '暂无内容' }}</p>
              </div>
            </template>
            <div class="node-actions" @pointerdown.stop>
              <button type="button" :aria-label="connecting === node.id ? '取消连线' : '连线'" :title="connecting === node.id ? '取消连线' : '连线到其他节点'" @click.stop="useLinkButton(node.id)">
                <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path v-for="(d, i) in ICONS.link" :key="i" :d="d" /></svg>
              </button>
              <button v-if="node.type !== 'shot'" type="button" aria-label="删除" title="删除节点" @click.stop="removeNode(node.id)">
                <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path v-for="(d, i) in ICONS.trash" :key="i" :d="d" /></svg>
              </button>
            </div>
          </div>
          <button
            type="button" class="port port-input" :class="{ 'drop-target': linkPreview?.target === node.id }"
            :aria-label="`${nodeTitle(node)} 输入端口`" title="输入端口"
            :data-input-for="node.id" @pointerdown.stop @click.stop="finishLink(node.id)"
          ></button>
          <button
            type="button" class="port port-output" :aria-label="`${nodeTitle(node)} 输出端口`" title="输出端口"
            :aria-pressed="connecting === node.id"
            @pointerdown.stop="begin($event, 'link', node)" @click.stop="armLink(node.id)"
          ></button>
        </article>
      </div>
    </div>

    <div class="canvas-bar">
      <span class="canvas-mark"></span>
      <strong>关系画布</strong>
      <span class="bar-divider"></span>
      <span class="bar-stat">{{ shotCount }} 镜 · {{ state.nodes.length }} 节点 · {{ state.edges.length }} 关系</span>
      <span class="bar-hint">双击镜头卡片可回到分镜工作台</span>
    </div>

    <nav class="rail" aria-label="画布工具">
      <button v-for="type in addTypes" :key="type" type="button" class="rail-btn" :aria-label="`＋${labels[type]}`" :title="labels[type]" @click="add(type)">
        <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path v-for="(d, i) in ICONS[NODE_ICON[type]]" :key="i" :d="d" /></svg>
      </button>
      <span class="rail-divider"></span>
      <button
        type="button" class="rail-btn" :class="{ on: onlyShots }"
        :aria-label="onlyShots ? '显示全部节点' : '只看分镜'" :aria-pressed="onlyShots"
        :title="onlyShots ? '显示全部节点' : '只看分镜'"
        @click="onlyShots = !onlyShots"
      >
        <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path v-for="(d, i) in ICONS.film" :key="i" :d="d" /></svg>
      </button>
      <button type="button" class="rail-btn" aria-label="按分镜顺序重排" title="按分镜顺序重排" @click="arrangeShots">
        <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path v-for="(d, i) in ICONS.grid" :key="i" :d="d" /></svg>
      </button>
      <button type="button" class="rail-btn" aria-label="回到分镜工作台" title="回到分镜工作台" @click="emit('back-to-board')">
        <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path v-for="(d, i) in ICONS.board" :key="i" :d="d" /></svg>
      </button>
      <span class="rail-divider"></span>
      <button type="button" class="rail-btn" aria-label="自动整理" title="自动整理" @click="arrange">
        <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path v-for="(d, i) in ICONS.grid" :key="i" :d="d" /></svg>
      </button>
      <button type="button" class="rail-btn" aria-label="适应画面" title="适应画面" @click="fit">
        <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path v-for="(d, i) in ICONS.fit" :key="i" :d="d" /></svg>
      </button>
      <button type="button" class="rail-btn" aria-label="重置视图" title="重置视图" @click="resetView">
        <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path v-for="(d, i) in ICONS.reset" :key="i" :d="d" /></svg>
      </button>
    </nav>

    <div class="zoombar">
      <button type="button" aria-label="缩小" title="缩小" @click="zoomButton(1 / 1.2)">
        <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path v-for="(d, i) in ICONS.zoomOut" :key="i" :d="d" /></svg>
      </button>
      <span class="zoom-value">{{ zoomPercent }}%</span>
      <button type="button" aria-label="放大" title="放大" @click="zoomButton(1.2)">
        <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path v-for="(d, i) in ICONS.zoomIn" :key="i" :d="d" /></svg>
      </button>
    </div>

    <p v-if="connecting" class="connect-hint" role="status">
      <span>已选择起点，点击目标节点完成连线</span>
      <button type="button" @click="connecting = null">取消</button>
    </p>

    <aside v-if="active" class="inspector" aria-label="节点信息">
      <div class="inspector-head">
        <strong>节点信息</strong>
        <button type="button" class="inspector-close" aria-label="关闭节点信息" title="关闭" @click="selected = null">
          <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path v-for="(d, i) in ICONS.close" :key="i" :d="d" /></svg>
        </button>
      </div>
      <p class="inspector-type">{{ labels[active.type] }}</p>
      <label v-if="active.type === 'shot'">镜头 <input :value="`${nodeTitle(active)} · ${shotCardTitle(active)}`" readonly /></label>
      <label v-else>标题 <input v-model="active.title" @input="publish" /></label>
      <label>元数据 <textarea v-model="active.metadata" rows="4" placeholder="补充说明、参考方向或备注" @input="publish" /></label>
      <button v-if="active.type === 'shot'" type="button" class="primary" :disabled="active.shotId == null" @click="active.shotId != null && emit('edit-shot', active.shotId)">打开分镜</button>
      <template v-else>
        <label v-if="active.type === 'character-views'">角色 <select v-model="active.characterId" @change="publish"><option :value="null">未选择</option><option v-for="character in characters" :key="character.id" :value="character.id">{{ character.name }}</option></select></label>
        <button type="button" class="primary" @click="emit('select-image', active.id)">选择图片…</button>
      </template>
    </aside>
  </section>
</template>

<style scoped>
.relation-canvas {
  --ink-0: #08080a;
  --ink-1: #121215;
  --ink-2: #17171b;
  --line: #26262c;
  --line-strong: #3a3a44;
  --text: #e9e9ef;
  --muted: #8b8b96;
  --accent: #7d8cff;
  position: relative;
  height: clamp(540px, calc(100vh - 300px), 1080px);
  min-height: 540px;
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: 16px;
  color: var(--text);
  background: radial-gradient(1200px 520px at 50% -10%, #15151a 0%, #0b0b0e 58%, var(--ink-0) 100%);
  isolation: isolate;
}
button, input, textarea, select { font: inherit; }
.icon { width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; }
.stage { position: absolute; inset: 0; overflow: hidden; touch-action: none; cursor: grab; }
.stage:active { cursor: grabbing; }
.world { position: absolute; top: 0; left: 0; transform-origin: 0 0; pointer-events: none; }
.edges { position: absolute; width: 1px; height: 1px; overflow: visible; pointer-events: none; }
.edge-path { fill: none; stroke: #3c3c46; stroke-width: 1.6; pointer-events: stroke; transition: stroke .16s ease; }
.edge-group:hover .edge-path, .edge-group.active .edge-path { stroke: var(--accent); }
.edge-delete { fill: #a0a0ab; font-size: 14px; text-anchor: middle; dominant-baseline: middle; cursor: pointer; opacity: 0; pointer-events: auto; transition: opacity .16s ease, fill .16s ease; }
.edge-group:hover .edge-delete { opacity: 1; fill: #ffb4b4; }
.edge-preview { fill: none; stroke: var(--accent); stroke-width: 2; stroke-dasharray: 6 4; pointer-events: none; }
.node { position: absolute; width: 200px; pointer-events: auto; cursor: grab; user-select: none; }
.node:active { cursor: grabbing; }
.node-label { display: flex; align-items: center; gap: 6px; height: 24px; margin-bottom: 4px; padding: 0 2px; font-size: 11px; color: var(--muted); }
.port { position: absolute; top: 103px; width: 22px; height: 22px; padding: 0; transform: translate(-50%, -50%); display: grid; place-items: center; border: 0; border-radius: 50%; background: transparent; cursor: crosshair; }
.port-input { left: 0; }
.port-output { left: 100%; }
.port::before { content: ''; width: 10px; height: 10px; box-sizing: border-box; border: 2px solid #8b8b96; border-radius: 50%; background: var(--ink-1); }
.port:hover::before, .port:focus-visible::before, .port.drop-target::before, .node.linking .port-output::before { background: var(--accent); border-color: var(--accent); }
.port:focus-visible, .port.drop-target { outline: 2px solid var(--accent); outline-offset: -3px; }
.node-kind { display: grid; place-items: center; width: 15px; height: 15px; color: #74747f; }
.node-kind .icon { width: 13px; height: 13px; stroke-width: 1.7; }
.node-title { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #b6b6c0; }
.node-type { margin-left: auto; font-size: 9px; letter-spacing: .4px; color: #5f5f69; }
.node-card { position: relative; height: 150px; border: 1px solid var(--line); border-radius: 12px; overflow: hidden; background: linear-gradient(180deg, var(--ink-2) 0%, #131317 100%); box-shadow: 0 10px 26px #00000059; transition: border-color .16s ease, box-shadow .16s ease, transform .16s ease; }
.node:hover .node-card { border-color: #37373f; }
.node.selected .node-card { border-color: #5b64c4; box-shadow: 0 0 0 1px #5b64c4, 0 14px 34px #0000006b; }
.node.armed .node-card { border-color: #40405a; }
.node.armed:hover .node-card { border-color: var(--accent); }
.node.linking .node-card { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent), 0 0 22px #7d8cff40; }
.node-card img { display: block; width: 100%; height: 100%; object-fit: cover; }
.node-empty { display: grid; place-content: center; justify-items: center; gap: 7px; height: 100%; padding: 0 16px; text-align: center; }
.node-empty .placeholder { width: 22px; height: 22px; color: #3f3f49; stroke-width: 1.4; }
.node-empty p { margin: 0; font-size: 11px; line-height: 1.5; color: #6e6e79; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.node-actions { position: absolute; top: 6px; right: 6px; display: flex; gap: 4px; opacity: 0; transition: opacity .16s ease; }
.node:hover .node-actions, .node.selected .node-actions, .node:focus-within .node-actions { opacity: 1; }
.node-actions button { display: grid; place-items: center; width: 26px; height: 26px; padding: 0; border: 1px solid #30303a; border-radius: 8px; background: #17171bee; color: #c2c2cc; backdrop-filter: blur(6px); }
.node-actions button:hover { border-color: #4c4c85; color: #dfe2ff; }
.node-actions .icon { width: 14px; height: 14px; }
.canvas-bar { position: absolute; top: 14px; left: 74px; display: flex; align-items: center; gap: 9px; height: 32px; padding: 0 12px; border: 1px solid #212127; border-radius: 10px; background: #0d0d10cc; color: var(--muted); font-size: 11px; backdrop-filter: blur(14px); pointer-events: none; }
.canvas-bar strong { color: #d6d6de; font-size: 11px; font-weight: 600; letter-spacing: .2px; }
.canvas-mark { width: 6px; height: 6px; border-radius: 50%; background: var(--accent); box-shadow: 0 0 10px #7d8cffaa; }
.bar-divider { width: 1px; height: 11px; background: #2b2b33; }
.bar-stat { color: #8f8f9b; }
.bar-hint { color: #5c5c66; }
.rail { position: absolute; top: 58px; left: 14px; display: flex; flex-direction: column; gap: 4px; padding: 6px; border: 1px solid #212127; border-radius: 14px; background: #101013d9; backdrop-filter: blur(16px); box-shadow: 0 12px 30px #00000059; }
.rail-btn { display: grid; place-items: center; width: 36px; height: 36px; padding: 0; border: 1px solid transparent; border-radius: 10px; background: transparent; color: #a5a5b0; transition: background .14s ease, color .14s ease, border-color .14s ease; }
.rail-btn:hover { background: #1d1d23; border-color: #2b2b33; color: #ffffff; }
.rail-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.rail-divider { height: 1px; margin: 4px 2px; background: #26262d; }
.zoombar { position: absolute; left: 14px; bottom: 14px; display: flex; align-items: center; gap: 2px; height: 36px; padding: 0 5px; border: 1px solid #212127; border-radius: 12px; background: #101013d9; backdrop-filter: blur(16px); }
.zoombar button { display: grid; place-items: center; width: 28px; height: 28px; padding: 0; border: 0; border-radius: 8px; background: transparent; color: #a5a5b0; }
.zoombar button:hover { background: #1d1d23; color: #ffffff; }
.zoombar .icon { width: 15px; height: 15px; }
.zoom-value { min-width: 42px; text-align: center; font-size: 11px; font-variant-numeric: tabular-nums; color: #b9b9c4; }
.connect-hint { position: absolute; top: 14px; left: 50%; transform: translateX(-50%); display: flex; align-items: center; gap: 10px; margin: 0; padding: 7px 10px 7px 14px; border: 1px solid #3a3f68; border-radius: 999px; background: #171a2ee6; color: #ccd2ff; font-size: 11px; box-shadow: 0 12px 30px #00000066; }
.connect-hint button { padding: 3px 9px; border: 1px solid #43497a; border-radius: 999px; background: transparent; color: #dfe3ff; font-size: 11px; }
.connect-hint button:hover { background: #262b4a; }
.inspector { position: absolute; top: 58px; right: 14px; display: flex; flex-direction: column; gap: 12px; width: 248px; max-height: calc(100% - 108px); padding: 14px; overflow-y: auto; overscroll-behavior: contain; border: 1px solid var(--ui-border); border-radius: var(--ui-radius-panel); background: var(--ui-surface-raised); box-shadow: var(--ui-shadow-panel); }
.inspector-head { display: flex; align-items: center; justify-content: space-between; }
.inspector-head strong { font-size: 12px; font-weight: 600; color: #dcdce4; }
.inspector-close { display: grid; place-items: center; width: 24px; height: 24px; padding: 0; border: 0; border-radius: 6px; background: transparent; color: #7a7a85; }
.inspector-close:hover { background: #1d1d23; color: #ffffff; }
.inspector-close .icon { width: 14px; height: 14px; }
.inspector-type { margin: -6px 0 0; font-size: 10px; letter-spacing: .4px; color: #6b6b76; }
.inspector label { display: grid; gap: 5px; font-size: 11px; color: #9a9aa5; }
.inspector input, .inspector textarea, .inspector select { width: 100%; box-sizing: border-box; padding: 7px 9px; border: 1px solid var(--ui-border); border-radius: var(--ui-radius-field); background: var(--ui-surface-field); color: var(--ui-text); font-size: 11px; transition: border-color .14s ease; }
.inspector textarea { min-height: 78px; resize: vertical; line-height: 1.6; }
.inspector .primary { padding: 8px 10px; border: 1px solid #454c9c; border-radius: 9px; background: #23264a; color: #e2e5ff; font-size: 11px; }
.inspector .primary:hover:not(:disabled) { background: #2c3060; }
.inspector .primary:disabled { opacity: .5; cursor: not-allowed; }
@media (max-width: 1023px) {
  .canvas-bar { left: 14px; right: 14px; top: 62px; }
  .bar-hint { display: none; }
  .rail { top: 106px; }
  .inspector { top: 106px; }
}
@media (max-width: 767px) {
  .relation-canvas { height: clamp(460px, 72vh, 760px); min-height: 460px; border-radius: 12px; }
  .canvas-bar { top: 10px; left: 10px; right: auto; max-width: calc(100% - 20px); }
  .canvas-bar .bar-stat { display: none; }
  .rail { top: auto; bottom: 58px; left: 10px; right: 10px; flex-direction: row; justify-content: space-between; overflow-x: auto; }
  .rail-divider { width: 1px; height: auto; margin: 4px; }
  .zoombar { left: 10px; bottom: 10px; }
  .inspector { top: auto; right: 10px; left: 10px; bottom: 58px; width: auto; max-height: 46%; }
  .connect-hint { top: 54px; }
}

/* ---- 分镜卡片与工作台联动状态 ---- */
.node-shot { position: relative; height: 100%; }
.node-shot-art { display: grid; place-content: center; justify-items: center; gap: 8px; height: 100%; padding: 0 14px; background-size: cover; background-position: center; text-align: center; }
.node-shot-art .placeholder { width: 26px; height: 26px; color: #ffffff55; stroke-width: 1.3; }
.node-shot-scene { max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 10px; letter-spacing: .5px; color: #ffffffb0; }
.node-shot-scrim { position: absolute; inset: 0; background: linear-gradient(180deg, #0000 34%, #000000d9 100%); pointer-events: none; }
.node-shot-info { position: absolute; left: 10px; right: 10px; bottom: 9px; display: grid; gap: 2px; pointer-events: none; }
.node-shot-no { font: 9px 'DM Mono', monospace; letter-spacing: 1px; color: #fbbf24; }
.node-shot-title { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 12px; font-weight: 600; color: #f8fafc; text-shadow: 0 1px 4px #000000aa; }
.node-shot-meta { display: flex; gap: 5px; overflow: hidden; }
.node-shot-meta span { padding: 1px 5px; border: 1px solid #ffffff22; border-radius: 999px; background: #0f172a99; font-size: 9px; color: #cbd5e1; white-space: nowrap; }
.node-shot-badge { position: absolute; top: 8px; left: 8px; padding: 2px 7px; border: 1px solid #ffffff33; border-radius: 999px; background: #0f172acc; font-size: 9px; color: #e2e8f0; letter-spacing: .3px; }
.node.shot-active .node-card { border-color: #f59e0b99; box-shadow: 0 0 0 1px #f59e0b66, 0 14px 34px #00000080; }
.node.pulse .node-card { animation: node-pulse 1.4s ease; }
@keyframes node-pulse {
  0%, 100% { box-shadow: 0 0 0 0 #f59e0b00; }
  35% { box-shadow: 0 0 0 4px #f59e0b66, 0 0 32px #f59e0b55; }
}
.sequence-edges { position: absolute; width: 1px; height: 1px; overflow: visible; pointer-events: none; }
.sequence-path { fill: none; stroke: #f59e0b55; stroke-width: 1.4; stroke-dasharray: 5 6; }
.rail-btn.on { background: #2a2415; border-color: #f59e0b44; color: #fbbf24; }
</style>
