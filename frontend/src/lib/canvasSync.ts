/**
 * 分镜工作台 → 关系画布的投影规则。
 *
 * 这里刻意保持纯函数：节点 id、自动补卡片、重排都可以脱离 Vue 单测，
 * 也避免画布组件反过来依赖 App 的响应式状态。
 */
import type { RelationCanvasModel, RelationNode } from './relationCanvas'
import type { Shot } from './types'

/** 一个镜头在画布上的唯一节点 id。 */
export function shotNodeId(shotId: number): string {
  return `shot-${shotId}`
}

/** 卡片初始落位：4 列网格，和画布「自动整理」的节奏一致。 */
const COLUMNS = 4
const COLUMN_WIDTH = 250
const ROW_HEIGHT = 200

function positionFor(index: number): { x: number; y: number } {
  return { x: (index % COLUMNS) * COLUMN_WIDTH, y: Math.floor(index / COLUMNS) * ROW_HEIGHT }
}

/**
 * 让画布与分镜列表对齐：
 * - 镜头删除后，对应节点和悬空连线一起清掉；
 * - 镜头新增后，补一张 shot 节点（已有节点保留原位置）；
 * - 用户手动连的边只在两端都存在时保留。
 */
export function syncShotNodes(model: RelationCanvasModel, shots: Shot[]): RelationCanvasModel {
  const shotIds = new Set(shots.map((shot) => shot.id))
  const nodes = model.nodes.filter(
    (node) => node.type !== 'shot' || (node.shotId != null && shotIds.has(node.shotId)),
  )
  const existing = new Set(
    nodes.filter((node) => node.type === 'shot' && node.shotId != null).map((node) => node.shotId),
  )
  shots.forEach((shot, index) => {
    if (existing.has(shot.id)) return
    nodes.push({
      id: shotNodeId(shot.id),
      type: 'shot',
      shotId: shot.id,
      ...positionFor(index),
      title: `第 ${index + 1} 镜`,
      metadata: '',
    })
  })
  const ids = new Set(nodes.map((node) => node.id))
  return {
    nodes,
    edges: model.edges.filter((edge) => ids.has(edge.source) && ids.has(edge.target)),
    viewport: model.viewport,
  }
}

/**
 * 按当前分镜顺序重排 shot 节点；自由节点保持原位。
 * 返回新对象，便于直接写回 canvasDoc。
 */
export function arrangeShotNodes(model: RelationCanvasModel, shots: Shot[]): RelationCanvasModel {
  const order = new Map(shots.map((shot, index) => [shot.id, index]))
  const shotNodes = model.nodes
    .filter((node) => node.type === 'shot' && node.shotId != null && order.has(node.shotId))
    .sort((a, b) => (order.get(a.shotId!) ?? 0) - (order.get(b.shotId!) ?? 0))
  const positions = new Map(
    shotNodes.map((node, index) => [node.id, positionFor(index)] as const),
  )
  return {
    ...model,
    nodes: model.nodes.map((node) => {
      const position = positions.get(node.id)
      return position ? { ...node, ...position } : node
    }),
  }
}

/** 找到某个镜头对应的画布节点。 */
export function findShotNode(model: RelationCanvasModel, shotId: number): RelationNode | undefined {
  return model.nodes.find((node) => node.type === 'shot' && node.shotId === shotId)
}
