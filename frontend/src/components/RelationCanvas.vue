<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { RelationCanvasModel, RelationCharacter, RelationNode, RelationNodeType } from '../lib/relationCanvas'

const props = withDefaults(defineProps<{ modelValue: RelationCanvasModel; characters?: RelationCharacter[] }>(), { characters: () => [] })
const emit = defineEmits<{
  'update:modelValue': [value: RelationCanvasModel]
  'edit-shot': [shotId: number]
  'select-image': [nodeId: string]
  'viewport-change': [viewport: RelationCanvasModel['viewport']]
}>()
const clone = (value: RelationCanvasModel): RelationCanvasModel => ({ nodes: value.nodes.map(n => ({ ...n, image: n.image ? { ...n.image } : n.image })), edges: value.edges.map(e => ({ ...e })), viewport: { ...value.viewport } })
const state = ref(clone(props.modelValue))
watch(() => props.modelValue, value => { if (!gesture) state.value = clone(value) }, { deep: true })
const stage = ref<HTMLElement | null>(null)
const selected = ref<string | null>(null)
const connecting = ref<string | null>(null)
const labels: Record<RelationNodeType, string> = { shot: '分镜', 'first-frame': '首帧', 'last-frame': '尾帧', 'key-frame': '关键帧', reference: '参考图', 'character-views': '人物三视图' }
const active = computed(() => state.value.nodes.find(n => n.id === selected.value))
const width = 200, height = 150
const nodeById = (id: string) => state.value.nodes.find(n => n.id === id)
const publish = () => emit('update:modelValue', clone(state.value))
const uid = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
let gesture: { kind: 'node' | 'pan'; id?: string; pointer: number; startX: number; startY: number; x: number; y: number; moved: boolean } | null = null
function add(type: RelationNodeType) {
  const rect = stage.value?.getBoundingClientRect()
  const v = state.value.viewport
  state.value.nodes.push({ id: uid(), type, x: ((rect?.width ?? 500) / 2 - v.x) / v.zoom - width / 2, y: ((rect?.height ?? 400) / 2 - v.y) / v.zoom - height / 2, title: labels[type], metadata: '' })
  publish()
}
function begin(event: PointerEvent, kind: 'node' | 'pan', node?: RelationNode) {
  if (event.button !== 0 || gesture) return
  if (kind === 'node' && node) selected.value = node.id
  gesture = { kind, id: node?.id, pointer: event.pointerId, startX: event.clientX, startY: event.clientY, x: kind === 'node' ? node!.x : state.value.viewport.x, y: kind === 'node' ? node!.y : state.value.viewport.y, moved: false }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', end)
  window.addEventListener('pointercancel', cancel)
}
function move(event: PointerEvent) {
  if (!gesture || event.pointerId !== gesture.pointer) return
  const dx = event.clientX - gesture.startX, dy = event.clientY - gesture.startY
  if (Math.abs(dx) + Math.abs(dy) > 3) gesture.moved = true
  if (gesture.kind === 'pan') { state.value.viewport.x = gesture.x + dx; state.value.viewport.y = gesture.y + dy }
  else { const node = nodeById(gesture.id!); if (node) { node.x = gesture.x + dx / state.value.viewport.zoom; node.y = gesture.y + dy / state.value.viewport.zoom } }
}
function cleanup() { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', end); window.removeEventListener('pointercancel', cancel) }
function end(event: PointerEvent) {
  if (!gesture || event.pointerId !== gesture.pointer) return
  const previous = gesture; gesture = null; cleanup()
  if (previous.moved) {
    if (previous.kind === 'pan') { const viewport = { ...state.value.viewport }; state.value = clone(props.modelValue); state.value.viewport = viewport; emit('viewport-change', viewport) }
    else {
      const position = nodeById(previous.id!)
      const latest = clone(props.modelValue)
      const node = latest.nodes.find(item => item.id === previous.id)
      if (node && position) { node.x = position.x; node.y = position.y; state.value = latest; publish() }
      else state.value = latest
    }
  } else state.value = clone(props.modelValue)
}
function cancel(event: PointerEvent) { if (gesture && event.pointerId === gesture.pointer) { gesture = null; cleanup(); state.value = clone(props.modelValue) } }
onBeforeUnmount(cleanup)
function connect(id: string) {
  if (!connecting.value) { connecting.value = id; return }
  const source = connecting.value; connecting.value = null
  if (source !== id && !state.value.edges.some(e => e.source === source && e.target === id)) { state.value.edges.push({ id: uid(), source, target: id }); publish() }
}
function removeNode(id: string) { state.value.nodes = state.value.nodes.filter(n => n.id !== id); state.value.edges = state.value.edges.filter(e => e.source !== id && e.target !== id); if (selected.value === id) selected.value = null; if (connecting.value === id) connecting.value = null; publish() }
function removeEdge(id: string) { state.value.edges = state.value.edges.filter(e => e.id !== id); publish() }
function zoomAt(factor: number, x: number, y: number) { const v = state.value.viewport; const next = Math.max(.2, Math.min(2, v.zoom * factor)); v.x = x - (x - v.x) * next / v.zoom; v.y = y - (y - v.y) * next / v.zoom; v.zoom = next; emit('viewport-change', { ...v }) }
function wheel(event: WheelEvent) { const rect = stage.value?.getBoundingClientRect(); if (rect) zoomAt(event.deltaY < 0 ? 1.1 : 1 / 1.1, event.clientX - rect.left, event.clientY - rect.top) }
function fit() {
  const nodes = state.value.nodes, rect = stage.value?.getBoundingClientRect(); if (!nodes.length || !rect) return
  const minX = Math.min(...nodes.map(n => n.x)), minY = Math.min(...nodes.map(n => n.y)), maxX = Math.max(...nodes.map(n => n.x + width)), maxY = Math.max(...nodes.map(n => n.y + height))
  const zoom = Math.max(.2, Math.min(2, (rect.width - 80) / (maxX - minX), (rect.height - 80) / (maxY - minY)))
  state.value.viewport = { x: (rect.width - (maxX - minX) * zoom) / 2 - minX * zoom, y: (rect.height - (maxY - minY) * zoom) / 2 - minY * zoom, zoom }; emit('viewport-change', { ...state.value.viewport })
}
function arrange() { state.value.nodes.forEach((node, i) => { node.x = (i % 4) * 250; node.y = Math.floor(i / 4) * 200 }); publish(); fit() }
function zoomButton(factor: number) { const rect = stage.value?.getBoundingClientRect(); if (rect) zoomAt(factor, rect.width / 2, rect.height / 2) }
function resetView() { state.value.viewport = { x: 0, y: 0, zoom: 1 }; emit('viewport-change', { ...state.value.viewport }) }
</script>

<template>
  <section class="relation-canvas" aria-label="关系画布">
    <div class="toolbar">
      <template v-for="(label, type) in labels" :key="type"><button v-if="type !== 'shot'" type="button" @click="add(type)">＋{{ label }}</button></template>
      <button type="button" @click="arrange">自动整理</button><button type="button" @click="fit">适应画面</button><button type="button" aria-label="缩小" @click="zoomButton(1 / 1.2)">−</button><button type="button" aria-label="放大" @click="zoomButton(1.2)">＋</button><button type="button" @click="resetView">重置视图</button>
      <small>连线仅用于整理关系，不参与生成。</small>
      <span v-if="connecting">请选择目标节点的连线按钮 <button type="button" @click="connecting = null">取消</button></span>
    </div>
    <div ref="stage" class="stage" @pointerdown.self="begin($event, 'pan')" @wheel.prevent="wheel">
      <div class="world" :style="{ transform: `translate(${state.viewport.x}px, ${state.viewport.y}px) scale(${state.viewport.zoom})` }">
        <svg class="edges" aria-label="连线">
          <g v-for="edge in state.edges" :key="edge.id">
            <template v-if="nodeById(edge.source) && nodeById(edge.target)">
              <line :x1="nodeById(edge.source)!.x + width" :y1="nodeById(edge.source)!.y + height / 2" :x2="nodeById(edge.target)!.x" :y2="nodeById(edge.target)!.y + height / 2" />
              <text :x="(nodeById(edge.source)!.x + width + nodeById(edge.target)!.x) / 2" :y="(nodeById(edge.source)!.y + nodeById(edge.target)!.y + height) / 2" class="edge-delete" @pointerdown.stop @click.stop="removeEdge(edge.id)">×</text>
            </template>
          </g>
        </svg>
        <article v-for="node in state.nodes" :key="node.id" class="node" :class="{ selected: selected === node.id }" :style="{ left: `${node.x}px`, top: `${node.y}px` }" @pointerdown.stop="selected = node.id">
          <header @pointerdown.stop="begin($event, 'node', node)">{{ labels[node.type] }} <span>{{ node.title }}</span></header>
          <img v-if="node.image && Number.isSafeInteger(node.image.uploadId) && node.image.uploadId > 0" :src="`/api/v1/uploads/${node.image.uploadId}`" :alt="node.title" draggable="false" />
          <p v-else>{{ node.metadata || '暂无内容' }}</p>
          <div class="node-actions" @pointerdown.stop><button type="button" @click.stop="connect(node.id)">{{ connecting === node.id ? '起点' : '连线' }}</button><button v-if="node.type !== 'shot'" type="button" @click.stop="removeNode(node.id)">删除</button></div>
        </article>
      </div>
    </div>
    <aside v-if="active" class="inspector" aria-label="节点信息">
      <strong>节点信息</strong>
      <label>标题 <input v-model="active.title" @input="publish" /></label>
      <label>元数据 <textarea v-model="active.metadata" @input="publish" /></label>
      <button v-if="active.type === 'shot'" type="button" :disabled="active.shotId == null" @click="active.shotId != null && emit('edit-shot', active.shotId)">打开分镜</button>
      <template v-else>
        <label v-if="active.type === 'character-views'">角色 <select v-model="active.characterId" @change="publish"><option :value="null">未选择</option><option v-for="character in characters" :key="character.id" :value="character.id">{{ character.name }}</option></select></label>
        <button type="button" @click="emit('select-image', active.id)">选择图片…</button>
      </template>
    </aside>
  </section>
</template>

<style scoped>
.relation-canvas { display:grid; grid-template-columns:minmax(0,1fr) 220px; border:1px solid #556; color:#e8eaf1; background:#171b27; min-height:500px; }
.toolbar { grid-column:1 / -1; display:flex; gap:6px; padding:8px; flex-wrap:wrap; background:#252b3b; }
button, input, textarea, select { font:inherit; } button { cursor:pointer; } .stage { position:relative; overflow:hidden; min-height:460px; touch-action:none; background-color:#171b27; background-image:radial-gradient(#3b4456 1px,transparent 1px); background-size:20px 20px; cursor:grab; }
.world { position:absolute; top:0; left:0; transform-origin:0 0; pointer-events:none; } .edges { position:absolute; width:1px; height:1px; overflow:visible; pointer-events:none; } .edges line { stroke:#83a5ef; stroke-width:2; } .edge-delete { fill:#ff9d9d; font-size:22px; cursor:pointer; pointer-events:auto; }
.node { box-sizing:border-box; position:absolute; width:200px; height:150px; border:1px solid #66738b; border-radius:8px; background:#293143; overflow:hidden; pointer-events:auto; cursor:grab; touch-action:none; } .node.selected { border-color:#a8c0ff; box-shadow:0 0 0 2px #668cef; } .node header { padding:6px; background:#37445c; font-size:12px; } .node header span { font-weight:bold; } .node img { display:block; width:100%; height:85px; object-fit:contain; } .node p { margin:8px; height:70px; overflow:hidden; font-size:12px; } .node-actions { position:absolute; right:4px; bottom:4px; display:flex; gap:4px; }
.inspector { padding:12px; display:flex; flex-direction:column; gap:10px; background:#222a39; } .inspector label { display:grid; gap:4px; font-size:12px; } .inspector input, .inspector textarea, .inspector select { width:100%; box-sizing:border-box; } .inspector textarea { min-height:80px; resize:vertical; }
@media (max-width: 700px) { .relation-canvas { grid-template-columns:minmax(0,1fr); } .toolbar { grid-column:1; } .stage { min-height:340px; } .inspector { grid-column:1; } }
</style>
