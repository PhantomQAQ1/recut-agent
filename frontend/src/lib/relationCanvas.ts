/** 可序列化的关系画布模型；持久化和历史记录由宿主负责。 */
export type RelationNodeType = 'shot' | 'first-frame' | 'last-frame' | 'key-frame' | 'reference' | 'character-views'
export type RelationImage = { uploadId: number; url: string }
export type RelationNode = {
  id: string
  type: RelationNodeType
  x: number
  y: number
  title: string
  metadata: string
  shotId?: number
  characterId?: number | null
  /** 三视图也是单张整体图片，不拆分为三个资源。 */
  image?: RelationImage | null
}
export type RelationEdge = { id: string; source: string; target: string }
export type RelationViewport = { x: number; y: number; zoom: number }
export type RelationCanvasModel = { nodes: RelationNode[]; edges: RelationEdge[]; viewport: RelationViewport }
export type RelationCharacter = { id: number; name: string }
export type RelationReference = { upload_id: number; url: string; character_id?: number | null }
